"""SQLite persistence layer for Disklavier library cache, custom playlists, favorites, and history."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from collections import defaultdict
from typing import Any, Dict, List, Optional

from .metadata import normalize_search_text

DATA_DIR = Path(os.environ.get("DISKLAVIER_DATA_DIR", str(Path(__file__).resolve().parent.parent / "data")))
DB_PATH = DATA_DIR / "disklavier.db"


class LibraryDB:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS albums (
                        uid TEXT PRIMARY KEY,
                        source TEXT NOT NULL,
                        album_id INTEGER NOT NULL,
                        display_order INTEGER NOT NULL DEFAULT 0,
                        raw_title TEXT NOT NULL DEFAULT '',
                        title TEXT NOT NULL DEFAULT '',
                        subtitle TEXT NOT NULL DEFAULT '',
                        comment TEXT NOT NULL DEFAULT '',
                        song_count INTEGER NOT NULL DEFAULT 0,
                        primary_artist TEXT NOT NULL DEFAULT '',
                        primary_genre TEXT NOT NULL DEFAULT 'piano_solo',
                        play_count INTEGER NOT NULL DEFAULT 0,
                        last_played TEXT NOT NULL DEFAULT '',
                        synced_at REAL NOT NULL DEFAULT 0,
                        songs_synced INTEGER NOT NULL DEFAULT 0
                    );
                    CREATE INDEX IF NOT EXISTS idx_albums_source ON albums(source, display_order);

                    CREATE TABLE IF NOT EXISTS songs (
                        uid TEXT PRIMARY KEY,
                        source TEXT NOT NULL,
                        song_id INTEGER NOT NULL,
                        album_id INTEGER NOT NULL,
                        album_uid TEXT NOT NULL,
                        display_order INTEGER NOT NULL DEFAULT 0,
                        raw_title TEXT NOT NULL DEFAULT '',
                        title TEXT NOT NULL DEFAULT '',
                        artist TEXT NOT NULL DEFAULT '',
                        album_title TEXT NOT NULL DEFAULT '',
                        primary_genre TEXT NOT NULL DEFAULT 'piano_solo',
                        genres_json TEXT NOT NULL DEFAULT '["piano_solo"]',
                        filename TEXT NOT NULL DEFAULT '',
                        comment TEXT NOT NULL DEFAULT '',
                        duration_ms INTEGER NOT NULL DEFAULT 0,
                        play_count INTEGER NOT NULL DEFAULT 0,
                        last_played TEXT NOT NULL DEFAULT '',
                        rating INTEGER NOT NULL DEFAULT 0,
                        song_type TEXT NOT NULL DEFAULT '',
                        your_record INTEGER NOT NULL DEFAULT 0,
                        added_at REAL NOT NULL DEFAULT 0,
                        on_piano INTEGER NOT NULL DEFAULT 1,
                        vault_filename TEXT NOT NULL DEFAULT '',
                        search_blob TEXT NOT NULL DEFAULT ''
                    );
                    CREATE INDEX IF NOT EXISTS idx_songs_album ON songs(source, album_id, display_order);
                    CREATE INDEX IF NOT EXISTS idx_songs_genre ON songs(primary_genre);
                    CREATE INDEX IF NOT EXISTS idx_songs_artist ON songs(artist);
                    CREATE INDEX IF NOT EXISTS idx_songs_lookup ON songs(source, album_id, song_id);

                    CREATE TABLE IF NOT EXISTS custom_playlists (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL,
                        description TEXT NOT NULL DEFAULT '',
                        color TEXT NOT NULL DEFAULT '#10b981',
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS custom_playlist_tracks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        playlist_id INTEGER NOT NULL REFERENCES custom_playlists(id) ON DELETE CASCADE,
                        song_uid TEXT NOT NULL,
                        position INTEGER NOT NULL,
                        added_at REAL NOT NULL,
                        song_filename TEXT NOT NULL DEFAULT '',
                        song_source TEXT NOT NULL DEFAULT ''
                    );
                    CREATE INDEX IF NOT EXISTS idx_cpl_tracks ON custom_playlist_tracks(playlist_id, position);

                    CREATE TABLE IF NOT EXISTS favorites (
                        song_uid TEXT PRIMARY KEY,
                        created_at REAL NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS play_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        song_uid TEXT NOT NULL,
                        played_at REAL NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_play_history_time ON play_history(played_at DESC);

                    CREATE TABLE IF NOT EXISTS settings (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS hidden_songs (
                        song_uid TEXT PRIMARY KEY,
                        hidden_at REAL NOT NULL
                    );
                    """
                )
                # Lightweight schema migrations for existing DBs
                song_cols_init = {r["name"] for r in conn.execute("PRAGMA table_info(songs)")}
                if "added_at" not in song_cols_init:
                    conn.execute("ALTER TABLE songs ADD COLUMN added_at REAL NOT NULL DEFAULT 0")
                if "on_piano" not in song_cols_init:
                    conn.execute("ALTER TABLE songs ADD COLUMN on_piano INTEGER NOT NULL DEFAULT 1")
                if "vault_filename" not in song_cols_init:
                    conn.execute("ALTER TABLE songs ADD COLUMN vault_filename TEXT NOT NULL DEFAULT ''")
                cpl_cols = {r["name"] for r in conn.execute("PRAGMA table_info(custom_playlist_tracks)")}
                if "song_filename" not in cpl_cols:
                    conn.execute("ALTER TABLE custom_playlist_tracks ADD COLUMN song_filename TEXT NOT NULL DEFAULT ''")
                if "song_source" not in cpl_cols:
                    conn.execute("ALTER TABLE custom_playlist_tracks ADD COLUMN song_source TEXT NOT NULL DEFAULT ''")
                # Backfill stable filename/source identifiers so playlists survive Disklavier network DB renumbering
                conn.execute(
                    """
                    UPDATE custom_playlist_tracks
                    SET song_filename = COALESCE((SELECT s.filename FROM songs s WHERE s.uid = custom_playlist_tracks.song_uid), ''),
                        song_source = COALESCE((SELECT s.source FROM songs s WHERE s.uid = custom_playlist_tracks.song_uid), '')
                    WHERE song_filename = ''
                      AND EXISTS (SELECT 1 FROM songs s WHERE s.uid = custom_playlist_tracks.song_uid AND s.filename != '')
                    """
                )
                conn.commit()
            finally:
                conn.close()

    # ---------- Settings ----------
    def get_setting(self, key: str, default: str = "") -> str:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
                return row["value"] if row else default
            finally:
                conn.close()

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, value),
                )
                conn.commit()
            finally:
                conn.close()

    # ---------- Albums & Songs Upsert ----------
    def upsert_albums(
        self, source: str, albums: List[Dict[str, Any]], allow_delete: bool = True, allow_empty: bool = False
    ) -> None:
        if not albums and not allow_empty:
            # Never wipe cached albums if the piano returned an empty list (e.g. mid remake_db)
            return
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                # Preserve songs_synced flag if album already exists
                existing = {
                    r["uid"]: (r["songs_synced"], r["primary_artist"], r["primary_genre"])
                    for r in conn.execute("SELECT uid, songs_synced, primary_artist, primary_genre FROM albums WHERE source = ?", (source,))
                }
                seen_uids = set()
                for a in albums:
                    uid = f"{source}:{a['album_id']}"
                    seen_uids.add(uid)
                    prev_synced, prev_artist, prev_genre = existing.get(uid, (0, "", ""))
                    conn.execute(
                        """
                        INSERT INTO albums (
                            uid, source, album_id, display_order, raw_title, title, subtitle, comment,
                            song_count, primary_artist, primary_genre, play_count, last_played, synced_at, songs_synced
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(uid) DO UPDATE SET
                            display_order=excluded.display_order,
                            raw_title=excluded.raw_title,
                            title=excluded.title,
                            subtitle=excluded.subtitle,
                            comment=excluded.comment,
                            song_count=excluded.song_count,
                            primary_artist=CASE WHEN excluded.primary_artist != '' THEN excluded.primary_artist ELSE albums.primary_artist END,
                            primary_genre=CASE WHEN albums.songs_synced = 1 AND albums.primary_genre != 'piano_solo' THEN albums.primary_genre ELSE excluded.primary_genre END,
                            play_count=excluded.play_count,
                            last_played=excluded.last_played,
                            synced_at=excluded.synced_at
                        """,
                        (
                            uid,
                            source,
                            a["album_id"],
                            a["display_order"],
                            a["raw_title"],
                            a["title"],
                            a.get("subtitle", ""),
                            a.get("comment", ""),
                            a.get("song_count", 0),
                            a.get("primary_artist", "") or prev_artist,
                            a.get("primary_genre", "piano_solo") or prev_genre or "piano_solo",
                            a.get("play_count", 0),
                            a.get("last_played", ""),
                            now,
                            prev_synced,
                        ),
                    )
                # Remove deleted albums for this source only when explicitly allowed
                if allow_delete:
                    existing_uids = set(existing.keys())
                    to_delete = existing_uids - seen_uids
                    for del_uid in to_delete:
                        conn.execute("DELETE FROM songs WHERE album_uid = ? AND on_piano = 1", (del_uid,))
                        conn.execute(
                            "DELETE FROM albums WHERE uid = ? AND NOT EXISTS (SELECT 1 FROM songs WHERE album_uid = ?)",
                            (del_uid, del_uid),
                        )
                        conn.execute("UPDATE albums SET song_count = 0 WHERE uid = ?", (del_uid,))
                conn.commit()
            finally:
                conn.close()

    def _relink_custom_playlist_tracks_conn(
        self, conn: sqlite3.Connection, source: str, uid_migrations: Optional[Dict[str, str]] = None
    ) -> None:
        """Keep custom playlists, favorites, and play history pointing at the right song_uid even when Mark IV renumbers network songs."""
        # 1. Re-link custom_playlist_tracks atomically by row id (avoids chain-collision when 90:1->91:2 and 91:2->92:3)
        filename_uids = defaultdict(list)
        filenames_by_uid = {}
        for row in conn.execute("SELECT uid, filename FROM songs WHERE source = ?", (source,)):
            filename = row["filename"].lower()
            filenames_by_uid[row["uid"]] = filename
            if filename:
                filename_uids[filename].append(row["uid"])

        track_rows = conn.execute(
            "SELECT id, song_uid, song_filename, song_source FROM custom_playlist_tracks"
        ).fetchall()
        track_updates: List[tuple[str, int]] = []
        for tr in track_rows:
            old_uid = tr["song_uid"]
            filename = tr["song_filename"].lower()
            target_uid = (uid_migrations or {}).get(old_uid)
            if not target_uid and tr["song_source"] == source and filename and filenames_by_uid.get(old_uid) != filename:
                matches = filename_uids.get(filename, [])
                if len(matches) == 1:
                    target_uid = matches[0]
            if target_uid and target_uid != old_uid:
                track_updates.append((target_uid, tr["id"]))
        if track_updates:
            conn.executemany(
                "UPDATE custom_playlist_tracks SET song_uid = ? WHERE id = ?",
                track_updates,
            )

        # 2. Migrate favorites & play_history atomically (snapshot before writing so chains never collide)
        if uid_migrations:
            fav_rows = conn.execute("SELECT song_uid, created_at FROM favorites").fetchall()
            fav_to_delete: List[tuple[str]] = []
            fav_to_insert: List[tuple[str, float]] = []
            for fr in fav_rows:
                new_uid = uid_migrations.get(fr["song_uid"])
                if new_uid and new_uid != fr["song_uid"]:
                    fav_to_delete.append((fr["song_uid"],))
                    fav_to_insert.append((new_uid, fr["created_at"]))
            if fav_to_delete:
                conn.executemany("DELETE FROM favorites WHERE song_uid = ?", fav_to_delete)
                conn.executemany(
                    "INSERT OR IGNORE INTO favorites(song_uid, created_at) VALUES(?, ?)",
                    fav_to_insert,
                )

            hist_rows = conn.execute("SELECT id, song_uid FROM play_history").fetchall()
            hist_updates = [
                (uid_migrations[hr["song_uid"]], hr["id"])
                for hr in hist_rows
                if hr["song_uid"] in uid_migrations and uid_migrations[hr["song_uid"]] != hr["song_uid"]
            ]
            if hist_updates:
                conn.executemany("UPDATE play_history SET song_uid = ? WHERE id = ?", hist_updates)

        # 3. Backfill filename/source on any rows that now match songs
        conn.execute(
            """
            UPDATE custom_playlist_tracks
            SET song_filename = COALESCE((SELECT s.filename FROM songs s WHERE s.uid = custom_playlist_tracks.song_uid), ''),
                song_source = COALESCE((SELECT s.source FROM songs s WHERE s.uid = custom_playlist_tracks.song_uid), '')
            WHERE song_filename = ''
              AND EXISTS (SELECT 1 FROM songs s WHERE s.uid = custom_playlist_tracks.song_uid AND s.filename != '')
            """
        )

    def replace_album_songs(
        self, source: str, album_id: int, songs: List[Dict[str, Any]],
        primary_artist: str = "", primary_genre: str = "", allow_empty_network: bool = False,
    ) -> None:
        if source == "network" and not songs and not allow_empty_network:
            # Mark IV HTTPDB transiently returns 0 songs during remake_db; never wipe cached network album songs on an empty response
            return
        album_uid = f"{source}:{album_id}"
        with self._lock:
            conn = self._connect()
            try:
                song_cols = {r["name"] for r in conn.execute("PRAGMA table_info(songs)")}
                has_artwork = "artwork_url" in song_cols
                has_added_at = "added_at" in song_cols
                has_vault = "on_piano" in song_cols and "vault_filename" in song_cols

                # Snapshot prior metadata by filename so network re-indexing preserves durations, cover art, enriched titles, genres, added_at, vault links, and playlist links
                prev_by_fn = defaultdict(list)
                prev_by_uid: Dict[str, Dict[str, Any]] = {}
                extra_sel = ""
                if has_artwork:
                    extra_sel += ", artwork_url"
                if has_added_at:
                    extra_sel += ", added_at"
                if has_vault:
                    extra_sel += ", on_piano, vault_filename"
                select_cols = f"uid, album_uid, raw_title, filename, title, artist, primary_genre, genres_json, duration_ms{extra_sel}"
                for r in conn.execute(
                    f"SELECT {select_cols} FROM songs WHERE source = ? AND (album_uid = ? OR filename != '')",
                    (source, album_uid),
                ):
                    rd = dict(r)
                    prev_by_uid[rd["uid"]] = rd
                    fn_low = (rd.get("filename") or "").lower()
                    if fn_low:
                        prev_by_fn[fn_low].append(rd)

                hidden_uids = {r["song_uid"] for r in conn.execute("SELECT song_uid FROM hidden_songs")}
                now_ts = time.time()
                uid_migrations: Dict[str, str] = {}
                restored_archived_uids: List[str] = []
                prepared_rows = []
                for s in songs:
                    if s["uid"] in hidden_uids:
                        continue
                    fn_low = (s.get("filename") or "").lower()
                    prev = prev_by_uid.get(s["uid"])
                    if fn_low and (not prev or prev["filename"].lower() != fn_low):
                        same_album = [p for p in prev_by_fn[fn_low] if p["album_uid"] == album_uid]
                        archived = [p for p in prev_by_fn[fn_low] if p.get("on_piano") == 0]
                        matches = same_album or archived
                        prev = matches[0] if len(matches) == 1 else None
                    duration_ms = s["duration_ms"]
                    title = s["title"]
                    artist = s["artist"]
                    primary_genre_row = s["primary_genre"]
                    genres_json_row = json.dumps(s["genres"])
                    search_blob = s["search_blob"]
                    artwork_url = s.get("artwork_url", "")
                    added_at_val = float(s.get("added_at") or 0.0)
                    vault_fn_val = s.get("vault_filename", "")
                    if prev:
                        if prev["uid"] != s["uid"]:
                            uid_migrations[prev["uid"]] = s["uid"]
                            if prev.get("on_piano") == 0:
                                restored_archived_uids.append(prev["uid"])
                        if (duration_ms or 0) <= 0 and (prev.get("duration_ms") or 0) > 0:
                            duration_ms = prev["duration_ms"]
                        if not artwork_url and prev.get("artwork_url"):
                            artwork_url = prev["artwork_url"]
                        if added_at_val <= 0 and float(prev.get("added_at") or 0.0) > 0:
                            added_at_val = float(prev["added_at"])
                        if not vault_fn_val and prev.get("vault_filename"):
                            vault_fn_val = prev["vault_filename"]
                        # Preserve enriched YouTube/curated title, artist & genre on network re-syncs
                        if source == "network" and (prev.get("artwork_url") or (prev.get("duration_ms") or 0) > 0 or float(prev.get("added_at") or 0.0) > 0):
                            if prev.get("title") and prev["raw_title"] == s["raw_title"]:
                                title = prev["title"]
                            if prev.get("artist"):
                                artist = prev["artist"]
                            if prev.get("primary_genre") and prev.get("primary_genre") != "piano_solo":
                                primary_genre_row = prev["primary_genre"]
                                if prev.get("genres_json"):
                                    genres_json_row = prev["genres_json"]
                            search_blob = normalize_search_text(
                                f"{title} {artist} {s['album_title']} {s['comment']} {s['filename']} {source} "
                                f"{' '.join(json.loads(genres_json_row))}"
                            )
                    elif source == "network" and added_at_val <= 0:
                        # Brand-new network song discovered for the first time
                        added_at_val = now_ts

                    row_tuple = (
                        s["uid"],
                        s["source"],
                        s["song_id"],
                        s["album_id"],
                        album_uid,
                        s["display_order"],
                        s["raw_title"],
                        title,
                        artist,
                        s["album_title"],
                        primary_genre_row,
                        genres_json_row,
                        s["filename"],
                        s["comment"],
                        duration_ms,
                        s["play_count"],
                        s["last_played"],
                        s["rating"],
                        s["song_type"],
                        1 if s.get("your_record") else 0,
                        search_blob,
                    )
                    if has_artwork:
                        row_tuple = row_tuple + (artwork_url,)
                    if has_added_at:
                        row_tuple = row_tuple + (added_at_val,)
                    if has_vault:
                        row_tuple = row_tuple + (1, vault_fn_val)
                    prepared_rows.append(row_tuple)

                if has_vault:
                    # Never wipe archived (on_piano = 0) vault songs during normal piano syncs!
                    conn.execute("DELETE FROM songs WHERE album_uid = ? AND on_piano = 1", (album_uid,))
                    for old_arch_uid in restored_archived_uids:
                        conn.execute("DELETE FROM songs WHERE uid = ?", (old_arch_uid,))
                else:
                    conn.execute("DELETE FROM songs WHERE album_uid = ?", (album_uid,))
                insert_cols = [
                    "uid", "source", "song_id", "album_id", "album_uid", "display_order",
                    "raw_title", "title", "artist", "album_title", "primary_genre", "genres_json",
                    "filename", "comment", "duration_ms", "play_count", "last_played",
                    "rating", "song_type", "your_record", "search_blob",
                ]
                if has_artwork:
                    insert_cols.append("artwork_url")
                if has_added_at:
                    insert_cols.append("added_at")
                if has_vault:
                    insert_cols.extend(["on_piano", "vault_filename"])
                placeholders_sql = ", ".join("?" for _ in insert_cols)
                conn.executemany(
                    f"INSERT OR REPLACE INTO songs ({', '.join(insert_cols)}) VALUES ({placeholders_sql})",
                    prepared_rows,
                )
                conn.execute(
                    """
                    UPDATE albums
                    SET songs_synced = 1,
                        song_count = ?,
                        primary_artist = CASE WHEN ? != '' THEN ? ELSE primary_artist END,
                        primary_genre = CASE WHEN ? != '' THEN ? ELSE primary_genre END,
                        synced_at = ?
                    WHERE uid = ?
                    """,
                    (len(songs), primary_artist, primary_artist, primary_genre, primary_genre, time.time(), album_uid),
                )
                self._relink_custom_playlist_tracks_conn(conn, source, uid_migrations)
                conn.commit()
            finally:
                conn.close()

    def has_other_network_copies(self, song_uid: str, filename: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                return conn.execute(
                    """
                    SELECT 1 FROM songs WHERE source = 'network' AND uid != ?
                    AND (LOWER(filename) = LOWER(?) OR LOWER(vault_filename) = LOWER(?)) LIMIT 1
                    """,
                    (song_uid, filename, filename),
                ).fetchone() is not None
            finally:
                conn.close()

    def count_on_piano_network_songs(self) -> int:
        with self._lock:
            conn = self._connect()
            try:
                return int(
                    conn.execute("SELECT COUNT(*) FROM songs WHERE source = 'network' AND on_piano = 1").fetchone()[0]
                )
            finally:
                conn.close()

    def count_archived_network_songs(self) -> int:
        with self._lock:
            conn = self._connect()
            try:
                return int(
                    conn.execute("SELECT COUNT(*) FROM songs WHERE source = 'network' AND on_piano = 0").fetchone()[0]
                )
            finally:
                conn.close()

    def mark_song_archived(self, song_uid: str, vault_filename: str) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE songs SET on_piano = 0, vault_filename = ? WHERE uid = ?",
                    (vault_filename, song_uid),
                )
                conn.commit()
            finally:
                conn.close()

    def list_eviction_candidates(self, protected_uids: set, min_age_sec: float = 7 * 86400) -> List[Dict[str, Any]]:
        """Return coldest on-piano network songs (never favorites, never protected/active/queued)."""
        cutoff = time.time() - min_age_sec
        with self._lock:
            conn = self._connect()
            try:
                favs = {r["song_uid"] for r in conn.execute("SELECT song_uid FROM favorites")}
                skip = set(protected_uids) | favs
                rows = conn.execute(
                    """
                    SELECT * FROM songs
                    WHERE source = 'network' AND on_piano = 1 AND filename != ''
                    ORDER BY
                        (CASE WHEN added_at > ? THEN 1 ELSE 0 END) ASC,
                        last_played ASC,
                        play_count ASC,
                        added_at ASC
                    """,
                    (cutoff,),
                ).fetchall()
                return [dict(r) for r in rows if r["uid"] not in skip]
            finally:
                conn.close()

    def delete_song_permanently(self, song_uid: str, hide_from_resync: bool = False) -> Optional[Dict[str, Any]]:
        """Permanently delete a song from songs, all custom playlists, favorites, and play history."""
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM songs WHERE uid = ?", (song_uid,)).fetchone()
                if not row:
                    return None
                song = dict(row)
                fn_low = (song.get("filename") or "").strip().lower()
                src = song.get("source") or ""
                album_uid = song.get("album_uid") or ""

                conn.execute("DELETE FROM songs WHERE uid = ?", (song_uid,))
                conn.execute("DELETE FROM custom_playlist_tracks WHERE song_uid = ?", (song_uid,))
                if fn_low and src == "network":
                    conn.execute(
                        "DELETE FROM custom_playlist_tracks WHERE song_source = 'network' AND LOWER(song_filename) = ?",
                        (fn_low,),
                    )
                conn.execute("DELETE FROM favorites WHERE song_uid = ?", (song_uid,))
                conn.execute("DELETE FROM play_history WHERE song_uid = ?", (song_uid,))
                if hide_from_resync:
                    conn.execute(
                        "INSERT OR REPLACE INTO hidden_songs(song_uid, hidden_at) VALUES(?, ?)",
                        (song_uid, time.time()),
                    )
                if album_uid:
                    remaining = conn.execute("SELECT COUNT(*) FROM songs WHERE album_uid = ?", (album_uid,)).fetchone()[0]
                    conn.execute("UPDATE albums SET song_count = ? WHERE uid = ?", (remaining, album_uid))
                conn.commit()
                return song
            finally:
                conn.close()

    # ---------- Reads ----------
    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                total_albums = conn.execute("SELECT COUNT(*) FROM albums").fetchone()[0]
                synced_albums = conn.execute("SELECT COUNT(*) FROM albums WHERE songs_synced = 1").fetchone()[0]
                total_songs = conn.execute("SELECT COUNT(*) FROM songs").fetchone()[0]
                custom_playlists = conn.execute("SELECT COUNT(*) FROM custom_playlists").fetchone()[0]
                favorites_count = conn.execute("SELECT COUNT(*) FROM favorites").fetchone()[0]
                by_source = {
                    r["source"]: {"albums": r["albums"], "songs": r["songs"]}
                    for r in conn.execute(
                        "SELECT source, COUNT(*) as albums, COALESCE(SUM(song_count), 0) as songs FROM albums GROUP BY source"
                    )
                }
                return {
                    "total_albums": total_albums,
                    "synced_albums": synced_albums,
                    "total_songs": total_songs,
                    "custom_playlists": custom_playlists,
                    "favorites_count": favorites_count,
                    "by_source": by_source,
                }
            finally:
                conn.close()

    def list_songs_for_source(self, source: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                favs = {row["song_uid"] for row in conn.execute("SELECT song_uid FROM favorites")}
                if source == "all":
                    rows = conn.execute("SELECT * FROM songs WHERE source != 'playlist'")
                else:
                    rows = conn.execute("SELECT * FROM songs WHERE source = ?", (source,))
                return [self._row_to_song(row, favs) for row in rows]
            finally:
                conn.close()

    def library_export_rows(self) -> List[sqlite3.Row]:
        with self._lock:
            conn = self._connect()
            try:
                return conn.execute(
                    """
                    SELECT CASE s.source
                               WHEN 'network' THEN 'From/To PC'
                               WHEN 'pianosoft' THEN 'PianoSoft'
                               WHEN 'user' THEN 'User Library'
                               WHEN 'playlist' THEN 'Piano Playlists'
                               WHEN 'audio' THEN 'CD / Audio'
                               WHEN 'demo' THEN 'Demo'
                               ELSE s.source
                           END AS source_name,
                           COALESCE(a.title, s.album_title), s.artist, s.title, s.display_order,
                           CASE WHEN s.duration_ms > 0 THEN ROUND(s.duration_ms / 1000.0, 1) END,
                           s.filename
                    FROM songs s LEFT JOIN albums a ON a.uid = s.album_uid
                    ORDER BY source_name COLLATE NOCASE, COALESCE(a.title, s.album_title) COLLATE NOCASE,
                             s.artist COLLATE NOCASE, s.display_order, s.uid
                    """
                ).fetchall()
            finally:
                conn.close()

    def list_albums(
        self,
        source: Optional[str] = None,
        genre: Optional[str] = None,
        sort: str = "order",
        limit: int = 500,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                where = []
                params: List[Any] = []
                if source and source != "all":
                    where.append("source = ?")
                    params.append(source)
                if genre and genre != "all":
                    where.append("primary_genre = ?")
                    params.append(genre)
                where_sql = ("WHERE " + " AND ".join(where)) if where else ""
                order_map = {
                    "order": "source, display_order ASC",
                    "title": "LOWER(title) ASC",
                    "most_played": "play_count DESC, LOWER(title) ASC",
                    "songs": "song_count DESC, LOWER(title) ASC",
                    "recent": "last_played DESC, LOWER(title) ASC",
                }
                order_sql = order_map.get(sort, "source, display_order ASC")
                rows = conn.execute(
                    f"SELECT * FROM albums {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                    params + [limit, offset],
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def get_album(self, source: str, album_id: int) -> Optional[Dict[str, Any]]:
        uid = f"{source}:{album_id}"
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM albums WHERE uid = ?", (uid,)).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()

    def get_album_songs(self, source: str, album_id: int) -> List[Dict[str, Any]]:
        uid = f"{source}:{album_id}"
        with self._lock:
            conn = self._connect()
            try:
                favs = {r["song_uid"] for r in conn.execute("SELECT song_uid FROM favorites")}
                rows = conn.execute(
                    "SELECT * FROM songs WHERE album_uid = ? ORDER BY display_order ASC",
                    (uid,),
                ).fetchall()
                return [self._row_to_song(r, favs) for r in rows]
            finally:
                conn.close()

    def get_song_by_uid(self, uid: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                fav = conn.execute("SELECT 1 FROM favorites WHERE song_uid = ?", (uid,)).fetchone() is not None
                row = conn.execute("SELECT * FROM songs WHERE uid = ?", (uid,)).fetchone()
                return self._row_to_song(row, {uid} if fav else set()) if row else None
            finally:
                conn.close()

    def lookup_song_from_status(self, source: str, album_id: int, sel_song_no: int, song_id: int = 0) -> Optional[Dict[str, Any]]:
        src = (source or "").lower()
        with self._lock:
            conn = self._connect()
            try:
                row = None
                if song_id:
                    row = conn.execute(
                        "SELECT * FROM songs WHERE source = ? AND album_id = ? AND song_id = ? LIMIT 1",
                        (src, album_id, song_id),
                    ).fetchone()
                if not row and sel_song_no:
                    row = conn.execute(
                        "SELECT * FROM songs WHERE source = ? AND album_id = ? AND display_order = ? LIMIT 1",
                        (src, album_id, sel_song_no),
                    ).fetchone()
                if not row:
                    return None
                fav = conn.execute("SELECT 1 FROM favorites WHERE song_uid = ?", (row["uid"],)).fetchone() is not None
                return self._row_to_song(row, {row["uid"]} if fav else set())
            finally:
                conn.close()

    def get_all_songs_for_search(self) -> List[Dict[str, Any]]:
        """Load compact song records for fast in-memory fuzzy search."""
        with self._lock:
            conn = self._connect()
            try:
                favs = {r["song_uid"] for r in conn.execute("SELECT song_uid FROM favorites")}
                rows = conn.execute(
                    """
                    SELECT uid, source, song_id, album_id, album_uid, display_order,
                           title, artist, album_title, primary_genre, genres_json,
                           duration_ms, play_count, your_record, artwork_url, search_blob
                    FROM songs
                    """
                ).fetchall()
                result = []
                for r in rows:
                    d = dict(r)
                    d["genres"] = json.loads(d.pop("genres_json", '["piano_solo"]'))
                    d["is_favorite"] = d["uid"] in favs
                    result.append(d)
                return result
            finally:
                conn.close()

    def list_genres(self, genre_defs: List[Dict[str, str]]) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                # Count distinct songs across non-playlist sources (avoid double-counting playlist copies)
                rows = conn.execute(
                    """
                    SELECT genres_json, COUNT(*) as cnt
                    FROM songs
                    WHERE source != 'playlist'
                    GROUP BY genres_json
                    """
                ).fetchall()
                counts: Dict[str, int] = {}
                for r in rows:
                    for g in json.loads(r["genres_json"]):
                        counts[g] = counts.get(g, 0) + r["cnt"]
                out = []
                for gd in genre_defs:
                    c = counts.get(gd["id"], 0)
                    out.append({**gd, "song_count": c})
                return out
            finally:
                conn.close()

    def get_genre_songs(
        self,
        genre_id: str,
        limit: int = 200,
        offset: int = 0,
        sort: str = "popular",
        source: str = "all",
    ) -> Dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                favs = {r["song_uid"] for r in conn.execute("SELECT song_uid FROM favorites")}
                like_pat = f'%"{genre_id}"%'
                all_total = conn.execute(
                    "SELECT COUNT(*) FROM songs WHERE source != 'playlist' AND genres_json LIKE ?",
                    (like_pat,),
                ).fetchone()[0]
                added_count = conn.execute(
                    "SELECT COUNT(*) FROM songs WHERE source = 'network' AND genres_json LIKE ?",
                    (like_pat,),
                ).fetchone()[0]

                where_sql = "source = 'network' AND genres_json LIKE ?" if source == "network" else "source != 'playlist' AND genres_json LIKE ?"
                total = added_count if source == "network" else all_total

                if sort == "recent":
                    order_sql = (
                        "(CASE WHEN added_at > 0 THEN 2 WHEN source = 'network' THEN 1 ELSE 0 END) DESC, "
                        "added_at DESC, album_id DESC, song_id DESC, LOWER(title) ASC"
                    )
                elif sort == "title":
                    order_sql = "LOWER(title) ASC"
                else:
                    order_sql = "play_count DESC, LOWER(title) ASC"

                rows = conn.execute(
                    f"""
                    SELECT * FROM songs
                    WHERE {where_sql}
                    ORDER BY {order_sql}
                    LIMIT ? OFFSET ?
                    """,
                    (like_pat, limit, offset),
                ).fetchall()
                return {
                    "total": total,
                    "all_total": all_total,
                    "added_count": added_count,
                    "sort": sort,
                    "source": source,
                    "songs": [self._row_to_song(r, favs) for r in rows],
                }
            finally:
                conn.close()

    def list_artists(self, q: str = "", limit: int = 200) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT artist,
                           COUNT(*) as song_count,
                           COUNT(DISTINCT album_uid) as album_count,
                           MAX(primary_genre) as primary_genre,
                           SUM(play_count) as total_plays
                    FROM songs
                    WHERE artist != '' AND source != 'playlist'
                    GROUP BY artist
                    ORDER BY song_count DESC, LOWER(artist) ASC
                    """
                ).fetchall()
                items = [dict(r) for r in rows]
                if q:
                    ql = q.lower().strip()
                    items = [i for i in items if ql in i["artist"].lower()]
                return items[:limit]
            finally:
                conn.close()

    def get_artist_detail(self, artist_name: str) -> Dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                favs = {r["song_uid"] for r in conn.execute("SELECT song_uid FROM favorites")}
                rows = conn.execute(
                    """
                    SELECT * FROM songs
                    WHERE LOWER(artist) = LOWER(?) AND source != 'playlist'
                    ORDER BY play_count DESC, LOWER(title) ASC
                    """,
                    (artist_name,),
                ).fetchall()
                songs = [self._row_to_song(r, favs) for r in rows]
                album_uids = list({s["album_uid"] for s in songs})
                albums = []
                if album_uids:
                    placeholders = ",".join("?" for _ in album_uids)
                    arows = conn.execute(
                        f"SELECT * FROM albums WHERE uid IN ({placeholders}) ORDER BY LOWER(title) ASC",
                        album_uids,
                    ).fetchall()
                    albums = [dict(a) for a in arows]
                primary_genre = songs[0]["primary_genre"] if songs else "piano_solo"
                return {
                    "artist": songs[0]["artist"] if songs else artist_name,
                    "primary_genre": primary_genre,
                    "song_count": len(songs),
                    "album_count": len(albums),
                    "songs": songs,
                    "albums": albums,
                }
            finally:
                conn.close()

    def get_most_played_songs(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                favs = {r["song_uid"] for r in conn.execute("SELECT song_uid FROM favorites")}
                rows = conn.execute(
                    """
                    SELECT * FROM songs
                    WHERE source != 'playlist' AND play_count > 0
                    ORDER BY play_count DESC, last_played DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
                return [self._row_to_song(r, favs) for r in rows]
            finally:
                conn.close()

    def get_recently_played_songs(self, limit: int = 25) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                favs = {r["song_uid"] for r in conn.execute("SELECT song_uid FROM favorites")}
                # First prefer our app's play_history, then supplement with piano's last_played timestamps
                hist_rows = conn.execute(
                    """
                    SELECT s.*, MAX(h.played_at) as recent_ts
                    FROM play_history h
                    JOIN songs s ON s.uid = h.song_uid
                    GROUP BY s.uid
                    ORDER BY recent_ts DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
                results = [self._row_to_song(r, favs) for r in hist_rows]
                seen = {s["uid"] for s in results}
                if len(results) < limit:
                    piano_rows = conn.execute(
                        """
                        SELECT * FROM songs
                        WHERE source != 'playlist' AND last_played != '' AND last_played NOT LIKE '0001-%'
                        ORDER BY last_played DESC
                        LIMIT ?
                        """,
                        (limit * 2,),
                    ).fetchall()
                    for r in piano_rows:
                        if r["uid"] not in seen:
                            results.append(self._row_to_song(r, favs))
                            seen.add(r["uid"])
                            if len(results) >= limit:
                                break
                return results
            finally:
                conn.close()

    def record_play(self, song_uid: str) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("INSERT INTO play_history(song_uid, played_at) VALUES(?, ?)", (song_uid, time.time()))
                conn.execute("UPDATE songs SET play_count = play_count + 1 WHERE uid = ?", (song_uid,))
                conn.commit()
            finally:
                conn.close()

    # ---------- Favorites ----------
    def toggle_favorite(self, song_uid: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                exists = conn.execute("SELECT 1 FROM favorites WHERE song_uid = ?", (song_uid,)).fetchone()
                if exists:
                    conn.execute("DELETE FROM favorites WHERE song_uid = ?", (song_uid,))
                    conn.commit()
                    return False
                conn.execute("INSERT INTO favorites(song_uid, created_at) VALUES(?, ?)", (song_uid, time.time()))
                conn.commit()
                return True
            finally:
                conn.close()

    def list_favorites(self) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT s.*
                    FROM favorites f
                    JOIN songs s ON s.uid = f.song_uid
                    ORDER BY f.created_at DESC
                    """
                ).fetchall()
                favs = {r["uid"] for r in rows}
                return [self._row_to_song(r, favs) for r in rows]
            finally:
                conn.close()

    # ---------- Custom Playlists ----------
    def list_custom_playlists(self) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT p.*, COUNT(s.uid) as song_count
                    FROM custom_playlists p
                    LEFT JOIN custom_playlist_tracks t ON t.playlist_id = p.id
                    LEFT JOIN songs s ON s.uid = t.song_uid
                    GROUP BY p.id
                    ORDER BY p.updated_at DESC
                    """
                ).fetchall()
                result = []
                for r in rows:
                    pl = dict(r)
                    # Collect up to 4 unique album cover URLs for Spotify-style mosaic art
                    crows = conn.execute(
                        """
                        SELECT DISTINCT s.artwork_url
                        FROM custom_playlist_tracks t
                        JOIN songs s ON s.uid = t.song_uid
                        WHERE t.playlist_id = ? AND s.artwork_url != ''
                        ORDER BY t.position ASC
                        LIMIT 4
                        """,
                        (pl["id"],),
                    ).fetchall()
                    pl["cover_urls"] = [cr["artwork_url"] for cr in crows]
                    result.append(pl)
                return result
            finally:
                conn.close()

    def create_custom_playlist(
        self, name: str, description: str = "", color: str = "#10b981",
        song_uids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "INSERT INTO custom_playlists(name, description, color, created_at, updated_at) VALUES(?, ?, ?, ?, ?)",
                    (name.strip() or "Untitled Playlist", description.strip(), color or "#10b981", now, now),
                )
                pid = cur.lastrowid
                if song_uids:
                    self._insert_playlist_tracks(conn, pid, song_uids, 0, now)
                conn.commit()
                if song_uids:
                    return self.get_custom_playlist(pid)
                row = conn.execute("SELECT *, 0 as song_count FROM custom_playlists WHERE id = ?", (pid,)).fetchone()
                return dict(row)
            finally:
                conn.close()

    def update_custom_playlist(self, playlist_id: int, name: Optional[str] = None, description: Optional[str] = None, color: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM custom_playlists WHERE id = ?", (playlist_id,)).fetchone()
                if not row:
                    return None
                new_name = name.strip() if name is not None else row["name"]
                new_desc = description.strip() if description is not None else row["description"]
                new_color = color if color is not None else row["color"]
                conn.execute(
                    "UPDATE custom_playlists SET name = ?, description = ?, color = ?, updated_at = ? WHERE id = ?",
                    (new_name or row["name"], new_desc, new_color, time.time(), playlist_id),
                )
                conn.commit()
                return self.get_custom_playlist(playlist_id)
            finally:
                conn.close()

    def delete_custom_playlist(self, playlist_id: int) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM custom_playlist_tracks WHERE playlist_id = ?", (playlist_id,))
                cur = conn.execute("DELETE FROM custom_playlists WHERE id = ?", (playlist_id,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def get_custom_playlist(self, playlist_id: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM custom_playlists WHERE id = ?", (playlist_id,)).fetchone()
                if not row:
                    return None
                favs = {r["song_uid"] for r in conn.execute("SELECT song_uid FROM favorites")}
                trows = conn.execute(
                    """
                    SELECT t.id as track_row_id, t.position, s.*
                    FROM custom_playlist_tracks t
                    JOIN songs s ON s.uid = t.song_uid
                    WHERE t.playlist_id = ?
                    ORDER BY t.position ASC, t.id ASC
                    """,
                    (playlist_id,),
                ).fetchall()
                songs = []
                for tr in trows:
                    sd = self._row_to_song(tr, favs)
                    sd["track_row_id"] = tr["track_row_id"]
                    sd["position"] = tr["position"]
                    songs.append(sd)
                pl = dict(row)
                pl["song_count"] = len(songs)
                pl["songs"] = songs
                seen_covers: List[str] = []
                for s in songs:
                    u = s.get("artwork_url", "")
                    if u and u not in seen_covers:
                        seen_covers.append(u)
                        if len(seen_covers) >= 4:
                            break
                pl["cover_urls"] = seen_covers
                return pl
            finally:
                conn.close()

    def add_songs_to_custom_playlist(self, playlist_id: int, song_uids: List[str]) -> Optional[Dict[str, Any]]:
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                exists = conn.execute("SELECT 1 FROM custom_playlists WHERE id = ?", (playlist_id,)).fetchone()
                if not exists:
                    return None
                max_pos = conn.execute(
                    "SELECT COALESCE(MAX(position), 0) FROM custom_playlist_tracks WHERE playlist_id = ?",
                    (playlist_id,),
                ).fetchone()[0]
                self._insert_playlist_tracks(conn, playlist_id, song_uids, max_pos, now)
                conn.execute("UPDATE custom_playlists SET updated_at = ? WHERE id = ?", (now, playlist_id))
                conn.commit()
                return self.get_custom_playlist(playlist_id)
            finally:
                conn.close()

    @staticmethod
    def _insert_playlist_tracks(
        conn: sqlite3.Connection, playlist_id: int, song_uids: List[str], offset: int, added_at: float,
    ) -> None:
        for position, uid in enumerate(song_uids, start=offset + 1):
            conn.execute(
                """
                INSERT INTO custom_playlist_tracks(playlist_id, song_uid, position, added_at, song_filename, song_source)
                SELECT ?, uid, ?, ?, filename, source FROM songs WHERE uid = ?
                """,
                (playlist_id, position, added_at, uid),
            )

    def remove_track_from_custom_playlist(self, playlist_id: int, track_row_id: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "DELETE FROM custom_playlist_tracks WHERE playlist_id = ? AND id = ?",
                    (playlist_id, track_row_id),
                )
                # Re-pack positions
                rows = conn.execute(
                    "SELECT id FROM custom_playlist_tracks WHERE playlist_id = ? ORDER BY position ASC, id ASC",
                    (playlist_id,),
                ).fetchall()
                for idx, r in enumerate(rows, start=1):
                    conn.execute("UPDATE custom_playlist_tracks SET position = ? WHERE id = ?", (idx, r["id"]))
                conn.execute("UPDATE custom_playlists SET updated_at = ? WHERE id = ?", (time.time(), playlist_id))
                conn.commit()
                return self.get_custom_playlist(playlist_id)
            finally:
                conn.close()

    def reorder_custom_playlist(self, playlist_id: int, ordered_track_row_ids: List[int]) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                for idx, row_id in enumerate(ordered_track_row_ids, start=1):
                    conn.execute(
                        "UPDATE custom_playlist_tracks SET position = ? WHERE playlist_id = ? AND id = ?",
                        (idx, playlist_id, row_id),
                    )
                conn.execute("UPDATE custom_playlists SET updated_at = ? WHERE id = ?", (time.time(), playlist_id))
                conn.commit()
                return self.get_custom_playlist(playlist_id)
            finally:
                conn.close()

    @staticmethod
    def _row_to_song(row: sqlite3.Row, favs: set) -> Dict[str, Any]:
        d = dict(row)
        d["genres"] = json.loads(d.pop("genres_json", '["piano_solo"]'))
        d["your_record"] = bool(d.get("your_record", 0))
        d["is_favorite"] = d["uid"] in favs
        d.pop("search_blob", None)
        return d
