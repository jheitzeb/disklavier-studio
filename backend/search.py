"""Fast, accurate typo-tolerant search engine across songs, artists, albums, playlists, and genres."""

from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional

from .db import LibraryDB
from .metadata import GENRE_DEFINITIONS, normalize_search_text

STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "and", "or",
    "is", "it", "be", "by", "as", "my", "me", "i", "you", "your", "we",
    "no", "not", "do", "so", "up", "from", "with", "that", "this",
}


def _levenshtein_leq(a: str, b: str, max_dist: int = 2) -> int:
    """Fast bounded Levenshtein distance; returns max_dist + 1 if distance exceeds max_dist."""
    la, lb = len(a), len(b)
    if abs(la - lb) > max_dist:
        return max_dist + 1
    if a == b:
        return 0
    if la == 0:
        return lb
    if lb == 0:
        return la
    prev = list(range(lb + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [0] * lb
        row_min = i
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            val = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
            curr[j] = val
            if val < row_min:
                row_min = val
        if row_min > max_dist:
            return max_dist + 1
        prev = curr
    return prev[lb]


def _score_token_against_words(
    token: str,
    words: List[str],
    full_str: str,
    is_last_token: bool = True,
    multi_word: bool = False,
) -> float:
    """Score how well a single query token matches a list of normalized target words.

    Stays intentionally strict on short words and multi-word queries so typing a
    specific multi-word song title never returns unrelated noise.
    """
    if not token or not full_str:
        return 0.0
    if token in words:
        return 1.0

    tlen = len(token)

    # Prefix match on any word:
    # - Always allowed for words of length >= 3, or for the last token while user is mid-typing.
    # - Disallowed for completed 1-2 char words (e.g. "be" in "won't you be my neighbor" should NOT match "believe").
    if tlen >= 3 or is_last_token:
        for w in words:
            if w.startswith(token):
                return 0.94 if tlen >= 3 else 0.88

    # Substring match inside a word only for longer tokens (>= 4 chars)
    if tlen >= 4 and token in full_str:
        return 0.82

    # Short words (<= 3 chars) never fuzzy-match via edit distance (prevents "be"->"me", "my"->"by", "in"->"on")
    if tlen <= 3:
        return 0.0

    # Strict bounded Levenshtein typo tolerance:
    # - On 4-5 char words: allow 1 typo ONLY if first character matches (prevents "wont"->"dont", "love"->"live")
    # - On 6-8 char words: allow 1 typo (e.g. "neighber"->"neighbor", "chopen"->"chopin", "guarldy"->"guaraldi")
    # - On 9+ char words: allow 2 typos (e.g. "rachmaninoff")
    if tlen <= 5:
        max_d = 1
        require_same_first = True
    elif tlen <= 8:
        max_d = 1
        require_same_first = multi_word
    else:
        max_d = 2 if not multi_word else 1
        require_same_first = False

    best = 0.0
    for w in words:
        if len(w) < 4:
            continue
        if abs(len(w) - tlen) > max_d:
            continue
        if require_same_first and w[0] != token[0]:
            continue
        d = _levenshtein_leq(token, w, max_d)
        if d <= max_d:
            score = max(0.62, 0.86 - d * 0.14)
            if score > best:
                best = score
    return best


class FuzzySearchIndex:
    """In-memory search index refreshed on startup and after library syncs."""

    def __init__(self, db: LibraryDB) -> None:
        self.db = db
        self._lock = threading.RLock()
        self._songs: List[Dict[str, Any]] = []
        self._albums: List[Dict[str, Any]] = []
        self._artists: List[Dict[str, Any]] = []
        self._custom_playlists: List[Dict[str, Any]] = []
        self.refresh()

    def refresh(self) -> None:
        songs = self.db.get_all_songs_for_search()
        albums = self.db.list_albums(limit=5000)
        artists = self.db.list_artists(limit=5000)
        custom_playlists = self.db.list_custom_playlists()

        indexed_songs = []
        for s in songs:
            norm_title = normalize_search_text(s["title"])
            norm_artist = normalize_search_text(s["artist"])
            norm_album = normalize_search_text(s["album_title"])
            blob = s.get("search_blob") or normalize_search_text(f"{norm_title} {norm_artist} {norm_album}")
            indexed_songs.append(
                {
                    "song": {k: v for k, v in s.items() if k != "search_blob"},
                    "norm_title": norm_title,
                    "title_words": norm_title.split(),
                    "norm_artist": norm_artist,
                    "artist_words": norm_artist.split(),
                    "norm_album": norm_album,
                    "album_words": norm_album.split(),
                    "blob": blob,
                    "blob_words": blob.split(),
                }
            )

        indexed_albums = []
        for a in albums:
            nt = normalize_search_text(a["title"])
            na = normalize_search_text(a.get("primary_artist", ""))
            blob = f"{nt} {na}".strip()
            indexed_albums.append(
                {
                    "album": a,
                    "norm_title": nt,
                    "blob": blob,
                    "words": blob.split(),
                }
            )

        indexed_artists = []
        for ar in artists:
            na = normalize_search_text(ar["artist"])
            indexed_artists.append({"artist": ar, "norm": na, "words": na.split()})

        indexed_cpl = []
        for pl in custom_playlists:
            nt = normalize_search_text(f"{pl['name']} {pl.get('description', '')}")
            indexed_cpl.append({"playlist": pl, "norm": nt, "words": nt.split()})

        with self._lock:
            self._songs = indexed_songs
            self._albums = indexed_albums
            self._artists = indexed_artists
            self._custom_playlists = indexed_cpl

    def search(
        self,
        query: str,
        source: Optional[str] = None,
        genre: Optional[str] = None,
        limit_songs: int = 50,
        limit_entities: int = 12,
    ) -> Dict[str, Any]:
        q_norm = normalize_search_text(query)
        if not q_norm:
            return {
                "query": query,
                "top_result": None,
                "songs": [],
                "artists": [],
                "albums": [],
                "playlists": [],
                "genres": [],
            }

        tokens = q_norm.split()
        num_tokens = len(tokens)
        multi_word = num_tokens >= 3
        with self._lock:
            songs_snap = self._songs
            albums_snap = self._albums
            artists_snap = self._artists
            cpl_snap = self._custom_playlists

        def score_entity(words: List[str], full_str: str) -> Optional[float]:
            scores = [
                _score_token_against_words(t, words, full_str, is_last_token=(i == num_tokens - 1), multi_word=multi_word)
                for i, t in enumerate(tokens)
            ]
            if not all(sc >= 0.62 for sc in scores):
                return None
            avg = sum(scores) / num_tokens
            if avg < (0.72 if multi_word else 0.65):
                return None
            return avg

        # 1. Genres match
        genre_hits = []
        for g in GENRE_DEFINITIONS:
            gn = normalize_search_text(g["name"])
            avg = score_entity(gn.split(), gn)
            if avg is not None:
                genre_hits.append((avg, g))
        genre_hits.sort(key=lambda x: -x[0])

        # 2. Artists match
        artist_hits = []
        for entry in artists_snap:
            avg = score_entity(entry["words"], entry["norm"])
            if avg is not None:
                boost = 0.25 if entry["norm"].startswith(q_norm) else (0.15 if q_norm in entry["norm"] else 0.0)
                artist_hits.append((avg + boost + min(0.12, entry["artist"]["song_count"] * 0.002), entry["artist"]))
        artist_hits.sort(key=lambda x: -x[0])

        # 3. Albums & Native Playlists match
        album_hits = []
        playlist_hits = []
        for entry in cpl_snap:
            avg = score_entity(entry["words"], entry["norm"])
            if avg is not None:
                playlist_hits.append((avg + 0.15, {"kind": "custom", **entry["playlist"]}))

        for entry in albums_snap:
            alb = entry["album"]
            if source and source != "all" and alb["source"] != source:
                continue
            if genre and genre != "all" and alb["primary_genre"] != genre:
                continue
            avg = score_entity(entry["words"], entry["blob"])
            if avg is not None:
                boost = 0.2 if entry["norm_title"].startswith(q_norm) else (0.1 if q_norm in entry["norm_title"] else 0.0)
                if alb["source"] == "playlist":
                    playlist_hits.append((avg + boost, {"kind": "native", **alb}))
                else:
                    album_hits.append((avg + boost, alb))

        album_hits.sort(key=lambda x: -x[0])
        playlist_hits.sort(key=lambda x: -x[0])

        # 4. Songs match (deduplicate playlist shadows when searching All Sources)
        song_hits = []
        min_avg = 0.72 if multi_word else 0.62
        for entry in songs_snap:
            s = entry["song"]
            if source and source != "all":
                if s["source"] != source:
                    continue
            else:
                if s["source"] == "playlist":
                    continue
            if genre and genre != "all" and genre not in s["genres"]:
                continue

            blob = entry["blob"]
            if q_norm in entry["norm_title"]:
                score = 1.60 if entry["norm_title"].startswith(q_norm) else 1.40
            elif q_norm in entry["norm_artist"] and entry["norm_artist"]:
                score = 1.25
            elif q_norm in entry["norm_album"]:
                score = 1.05
            else:
                # Per-token scoring weighted toward title > artist > album > blob
                t_sum = 0.0
                missed_non_stopword = 0
                missed_stopword = 0
                title_hits = 0
                for i, tok in enumerate(tokens):
                    is_last = i == num_tokens - 1
                    st = _score_token_against_words(tok, entry["title_words"], entry["norm_title"], is_last, multi_word)
                    sa = (
                        _score_token_against_words(tok, entry["artist_words"], entry["norm_artist"], is_last, multi_word)
                        if entry["norm_artist"]
                        else 0.0
                    )
                    sal = _score_token_against_words(tok, entry["album_words"], entry["norm_album"], is_last, multi_word)
                    # Only fall back to blob on 1-2 word queries or if token is a distinctive word (>= 4 chars)
                    sb = 0.0
                    if max(st, sa, sal) < 0.6 and (not multi_word or len(tok) >= 4):
                        sb = _score_token_against_words(tok, entry["blob_words"], blob, is_last, multi_word)

                    raw_best = max(st, sa, sal, sb)
                    if raw_best >= 0.62:
                        if st >= 0.62:
                            title_hits += 1
                        weighted = max(st * 1.15, sa * 1.02, sal * 0.85, sb * 0.72)
                        t_sum += weighted
                    else:
                        if tok in STOPWORDS or len(tok) <= 2:
                            missed_stopword += 1
                        else:
                            missed_non_stopword += 1
                            break  # Never drop a distinctive content word!

                if missed_non_stopword > 0:
                    continue
                # On long queries (>= 4 words), allow at most 1 missed stopword (e.g. "the" / "a")
                if missed_stopword > 0 and not (num_tokens >= 4 and missed_stopword == 1):
                    continue

                score = t_sum / num_tokens
                if score < min_avg:
                    continue
                if title_hits == num_tokens:
                    score += 0.12

            score += min(0.12, s.get("play_count", 0) * 0.008)
            if s.get("is_favorite"):
                score += 0.05
            song_hits.append((score, s))

        song_hits.sort(key=lambda x: (-x[0], -x[1].get("play_count", 0), x[1]["title"].lower()))

        top_result = None
        candidates = []
        if artist_hits:
            candidates.append((artist_hits[0][0] + 0.15, {"type": "artist", "item": artist_hits[0][1]}))
        if song_hits:
            candidates.append((song_hits[0][0], {"type": "song", "item": song_hits[0][1]}))
        if album_hits:
            candidates.append((album_hits[0][0] + 0.05, {"type": "album", "item": album_hits[0][1]}))
        if playlist_hits:
            candidates.append((playlist_hits[0][0] + 0.05, {"type": "playlist", "item": playlist_hits[0][1]}))
        if candidates:
            candidates.sort(key=lambda x: -x[0])
            top_result = candidates[0][1]

        return {
            "query": query,
            "top_result": top_result,
            "songs": [s for _, s in song_hits[:limit_songs]],
            "artists": [a for _, a in artist_hits[:limit_entities]],
            "albums": [a for _, a in album_hits[:limit_entities]],
            "playlists": [p for _, p in playlist_hits[:limit_entities]],
            "genres": [g for _, g in genre_hits[:6]],
        }
