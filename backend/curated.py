"""Optional curated catalog loader and automatic starter playlist builder."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .db import LibraryDB
from .metadata import classify_genres, normalize_search_text
from .smb_upload import sync_local_midi_folder_to_piano
from .youtube_ingest import CURATED_DIR, CURATED_JSON


def load_curated_catalog() -> List[Dict[str, Any]]:
    if not CURATED_JSON.exists():
        return []
    try:
        data = json.loads(CURATED_JSON.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else data.get("songs", [])
    except Exception:
        return []


def build_curated_lookup() -> Dict[str, Dict[str, Any]]:
    """Map normalized MIDI filename (and stem) -> curated catalog entry."""
    lookup: Dict[str, Dict[str, Any]] = {}
    for entry in load_curated_catalog():
        midi_rel = entry.get("midi", "")
        fname = os.path.basename(midi_rel).lower()
        if fname:
            lookup[fname] = entry
            stem = re.sub(r"(\.mid|-ym4\.mid)$", "", fname, flags=re.IGNORECASE)
            lookup[stem] = entry
        title_key = normalize_search_text(entry.get("title", ""))
        if title_key and title_key not in lookup:
            lookup[f"title:{title_key}"] = entry
    return lookup


def enrich_network_songs_from_curated(db: LibraryDB) -> int:
    """Apply optional external catalog metadata (all.json) to synced network songs when configured."""
    lookup = build_curated_lookup()
    if not lookup:
        return 0
    updated = 0
    with db._lock:
        conn = db._connect()
        try:
            rows = conn.execute("SELECT * FROM songs WHERE source = 'network'").fetchall()
            for r in rows:
                fname = (r["filename"] or "").lower()
                stem = re.sub(r"(\.mid|-ym4\.mid)$", "", fname, flags=re.IGNORECASE)
                entry = lookup.get(fname) or lookup.get(stem)
                if not entry:
                    tkey = f"title:{normalize_search_text(r['title'])}"
                    entry = lookup.get(tkey)
                if not entry:
                    continue
                artist = (entry.get("artist") or r["artist"] or "").strip()
                composer = (entry.get("composer") or "").strip()
                title = (entry.get("title") or r["title"] or "").strip()
                notes = (entry.get("notes") or entry.get("source") or "").strip()
                duration_ms = int(float(entry.get("seconds") or 0) * 1000) or r["duration_ms"]

                # Classify genre with artist + composer + source hints
                source_hint = f"{entry.get('source', '')} {composer}"
                genres = classify_genres("", title, artist, source_hint, "network", False)
                # Explicit genre refinements for known piano soloists and songwriters
                if artist == "Vince Guaraldi":
                    genres = ["holiday", "jazz"]
                elif artist in ("Keith Jarrett", "Ahmad Jamal", "Chucho Valdes"):
                    genres = ["jazz"]
                elif artist in ("Ludovico Einaudi", "RIOPY", "Alexandra Streliski", "Ryuichi Sakamoto", "Luke Faulkner", "Ian Wong", "Yann Tiersen"):
                    genres = ["new_age", "classical"]
                elif artist == "Vikingur Olafsson":
                    genres = ["classical", "new_age"]
                elif artist in ("Ben Folds", "Bon Iver", "Chris Martin", "Elton John", "Phil Collins", "Goose feat Bruce Hornsby"):
                    genres = ["pop", "rock_oldies"]
                elif artist in ("Billy Joel", "Simon and Garfunkel", "Nicky Hopkins", "Larry Knechtel", "Randy Newman"):
                    genres = ["rock_oldies", "pop"]

                search_blob = normalize_search_text(
                    f"{title} {artist} {composer} {r['album_title']} {' '.join(genres)} {entry.get('source', '')} {fname} network"
                )
                conn.execute(
                    """
                    UPDATE songs
                    SET title = ?, artist = ?, comment = ?, primary_genre = ?, genres_json = ?,
                        duration_ms = ?, search_blob = ?
                    WHERE uid = ?
                    """,
                    (title, artist, notes[:240], genres[0], json.dumps(genres), duration_ms, search_blob, r["uid"]),
                )
                updated += 1
            conn.commit()
        finally:
            conn.close()
    return updated


def upload_curated_to_piano(host: str) -> Dict[str, Any]:
    midi_dir = CURATED_DIR / "MIDI"
    if not midi_dir.exists():
        return {"uploaded": 0, "skipped": 0, "total": 0, "error": "Local curated MIDI directory not found"}
    return sync_local_midi_folder_to_piano(
        host=host,
        local_dir=midi_dir,
        remote_folder="Curated Piano Collection",
        pattern="*-ym4.MID",
    )


def seed_starter_playlists(db: LibraryDB) -> List[Dict[str, Any]]:
    """Create starter playlists from the synced piano library (idempotent)."""
    existing_names = {p["name"].lower(): p for p in db.list_custom_playlists()}
    created: List[Dict[str, Any]] = []

    with db._lock:
        conn = db._connect()
        try:
            curated_alb = conn.execute(
                "SELECT album_id FROM albums WHERE source = 'network' AND LOWER(title) LIKE '%piano collection%' LIMIT 1"
            ).fetchone()
            curated_aid = curated_alb["album_id"] if curated_alb else None

            def get_curated_songs(where_sql: str = "1=1", params: tuple = ()) -> List[str]:
                if curated_aid is not None:
                    rows = conn.execute(
                        f"SELECT uid FROM songs WHERE source = 'network' AND album_id = ? AND ({where_sql}) ORDER BY display_order ASC",
                        (curated_aid, *params),
                    ).fetchall()
                    if rows:
                        return [r["uid"] for r in rows]
                rows = conn.execute(
                    f"SELECT uid FROM songs WHERE source = 'network' AND ({where_sql}) ORDER BY display_order ASC",
                    params,
                ).fetchall()
                return [r["uid"] for r in rows]

            def get_library_songs(where_sql: str, params: tuple = (), limit: int = 40) -> List[str]:
                rows = conn.execute(
                    f"""
                    SELECT uid FROM songs
                    WHERE source != 'playlist' AND ({where_sql})
                    GROUP BY LOWER(title)
                    ORDER BY play_count DESC, LOWER(title) ASC
                    LIMIT ?
                    """,
                    (*params, limit),
                ).fetchall()
                return [r["uid"] for r in rows]

            specs = [
                (
                    "Classical Masterpieces",
                    "Beloved classical piano works from your Disklavier library",
                    "#4338ca",
                    get_library_songs("primary_genre = 'classical'", (), limit=35),
                ),
                (
                    "Jazz & Late Night Lounge",
                    "Jazz standards, solo improvisations, and late-night piano",
                    "#0f766e",
                    list(
                        dict.fromkeys(
                            get_curated_songs("artist IN ('Keith Jarrett','Ahmad Jamal','Chucho Valdes','Vince Guaraldi')")
                            + get_library_songs("primary_genre = 'jazz'", (), limit=35)
                        )
                    ),
                ),
                (
                    "Sing-Along Pop & Rock",
                    "Pop and classic rock favorites arranged for acoustic piano",
                    "#db2777",
                    list(
                        dict.fromkeys(
                            get_curated_songs(
                                "artist IN ('Ben Folds','Billy Joel','Elton John','Chris Martin','Bon Iver','Phil Collins','Simon and Garfunkel','Randy Newman')"
                            )
                            + get_library_songs("primary_genre IN ('pop', 'rock_oldies')", (), limit=35)
                        )
                    ),
                ),
                (
                    "Christmas & Holiday Favorites",
                    "Festive holiday piano classics from your library",
                    "#dc2626",
                    list(
                        dict.fromkeys(
                            get_curated_songs("LOWER(artist) LIKE '%guaraldi%'")
                            + get_library_songs("primary_genre = 'holiday'", (), limit=35)
                        )
                    ),
                ),
                (
                    "Uploaded & YouTube Songs",
                    "Custom MIDI files and YouTube transcriptions added over Wi-Fi",
                    "#10b981",
                    get_curated_songs(),
                ),
                (
                    "Family & Personal Recordings",
                    "Your own performances and family recordings saved on the piano",
                    "#be123c",
                    get_library_songs("primary_genre = 'family'", (), limit=50),
                ),
            ]
        finally:
            conn.close()

    for name, desc, color, uids in specs:
        if not uids:
            continue
        if name.lower() in existing_names:
            continue
        pl = db.create_custom_playlist(name, desc, color)
        pl = db.add_songs_to_custom_playlist(pl["id"], uids)
        created.append(pl)
    return created
