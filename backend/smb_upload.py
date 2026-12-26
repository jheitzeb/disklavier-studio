"""Pure-Python SMB1 uploader to push MIDI files straight to the Disklavier FromToPC share."""

from __future__ import annotations

import io
import os
import re
import struct
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional

from smb.SMBConnection import SMBConnection

SHARE_NAME = "FromToPC"
MAX_SONGS_PER_FOLDER = int(os.environ.get("DISKLAVIER_MAX_PER_FOLDER", "250"))


def compute_midi_duration_ms(data: bytes) -> int:
    """Pure-Python SMF Type 0/1 duration parser in milliseconds (no external deps)."""
    try:
        if len(data) < 14 or data[:4] != b"MThd":
            return 0
        hdr_len = struct.unpack(">I", data[4:8])[0]
        _, n_tracks, division = struct.unpack(">HHH", data[8:14])
        if division & 0x8000 or division == 0:
            return 0
        pos = 8 + hdr_len
        tempo_changes: List[tuple[int, int]] = [(0, 500_000)]  # (tick, us_per_quarter)
        max_tick = 0

        for _ in range(n_tracks):
            if pos + 8 > len(data) or data[pos : pos + 4] != b"MTrk":
                break
            trk_len = struct.unpack(">I", data[pos + 4 : pos + 8])[0]
            trk_end = min(len(data), pos + 8 + trk_len)
            p = pos + 8
            tick = 0
            running = 0
            while p < trk_end:
                # Variable-length delta time
                delta = 0
                while p < trk_end:
                    b = data[p]
                    p += 1
                    delta = (delta << 7) | (b & 0x7F)
                    if not (b & 0x80):
                        break
                tick += delta
                if p >= trk_end:
                    break
                status = data[p]
                if status & 0x80:
                    p += 1
                    if status < 0xF0:
                        running = status
                else:
                    status = running
                if status == 0xFF:
                    if p >= trk_end:
                        break
                    meta_type = data[p]
                    p += 1
                    mlen = 0
                    while p < trk_end:
                        b = data[p]
                        p += 1
                        mlen = (mlen << 7) | (b & 0x7F)
                        if not (b & 0x80):
                            break
                    if meta_type == 0x51 and mlen == 3 and p + 3 <= trk_end:
                        us = (data[p] << 16) | (data[p + 1] << 8) | data[p + 2]
                        if us > 0:
                            tempo_changes.append((tick, us))
                    p += mlen
                elif status in (0xF0, 0xF7):
                    slen = 0
                    while p < trk_end:
                        b = data[p]
                        p += 1
                        slen = (slen << 7) | (b & 0x7F)
                        if not (b & 0x80):
                            break
                    p += slen
                else:
                    hi = status & 0xF0
                    if hi in (0xC0, 0xD0):
                        p += 1
                    elif hi in (0x80, 0x90, 0xA0, 0xB0, 0xE0):
                        p += 2
                    else:
                        break
            if tick > max_tick:
                max_tick = tick
            pos = trk_end

        if max_tick <= 0:
            return 0
        tempo_changes.sort(key=lambda x: x[0])
        total_us = 0.0
        cur_tick = 0
        cur_tempo = 500_000
        for t, us in tempo_changes:
            if t > cur_tick:
                total_us += ((t - cur_tick) / division) * cur_tempo
                cur_tick = t
            cur_tempo = us
        if max_tick > cur_tick:
            total_us += ((max_tick - cur_tick) / division) * cur_tempo
        return max(0, int(round(total_us / 1000.0)))
    except Exception:
        return 0


def _open_smb(host: str, timeout: float = 8.0) -> SMBConnection:
    conn = SMBConnection("", "", "disklavier-web", "DKV", use_ntlm_v2=False)
    ok = conn.connect(host, 139, timeout=timeout)
    if not ok:
        raise ConnectionError(f"Could not connect to Disklavier SMB share at {host}:139")
    return conn


def sanitize_midi_filename(name: str) -> str:
    """Keep clean ASCII filename ending in .MID for Disklavier Mark IV compatibility."""
    base = Path(name).name
    stem = re.sub(r"\.(mid|midi)$", "", base, flags=re.IGNORECASE)
    stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode("ascii")
    stem = re.sub(r'[\\/:*?"<>|]+', " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .")
    if not stem:
        stem = "Uploaded Song"
    return f"{stem[:90]}.MID"


