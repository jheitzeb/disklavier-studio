"""FastAPI backend + WebSocket live state hub + SPA server for the Disklavier web app."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import random
import re
import shutil
import socket
import tempfile
import time
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Set, Union

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .artwork import ArtworkService
from .curated import (
    enrich_network_songs_from_curated,
    load_curated_catalog,
    seed_starter_playlists,
    upload_curated_to_piano,
)
from .db import DATA_DIR, LibraryDB
from .httpdb import SOURCES, LibrarySyncManager, fetch_albums_for_source, fetch_songs_for_album
from .metadata import GENRE_DEFINITIONS, GENRE_MAP, classify_genres, normalize_search_text
from .midi_vault import (
    delete_from_vault,
    enforce_piano_cache_limit,
    get_storage_stats,
    get_vault_path,
    save_bytes_to_vault,
)
from .protocol import DisklavierClient, _get_local_ipv4, discover_disklavier_upnp
from .queue_manager import QueueManager
from .search import FuzzySearchIndex
from .smb_upload import (
    compute_midi_duration_ms,
    delete_remote_midi_file,
    list_remote_folders,
    sanitize_folder_name,
    sanitize_midi_filename,
    upload_midi_batch,
    upload_midi_file,
)
from .updater import AppUpdater
from .youtube_ingest import (
    UPLOADED_AUDIO_DIR,
    ToolkitInstaller,
    YouTubeIngestManager,
    fetch_youtube_metadata,
    is_pipeline_available,
    parse_youtube_urls,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
DEFAULT_PIANO_IP = os.environ.get("DISKLAVIER_IP", "").strip()
SERVER_PORT = int(os.environ.get("PORT", "8088"))


def get_lan_ip() -> str:
    ip = _get_local_ipv4()
    if ip:
        return ip
    try:
        return socket.gethostbyname(socket.gethostname())
    except Exception:
        return "127.0.0.1"


class ConnectionHub:
    def __init__(self) -> None:
        self._clients: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast(self, event_type: str, payload: Any) -> None:
        if not self._clients:
            return
        msg = json.dumps({"type": event_type, "data": payload})
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


db = LibraryDB()
artwork_svc = ArtworkService(db)
hub = ConnectionHub()
search_index = FuzzySearchIndex(db)

initial_ip = db.get_setting("piano_ip", DEFAULT_PIANO_IP) or DEFAULT_PIANO_IP


_auto_index_task: Optional[asyncio.Task] = None


def _has_pending_index() -> bool:
    if _pending_upload_state.get("pending_refresh"):
        return True
    for j in yt_mgr.jobs.values():
        if j.get("status") == "done" and not j.get("mac_only") and j.get("midi_filename") and (j.get("needs_index") or not j.get("song_uid")):
            return True
    return False


async def _auto_finish_pending_uploads(immediate: bool = False) -> None:
    """Automatically index any songs uploaded while the piano was playing as soon as playback stops/pauses or between tracks."""
    try:
        if not immediate:
            await asyncio.sleep(0.8)
        if piano.state.playback_status == "play":
            return
        if not _has_pending_index():
            return
        files = list(_pending_upload_state.get("pending_files", []))
        pl_id = _pending_upload_state.get("pending_playlist_id")
        await _finalize_network_index(files, pl_id, stop_if_playing=False)
    except Exception:
        pass


async def _before_next_track_auto_index() -> None:
    """Run right between tracks in a queue so newly processed YouTube/MIDI songs index automatically without interrupting playback."""
    if not _has_pending_index():
        return
    await _auto_finish_pending_uploads(immediate=True)


async def _resolve_all_pending_youtube_jobs() -> int:
    """Match all completed YouTube jobs without a song_uid against the synced network DB, enrich them, and clear stale messages."""
    loop = asyncio.get_running_loop()
    resolved = 0
    _pending_upload_state["pending_youtube_jobs"] = []
    for job in list(yt_mgr.jobs.values()):
        if job.get("status") != "done" or job.get("mac_only") or not job.get("midi_filename"):
            continue
        if job.get("song_uid") and not job.get("needs_index"):
            continue
        yt_song = await _lookup_network_song_by_filename(job["midi_filename"], job.get("target_folder", ""))
        if yt_song:
            await loop.run_in_executor(None, _enrich_youtube_song_in_db, yt_song["uid"], job)
            await loop.run_in_executor(None, _add_transcription_to_playlists, yt_song["uid"], job)
            job["song_uid"] = yt_song["uid"]
            job["needs_index"] = False
            job["message"] = f"Ready to play on your Disklavier! ({job['midi_filename']})"
            await yt_mgr._emit(job)
            resolved += 1
    if resolved:
        yt_mgr._save_jobs()
    return resolved


async def _on_state_change(state_dict: Dict[str, Any]) -> None:
    global _auto_index_task
    enriched = _enrich_piano_state(state_dict)
    await hub.broadcast("state", enriched)
    if (
        state_dict.get("playback_status") != "play"
        and _has_pending_index()
        and (_auto_index_task is None or _auto_index_task.done())
    ):
        _auto_index_task = asyncio.create_task(_auto_finish_pending_uploads())


async def _on_sync_progress(status: Dict[str, Any]) -> None:
    await hub.broadcast("sync", status)


async def _on_sync_complete() -> None:
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, enrich_network_songs_from_curated, db)
    stats = db.get_stats()
    if stats["custom_playlists"] == 0 and stats["total_songs"] > 0:
        await loop.run_in_executor(None, seed_starter_playlists, db)
    await loop.run_in_executor(None, search_index.refresh)
    await hub.broadcast("library_updated", db.get_stats())


async def _on_queue_change(q: Dict[str, Any]) -> None:
    await hub.broadcast("queue", q)


async def _on_youtube_job_update(job: Dict[str, Any]) -> None:
    await hub.broadcast("youtube_job", job)


async def _on_youtube_install_update(state: Dict[str, Any]) -> None:
    await hub.broadcast("youtube_install", state)


async def _on_update_change(state: Dict[str, Any]) -> None:
    await hub.broadcast("update", state)


def _classify_song_uid_in_db(
    song_uid: str,
    added_at: Optional[float] = None,
    extra_text: str = "",
    use_itunes: bool = True,
) -> None:
    """Automatically classify a song into Disklavier genres using artist, keywords, YouTube metadata, and iTunes genre lookup."""
    if not song_uid:
        return
    with db._lock:
        conn = db._connect()
        try:
            row = conn.execute("SELECT * FROM songs WHERE uid = ?", (song_uid,)).fetchone()
            if not row:
                return
            row_dict = dict(row)
        finally:
            conn.close()

    title = row_dict.get("title") or ""
    artist = row_dict.get("artist") or ""
    album_title = row_dict.get("album_title") or ""
    filename = row_dict.get("filename") or ""
    source = row_dict.get("source") or "network"

    itunes_genre = ""
    if use_itunes and (title or artist):
        try:
            itunes_genre = artwork_svc.lookup_itunes_genre(title, artist)
        except Exception:
            itunes_genre = ""

    genres = classify_genres(
        raw_genre="",
        title=title,
        artist=artist,
        album_title=album_title,
        source=source,
        your_record=bool(row_dict.get("your_record")),
        extra_text=f"{extra_text} {filename}".strip(),
        external_genre=itunes_genre,
    )
    primary_genre = genres[0]
    genre_names = " ".join(GENRE_MAP[g]["name"] for g in genres if g in GENRE_MAP)
    existing_added = float(row_dict.get("added_at") or 0.0)
    final_added = existing_added if existing_added > 0 else (float(added_at) if added_at and added_at > 0 else time.time())
    blob = normalize_search_text(
        f"{title} {artist} {album_title} {filename} {genre_names} {itunes_genre} {source}"
    )

    with db._lock:
        conn = db._connect()
        try:
            conn.execute(
                "UPDATE songs SET primary_genre = ?, genres_json = ?, added_at = ?, search_blob = ? WHERE uid = ?",
                (primary_genre, json.dumps(genres), final_added, blob, song_uid),
            )
            conn.commit()
        finally:
            conn.close()


def _enrich_youtube_song_in_db(song_uid: str, job: Optional[Dict[str, Any]]) -> None:
    """Apply clean YouTube title, artist/composer, duration, thumbnail, automatic genre classification, and added_at onto the synced song row."""
    if not song_uid or not job:
        return
    title = (job.get("title") or "").strip()
    artist = (job.get("artist") or job.get("composer") or "").strip()
    thumb = (job.get("thumbnail") or "").strip()
    dur_ms = int(round(float(job.get("duration_sec") or 0) * 1000))
    yt_extra = " ".join(
        part
        for part in (
            job.get("raw_title") or "",
            job.get("tags") or "",
            job.get("categories") or "",
            job.get("description") or "",
            job.get("composer") or "",
        )
        if part
    )
    job_ts = float(job.get("finished_at") or job.get("created_at") or time.time())

    with db._lock:
        conn = db._connect()
        try:
            row = conn.execute("SELECT * FROM songs WHERE uid = ?", (song_uid,)).fetchone()
            if not row:
                return
            row_dict = dict(row)
        finally:
            conn.close()

    new_title = title or row_dict["title"]
    new_artist = artist or row_dict["artist"]
    new_art = row_dict.get("artwork_url") or thumb
    new_dur = row_dict["duration_ms"] if (row_dict.get("duration_ms") or 0) > 0 else dur_ms

    local_import = YouTubeIngestManager.local_source(job) is not None or bool(job.get("source_filename"))
    itunes_genre = ""
    if not local_import:
        try:
            itunes_genre = artwork_svc.lookup_itunes_genre(new_title, new_artist)
        except Exception:
            pass

    genres = classify_genres(
        raw_genre="",
        title=new_title,
        artist=new_artist,
        album_title=row_dict.get("album_title") or "",
        source=row_dict.get("source") or "network",
        your_record=bool(row_dict.get("your_record")),
        extra_text=f"{yt_extra} {row_dict.get('filename') or ''}".strip(),
        external_genre=itunes_genre,
    )
    primary_genre = genres[0]
    genre_names = " ".join(GENRE_MAP[g]["name"] for g in genres if g in GENRE_MAP)
    existing_added = float(row_dict.get("added_at") or 0.0)
    final_added = existing_added if existing_added > 0 else job_ts

    origin = "uploaded" if local_import else "youtube"
    blob = normalize_search_text(
        f"{new_title} {new_artist} {job.get('composer', '')} {row_dict['album_title']} {row_dict['filename']} {genre_names} {itunes_genre} {origin} network"
    )
    with db._lock:
        conn = db._connect()
        try:
            conn.execute(
                """
                UPDATE songs
                SET title = ?, artist = ?, artwork_url = ?, duration_ms = ?,
                    primary_genre = ?, genres_json = ?, added_at = ?, search_blob = ?
                WHERE uid = ?
                """,
                (new_title, new_artist, new_art, new_dur, primary_genre, json.dumps(genres), final_added, blob, song_uid),
            )
            conn.commit()
        finally:
            conn.close()


def _backfill_network_genres_and_dates() -> int:
    """One-time gentle backfill so previously imported YouTube/network songs have accurate genres & added_at dates."""
    yt_by_uid: Dict[str, Dict[str, Any]] = {}
    yt_by_fn: Dict[str, Dict[str, Any]] = {}
    for j in yt_mgr.list_jobs():
        if j.get("status") == "done":
            if j.get("song_uid"):
                yt_by_uid[j["song_uid"]] = j
            if j.get("midi_filename"):
                yt_by_fn[j["midi_filename"].lower()] = j

    with db._lock:
        conn = db._connect()
        try:
            rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT uid, title, artist, album_title, filename, primary_genre, genres_json, added_at
                    FROM songs
                    WHERE source = 'network'
                      AND (primary_genre = 'piano_solo' OR added_at <= 0)
                    ORDER BY album_id DESC, song_id DESC
                    """
                ).fetchall()
            ]
        finally:
            conn.close()

    if not rows:
        return 0

    updated = 0
    # Give undated legacy network songs a deterministic descending baseline timestamp so YouTube/new imports sort ahead of older curated songs
    legacy_base = 1700000000.0
    for idx, r in enumerate(rows):
        uid = r["uid"]
        fn_low = (r.get("filename") or "").lower()
        yt_job = yt_by_uid.get(uid) or (yt_by_fn.get(fn_low) if fn_low else None)
        if yt_job:
            _enrich_youtube_song_in_db(uid, yt_job)
            updated += 1
        else:
            fallback_ts = legacy_base + max(0, 10000 - idx)
            # Only hit iTunes for songs still stuck in generic piano_solo (capped cleanly to avoid burst traffic)
            use_itunes = (r.get("primary_genre") == "piano_solo") and updated < 60
            _classify_song_uid_in_db(uid, added_at=fallback_ts, use_itunes=use_itunes)
            updated += 1
            if use_itunes and updated % 10 == 0:
                time.sleep(0.2)
    return updated


