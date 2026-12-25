"""Real album cover & artist portrait fetcher and SQLite cache (Deezer API primary + iTunes fallback)."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

from .db import LibraryDB


def _norm_key(kind: str, artist: str, title: str) -> str:
    a = re.sub(r"[^a-z0-9]+", " ", (artist or "").lower()).strip()
    t = re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()
    return f"{kind}:{a}|{t}"


def _clean_query_title(title: str) -> str:
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", title or "")
    t = re.sub(
        r"\b(instrumental|vocal|live|demo|vol\.?\s*\d+|selections?|playlist|ym4|remastered|take\s*\d+)\b",
        "",
        t,
        flags=re.I,
    )
    t = re.sub(r"\s+", " ", t).strip(" -_/")
    return t


def _http_json(url: str, timeout: float = 6.0) -> Optional[dict]:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "DisklavierStudio/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def fetch_deezer_artist(artist: str) -> str:
    q = artist.strip()
    if not q or len(q) < 2:
        return ""
    data = _http_json("https://api.deezer.com/search/artist?" + urllib.parse.urlencode({"q": q, "limit": 3}))
    if not data:
        return ""
    for item in data.get("data", []):
        pic = item.get("picture_medium") or item.get("picture_big") or ""
        if pic and "default" not in pic:
            return pic
    return ""


def fetch_deezer_track(query: str) -> str:
    q = query.strip()
    if not q or len(q) < 2:
        return ""
    data = _http_json("https://api.deezer.com/search?" + urllib.parse.urlencode({"q": q, "limit": 3}))
    if not data:
        return ""
    for item in data.get("data", []):
        alb = item.get("album") or {}
        pic = alb.get("cover_medium") or alb.get("cover_big") or ""
        if pic:
            return pic
    return ""


def fetch_deezer_album(query: str) -> str:
    q = query.strip()
    if not q or len(q) < 2:
        return ""
    data = _http_json("https://api.deezer.com/search/album?" + urllib.parse.urlencode({"q": q, "limit": 3}))
    if not data:
        return ""
    for item in data.get("data", []):
        pic = item.get("cover_medium") or item.get("cover_big") or ""
        if pic:
            return pic
    return ""


def fetch_itunes_artwork(term: str, entity: str = "song") -> str:
    q = term.strip()
    if not q or len(q) < 2:
        return ""
    data = _http_json(
        "https://itunes.apple.com/search?"
        + urllib.parse.urlencode({"term": q, "media": "music", "entity": entity, "limit": 3})
    )
    if not data:
        return ""
    for item in data.get("results", []):
        art = item.get("artworkUrl100") or item.get("artworkUrl60") or ""
        if art:
            return art.replace("100x100bb", "300x300bb").replace("60x60bb", "300x300bb")
    return ""


def fetch_itunes_track_metadata(title: str, artist: str = "") -> Dict[str, str]:
    """Query Apple's free iTunes Search API for primaryGenreName and artwork."""
    clean_t = _clean_query_title(title)
    clean_a = _clean_query_title(artist)
    term = f"{clean_t} {clean_a}".strip() or clean_t or clean_a
    if not term or len(term) < 2:
        return {}
    data = _http_json(
        "https://itunes.apple.com/search?"
        + urllib.parse.urlencode({"term": term, "media": "music", "entity": "song", "limit": 5}),
        timeout=4.5,
    )
    if not data or not data.get("results"):
        return {}
    results = data.get("results") or []
    t_low = clean_t.lower()
    a_low = clean_a.lower()
    best = None
    best_score = -1
    for item in results:
        it_track = (item.get("trackName") or "").lower()
        it_artist = (item.get("artistName") or "").lower()
        score = 0
        if t_low and (t_low in it_track or it_track in t_low):
            score += 4
        if a_low and (a_low in it_artist or it_artist in a_low):
            score += 4
        if item.get("primaryGenreName"):
            score += 1
        if score > best_score:
            best_score = score
            best = item
    if not best:
        return {}
    art = best.get("artworkUrl100") or best.get("artworkUrl60") or ""
    if art:
        art = art.replace("100x100bb", "300x300bb").replace("60x60bb", "300x300bb")
    return {
        "genre": best.get("primaryGenreName") or "",
        "artwork_url": art,
        "artist": best.get("artistName") or "",
        "track": best.get("trackName") or "",
    }