def sanitize_folder_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", (name or "")).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r'[\\/:*?"<>|]+', " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:64] or "Uploaded Songs"


def list_remote_folders(host: str) -> List[Dict[str, object]]:
    conn = _open_smb(host)
    try:
        out: List[Dict[str, object]] = []
        for entry in conn.listPath(SHARE_NAME, "/"):
            if entry.isDirectory and not entry.filename.startswith("."):
                out.append({"name": entry.filename})
        out.sort(key=lambda x: str(x["name"]).lower())
        return out
    finally:
        conn.close()


def ensure_remote_dir(conn: SMBConnection, folder_name: str) -> str:
    clean = sanitize_folder_name(folder_name)
    existing = {f.filename for f in conn.listPath(SHARE_NAME, "/") if f.isDirectory}
    if clean not in existing:
        conn.createDirectory(SHARE_NAME, f"/{clean}")
    return f"/{clean}"


def _count_midis_in_dir(conn: SMBConnection, remote_dir: str) -> int:
    try:
        return sum(
            1
            for e in conn.listPath(SHARE_NAME, remote_dir)
            if not e.isDirectory and not e.filename.startswith(".")
        )
    except Exception:
        return 0


def resolve_rollover_folder(
    conn: SMBConnection,
    base_folder: str,
    max_per_folder: int = MAX_SONGS_PER_FOLDER,
    incoming_filename: str = "",
) -> str:
    """Automatic folder rollover so no single FromToPC folder exceeds Mark IV's sweet spot (default 250 songs).
    If a file with the same name already exists in one of the shards, overwrite in place instead of duplicating."""
    clean_base = sanitize_folder_name(base_folder)
    existing_dirs = {f.filename for f in conn.listPath(SHARE_NAME, "/") if f.isDirectory and not f.filename.startswith(".")}
    target_low = incoming_filename.strip().lower()

    # Check if filename already lives in an existing shard so updates overwrite cleanly
    if target_low:
        for idx in range(1, 50):
            cand = clean_base if idx == 1 else f"{clean_base} {idx}"
            if cand not in existing_dirs:
                break
            try:
                for e in conn.listPath(SHARE_NAME, f"/{cand}"):
                    if not e.isDirectory and e.filename.lower() == target_low:
                        return f"/{cand}"
            except Exception:
                pass

    # Otherwise pick the first shard with fewer than max_per_folder files
    for idx in range(1, 50):
        cand = clean_base if idx == 1 else f"{clean_base} {idx}"
        if cand not in existing_dirs:
            conn.createDirectory(SHARE_NAME, f"/{cand}")
            return f"/{cand}"
        if _count_midis_in_dir(conn, f"/{cand}") < max_per_folder:
            return f"/{cand}"
    return ensure_remote_dir(conn, clean_base)


def upload_midi_file(host: str, local_path: Path, remote_folder: str = "YouTube Additions", remote_name: str = "") -> str:
    fname = sanitize_midi_filename(remote_name or local_path.name)
    data = local_path.read_bytes()
    return upload_midi_bytes(host, fname, data, remote_folder=remote_folder)


def upload_midi_bytes(host: str, filename: str, data: bytes, remote_folder: str = "Uploaded Songs") -> str:
    fname = sanitize_midi_filename(filename)
    conn = _open_smb(host)
    try:
        rdir = resolve_rollover_folder(conn, remote_folder, incoming_filename=fname)
        conn.storeFile(SHARE_NAME, f"{rdir}/{fname}", io.BytesIO(data))
        return fname
    finally:
        conn.close()


def upload_midi_batch(host: str, items: List[tuple[str, bytes]], remote_folder: str = "Uploaded Songs") -> List[str]:
    """Upload multiple (filename, bytes) tuples over a single SMB connection with automatic folder rollover."""
    conn = _open_smb(host)
    uploaded: List[str] = []
    try:
        rdir = resolve_rollover_folder(conn, remote_folder)
        cur_count = _count_midis_in_dir(conn, rdir)
        for raw_name, data in items:
            if cur_count >= MAX_SONGS_PER_FOLDER:
                rdir = resolve_rollover_folder(conn, remote_folder)
                cur_count = _count_midis_in_dir(conn, rdir)
            fname = sanitize_midi_filename(raw_name)
            conn.storeFile(SHARE_NAME, f"{rdir}/{fname}", io.BytesIO(data))
            uploaded.append(fname)
            cur_count += 1
        return uploaded
    finally:
        conn.close()