def _add_transcription_to_playlists(song_uid: str, job: Optional[Dict[str, Any]]) -> None:
    if not song_uid or not job:
        return
    playlist_ids = set()
    if job.get("playlist_id"):
        playlist_ids.add(job["playlist_id"])
    if not job.get("source_filename") and YouTubeIngestManager.local_source(job) is None:
        existing = db.list_custom_playlists()
        yt_pl = next((p for p in existing if p["name"].strip().lower() == "added from youtube"), None)
        if not yt_pl:
            yt_pl = db.create_custom_playlist(
                "Added from YouTube",
                "Songs transcribed from YouTube and sent to your Disklavier",
                "#10b981",
            )
        playlist_ids.add(yt_pl["id"])

    song_rec = db.get_song_by_uid(song_uid)
    song_fn_low = (song_rec.get("filename") or "").lower() if song_rec else ""
    for playlist_id in playlist_ids:
        playlist = db.get_custom_playlist(playlist_id)
        if playlist and not any(
            s["uid"] == song_uid or (song_fn_low and (s.get("filename") or "").lower() == song_fn_low)
            for s in playlist.get("songs") or []
        ):
            db.add_songs_to_custom_playlist(playlist_id, [song_uid])


async def _on_youtube_piano_uploaded(
    target_folder: str = "", target_filename: str = "", job: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    if piano.state.playback_status == "play":
        _pending_upload_state["pending_refresh"] = True
        # Converted files are indexed through their jobs and carry their own playlist selection.
        local_import = job is not None and YouTubeIngestManager.local_source(job) is not None
        if not local_import and target_filename and target_filename not in _pending_upload_state["pending_files"]:
            _pending_upload_state["pending_files"].append(target_filename)
        if job:
            _pending_upload_state.setdefault("pending_youtube_jobs", []).append(job.get("id"))
        return {"needs_index": True, "song_uid": ""}
    if job:
        job["progress"] = 97
        job["message"] = "Indexing new song on your Disklavier..."
        await yt_mgr._emit(job)
    song = await _sync_network_source_now(target_folder, target_filename)
    if song:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, _enrich_youtube_song_in_db, song["uid"], job)
        await loop.run_in_executor(None, _add_transcription_to_playlists, song["uid"], job)
        await loop.run_in_executor(None, search_index.refresh)
        await hub.broadcast("library_updated", db.get_stats())
        await _enforce_smart_piano_cache_if_needed()
    return {"needs_index": False, "song_uid": song["uid"] if song else ""}


async def _lookup_network_song_by_filename(
    target_filename: str, folder: str = ""
) -> Optional[Dict[str, Any]]:
    if not target_filename:
        return None
    filename = sanitize_midi_filename(target_filename).casefold()
    with db._lock:
        conn = db._connect()
        try:
            rows = conn.execute(
                """
                SELECT uid, album_title FROM songs
                WHERE source = 'network' AND LOWER(filename) IN (?, ?)
                """,
                (target_filename.casefold(), filename),
            ).fetchall()
            if folder:
                folder = folder.casefold()
                matching = [
                    row for row in rows
                    if row["album_title"].casefold() == folder
                    or (row["album_title"].casefold().startswith(folder + " ")
                        and row["album_title"][len(folder) + 1:].isdigit())
                ]
                if len(matching) == 1:
                    return db.get_song_by_uid(matching[0]["uid"])
                # Legacy uploads reused filenames across albums. A match in another
                # album is only safe after a folder rename when the name is unique.
                if len(rows) == 1 and not re.search(r" - [a-f0-9]{10}-ym4\.mid$", filename):
                    return None
            if len(rows) == 1:
                return db.get_song_by_uid(rows[0]["uid"])
        finally:
            conn.close()
    return None


async def _sync_network_source_now(target_folder: str = "", target_filename: str = "") -> Optional[Dict[str, Any]]:
    prev_album_count = len(db.list_albums(source="network", limit=500))
    await piano.refresh_network_db(wait_timeout=15.0)
    loop = asyncio.get_running_loop()
    # Mark IV HTTPDB rebuilds network_album rows asynchronously; never delete cached albums mid-rebuild
    # and poll until all previously known albums (plus target_filename if given) are visible.
    found_song: Optional[Dict[str, Any]] = None
    for attempt in range(7):
        await asyncio.sleep(2.0 if attempt == 0 else 2.5)
        net_albums = await loop.run_in_executor(None, fetch_albums_for_source, piano.host, "network")
        if not net_albums:
            continue
        db.upsert_albums("network", net_albums, allow_delete=False)
        for alb in net_albums:
            await sync_mgr.sync_single_album(piano.host, "network", int(alb["album_id"]))
        if target_filename:
            found_song = await _lookup_network_song_by_filename(target_filename, target_folder)
            if found_song and len(net_albums) >= prev_album_count:
                break
        elif len(net_albums) >= prev_album_count:
            break
    await loop.run_in_executor(None, enrich_network_songs_from_curated, db)
    await loop.run_in_executor(None, search_index.refresh)
    await hub.broadcast("library_updated", db.get_stats())
    return found_song


_network_sync_lock: Optional[asyncio.Lock] = None
_last_network_sync_at: float = 0.0


async def _refresh_network_catalog_from_piano(reason: str = "background", min_interval: float = 2.0) -> None:
    """Fast HTTPDB-only refresh of `network` albums so multi-Mac uploads or wake-from-sleep never have stale song indices."""
    global _network_sync_lock, _last_network_sync_at
    if not piano.host:
        return
    if _network_sync_lock is None:
        _network_sync_lock = asyncio.Lock()
    if min_interval > 0 and (time.time() - _last_network_sync_at) < min_interval:
        return
    async with _network_sync_lock:
        if min_interval > 0 and (time.time() - _last_network_sync_at) < min_interval:
            return
        loop = asyncio.get_running_loop()
        try:
            net_albums = await loop.run_in_executor(None, fetch_albums_for_source, piano.host, "network")
            if not net_albums:
                return
            db.upsert_albums("network", net_albums, allow_delete=False)
            for alb in net_albums:
                await sync_mgr.sync_single_album(piano.host, "network", int(alb["album_id"]))
            _last_network_sync_at = time.time()
            await loop.run_in_executor(None, enrich_network_songs_from_curated, db)
            # Re-link all completed YouTube jobs in case another Mac shifted song_ids
            for j in list(yt_mgr.jobs.values()):
                if j.get("status") == "done" and not j.get("mac_only") and j.get("midi_filename"):
                    found = await _lookup_network_song_by_filename(j["midi_filename"], j.get("target_folder", ""))
                    if found and found["uid"] != j.get("song_uid"):
                        j["song_uid"] = found["uid"]
                        j["needs_index"] = False
                        await loop.run_in_executor(None, _enrich_youtube_song_in_db, found["uid"], j)
                        await loop.run_in_executor(None, _add_transcription_to_playlists, found["uid"], j)
            yt_mgr._save_jobs()
            await loop.run_in_executor(None, search_index.refresh)
            await hub.broadcast("library_updated", db.get_stats())
            await hub.broadcast("state", _enrich_piano_state(piano.state.to_dict()))
        except Exception:
            pass