class ArtworkService:
    """Caches real album covers & artist portraits in SQLite and resolves misses on demand."""

    def __init__(self, db: LibraryDB) -> None:
        self.db = db
        self._lock = threading.RLock()
        self._init_table()

    def _init_table(self) -> None:
        with self.db._lock:
            conn = self.db._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS artwork_cache (
                        cache_key TEXT PRIMARY KEY,
                        url TEXT NOT NULL DEFAULT '',
                        fetched_at REAL NOT NULL DEFAULT 0
                    );
                    """
                )
                song_cols = {r[1] for r in conn.execute("PRAGMA table_info(songs)")}
                if "artwork_url" not in song_cols:
                    conn.execute("ALTER TABLE songs ADD COLUMN artwork_url TEXT NOT NULL DEFAULT ''")
                alb_cols = {r[1] for r in conn.execute("PRAGMA table_info(albums)")}
                if "artwork_url" not in alb_cols:
                    conn.execute("ALTER TABLE albums ADD COLUMN artwork_url TEXT NOT NULL DEFAULT ''")
                conn.commit()
            finally:
                conn.close()

    def get_cached(self, key: str) -> Optional[str]:
        with self.db._lock:
            conn = self.db._connect()
            try:
                row = conn.execute("SELECT url FROM artwork_cache WHERE cache_key = ?", (key,)).fetchone()
                return row["url"] if row else None
            finally:
                conn.close()

    def set_cached(self, key: str, url: str) -> None:
        with self.db._lock:
            conn = self.db._connect()
            try:
                conn.execute(
                    "INSERT INTO artwork_cache(cache_key, url, fetched_at) VALUES(?, ?, ?) "
                    "ON CONFLICT(cache_key) DO UPDATE SET url=excluded.url, fetched_at=excluded.fetched_at",
                    (key, url, time.time()),
                )
                conn.commit()
            finally:
                conn.close()

    def resolve(self, title: str = "", artist: str = "", album: str = "", kind: str = "song") -> str:
        clean_t = _clean_query_title(title)
        clean_a = _clean_query_title(artist)
        clean_alb = _clean_query_title(album)

        key = _norm_key(kind, clean_a, clean_t or clean_alb)
        cached = self.get_cached(key)
        if cached:
            return cached

        url = ""
        if kind == "artist" and clean_a:
            url = fetch_deezer_artist(clean_a) or fetch_deezer_album(clean_a) or fetch_itunes_artwork(clean_a, "album")
        else:
            # Iconic Charlie Brown Christmas album art for Vince Guaraldi holiday pieces
            if "guaraldi" in clean_a.lower():
                url = fetch_deezer_album("A Charlie Brown Christmas Vince Guaraldi") or fetch_deezer_track("Linus and Lucy Vince Guaraldi")
            if not url and clean_t and clean_a:
                url = fetch_deezer_track(f"{clean_t} {clean_a}")
            if not url and clean_alb and clean_a and clean_alb.lower() not in (
                "piano collection",
                "uploaded songs",
                "youtube additions",
                "curated piano collection",
                "miscellaneous piano midis 2023",
            ):
                url = fetch_deezer_album(f"{clean_alb} {clean_a}")
            if not url and clean_t and len(clean_t) >= 4:
                url = fetch_deezer_track(clean_t)
            if not url and clean_a:
                url = fetch_deezer_album(clean_a) or fetch_deezer_artist(clean_a)
            if not url and clean_t:
                url = fetch_itunes_artwork(f"{clean_t} {clean_a}".strip(), "song")

        if url:
            self.set_cached(key, url)
        return url

    def lookup_itunes_genre(self, title: str = "", artist: str = "") -> str:
        """Cached lookup of Apple Music / iTunes primaryGenreName (free, unauthenticated)."""
        clean_t = _clean_query_title(title)
        clean_a = _clean_query_title(artist)
        if not clean_t and not clean_a:
            return ""
        key = _norm_key("itunes_genre", clean_a, clean_t)
        cached = self.get_cached(key)
        if cached is not None:
            return cached
        meta = fetch_itunes_track_metadata(clean_t, clean_a)
        genre = (meta.get("genre") or "").strip()
        # Cache even empty string so we don't repeatedly hit iTunes on misses
        self.set_cached(key, genre)
        return genre

    def enrich_songs_and_albums(self, song_uids: List[str]) -> Dict[str, int]:
        """Gently fetch and persist real artwork_url for priority songs and albums."""
        if not song_uids:
            return {"resolved": 0, "total": 0}
        with self.db._lock:
            conn = self.db._connect()
            try:
                placeholders = ",".join("?" for _ in song_uids)
                rows = [
                    dict(r)
                    for r in conn.execute(
                        f"SELECT uid, title, artist, album_title, album_uid, artwork_url FROM songs WHERE uid IN ({placeholders})",
                        song_uids,
                    ).fetchall()
                ]
            finally:
                conn.close()

        todo = [r for r in rows if not r.get("artwork_url")]
        resolved = 0
        updates: List[Tuple[str, str]] = []
        album_art: Dict[str, str] = {}

        for idx, row in enumerate(todo):
            url = self.resolve(row["title"], row["artist"], row["album_title"], kind="song")
            if url:
                updates.append((url, row["uid"]))
                album_art.setdefault(row["album_uid"], url)
                resolved += 1
            # Gentle throttle for Deezer (well under 50 req / 5s)
            if idx % 8 == 7:
                time.sleep(0.25)

        if updates:
            with self.db._lock:
                conn = self.db._connect()
                try:
                    conn.executemany("UPDATE songs SET artwork_url = ? WHERE uid = ?", updates)
                    for auid, url in album_art.items():
                        conn.execute(
                            "UPDATE albums SET artwork_url = ? WHERE uid = ? AND artwork_url = ''",
                            (url, auid),
                        )
                    conn.commit()
                finally:
                    conn.close()

        return {"resolved": resolved, "total": len(todo)}

    def enrich_top_artists(self, limit: int = 80) -> int:
        artists = self.db.list_artists(limit=limit)
        found = 0
        for idx, ar in enumerate(artists):
            url = self.resolve("", ar["artist"], "", kind="artist")
            if url:
                found += 1
            if idx % 8 == 7:
                time.sleep(0.25)
        return found

    def get_artist_artwork_map(self, artist_names: List[str]) -> Dict[str, str]:
        if not artist_names:
            return {}
        out: Dict[str, str] = {}
        with self.db._lock:
            conn = self.db._connect()
            try:
                for name in artist_names:
                    key = _norm_key("artist", _clean_query_title(name), "")
                    row = conn.execute("SELECT url FROM artwork_cache WHERE cache_key = ?", (key,)).fetchone()
                    if row and row["url"]:
                        out[name] = row["url"]
                        continue
                    srow = conn.execute(
                        "SELECT artwork_url FROM songs WHERE artist = ? AND artwork_url != '' LIMIT 1",
                        (name,),
                    ).fetchone()
                    if srow and srow["artwork_url"]:
                        out[name] = srow["artwork_url"]
            finally:
                conn.close()
        return out