def download_remote_midi_bytes(host: str, filename: str, folder_hint: str = "") -> Optional[bytes]:
    """Download a MIDI file's bytes from the Disklavier FromToPC SMB share (used before smart cache eviction)."""
    target_low = (filename or "").strip().lower()
    if not target_low or not host:
        return None
    conn = _open_smb(host)
    try:
        dirs_to_check: List[str] = []
        hint = (folder_hint or "").strip().strip("/")
        if hint:
            dirs_to_check.append(f"/{hint}")
        dirs_to_check.append("/")
        try:
            for entry in conn.listPath(SHARE_NAME, "/"):
                if entry.isDirectory and not entry.filename.startswith("."):
                    dpath = f"/{entry.filename}"
                    if dpath not in dirs_to_check:
                        dirs_to_check.append(dpath)
        except Exception:
            pass

        for dpath in dirs_to_check:
            try:
                entries = conn.listPath(SHARE_NAME, dpath)
            except Exception:
                continue
            for e in entries:
                if e.isDirectory or e.filename.startswith("."):
                    continue
                if e.filename.lower() == target_low:
                    full_path = f"/{e.filename}" if dpath == "/" else f"{dpath}/{e.filename}"
                    buf = io.BytesIO()
                    conn.retrieveFile(SHARE_NAME, full_path, buf)
                    return buf.getvalue()
        return None
    finally:
        conn.close()


def delete_remote_midi_file(host: str, filename: str, folder_hint: str = "") -> str:
    """Locate and permanently delete a MIDI file from the Disklavier FromToPC SMB share.
    Returns the deleted remote path (e.g. '/YouTube Additions/Song.MID') or '' if not found."""
    target_low = (filename or "").strip().lower()
    if not target_low or not host:
        return ""
    conn = _open_smb(host)
    try:
        # 1. Check folder hint first (most common case: album_title matches folder name)
        dirs_to_check: List[str] = []
        hint = (folder_hint or "").strip().strip("/")
        if hint:
            dirs_to_check.append(f"/{hint}")
        dirs_to_check.append("/")
        try:
            for entry in conn.listPath(SHARE_NAME, "/"):
                if entry.isDirectory and not entry.filename.startswith("."):
                    dpath = f"/{entry.filename}"
                    if dpath not in dirs_to_check:
                        dirs_to_check.append(dpath)
        except Exception:
            pass

        for dpath in dirs_to_check:
            try:
                entries = conn.listPath(SHARE_NAME, dpath)
            except Exception:
                continue
            for e in entries:
                if e.isDirectory or e.filename.startswith("."):
                    continue
                if e.filename.lower() == target_low:
                    full_path = f"/{e.filename}" if dpath == "/" else f"{dpath}/{e.filename}"
                    conn.deleteFiles(SHARE_NAME, full_path)
                    return full_path
        return ""
    finally:
        conn.close()


def sync_local_midi_folder_to_piano(
    host: str,
    local_dir: Path,
    remote_folder: str = "Piano collection-ym4",
    pattern: str = "*-ym4.MID",
) -> Dict[str, int]:
    conn = _open_smb(host)
    uploaded = 0
    skipped = 0
    try:
        rdir = ensure_remote_dir(conn, remote_folder)
        remote_existing: Dict[str, int] = {
            f.filename: f.file_size
            for f in conn.listPath(SHARE_NAME, rdir)
            if not f.isDirectory and not f.filename.startswith(".")
        }
        for p in sorted(local_dir.glob(pattern)):
            if not p.is_file():
                continue
            size = p.stat().st_size
            if remote_existing.get(p.name) == size:
                skipped += 1
                continue
            with open(p, "rb") as fh:
                conn.storeFile(SHARE_NAME, f"{rdir}/{p.name}", fh)
            uploaded += 1
        return {"uploaded": uploaded, "skipped": skipped, "total": uploaded + skipped}
    finally:
        conn.close()