def _protected_song_uids() -> Set[str]:
    """Never evict songs that are currently playing or in the active Up Next queue."""
    protected: Set[str] = set()
    for item in queue_mgr.items:
        if item.get("uid"):
            protected.add(item["uid"])
    cur_state = _enrich_piano_state(piano.state.to_dict())
    cur_uid = (cur_state.get("current_song") or {}).get("uid")
    if cur_uid:
        protected.add(cur_uid)
    return protected


async def _enforce_smart_piano_cache_if_needed() -> None:
    """If FromToPC exceeds the smart cache cap (default 600 songs), archive the coldest non-favorited songs
    into the Mac MIDI vault and trim FromToPC so the Mark IV stays fast and logjam-free."""
    if not piano.host or piano.state.playback_status == "play":
        return
    loop = asyncio.get_running_loop()
    try:
        res = await loop.run_in_executor(
            None, enforce_piano_cache_limit, db, piano.host, _protected_song_uids()
        )
        if res.get("evicted", 0) > 0:
            await piano.refresh_network_db(wait_timeout=12.0)
            await _refresh_network_catalog_from_piano("smart_cache_evict", min_interval=0.0)
    except Exception:
        pass


async def _verify_network_song_before_play(song: Dict[str, Any]) -> Dict[str, Any]:
    """Before playing any `network` song:
    1. If archived in the Mac MIDI vault (on_piano == 0), restore it seamlessly to FromToPC and index it.
    2. Live-check its filename on the piano HTTPDB (~40ms) so multi-Mac renumbering can never play the wrong song."""
    if not piano.host or song.get("source") != "network":
        return song
    expected_fn = (song.get("filename") or "").strip().lower()
    if not expected_fn:
        return song
    loop = asyncio.get_running_loop()
    try:
        # 1. Transparent on-demand restore from Mac MIDI vault if archived off the piano
        if int(song.get("on_piano", 1) or 0) == 0:
            vpath = get_vault_path(song.get("vault_filename") or song.get("filename") or "")
            if vpath and vpath.is_file():
                target_folder = song.get("album_title") or "YouTube Additions"
                if piano.state.playback_status == "play":
                    await piano.stop()
                    await asyncio.sleep(0.3)
                uploaded_fn = await loop.run_in_executor(
                    None, upload_midi_file, piano.host, vpath, target_folder, vpath.name
                )
                restored = await _sync_network_source_now(target_folder, uploaded_fn)
                if restored:
                    return restored

        # 2. Live-check current slot on piano HTTPDB (~40ms)
        alb_id = int(song.get("album_id") or 0)
        order = int(song.get("display_order") or 0)
        if alb_id > 0 and order > 0:
            live_songs = await loop.run_in_executor(
                None, fetch_songs_for_album, piano.host, "network", alb_id, song.get("album_title", "")
            )
            match_at_slot = next((s for s in live_songs if int(s.get("display_order") or 0) == order), None)
            if match_at_slot and (match_at_slot.get("filename") or "").strip().lower() == expected_fn:
                return song
        # Drift detected! Re-sync network catalog right now and resolve true current slot by filename
        await _refresh_network_catalog_from_piano("pre_play_drift", min_interval=0.0)
        resolved = await _lookup_network_song_by_filename(expected_fn, song.get("album_title", ""))
        if resolved and resolved["on_piano"]:
            return resolved
    except Exception as exc:
        raise RuntimeError("Could not verify this track on the piano. Re-sync the library and try again.") from exc
    raise RuntimeError("This track could not be located on the piano. Re-sync the library and try again.")


async def _on_piano_authenticated() -> None:
    await asyncio.sleep(0.8)
    await _refresh_network_catalog_from_piano("authenticated", min_interval=5.0)


async def _on_piano_network_db_changed() -> None:
    # Piano broadcast <remake_db> (possibly triggered by another Mac on the house Wi-Fi!)
    await asyncio.sleep(2.2)
    await _refresh_network_catalog_from_piano("remake_db_broadcast", min_interval=2.0)


async def _on_host_discovered(ip: str, friendly_name: str, model_name: str) -> None:
    db.set_setting("piano_ip", ip)
    stats = db.get_stats()
    if (stats["total_songs"] == 0 or stats["synced_albums"] < stats["total_albums"]) and not sync_mgr.is_running():
        await sync_mgr.start_sync(ip, force_all=False)


piano = DisklavierClient(
    host=initial_ip,
    on_state_change=_on_state_change,
    on_host_discovered=_on_host_discovered,
    on_authenticated=_on_piano_authenticated,
    on_network_db_changed=_on_piano_network_db_changed,
)
queue_mgr = QueueManager(
    db=db,
    piano=piano,
    on_queue_change=_on_queue_change,
    verify_song_fn=_verify_network_song_before_play,
    before_next_track_fn=_before_next_track_auto_index,
)
piano._on_track_finished = queue_mgr.on_piano_track_finished
sync_mgr = LibrarySyncManager(db=db, on_progress=_on_sync_progress, on_complete=_on_sync_complete)
yt_installer = ToolkitInstaller(on_update=_on_youtube_install_update)
yt_mgr = YouTubeIngestManager(
    get_host=lambda: piano.host,
    on_job_update=_on_youtube_job_update,
    on_piano_uploaded=_on_youtube_piano_uploaded,
)
updater = AppUpdater(
    db=db,
    is_busy_fn=lambda: piano.state.playback_status == "play" or yt_mgr.active_count() > 0 or sync_mgr.is_running(),
    on_update=_on_update_change,
)


