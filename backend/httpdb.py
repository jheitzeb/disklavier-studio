"""HTTPDB library sync client for Yamaha Disklavier Mark IV (port 80 /db_access/)."""

from __future__ import annotations

import asyncio
import time
import urllib.parse
import urllib.request
from collections import Counter
from typing import Any, Awaitable, Callable, Dict, List, Optional

from .db import LibraryDB
from .metadata import (
    clean_album_title,
    classify_genres,
    extract_artist_from_album,
    normalize_search_text,
    parse_song_title_and_artist,
)

SOURCES = ["pianosoft", "user", "playlist", "audio", "network", "demo"]


def _parse_int(val: str, default: int = 0) -> int:
    try:
        v = int(val)
        return default if v < -1_000_000_000 else v
    except (TypeError, ValueError):
        return default


def _http_get(host: str, path: str, timeout: float = 15.0) -> str:
    url = f"http://{host}{path}"
    req = urllib.request.Request(url, headers={"User-Agent": "DisklavierWebApp/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_albums_for_source(host: str, source: str) -> List[Dict[str, Any]]:
    raw = _http_get(host, f"/db_access/getAlbumInfoByOrder.php/?src={source}_album&order=1&count=9999", timeout=15.0)
    qs = urllib.parse.parse_qs(raw, keep_blank_values=True)
    cnt = _parse_int(qs.get("result_cnt", [""])[0], -1)
    if not 0 <= cnt <= 9999:
        raise ValueError("The piano returned an invalid library response")
    albums: List[Dict[str, Any]] = []
    for i in range(1, cnt + 1):
        aid = _parse_int(qs.get(f"nAId{i}", [""])[0], -1)
        if aid < 0:
            raise ValueError("The piano returned an invalid album ID")
        if aid == 0:
            continue
        raw_title = qs.get(f"nTitle{i}", [""])[0]
        title = clean_album_title(raw_title)
        subtitle = qs.get(f"nSubT{i}", [""])[0].strip()
        comment = qs.get(f"nCmnt{i}", [""])[0].strip()
        order = _parse_int(qs.get(f"nOrder{i}", [str(i)])[0], i)
        num = _parse_int(qs.get(f"nNum{i}", ["0"])[0])
        play_count = _parse_int(qs.get(f"nCount{i}", ["0"])[0])
        last_played = qs.get(f"nATime{i}", [""])[0].strip()
        artist_hint = extract_artist_from_album(title)
        genres = classify_genres("", "", artist_hint, title, source, False)
        albums.append(
            {
                "album_id": aid,
                "display_order": order,
                "raw_title": raw_title.strip(),
                "title": title,
                "subtitle": subtitle,
                "comment": comment,
                "song_count": num,
                "primary_artist": artist_hint,
                "primary_genre": genres[0],
                "play_count": play_count,
                "last_played": last_played,
            }
        )
    if cnt and not albums:
        raise ValueError("The piano did not return any usable album IDs")
    return albums


def fetch_songs_for_album(host: str, source: str, album_id: int, album_title: str) -> List[Dict[str, Any]]:
    raw = _http_get(
        host,
        f"/db_access/getSongInfoByOrder.php/?src={source}_song&a_id={album_id}&order=1&count=9999",
        timeout=20.0,
    )
    qs = urllib.parse.parse_qs(raw, keep_blank_values=True)
    cnt = _parse_int(qs.get("result_cnt", [""])[0], -1)
    if not 0 <= cnt <= 9999:
        raise ValueError("The piano returned an invalid library response")
    songs: List[Dict[str, Any]] = []
    for i in range(1, cnt + 1):
        sid = _parse_int(qs.get(f"nSid{i}", ["0"])[0])
        order = _parse_int(qs.get(f"nOrder{i}", [str(i)])[0], i)
        raw_title = qs.get(f"nTitle{i}", [""])[0]
        raw_sub = qs.get(f"nSubT{i}", [""])[0]
        raw_cmnt = qs.get(f"nCmnt{i}", [""])[0]
        raw_genre = qs.get(f"nGenre{i}", [""])[0]
        fname = qs.get(f"nFname{i}", [""])[0].strip()
        length_ms = _parse_int(qs.get(f"nLen{i}", ["0"])[0])
        play_count = _parse_int(qs.get(f"nCount{i}", ["0"])[0])
        last_played = qs.get(f"nATime{i}", [""])[0].strip()
        rating = _parse_int(qs.get(f"nRate{i}", ["0"])[0])
        song_type = qs.get(f"nType{i}", [""])[0].strip()
        your_record = qs.get(f"nYouR{i}", [""])[0].strip() == "1"

        title, artist = parse_song_title_and_artist(raw_title, raw_cmnt, raw_sub, album_title, fname)
        genres = classify_genres(raw_genre, title, artist, album_title, source, your_record)
        uid = f"{source}:{album_id}:{sid}:{order}"
        search_blob = normalize_search_text(f"{title} {artist} {album_title} {' '.join(genres)} {raw_cmnt} {fname} {source}")

        songs.append(
            {
                "uid": uid,
                "source": source,
                "song_id": sid,
                "album_id": album_id,
                "display_order": order,
                "raw_title": raw_title.strip(),
                "title": title,
                "artist": artist,
                "album_title": album_title,
                "primary_genre": genres[0],
                "genres": genres,
                "filename": fname,
                "comment": raw_cmnt.strip(),
                "duration_ms": max(0, length_ms),
                "play_count": max(0, play_count),
                "last_played": last_played,
                "rating": max(0, rating),
                "song_type": song_type,
                "your_record": your_record,
                "search_blob": search_blob,
            }
        )
    return songs


class LibrarySyncManager:
    """Coordinates gentle background and on-demand library synchronization with the piano."""

    def __init__(
        self,
        db: LibraryDB,
        on_progress: Optional[Callable[[Dict[str, Any]], Awaitable[None]]] = None,
        on_complete: Optional[Callable[[], Awaitable[None]]] = None,
    ) -> None:
        self.db = db
        self._on_progress = on_progress
        self._on_complete = on_complete
        self._task: Optional[asyncio.Task] = None
        self.status: Dict[str, Any] = {
            "running": False,
            "phase": "idle",
            "albums_done": 0,
            "albums_total": 0,
            "songs_synced": 0,
            "current_source": "",
            "started_at": 0.0,
            "finished_at": 0.0,
            "error": "",
        }

    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start_sync(
        self, host: str, force_all: bool = False,
        refresh_network: Optional[Callable[[], Awaitable[bool]]] = None,
    ) -> bool:
        if self.is_running():
            return False
        self._task = asyncio.create_task(self._run_sync(host, force_all=force_all, refresh_network=refresh_network))
        return True

    async def sync_single_album(self, host: str, source: str, album_id: int) -> List[Dict[str, Any]]:
        album = self.db.get_album(source, album_id)
        album_title = album["title"] if album else ""
        loop = asyncio.get_running_loop()
        songs = await loop.run_in_executor(None, fetch_songs_for_album, host, source, album_id, album_title)
        primary_artist, primary_genre = self._infer_album_rollup(songs, album)
        self.db.replace_album_songs(source, album_id, songs, primary_artist, primary_genre)
        return self.db.get_album_songs(source, album_id)

    @staticmethod
    def _infer_album_rollup(songs: List[Dict[str, Any]], album: Optional[Dict[str, Any]]) -> tuple[str, str]:
        artists = [s["artist"] for s in songs if s["artist"]]
        genres = [s["primary_genre"] for s in songs if s["primary_genre"]]
        top_artist = ""
        if artists:
            cand, count = Counter(artists).most_common(1)[0]
            if count >= max(2, len(songs) * 0.5):
                top_artist = cand
        if not top_artist and album:
            top_artist = album.get("primary_artist", "")
        top_genre = ""
        if genres:
            # Prefer non-piano_solo genre if significant
            non_default = [g for g in genres if g != "piano_solo"]
            if non_default and len(non_default) >= len(songs) * 0.35:
                top_genre = Counter(non_default).most_common(1)[0][0]
            else:
                top_genre = Counter(genres).most_common(1)[0][0]
        return top_artist, top_genre

    async def _emit(self) -> None:
        if self._on_progress:
            try:
                await self._on_progress(dict(self.status))
            except Exception:
                pass

    async def _run_sync(
        self, host: str, force_all: bool = False,
        refresh_network: Optional[Callable[[], Awaitable[bool]]] = None,
    ) -> None:
        self.status.update(
            {
                "running": True,
                "phase": "albums",
                "albums_done": 0,
                "albums_total": 0,
                "songs_synced": 0,
                "current_source": "",
                "started_at": time.time(),
                "error": "",
            }
        )
        await self._emit()

        loop = asyncio.get_running_loop()
        try:
            errors: List[str] = []
            network_ready = not force_all
            if refresh_network:
                self.status["current_source"] = "network"
                await self._emit()
                try:
                    network_ready = await refresh_network()
                except Exception:
                    network_ready = False
                if not network_ready:
                    errors.append("The piano did not confirm the From/To PC rescan")

            work_items: List[tuple[str, int, str, int]] = []
            for src in SOURCES:
                if src == "network" and not network_ready:
                    continue
                self.status["current_source"] = src
                await self._emit()
                try:
                    albums = await loop.run_in_executor(None, fetch_albums_for_source, host, src)
                    self.db.upsert_albums(src, albums, allow_delete=force_all or src != "network", allow_empty=force_all)
                    unsynced = {
                        album["album_id"] for album in self.db.list_albums(source=src, limit=9999)
                        if not album["songs_synced"]
                    } if not force_all else set()
                    work_items.extend(
                        (src, album["album_id"], album["title"], album["song_count"])
                        for album in albums if force_all or album["album_id"] in unsynced
                    )
                except Exception:
                    errors.append(f"Could not read {src} albums")

            # Prioritize network, audio, playlist, pianosoft, user, demo so popular sources load first
            priority = {"network": 0, "audio": 1, "playlist": 2, "pianosoft": 3, "user": 4, "demo": 5}
            work_items.sort(key=lambda x: (priority.get(x[0], 9), x[1]))

            self.status["phase"] = "songs"
            self.status["albums_total"] = len(work_items)
            self.status["albums_done"] = 0
            await self._emit()

            # Step 2: Fetch songs sequentially (Apache 1.3 + PG 7.3 on Mark IV is ~6x faster without concurrency contention)
            last_emit = 0.0
            for src, aid, title, expected_count in work_items:
                try:
                    songs = await loop.run_in_executor(None, fetch_songs_for_album, host, src, aid, title)
                    album_rec = self.db.get_album(src, aid)
                    pa, pg = self._infer_album_rollup(songs, album_rec)
                    if not songs and expected_count:
                        raise ValueError("The piano returned no songs for a nonempty album")
                    self.db.replace_album_songs(src, aid, songs, pa, pg, allow_empty_network=force_all)
                    self.status["songs_synced"] += len(songs)
                except Exception:
                    errors.append(f"Could not read {title}")
                finally:
                    self.status["albums_done"] += 1
                    self.status["current_source"] = src
                    now = time.time()
                    if now - last_emit >= 0.4 or self.status["albums_done"] == self.status["albums_total"]:
                        last_emit = now
                        await self._emit()

            self.status["phase"] = "done"
            if errors:
                self.status["error"] = ". ".join(errors[:2]) + (f" and {len(errors) - 2} more" if len(errors) > 2 else "") + "."
            self.status["running"] = False
            self.status["finished_at"] = time.time()
            await self._emit()
            if self._on_complete:
                await self._on_complete()
        except Exception as exc:
            self.status["running"] = False
            self.status["phase"] = "error"
            self.status["error"] = str(exc)
            await self._emit()
