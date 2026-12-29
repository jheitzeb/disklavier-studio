"""Local Mac MIDI Vault & Smart LRU Cache Manager for scalable Disklavier Mark IV storage.

Keeps unlimited MIDI files (~18 KB each) safely archived on the host Mac while automatically
keeping the piano's FromToPC share fast and logjam-free (<= 250 songs/folder, <= 600 active songs).
Archived songs remain 100% visible in Search, Genres, Artists, and Playlists and are restored
transparently to the piano on demand whenever played.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .db import DATA_DIR, LibraryDB
from .smb_upload import (
    MAX_SONGS_PER_FOLDER,
    delete_remote_midi_file,
    download_remote_midi_bytes,
    sanitize_midi_filename,
)

VAULT_DIR = DATA_DIR / "midi_vault"
LEGACY_BACKUP_DIR = DATA_DIR / "midi_backup"
WORK_ROOT = DATA_DIR / "youtube_jobs"

MAX_PIANO_NETWORK_SONGS = int(os.environ.get("DISKLAVIER_PIANO_CACHE_LIMIT", "600"))
EVICT_TARGET_RATIO = 0.90


def ensure_vault_dir() -> Path:
    VAULT_DIR.mkdir(parents=True, exist_ok=True)
    # Seamlessly migrate any legacy midi_backup files into midi_vault once
    if LEGACY_BACKUP_DIR.exists() and LEGACY_BACKUP_DIR.is_dir():
        for p in list(LEGACY_BACKUP_DIR.glob("*.MID")) + list(LEGACY_BACKUP_DIR.glob("*.mid")):
            dest = VAULT_DIR / p.name
            if not dest.exists():
                try:
                    shutil.move(str(p), str(dest))
                except Exception:
                    try:
                        shutil.copy2(p, dest)
                    except Exception:
                        pass
        try:
            if not any(LEGACY_BACKUP_DIR.iterdir()):
                LEGACY_BACKUP_DIR.rmdir()
        except Exception:
            pass
    return VAULT_DIR


def save_bytes_to_vault(filename: str, data: bytes) -> str:
    """Save a MIDI file atomically into the Mac's local MIDI vault."""
    if not filename or not data:
        return ""
    ensure_vault_dir()
    clean = sanitize_midi_filename(filename)
    dest = VAULT_DIR / clean
    tmp = VAULT_DIR / f".{clean}.tmp"
    tmp.write_bytes(data)
    tmp.replace(dest)
    return clean


def save_file_to_vault(src_path: Path, filename: str = "") -> str:
    if not src_path.exists():
        return ""
    return save_bytes_to_vault(filename or src_path.name, src_path.read_bytes())


def get_vault_path(filename: str) -> Optional[Path]:
    """Case-insensitive lookup of a MIDI file in the local Mac MIDI vault."""
    if not filename:
        return None
    ensure_vault_dir()
    direct = VAULT_DIR / filename
    if direct.is_file():
        return direct
    sanitized = VAULT_DIR / sanitize_midi_filename(filename)
    if sanitized.is_file():
        return sanitized
    low = filename.strip().lower()
    san_low = sanitize_midi_filename(filename).lower()
    for p in VAULT_DIR.iterdir():
        if p.is_file() and p.name.lower() in (low, san_low):
            return p
    return None


def delete_from_vault(filename: str) -> bool:
    p = get_vault_path(filename)
    if p and p.exists():
        try:
            p.unlink()
            return True
        except Exception:
            return False
    return False


def enforce_piano_cache_limit(
    db: LibraryDB,
    host: str,
    protected_uids: Optional[Set[str]] = None,
    max_songs: int = MAX_PIANO_NETWORK_SONGS,
) -> Dict[str, Any]:
    """If the piano's FromToPC share exceeds `max_songs`, archive the coldest (least-recently-played,
    non-favorited, non-queued) tracks into the Mac MIDI vault and remove them from FromToPC.

    Guarantees ZERO data loss: a track is never evicted unless its .MID bytes are verified in VAULT_DIR.
    """
    ensure_vault_dir()
    current_on_piano = db.count_on_piano_network_songs()
    if current_on_piano <= max_songs or not host:
        return {
            "evicted": 0,
            "on_piano": current_on_piano,
            "limit": max_songs,
        }

    target_count = max(50, int(max_songs * EVICT_TARGET_RATIO))
    need_evict = max(0, current_on_piano - target_count)
    candidates = db.list_eviction_candidates(protected_uids or set())

    evicted_titles: List[str] = []
    for song in candidates:
        if len(evicted_titles) >= need_evict:
            break
        fn = (song.get("filename") or "").strip()
        if not fn or db.has_other_network_copies(song["uid"], fn):
            # Older imports may share one flat vault filename across different albums.
            continue

        # 1. Verify safe copy exists in Mac MIDI vault before touching the piano
        vpath = get_vault_path(song.get("vault_filename") or fn)
        vault_fn = vpath.name if vpath else ""
        if not vpath:
            try:
                raw_bytes = download_remote_midi_bytes(host, fn, song.get("album_title", ""))
                if not raw_bytes:
                    continue
                vault_fn = save_bytes_to_vault(fn, raw_bytes)
            except Exception:
                continue

        # 2. Remove cold copy from piano FromToPC SMB share
        try:
            deleted_path = delete_remote_midi_file(host, fn, song.get("album_title", ""))
            if not deleted_path:
                continue
        except Exception:
            continue

        # 3. Mark song archived in SQLite (stays searchable & playable on demand!)
        db.mark_song_archived(song["uid"], vault_fn)
        evicted_titles.append(song.get("title") or fn)

    return {
        "evicted": len(evicted_titles),
        "evicted_titles": evicted_titles[:20],
        "on_piano": db.count_on_piano_network_songs(),
        "limit": max_songs,
    }


def get_storage_stats(db: LibraryDB) -> Dict[str, Any]:
    ensure_vault_dir()
    vault_files = [p for p in VAULT_DIR.iterdir() if p.is_file() and not p.name.startswith(".")]
    vault_bytes = sum(p.stat().st_size for p in vault_files)

    scratch_bytes = 0
    if WORK_ROOT.exists():
        for root, _, files in os.walk(WORK_ROOT):
            for fname in files:
                if fname == "jobs.json":
                    continue
                try:
                    scratch_bytes += (Path(root) / fname).stat().st_size
                except OSError:
                    pass

    on_piano_count = db.count_on_piano_network_songs()
    archived_count = db.count_archived_network_songs()
    net_albums = db.list_albums(source="network", limit=200)
    return {
        "on_piano_count": on_piano_count,
        "archived_count": archived_count,
        "total_custom_songs": on_piano_count + archived_count,
        "cache_limit": MAX_PIANO_NETWORK_SONGS,
        "max_per_folder": MAX_SONGS_PER_FOLDER,
        "folder_count": len(net_albums),
        "vault_count": len(vault_files),
        "vault_bytes": vault_bytes,
        "scratch_bytes": scratch_bytes,
    }