def _enrich_piano_state(state_dict: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(state_dict)
    song = None
    if out.get("source_id") and out.get("album_id"):
        song = db.lookup_song_from_status(
            out["source_id"],
            int(out.get("album_id") or 0),
            int(out.get("sel_song_no") or 0),
            int(out.get("song_id") or 0),
        )
    out["current_song"] = song
    return out


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Try UPnP discovery briefly in background; connect immediately to saved/default IP
    await piano.start()
    await yt_mgr.start()
    updater.start()
    stats = db.get_stats()
    # Auto-start initial library sync if we have a piano IP and DB is empty or partially synced
    if piano.host and (stats["total_songs"] == 0 or stats["synced_albums"] < stats["total_albums"]):
        await sync_mgr.start_sync(piano.host, force_all=False)

    async def _run_startup_genre_backfill() -> None:
        await asyncio.sleep(3.5)
        loop = asyncio.get_running_loop()
        try:
            changed = await loop.run_in_executor(None, _backfill_network_genres_and_dates)
            if changed:
                await loop.run_in_executor(None, search_index.refresh)
                await hub.broadcast("library_updated", db.get_stats())
        except Exception:
            pass

    asyncio.create_task(_run_startup_genre_backfill())
    yield
    await updater.stop()
    await piano.stop_client()


app = FastAPI(title="Disklavier Studio", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- Pydantic Models ----------
class PlaySongReq(BaseModel):
    song_uid: str


class PlayContextReq(BaseModel):
    context_type: str  # "album", "custom_playlist", "artist", "genre", "source", or "favorites"
    source: Optional[str] = None
    album_id: Optional[int] = None
    playlist_id: Optional[int] = None
    artist: Optional[str] = None
    genre_id: Optional[str] = None
    sort: Optional[str] = None
    start_song_uid: Optional[str] = None
    start_song_filename: Optional[str] = None
    shuffle: bool = False


class QueueAddReq(BaseModel):
    song_uid: str
    play_next: bool = False


class SeekReq(BaseModel):
    position_ms: int


class VolumeReq(BaseModel):
    kind: str = "main_acoustic"
    value: int


class ModeReq(BaseModel):
    mode: str


class IntValReq(BaseModel):
    value: int


class PartReq(BaseModel):
    part: str
    enabled: bool


class PlaylistCreateReq(BaseModel):
    name: str
    description: str = ""
    color: str = "#10b981"
    song_uids: List[str] = []


class PlaylistUpdateReq(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    color: Optional[str] = None


class PlaylistAddSongsReq(BaseModel):
    song_uids: List[str]


class PlaylistReorderReq(BaseModel):
    track_row_ids: List[int]


class PianoHostReq(BaseModel):
    ip: str


class YouTubePreviewReq(BaseModel):
    url: str


class YouTubeAddReq(BaseModel):
    url: str
    title: str = ""
    artist: str = ""
    composer: str = ""
    solo: bool = False
    folder_name: str = "YouTube Additions"
    mac_only: bool = False
    playlist_id: Optional[int] = None


class YouTubeBatchAddReq(BaseModel):
    urls: str
    solo: bool = False
    folder_name: str = "YouTube Additions"
    mac_only: bool = False
    playlist_id: Optional[int] = None


class PathImportReq(BaseModel):
    path: str
    folder_name: str = "Uploaded Songs"
    playlist_id: Optional[int] = None
    create_playlist_name: str = ""
    stop_to_index: bool = False
    mac_only: bool = False


class FinishIndexReq(BaseModel):
    stop_if_playing: bool = True


# ---------- WebSocket ----------
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await hub.connect(ws)
    try:
        # Push full initial snapshot immediately
        await ws.send_text(
            json.dumps(
                {
                    "type": "snapshot",
                    "data": {
                        "state": _enrich_piano_state(piano.state.to_dict()),
                        "queue": queue_mgr.to_dict(),
                        "sync": sync_mgr.status,
                        "stats": db.get_stats(),
                        "youtube_jobs": yt_mgr.list_jobs(),
                        "youtube_install": yt_installer.to_dict(),
                        "update": updater.to_dict(),
                    },
                }
            )
        )
        while True:
            # Keep alive; client may send pings
            _ = await ws.receive_text()
    except WebSocketDisconnect:
        hub.disconnect(ws)
    except Exception:
        hub.disconnect(ws)


# ---------- System & Discovery ----------
class AutoUpdateSettingReq(BaseModel):
    auto_update: bool


@app.get("/api/update/status")
async def update_status():
    return updater.to_dict()


@app.post("/api/update/check")
async def update_check():
    return await updater.check_for_updates()


@app.post("/api/update/apply")
async def update_apply():
    return await updater.apply_update()


@app.post("/api/update/settings")
async def update_settings(req: AutoUpdateSettingReq):
    return updater.set_auto_update(req.auto_update)


@app.get("/api/status")
async def get_status():
    lan_ip = get_lan_ip()
    return {
        "state": _enrich_piano_state(piano.state.to_dict()),
        "queue": queue_mgr.to_dict(),
        "sync": sync_mgr.status,
        "stats": db.get_stats(),
        "processing_count": yt_mgr.active_count(),
        "network": {
            "lan_ip": lan_ip,
            "port": SERVER_PORT,
            "url": f"http://{lan_ip}:{SERVER_PORT}",
            "hostname_url": f"http://{socket.gethostname()}:{SERVER_PORT}",
        },
        "app": {
            "version": updater.state.get("current_version", "v1.0.13"),
            "commit": updater.state.get("current_commit", ""),
            "update_available": bool(updater.state.get("update_available", False)),
        },
        "update": updater.to_dict(),
    }


@app.post("/api/discover")
async def discover_piano():
    loop = asyncio.get_running_loop()
    piano.state.scanning = True
    await piano._emit_state()
    try:
        found = await loop.run_in_executor(None, discover_disklavier_upnp, 2.5, piano.host)
    except Exception as exc:
        return {
            "found": False,
            "ip": piano.host,
            "error": f"Network scan failed: {exc}",
        }
    finally:
        piano.state.scanning = False
        await piano._emit_state()

    if not found:
        return {
            "found": False,
            "ip": piano.host,
            "error": piano.state.last_error
            or "No Disklavier responded on Wi-Fi (checked UPnP and scanned local subnet on port 3191). Check that the piano is powered on and on the same Wi-Fi.",
        }
    db.set_setting("piano_ip", found["ip"])
    await piano.set_host(found["ip"], found["friendly_name"], found["model_name"])
    return {"found": True, **found}


@app.post("/api/reconnect")
async def reconnect_piano():
    await piano.reconnect()
    return {"ok": True, "ip": piano.host}


@app.post("/api/piano/host")
async def set_piano_host(req: PianoHostReq):
    ip = req.ip.strip()
    if not ip:
        raise HTTPException(400, "IP address required")
    db.set_setting("piano_ip", ip)
    await piano.set_host(ip)
    return {"ok": True, "ip": ip}


async def _refresh_network_for_resync() -> bool:
    if piano.state.playback_status == "play" or piano.state.power != "on":
        return False
    ok = await piano.refresh_network_db(wait_timeout=15, require_confirmation=True)
    if ok:
        await asyncio.sleep(2)
    return ok


@app.post("/api/sync")
async def trigger_sync(force: bool = False):
    _require_piano_connected()
    if force and (piano.state.playback_status == "play" or piano.state.power != "on"):
        raise HTTPException(409, "Turn on the piano and stop playback before re-syncing.")
    started = await sync_mgr.start_sync(
        piano.host, force_all=force, refresh_network=_refresh_network_for_resync if force else None
    )
    return {"started": started, "sync": sync_mgr.status}


# ---------- Home & Browse ----------
@app.get("/api/home")
async def get_home():
    genres = db.list_genres(GENRE_DEFINITIONS)
    custom_playlists = db.list_custom_playlists()
    native_playlists = db.list_albums(source="playlist", sort="songs", limit=16)
    recent_songs = db.get_recently_played_songs(limit=12)
    most_played = db.get_most_played_songs(limit=12)
    top_artists = db.list_artists(limit=14)
    art_map = artwork_svc.get_artist_artwork_map([a["artist"] for a in top_artists])
    for a in top_artists:
        a["artwork_url"] = art_map.get(a["artist"], "")
    family_albums = db.list_albums(genre="family", limit=8)
    favorites = db.list_favorites()
    stats = db.get_stats()
    return {
        "stats": stats,
        "genres": genres,
        "custom_playlists": custom_playlists[:12],
        "native_playlists": native_playlists,
        "recent_songs": recent_songs,
        "most_played": most_played,
        "top_artists": top_artists,
        "family_albums": family_albums,
        "favorites_count": len(favorites),
    }


@app.get("/api/library/export.csv")
def export_library():
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Source", "Album", "Artist", "Song", "Track", "Duration (seconds)", "Filename"])
    for row in db.library_export_rows():
        values = list(row)
        # Treat piano-supplied names as text when a spreadsheet opens the CSV.
        for index in (0, 1, 2, 3, 6):
            if values[index].lstrip().startswith(("=", "+", "-", "@")):
                values[index] = "'" + values[index]
        writer.writerow(values)
    return Response(output.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="Disklavier Library.csv"'})


@app.get("/api/storage/stats")
async def storage_stats():
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, get_storage_stats, db)


@app.delete("/api/songs/{song_uid:path}")
async def delete_song_from_library(song_uid: str):
    """Permanently delete a song from the Disklavier (if network/uploaded) and from the app library, playlists, and favorites."""
    song = db.get_song_by_uid(song_uid)
    if not song:
        raise HTTPException(404, "Song not found")

    is_network = song.get("source") == "network"
    on_piano = is_network and song.get("on_piano", 1) == 1
    if on_piano:
        _require_piano_connected()
    cur_state = _enrich_piano_state(piano.state.to_dict())
    cur_uid = (cur_state.get("current_song") or {}).get("uid") or ""
    if cur_uid == song_uid or (
        piano.state.source_id == song.get("source")
        and int(piano.state.album_id or 0) == int(song.get("album_id") or -1)
        and int(piano.state.sel_song_no or 0) == int(song.get("display_order") or -1)
    ):
        await piano.stop()
        await asyncio.sleep(0.35)

    deleted_remote_path = ""
    loop = asyncio.get_running_loop()
    if on_piano:
        try:
            deleted_remote_path = await loop.run_in_executor(
                None,
                delete_remote_midi_file,
                piano.host,
                song["filename"],
                song.get("album_title", ""),
            )
        except Exception as exc:
            raise HTTPException(502, f"Could not delete file from Disklavier share: {exc}") from exc
        if not deleted_remote_path:
            raise HTTPException(409, "The file is no longer in this piano folder. Re-sync the library and try again.")

    await queue_mgr.remove_song_uid(song_uid)

    # Remove permanently from SQLite (for built-in read-only Yamaha hardware songs, hide from future re-syncs)
    db.delete_song_permanently(song_uid, hide_from_resync=not is_network)
    vault_filename = song.get("vault_filename") or song.get("filename") or ""
    if is_network and vault_filename and not db.has_other_network_copies(song_uid, vault_filename):
        delete_from_vault(vault_filename)

    # Remove any matching YouTube history entry so dead Play buttons never linger
    fn_low = (song.get("filename") or "").strip().lower()
    yt_changed = False
    for jid, j in list(yt_mgr.jobs.items()):
        if j.get("song_uid") == song_uid or (
            not j.get("song_uid") and not j.get("mac_only") and fn_low
            and (j.get("midi_filename") or "").strip().lower() == fn_low
            and (j.get("target_folder") or "").casefold() == song.get("album_title", "").casefold()
        ):
            yt_mgr.jobs.pop(jid, None)
            yt_changed = True
    if yt_changed:
        yt_mgr._save_jobs()
        await hub.broadcast("youtube_jobs_sync", yt_mgr.list_jobs())

    # Ask the Disklavier to rebuild its network DB so the deleted file disappears on the piano and all other Macs
    if deleted_remote_path:
        if piano.state.playback_status != "play":
            await _sync_network_source_now()
        else:
            _pending_upload_state["pending_refresh"] = True

    await loop.run_in_executor(None, search_index.refresh)
    await hub.broadcast("library_updated", db.get_stats())
    await hub.broadcast("state", _enrich_piano_state(piano.state.to_dict()))
    return {
        "ok": True,
        "title": song.get("title", ""),
        "deleted_from_piano": bool(deleted_remote_path),
        "remote_path": deleted_remote_path,
    }


@app.get("/api/songs/recently-added")
async def get_recently_added_songs(limit: int = Query(40, ge=1, le=200)):
    """Return newest YouTube & uploaded network songs first for quick playlist building."""
    seen: set[str] = set()
    ordered: List[Dict[str, Any]] = []

    # 1. Completed YouTube jobs in reverse-chronological order (newest first)
    yt_jobs = [j for j in yt_mgr.list_jobs() if j.get("status") == "done" and (j.get("song_uid") or j.get("midi_filename"))]
    yt_jobs.sort(key=lambda j: float(j.get("finished_at") or j.get("created_at") or 0.0), reverse=True)
    for j in yt_jobs:
        uid = j.get("song_uid") or ""
        song = db.get_song_by_uid(uid) if uid else None
        if not song and j.get("midi_filename"):
            song = await _lookup_network_song_by_filename(j["midi_filename"], j.get("target_folder", ""))
        if song and song["uid"] not in seen:
            seen.add(song["uid"])
            ordered.append(song)
            if len(ordered) >= limit:
                return {"songs": ordered}

    # 2. Custom 'Added from YouTube' playlist tracks (newest added first)
    for pl in db.list_custom_playlists():
        if pl["name"].strip().lower() == "added from youtube":
            full = db.get_custom_playlist(pl["id"])
            for s in reversed(full.get("songs") or []) if full else []:
                if s["uid"] not in seen:
                    seen.add(s["uid"])
                    ordered.append(s)
                    if len(ordered) >= limit:
                        return {"songs": ordered}

    # 3. Remaining network (FromToPC) songs (newest album/song_id first)
    with db._lock:
        conn = db._connect()
        try:
            favs = {r["song_uid"] for r in conn.execute("SELECT song_uid FROM favorites")}
            rows = conn.execute(
                "SELECT * FROM songs WHERE source = 'network' ORDER BY album_id DESC, song_id DESC LIMIT ?",
                (limit * 2,),
            ).fetchall()
            for r in rows:
                if r["uid"] not in seen:
                    seen.add(r["uid"])
                    ordered.append(db._row_to_song(r, favs))
                    if len(ordered) >= limit:
                        break
        finally:
            conn.close()

    return {"songs": ordered}


@app.get("/api/search")
async def search_library(
    q: str = Query("", min_length=0),
    source: str = "all",
    genre: str = "all",
    limit: int = 50,
):
    return search_index.search(q, source=source, genre=genre, limit_songs=min(limit, 150))


@app.get("/api/genres")
async def get_genres():
    return {"genres": db.list_genres(GENRE_DEFINITIONS)}


@app.get("/api/genres/{genre_id}")
async def get_genre_detail(
    genre_id: str,
    limit: int = 200,
    offset: int = 0,
    sort: str = Query("popular"),
    source: str = Query("all"),
):
    meta = next((g for g in GENRE_DEFINITIONS if g["id"] == genre_id), None)
    if not meta:
        raise HTTPException(404, "Genre not found")
    data = db.get_genre_songs(genre_id, limit=limit, offset=offset, sort=sort, source=source)
    albums = db.list_albums(genre=genre_id, sort="most_played", limit=40)
    return {"genre": meta, "albums": albums, **data}


@app.get("/api/artists")
async def get_artists(q: str = "", limit: int = 200):
    items = db.list_artists(q=q, limit=limit)
    art_map = artwork_svc.get_artist_artwork_map([a["artist"] for a in items])
    for a in items:
        a["artwork_url"] = art_map.get(a["artist"], "")
    return {"artists": items}


@app.get("/api/artists/{artist_name:path}")
async def get_artist(artist_name: str):
    detail = db.get_artist_detail(artist_name)
    art_map = artwork_svc.get_artist_artwork_map([detail["artist"]])
    detail["artwork_url"] = art_map.get(detail["artist"], "")
    return detail


@app.get("/api/artwork/resolve")
async def resolve_artwork(
    title: str = "",
    artist: str = "",
    album: str = "",
    kind: str = "song",
    song_uid: str = "",
):
    loop = asyncio.get_running_loop()
    url = await loop.run_in_executor(None, artwork_svc.resolve, title, artist, album, kind)
    if url and song_uid:
        with db._lock:
            conn = db._connect()
            try:
                conn.execute("UPDATE songs SET artwork_url = ? WHERE uid = ? AND artwork_url = ''", (url, song_uid))
                conn.commit()
            finally:
                conn.close()
    return {"url": url}


@app.get("/api/albums")
async def get_albums(
    source: str = "all",
    genre: str = "all",
    sort: str = "title",
    limit: int = 400,
    offset: int = 0,
):
    return {"albums": db.list_albums(source=source, genre=genre, sort=sort, limit=limit, offset=offset)}


@app.get("/api/albums/{source}/{album_id}")
async def get_album_detail(source: str, album_id: int):
    album = db.get_album(source, album_id)
    if not album:
        raise HTTPException(404, "Album not found")
    songs = db.get_album_songs(source, album_id)
    # If album hasn't synced its songs yet, fetch them on demand immediately!
    if not album.get("songs_synced") and not songs:
        songs = await sync_mgr.sync_single_album(piano.host, source, album_id)
        album = db.get_album(source, album_id)
    return {"album": album, "songs": songs}


# ---------- Favorites ----------
@app.get("/api/favorites")
async def get_favorites():
    return {"songs": db.list_favorites()}


@app.post("/api/favorites/toggle")
async def toggle_favorite(req: PlaySongReq):
    is_fav = db.toggle_favorite(req.song_uid)
    search_index.refresh()
    return {"song_uid": req.song_uid, "is_favorite": is_fav}


# ---------- Custom Playlists ----------
@app.get("/api/playlists")
async def get_all_playlists():
    return {
        "custom": db.list_custom_playlists(),
        "native": db.list_albums(source="playlist", sort="title", limit=300),
    }


@app.post("/api/playlists")
async def create_playlist(req: PlaylistCreateReq):
    pl = db.create_custom_playlist(req.name, req.description, req.color, req.song_uids)
    search_index.refresh()
    return pl


@app.get("/api/playlists/{playlist_id}")
async def get_playlist(playlist_id: int):
    pl = db.get_custom_playlist(playlist_id)
    if not pl:
        raise HTTPException(404, "Playlist not found")
    return pl


@app.patch("/api/playlists/{playlist_id}")
async def update_playlist(playlist_id: int, req: PlaylistUpdateReq):
    pl = db.update_custom_playlist(playlist_id, name=req.name, description=req.description, color=req.color)
    if not pl:
        raise HTTPException(404, "Playlist not found")
    search_index.refresh()
    return pl


@app.delete("/api/playlists/{playlist_id}")
async def delete_playlist(playlist_id: int):
    ok = db.delete_custom_playlist(playlist_id)
    if not ok:
        raise HTTPException(404, "Playlist not found")
    search_index.refresh()
    return {"deleted": True}


@app.post("/api/playlists/{playlist_id}/songs")
async def add_playlist_songs(playlist_id: int, req: PlaylistAddSongsReq):
    pl = db.add_songs_to_custom_playlist(playlist_id, req.song_uids)
    if not pl:
        raise HTTPException(404, "Playlist not found")
    return pl


@app.delete("/api/playlists/{playlist_id}/tracks/{track_row_id}")
async def remove_playlist_track(playlist_id: int, track_row_id: int):
    pl = db.remove_track_from_custom_playlist(playlist_id, track_row_id)
    if not pl:
        raise HTTPException(404, "Playlist not found")
    return pl


@app.post("/api/playlists/{playlist_id}/reorder")
async def reorder_playlist(playlist_id: int, req: PlaylistReorderReq):
    pl = db.reorder_custom_playlist(playlist_id, req.track_row_ids)
    if not pl:
        raise HTTPException(404, "Playlist not found")
    return pl


@app.post("/api/playlists/clone-native/{album_id}")
async def clone_native_playlist(album_id: int):
    album = db.get_album("playlist", album_id)
    if not album:
        raise HTTPException(404, "Native playlist not found")
    songs = db.get_album_songs("playlist", album_id)
    if not songs:
        songs = await sync_mgr.sync_single_album(piano.host, "playlist", album_id)
    pl = db.create_custom_playlist(album["title"], f"Cloned from piano playlist ({len(songs)} songs)", "#10b981")
    pl = db.add_songs_to_custom_playlist(pl["id"], [s["uid"] for s in songs])
    search_index.refresh()
    return pl


@app.post("/api/playlists/{playlist_id}/save-to-piano")
async def save_playlist_to_piano(playlist_id: int):
    """Push a custom playlist onto the Disklavier's built-in playlist library."""
    pl = db.get_custom_playlist(playlist_id)
    if not pl:
        raise HTTPException(404, "Playlist not found")
    if piano.state.playback_status == "play":
        raise HTTPException(
            409,
            "Pause or stop playback before saving a playlist directly to the Disklavier hardware (custom app playlists already play immediately without stopping!).",
        )
    await piano.create_native_playlist(pl["name"])
    await asyncio.sleep(1.0)
    # Refresh playlist list from piano to discover new album_id
    from .httpdb import fetch_albums_for_source

    loop = asyncio.get_running_loop()
    native_albums = await loop.run_in_executor(None, fetch_albums_for_source, piano.host, "playlist")
    db.upsert_albums("playlist", native_albums)
    target = next((a for a in reversed(native_albums) if a["title"].lower() == pl["name"].lower()), None)
    if not target:
        raise HTTPException(500, "Could not locate newly created playlist on the piano")
    added = 0
    for s in pl["songs"]:
        if s["source"] in ("pianosoft", "user", "audio", "demo"):
            await piano.add_song_to_native_playlist(s["source"], int(s["song_id"]), int(target["album_id"]))
            added += 1
            await asyncio.sleep(0.3)
    await sync_mgr.sync_single_album(piano.host, "playlist", int(target["album_id"]))
    return {"ok": True, "piano_album_id": target["album_id"], "songs_added": added}


def _require_piano_connected() -> None:
    if not piano.state.authenticated:
        detail = (
            piano.state.last_error
            or (f"Piano at {piano.host} is still connecting. Check Piano Studio -> Connection." if piano.host else "Piano is not connected yet. Open Piano Studio and click Auto-Find.")
        )
        raise HTTPException(503, detail)


# ---------- Playback & Queue Controls ----------
@app.post("/api/play/song")
async def play_song(req: PlaySongReq):
    _require_piano_connected()
    song = db.get_song_by_uid(req.song_uid)
    if not song:
        raise HTTPException(404, "Song not found")
    ok = await queue_mgr.play_single_song(song)
    if not ok:
        raise HTTPException(502, piano.state.last_error or "Could not send play command to the piano.")
    return {"ok": ok, "song": song, "queue": queue_mgr.to_dict()}


@app.post("/api/play/context")
async def play_context(req: PlayContextReq):
    songs: List[Dict[str, Any]] = []
    name = ""
    if req.context_type == "album" and req.source and req.album_id is not None:
        album = db.get_album(req.source, req.album_id)
        name = album["title"] if album else "Album"
        songs = db.get_album_songs(req.source, req.album_id)
        if not songs:
            songs = await sync_mgr.sync_single_album(piano.host, req.source, req.album_id)
    elif req.context_type == "custom_playlist" and req.playlist_id is not None:
        pl = db.get_custom_playlist(req.playlist_id)
        if not pl:
            raise HTTPException(404, "Playlist not found")
        name = pl["name"]
        songs = pl["songs"]
    elif req.context_type == "artist" and req.artist:
        detail = db.get_artist_detail(req.artist)
        name = detail["artist"]
        songs = detail["songs"]
    elif req.context_type == "genre" and req.genre_id:
        meta = next((g for g in GENRE_DEFINITIONS if g["id"] == req.genre_id), None)
        name = meta["name"] if meta else req.genre_id
        songs = db.get_genre_songs(
            req.genre_id,
            limit=250,
            sort=req.sort or "popular",
            source=req.source or "all",
        )["songs"]
    elif req.context_type == "source" and req.source in SOURCES + ["all"]:
        name = {
            "network": "From/To PC", "pianosoft": "PianoSoft", "user": "User Library",
            "audio": "Audio", "demo": "Demo", "playlist": "Piano Playlists", "all": "All Albums",
        }[req.source]
        songs = db.list_songs_for_source(req.source)
    elif req.context_type == "favorites":
        name = "Liked Songs"
        songs = db.list_favorites()
    else:
        raise HTTPException(400, "Invalid playback context")

    if not songs:
        raise HTTPException(404, "No songs to play in this collection")

    start_idx = 0
    matched_start = False
    if req.start_song_uid:
        for i, s in enumerate(songs):
            if s["uid"] == req.start_song_uid:
                start_idx = i
                matched_start = True
                break
    if not matched_start and req.start_song_filename:
        target_fn = req.start_song_filename.strip().lower()
        for i, s in enumerate(songs):
            if (s.get("filename") or "").strip().lower() == target_fn:
                start_idx = i
                matched_start = True
                break

    if req.shuffle and not matched_start:
        start_idx = random.randrange(len(songs))

    _require_piano_connected()
    ok = await queue_mgr.play_song_list(
        songs,
        start_index=start_idx,
        context_name=name,
        context_type=req.context_type,
        shuffle=req.shuffle,
    )
    if not ok:
        raise HTTPException(502, piano.state.last_error or "Could not send play command to the piano.")
    return {"ok": ok, "queue": queue_mgr.to_dict()}


@app.get("/api/queue")
async def get_queue():
    return queue_mgr.to_dict()


@app.post("/api/queue/add")
async def add_to_queue(req: QueueAddReq):
    song = db.get_song_by_uid(req.song_uid)
    if not song:
        raise HTTPException(404, "Song not found")
    return await queue_mgr.add_to_queue(song, play_next=req.play_next)


@app.delete("/api/queue/{queue_id}")
async def remove_from_queue(queue_id: str):
    return await queue_mgr.remove_from_queue(queue_id)


@app.post("/api/queue/jump/{queue_id}")
async def jump_queue(queue_id: str):
    ok = await queue_mgr.jump_to_queue_item(queue_id)
    return {"ok": ok, "queue": queue_mgr.to_dict()}


@app.post("/api/queue/clear")
async def clear_queue():
    return await queue_mgr.clear_up_next()


@app.post("/api/queue/shuffle")
async def toggle_shuffle(req: ModeReq):
    return await queue_mgr.set_shuffle(req.mode == "on")


@app.post("/api/queue/repeat")
async def set_queue_repeat(req: ModeReq):
    return await queue_mgr.set_repeat_mode(req.mode)


# ---------- Direct Piano Transport & Sound Controls ----------
@app.post("/api/control/play")
async def ctrl_play():
    _require_piano_connected()
    ok = await piano.play()
    if not ok:
        raise HTTPException(502, piano.state.last_error or "Could not send play command to the piano.")
    return {"ok": ok}


@app.post("/api/control/pause")
async def ctrl_pause():
    return {"ok": await piano.pause()}


@app.post("/api/control/stop")
async def ctrl_stop():
    return {"ok": await piano.stop()}


@app.post("/api/control/next")
async def ctrl_next():
    return {"ok": await queue_mgr.next_track()}


@app.post("/api/control/prev")
async def ctrl_prev():
    return {"ok": await queue_mgr.prev_track()}


@app.post("/api/control/seek")
async def ctrl_seek(req: SeekReq):
    _require_piano_connected()
    pos = max(0, int(req.position_ms))
    ok = await piano.seek(pos)
    if ok:
        piano.state.time_ms = pos
        await piano._emit_state()
    return {"ok": ok, "position_ms": pos}


@app.post("/api/control/volume")
async def ctrl_volume(req: VolumeReq):
    return {"ok": await piano.set_volume(req.kind, req.value)}


@app.post("/api/control/quiet")
async def ctrl_quiet(req: ModeReq):
    return {"ok": await piano.set_quiet_mode(req.mode)}


@app.post("/api/control/tempo")
async def ctrl_tempo(req: IntValReq):
    return {"ok": await piano.set_tempo(req.value)}


@app.post("/api/control/transpose")
async def ctrl_transpose(req: IntValReq):
    return {"ok": await piano.set_transpose(req.value)}


@app.post("/api/control/part")
async def ctrl_part(req: PartReq):
    return {"ok": await piano.set_part(req.part, req.enabled)}


@app.post("/api/control/power")
async def ctrl_power(req: ModeReq):
    return {"ok": await piano.set_power(req.mode)}


# ---------- YouTube -> Disklavier MIDI Pipeline & Curated Collection ----------
@app.get("/api/youtube/status")
async def youtube_status():
    jobs = yt_mgr.list_jobs()
    loop = asyncio.get_running_loop()
    backfilled = False
    # Backfill and verify song_uid (healing any multi-Mac renumbering drift), duration_ms, and 'Added from YouTube' playlist
    for j in jobs:
        if j.get("status") != "done" or j.get("mac_only"):
            continue
        uid = j.get("song_uid") or ""
        if j.get("midi_filename"):
            live_song = await _lookup_network_song_by_filename(j["midi_filename"], j.get("target_folder", ""))
            if live_song and live_song["uid"] != uid:
                uid = live_song["uid"]
                j["song_uid"] = uid
                j["needs_index"] = False
                if "finish indexing" in (j.get("message") or "").lower() or "piano was playing" in (j.get("message") or "").lower() or "will index automatically" in (j.get("message") or "").lower():
                    j["message"] = f"Ready to play on your Disklavier! ({j['midi_filename']})"
                if j["id"] in yt_mgr.jobs:
                    yt_mgr.jobs[j["id"]]["song_uid"] = uid
                    yt_mgr.jobs[j["id"]]["needs_index"] = False
                    yt_mgr.jobs[j["id"]]["message"] = j["message"]
                    yt_mgr._save_jobs()
                await loop.run_in_executor(None, _enrich_youtube_song_in_db, uid, j)
                await loop.run_in_executor(None, _add_transcription_to_playlists, uid, j)
                backfilled = True
        if uid:
            if j.get("needs_index") or "finish indexing" in (j.get("message") or "").lower() or "piano was playing" in (j.get("message") or "").lower():
                j["needs_index"] = False
                j["message"] = f"Ready to play on your Disklavier! ({j.get('midi_filename') or ''})"
                if j["id"] in yt_mgr.jobs:
                    yt_mgr.jobs[j["id"]]["needs_index"] = False
                    yt_mgr.jobs[j["id"]]["message"] = j["message"]
                    yt_mgr._save_jobs()
            if j.get("duration_sec"):
                song = db.get_song_by_uid(uid)
                if song and (song.get("duration_ms") or 0) <= 0:
                    await loop.run_in_executor(None, _enrich_youtube_song_in_db, uid, j)
                    backfilled = True
    if backfilled:
        await loop.run_in_executor(None, search_index.refresh)
        await hub.broadcast("library_updated", db.get_stats())
    return {
        "available": is_pipeline_available(),
        "installing": yt_installer.is_installing(),
        "install": yt_installer.to_dict(),
        "jobs": jobs,
        "active_count": yt_mgr.active_count(),
        "curated_count": len(load_curated_catalog()),
    }


@app.get("/api/youtube/jobs/{job_id}/midi")
def download_conversion(job_id: str):
    job = yt_mgr.jobs.get(job_id)
    path = get_vault_path(job.get("midi_filename", "")) if job and job.get("status") == "done" else None
    if not path:
        raise HTTPException(404, "This MIDI is no longer in the Mac vault.")
    filename = sanitize_midi_filename(job.get("title") or path.name)
    return FileResponse(path, media_type="audio/midi", filename=filename)


@app.post("/api/youtube/jobs/{job_id}/send-to-piano")
async def send_conversion_to_piano(job_id: str):
    job = yt_mgr.jobs.get(job_id)
    if not job or job.get("status") != "done":
        raise HTTPException(404, "Completed conversion not found")
    if not job.get("mac_only") or job.get("sending_to_piano"):
        raise HTTPException(409, "This conversion is already being sent or is on the piano.")
    _require_piano_connected()
    path = get_vault_path(job.get("midi_filename", ""))
    if not path:
        raise HTTPException(404, "This MIDI is no longer in the Mac vault.")
    job["sending_to_piano"] = True
    try:
        await asyncio.to_thread(upload_midi_file, piano.host, path, job["target_folder"], path.name)
    except Exception as exc:
        raise HTTPException(502, f"Could not send MIDI to the piano: {exc}") from exc
    finally:
        job.pop("sending_to_piano", None)
    job.update(mac_only=False, needs_index=True, message="Sent to piano. Indexing will finish when the piano is idle.")
    await yt_mgr._emit(job)
    await _on_state_change(piano.state.to_dict())
    return yt_mgr._serialize_job(job)


@app.post("/api/youtube/jobs/{job_id}/sync")
async def youtube_sync_job(job_id: str):
    job = yt_mgr.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    if job.get("mac_only"):
        raise HTTPException(409, "Send this conversion to the piano first.")
    # If the user explicitly clicked Play on an unindexed song while another song is playing,
    # stop playback briefly so the Mark IV allows <refresh_db source_id="network" />.
    if piano.state.playback_status == "play":
        await piano.stop()
        await asyncio.sleep(0.7)
    song = await _sync_network_source_now(job.get("target_folder", ""), job.get("midi_filename", ""))
    _pending_upload_state["pending_refresh"] = False
    _pending_upload_state["pending_files"] = []
    _pending_upload_state["pending_playlist_id"] = None
    await _resolve_all_pending_youtube_jobs()
    if song:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, _enrich_youtube_song_in_db, song["uid"], job)
        await loop.run_in_executor(None, _add_transcription_to_playlists, song["uid"], job)
        job["song_uid"] = song["uid"]
        job["needs_index"] = False
        job["message"] = f"Ready to play on your Disklavier! ({job.get('midi_filename') or ''})"
        yt_mgr._save_jobs()
        await yt_mgr._emit(job)
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, search_index.refresh)
    await hub.broadcast("library_updated", db.get_stats())
    return {"ok": bool(song), "song_uid": song["uid"] if song else "", "job": yt_mgr._serialize_job(job)}


@app.post("/api/youtube/install")
async def youtube_install():
    return await yt_installer.start_install()


@app.post("/api/youtube/preview")
async def youtube_preview(req: YouTubePreviewReq):
    loop = asyncio.get_running_loop()
    try:
        urls = parse_youtube_urls(req.url)
        first = urls[0] if urls else req.url.strip()
        meta = await loop.run_in_executor(None, fetch_youtube_metadata, first)
        return meta
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/youtube/add")
async def youtube_add(req: YouTubeAddReq):
    try:
        urls = parse_youtube_urls(req.url)
        if len(urls) > 1:
            jobs = await yt_mgr.start_batch(
                req.url, solo=req.solo, target_folder=req.folder_name, playlist_id=req.playlist_id, mac_only=req.mac_only
            )
            return {"batch": True, "jobs": jobs, **jobs[0]}
        target_url = urls[0] if urls else req.url.strip()
        job = await yt_mgr.start_job(
            url=target_url,
            title=req.title,
            artist=req.artist,
            composer=req.composer,
            solo=req.solo,
            target_folder=req.folder_name,
            playlist_id=req.playlist_id,
            mac_only=req.mac_only,
        )
        return job
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/youtube/add-batch")
async def youtube_add_batch(req: YouTubeBatchAddReq):
    try:
        jobs = await yt_mgr.start_batch(
            raw_urls=req.urls,
            solo=req.solo,
            target_folder=req.folder_name,
            playlist_id=req.playlist_id,
            mac_only=req.mac_only,
        )
        return {"jobs": jobs, "count": len(jobs)}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/youtube/jobs/{job_id}/retry")
async def youtube_retry_job(job_id: str):
    try:
        return await yt_mgr.retry_job(job_id)
    except KeyError:
        raise HTTPException(404, "Job not found")
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.delete("/api/youtube/jobs/{job_id}")
async def youtube_delete_or_cancel_job(job_id: str, remove: bool = True):
    ok = await yt_mgr.cancel_or_delete_job(job_id, remove_from_history=remove)
    if not ok:
        raise HTTPException(404, "Job not found")
    jobs = yt_mgr.list_jobs()
    await hub.broadcast("youtube_jobs_sync", jobs)
    return {"ok": True, "jobs": jobs}


@app.post("/api/youtube/jobs/clear-history")
async def youtube_clear_history():
    removed = yt_mgr.clear_history()
    return {"removed": removed, "jobs": yt_mgr.list_jobs()}


@app.post("/api/curated/sync")
async def sync_curated_collection():
    loop = asyncio.get_running_loop()
    upload_res = await loop.run_in_executor(None, upload_curated_to_piano, piano.host)
    await _sync_network_source_now()
    created_playlists = await loop.run_in_executor(None, seed_starter_playlists, db)
    await loop.run_in_executor(None, search_index.refresh)
    await hub.broadcast("library_updated", db.get_stats())
    return {
        "upload": upload_res,
        "created_playlists": [p["name"] for p in created_playlists],
        "stats": db.get_stats(),
    }


# ---------- Upload MIDI Files / Folders / ZIPs & Local Path Import ----------
_pending_upload_state: Dict[str, Any] = {
    "pending_refresh": False,
    "pending_files": [],
    "pending_playlist_id": None,
    "pending_durations": {},
}

MIDI_EXTS = {".mid", ".midi"}
MEDIA_EXTS = {
    ".aac", ".aif", ".aiff", ".alac", ".flac", ".m4a", ".mp3", ".ogg", ".opus", ".wav", ".wma",
    ".m4v", ".mov", ".mp4", ".webm",
}
IMPORT_FORMATS = "MIDI, MIDI ZIP, MP3, M4A, WAV, FLAC, AAC, AIFF, ALAC, Ogg, Opus, WMA, MP4, M4V, MOV, or WebM"


def _extract_midis_from_zip_bytes(data: bytes) -> List[tuple[str, bytes]]:
    found: List[tuple[str, bytes]] = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = Path(info.filename).name
            if not name or name.startswith(".") or "__MACOSX" in info.filename:
                continue
            if Path(name).suffix.lower() in MIDI_EXTS:
                found.append((name, zf.read(info)))
    return found


def _collect_local_import(raw_path: str) -> tuple[List[tuple[str, bytes]], List[Path], List[str]]:
    path = Path(os.path.expanduser(raw_path.strip().strip('"').strip("'"))).resolve()
    if not path.exists():
        raise HTTPException(404, f"Path not found on this Mac: {path}")
    candidates = sorted(path.rglob("*")) if path.is_dir() else [path]
    midi_items = []
    media_paths = []
    skipped = []
    for child in candidates:
        if not child.is_file() or child.name.startswith(".") or "__MACOSX" in child.parts:
            continue
        suffix = child.suffix.lower()
        if suffix in MIDI_EXTS:
            midi_items.append((child.name, child.read_bytes()))
        elif suffix == ".zip":
            try:
                midi_items.extend(_extract_midis_from_zip_bytes(child.read_bytes()))
            except zipfile.BadZipFile:
                skipped.append(f"{child.name} (invalid ZIP)")
        elif suffix in MEDIA_EXTS:
            media_paths.append(child)
        elif child == path:
            skipped.append(child.name)
    return midi_items, media_paths, skipped


def _stage_import_media(source: Union[Path, BinaryIO], suffix: str) -> Path:
    UPLOADED_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    staged = tempfile.NamedTemporaryFile(dir=UPLOADED_AUDIO_DIR, suffix=suffix, delete=False)
    path = Path(staged.name)
    try:
        with staged:
            if isinstance(source, Path):
                with source.open("rb") as file:
                    shutil.copyfileobj(file, staged, length=1024 * 1024)
            else:
                source.seek(0)
                shutil.copyfileobj(source, staged, length=1024 * 1024)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return path


async def _import_music(
    midi_items: List[tuple[str, bytes]],
    media_items: List[tuple[str, Union[Path, BinaryIO]]],
    skipped: List[str],
    folder_name: str,
    playlist_id: Optional[int],
    create_playlist_name: str,
    stop_to_index: bool,
    mac_only: bool,
) -> Dict[str, Any]:
    if media_items and not is_pipeline_available():
        if not midi_items:
            raise HTTPException(400, "Set up the local transcription engine in Processing to import audio and video.")
        skipped.extend(f"{name} (transcription engine required)" for name, _ in media_items)
        media_items = []

    if not midi_items and not media_items:
        detail = f"Choose {IMPORT_FORMATS} files."
        if skipped:
            detail += f" Skipped: {', '.join(skipped[:5])}"
        raise HTTPException(400, detail)

    if mac_only and midi_items:
        raise HTTPException(400, "Choose audio or video files to convert and save on the Mac. Existing MIDI files are already ready to keep on the Mac.")

    clean_folder = sanitize_folder_name(folder_name)
    created_pl = None
    # Handle the direct upload before queuing media so a failed MIDI upload cannot queue duplicates on retry.
    uploaded_names = []
    if midi_items:
        for raw_name, raw_bytes in midi_items:
            save_bytes_to_vault(raw_name, raw_bytes)
            dur = compute_midi_duration_ms(raw_bytes)
            if dur > 0:
                _pending_upload_state.setdefault("pending_durations", {})[sanitize_midi_filename(raw_name).lower()] = dur
        uploaded_names = await asyncio.to_thread(upload_midi_batch, piano.host, midi_items, clean_folder)

    if create_playlist_name.strip():
        created_pl = db.create_custom_playlist(create_playlist_name.strip(), "", "#10b981")
        playlist_id = created_pl["id"]

    index_result = {"indexed": False, "needs_stop": False, "songs": [], "message": ""}
    if uploaded_names:
        index_result = await _finalize_network_index(
            uploaded_names, playlist_id=playlist_id, stop_if_playing=stop_to_index
        )

    audio_jobs = []
    for filename, source in media_items:
        staged = None
        try:
            staged = await asyncio.to_thread(_stage_import_media, source, Path(filename).suffix.lower())
            job = await yt_mgr.start_job(
                url=str(staged),
                title=Path(filename).stem,
                target_folder=clean_folder,
                playlist_id=playlist_id,
                source_filename=filename,
                mac_only=mac_only,
            )
            audio_jobs.append(job)
        except (OSError, RuntimeError):
            if staged is not None:
                staged.unlink(missing_ok=True)
            skipped.append(f"{filename} (could not queue for transcription)")

    if not uploaded_names and not audio_jobs:
        detail = ", ".join(skipped[:5])
        raise HTTPException(400, f"No files could be imported. {detail}".strip())

    if audio_jobs:
        queued = f"Queued {len(audio_jobs)} for piano transcription."
        index_result["message"] = " ".join(filter(None, [index_result["message"], queued]))

    return {
        "ok": True,
        "folder": clean_folder,
        "mac_only": mac_only,
        "uploaded_count": len(uploaded_names),
        "uploaded_files": uploaded_names,
        "audio_jobs": audio_jobs,
        "skipped": skipped,
        "playlist_id": playlist_id,
        "created_playlist": created_pl,
        **index_result,
    }


async def _finalize_network_index(
    uploaded_filenames: List[str],
    playlist_id: Optional[int] = None,
    stop_if_playing: bool = False,
) -> Dict[str, Any]:
    """Ask the Disklavier to scan FromToPC into network_album, sync SQLite, enrich covers, and update playlists."""
    was_playing = piano.state.playback_status == "play"
    if was_playing and not stop_if_playing:
        _pending_upload_state["pending_refresh"] = True
        _pending_upload_state["pending_files"] = list(
            dict.fromkeys(_pending_upload_state["pending_files"] + uploaded_filenames)
        )
        if playlist_id is not None:
            _pending_upload_state["pending_playlist_id"] = playlist_id
        return {
            "indexed": False,
            "needs_stop": True,
            "message": "Uploaded to piano! Your piano is currently playing, so tap 'Stop & Finish Indexing' when ready (or it will appear once stopped and refreshed).",
            "songs": [],
        }

    if was_playing and stop_if_playing:
        await piano.stop()
        await asyncio.sleep(0.9)

    prev_album_count = len(db.list_albums(source="network", limit=500))
    expected_files = set(uploaded_filenames)
    expected_files.update(
        job["midi_filename"] for job in yt_mgr.jobs.values()
        if job["status"] == "done" and job.get("needs_index") and job.get("midi_filename")
    )
    await piano.refresh_network_db(wait_timeout=15.0)
    # Give Mark IV embedded Linux time to finish committing all network_album rows; never delete mid-rebuild
    loop = asyncio.get_running_loop()
    wait_sec = min(8.0, 2.5 + len(expected_files) * 0.08)
    for attempt in range(5):
        await asyncio.sleep(wait_sec if attempt == 0 else 2.5)
        net_albums = await loop.run_in_executor(None, fetch_albums_for_source, piano.host, "network")
        if not net_albums:
            continue
        db.upsert_albums("network", net_albums, allow_delete=False)
        for alb in net_albums:
            await sync_mgr.sync_single_album(piano.host, "network", int(alb["album_id"]))
        if len(net_albums) >= prev_album_count:
            if not expected_files:
                break
            found_any = False
            for ufn in expected_files:
                if await _lookup_network_song_by_filename(ufn):
                    found_any = True
                    break
            if found_any:
                break

    await loop.run_in_executor(None, enrich_network_songs_from_curated, db)

    # Enrich and add ALL pending YouTube jobs to 'Added from YouTube' (plus optional user playlist)
    await _resolve_all_pending_youtube_jobs()

    # Locate newly synced songs by filename and persist parsed MIDI durations
    durations_map: Dict[str, int] = dict(_pending_upload_state.get("pending_durations", {}))
    target_names = [fn.lower() for fn in uploaded_filenames]
    matched_songs: List[Dict[str, Any]] = []
    if target_names:
        with db._lock:
            conn = db._connect()
            try:
                placeholders = ",".join("?" for _ in target_names)
                rows = conn.execute(
                    f"SELECT uid, filename, duration_ms FROM songs WHERE source = 'network' AND LOWER(filename) IN ({placeholders})",
                    target_names,
                ).fetchall()
                for r in rows:
                    fn_low = (r["filename"] or "").lower()
                    dur = durations_map.get(fn_low, 0)
                    if dur > 0 and (r["duration_ms"] or 0) <= 0:
                        conn.execute("UPDATE songs SET duration_ms = ? WHERE uid = ?", (dur, r["uid"]))
                conn.commit()
                for r in rows:
                    s = db.get_song_by_uid(r["uid"])
                    if s:
                        matched_songs.append(s)
            finally:
                conn.close()

    # Fetch real album covers and classify genres for uploaded songs (capped at 25 inline so upload returns quickly)
    if matched_songs:
        upload_now = time.time()
        await loop.run_in_executor(
            None, artwork_svc.enrich_songs_and_albums, [s["uid"] for s in matched_songs[:25]]
        )
        for idx, m in enumerate(matched_songs[:40]):
            await loop.run_in_executor(
                None, _classify_song_uid_in_db, m["uid"], upload_now, "", idx < 20
            )
        # Re-read with updated artwork_url and genres
        matched_songs = [s for s in (db.get_song_by_uid(m["uid"]) for m in matched_songs) if s]

    if playlist_id is not None and matched_songs:
        db.add_songs_to_custom_playlist(playlist_id, [s["uid"] for s in matched_songs])

    await loop.run_in_executor(None, search_index.refresh)
    await hub.broadcast("library_updated", db.get_stats())
    await _enforce_smart_piano_cache_if_needed()

    _pending_upload_state["pending_refresh"] = False
    _pending_upload_state["pending_files"] = []
    _pending_upload_state["pending_playlist_id"] = None

    return {
        "indexed": True,
        "needs_stop": False,
        "message": (
            f"Uploaded and indexed {len(uploaded_filenames)} song(s) on your Disklavier!"
            if uploaded_filenames else "Piano library updated."
        ),
        "songs": matched_songs,
    }


@app.get("/api/upload/folders")
async def get_upload_folders():
    loop = asyncio.get_running_loop()
    try:
        folders = await loop.run_in_executor(None, list_remote_folders, piano.host)
    except Exception:
        folders = []
    pending_media = sum(
        job["status"] == "done" and job.get("needs_index", False)
        and YouTubeIngestManager.local_source(job) is not None
        for job in yt_mgr.jobs.values()
    )
    return {
        "folders": folders,
        "pending_refresh": _pending_upload_state["pending_refresh"],
        "pending_count": len(_pending_upload_state["pending_files"]) + pending_media,
        "piano_playing": piano.state.playback_status == "play",
    }


@app.post("/api/upload/files")
async def upload_song_files(
    files: List[UploadFile] = File(...),
    folder_name: str = Form("Uploaded Songs"),
    playlist_id: Optional[int] = Form(None),
    create_playlist_name: str = Form(""),
    stop_to_index: bool = Form(False),
    mac_only: bool = Form(False),
):
    midi_items = []
    media_items = []
    skipped = []
    for file in files:
        raw_name = Path(file.filename or "").name
        if not raw_name or raw_name.startswith(".") or "__MACOSX" in Path(file.filename or "").parts:
            continue
        suffix = Path(raw_name).suffix.lower()
        if suffix in MIDI_EXTS:
            midi_items.append((raw_name, await file.read()))
        elif suffix == ".zip":
            try:
                midi_items.extend(_extract_midis_from_zip_bytes(await file.read()))
            except zipfile.BadZipFile:
                skipped.append(f"{raw_name} (invalid ZIP)")
        elif suffix in MEDIA_EXTS:
            media_items.append((raw_name, file.file))
        else:
            skipped.append(raw_name)
    return await _import_music(
        midi_items, media_items, skipped, folder_name, playlist_id, create_playlist_name, stop_to_index, mac_only
    )


@app.post("/api/upload/from-path")
async def import_from_local_path(req: PathImportReq):
    midi_items, media_paths, skipped = await asyncio.to_thread(_collect_local_import, req.path)
    return await _import_music(
        midi_items,
        [(path.name, path) for path in media_paths],
        skipped,
        req.folder_name or Path(req.path).stem or "Uploaded Songs",
        req.playlist_id,
        req.create_playlist_name,
        req.stop_to_index,
        req.mac_only,
    )


@app.post("/api/upload/finish-index")
async def finish_pending_index(req: FinishIndexReq):
    files = list(_pending_upload_state["pending_files"])
    pl_id = _pending_upload_state["pending_playlist_id"]
    return await _finalize_network_index(files, playlist_id=pl_id, stop_if_playing=req.stop_if_playing)


# ---------- Serve Built Frontend SPA ----------
if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


@app.get("/manifest.json")
async def pwa_manifest():
    return JSONResponse(
        {
            "name": "Disklavier Studio",
            "short_name": "Disklavier",
            "description": "Spotify-style controller for your Yamaha Disklavier piano",
            "start_url": "/",
            "display": "standalone",
            "background_color": "#0b0d12",
            "theme_color": "#0b0d12",
            "icons": [
                {"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any maskable"}
            ],
        }
    )


@app.get("/icon.svg")
async def pwa_icon():
    svg = FRONTEND_DIST / "icon.svg"
    if svg.exists():
        return FileResponse(svg, media_type="image/svg+xml")
    raise HTTPException(404)


@app.get("/download/mac-zip")
async def download_mac_zip():
    zp = ROOT_DIR / "Disklavier-Studio-Mac.zip"
    if not zp.exists():
        raise HTTPException(404, "Disklavier-Studio-Mac.zip not found")
    return FileResponse(zp, media_type="application/zip", filename="Disklavier-Studio-Mac.zip")


@app.get("/install", response_class=HTMLResponse)
async def install_page():
    return """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Install Disklavier Studio for Mac</title>
  <style>
    body { margin:0; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; background:#121212; color:#f4f4f5; display:flex; align-items:center; justify-content:center; min-height:100vh; padding:24px; box-sizing:border-box; }
    .card { max-width:520px; width:100%; background:#1c1c1e; border:1px solid rgba(255,255,255,0.1); border-radius:20px; padding:28px; box-shadow:0 20px 60px rgba(0,0,0,0.5); }
    h1 { margin:0 0 8px; font-size:24px; }
    p { margin:0 0 20px; color:#a1a1aa; font-size:14px; line-height:1.5; }
    .btn { display:block; text-align:center; background:#10b981; color:#052e16; font-weight:800; font-size:16px; padding:14px 20px; border-radius:999px; text-decoration:none; margin-bottom:22px; }
    .btn:hover { background:#34d399; }
    ol { margin:0; padding-left:20px; color:#d4d4d8; font-size:14px; line-height:1.65; }
    li { margin-bottom:8px; }
    code { background:rgba(255,255,255,0.08); padding:2px 6px; border-radius:6px; font-size:13px; color:#6ee7b7; }
    .sub { margin-top:18px; font-size:12px; color:#71717a; }
    .sub a { color:#34d399; }
  </style>
</head>
<body>
  <div class="card">
    <h1>Disklavier Studio for Mac</h1>
    <p>Download the complete bundle (2.1 MB) with all 15,185 songs, album covers, and playlists pre-loaded.</p>
    <a class="btn" href="/download/mac-zip">Download Disklavier-Studio-Mac.zip</a>
    <ol>
      <li>Double-click <code>Disklavier-Studio-Mac.zip</code> in Downloads to unzip, then move <code>disklavier-app</code> to Applications or Documents.</li>
      <li><strong>Right-click</strong> <code>Start Disklavier Studio.command</code> &rarr; click <strong>Open</strong> &rarr; click <strong>Open</strong> again.</li>
      <li>If Mac asks for Local Network access, click <strong>Allow</strong>. Safari will open automatically in ~15 seconds.</li>
      <li>On your iPhone or iPad, scan the QR code in the <strong>Piano</strong> tab and tap <strong>Share &rarr; Add to Home Screen</strong>.</li>
    </ol>
    <div class="sub">Already running? <a href="/">Open Disklavier Studio &rarr;</a></div>
  </div>
</body>
</html>"""


@app.get("/{full_path:path}")
async def serve_spa(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(404)
    candidate = FRONTEND_DIST / full_path
    if full_path and candidate.is_file():
        return FileResponse(candidate)
    index_file = FRONTEND_DIST / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return JSONResponse({"status": "Backend running. Build frontend in /frontend to serve UI."})
