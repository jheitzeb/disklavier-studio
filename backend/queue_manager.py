"""Server-side Spotify-style playback queue manager for the Disklavier."""

from __future__ import annotations

import asyncio
import random
import uuid
from typing import Any, Awaitable, Callable, Dict, List, Optional

from .db import LibraryDB
from .protocol import DisklavierClient


class QueueManager:
    """Manages Up Next queue, custom playlist playback, shuffle, repeat, and auto-advance."""

    def __init__(
        self,
        db: LibraryDB,
        piano: DisklavierClient,
        on_queue_change: Optional[Callable[[Dict[str, Any]], Awaitable[None]]] = None,
        verify_song_fn: Optional[Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]] = None,
        before_next_track_fn: Optional[Callable[[], Awaitable[None]]] = None,
    ) -> None:
        self.db = db
        self.piano = piano
        self._on_queue_change = on_queue_change
        self._verify_song_fn = verify_song_fn
        self._before_next_track_fn = before_next_track_fn
        self.context_name: str = ""
        self.context_type: str = ""  # "playlist" | "album" | "artist" | "genre" | "favorites" | "search"
        self.items: List[Dict[str, Any]] = []  # each item has queue_id + song fields
        self.current_index: int = -1
        self.shuffle: bool = False
        self.repeat_mode: str = "off"  # "off" | "all" | "one"
        self._lock_obj: Optional[asyncio.Lock] = None
        self._load_seq: int = 0
        self._pending_load_task: Optional[asyncio.Task] = None

    @property
    def _lock(self) -> asyncio.Lock:
        if self._lock_obj is None:
            self._lock_obj = asyncio.Lock()
        return self._lock_obj

    def to_dict(self) -> Dict[str, Any]:
        current = self.items[self.current_index] if 0 <= self.current_index < len(self.items) else None
        up_next = self.items[self.current_index + 1 :] if 0 <= self.current_index < len(self.items) else []
        return {
            "context_name": self.context_name,
            "context_type": self.context_type,
            "current_index": self.current_index,
            "total": len(self.items),
            "shuffle": self.shuffle,
            "repeat_mode": self.repeat_mode,
            "current": current,
            "up_next": up_next[:100],
            "items": self.items[:200],
        }

    async def _emit(self) -> None:
        if self._on_queue_change:
            try:
                await self._on_queue_change(self.to_dict())
            except Exception:
                pass

    def _wrap_song(self, song: Dict[str, Any]) -> Dict[str, Any]:
        return {**song, "queue_id": uuid.uuid4().hex[:10]}

    async def play_song_list(
        self,
        songs: List[Dict[str, Any]],
        start_index: int = 0,
        context_name: str = "",
        context_type: str = "",
        shuffle: Optional[bool] = None,
    ) -> bool:
        if not songs:
            return False
        async with self._lock:
            self.context_name = context_name
            self.context_type = context_type
            if shuffle is not None:
                self.shuffle = shuffle

            wrapped = [self._wrap_song(s) for s in songs]
            idx = max(0, min(start_index, len(wrapped) - 1))
            if self.shuffle and len(wrapped) > 1:
                chosen = wrapped.pop(idx)
                random.shuffle(wrapped)
                wrapped.insert(0, chosen)
                idx = 0
            self.items = wrapped
            self.current_index = idx
            target = self.items[self.current_index]

        await self._emit()
        return await self._schedule_load(target, debounce_sec=0.0)

    async def play_single_song(self, song: Dict[str, Any]) -> bool:
        # Load the rest of the song's album/folder into the queue (just like Spotify)
        # so swiping Next/Prev from any song works across multiple tracks!
        album_songs: List[Dict[str, Any]] = []
        if song.get("source") and song.get("album_id") is not None:
            try:
                album_songs = self.db.get_album_songs(song["source"], int(song["album_id"]))
            except Exception:
                album_songs = []
        if album_songs and any(s["uid"] == song["uid"] for s in album_songs):
            start_idx = next(i for i, s in enumerate(album_songs) if s["uid"] == song["uid"])
            return await self.play_song_list(
                album_songs,
                start_index=start_idx,
                context_name=song.get("album_title", ""),
                context_type="album",
                shuffle=False,
            )
        return await self.play_song_list([song], 0, context_name=song.get("album_title", ""), context_type="song", shuffle=False)

    async def add_to_queue(self, song: Dict[str, Any], play_next: bool = False) -> Dict[str, Any]:
        async with self._lock:
            entry = self._wrap_song(song)
            if not self.items or self.current_index < 0:
                self.items = [entry]
                self.current_index = -1  # ready, not auto-interrupting unless nothing playing
            elif play_next:
                self.items.insert(self.current_index + 1, entry)
            else:
                self.items.append(entry)
        await self._emit()
        return self.to_dict()

    async def remove_from_queue(self, queue_id: str) -> Dict[str, Any]:
        async with self._lock:
            for i, item in enumerate(self.items):
                if item["queue_id"] == queue_id:
                    if i == self.current_index:
                        break
                    self.items.pop(i)
                    if i < self.current_index:
                        self.current_index -= 1
                    break
        await self._emit()
        return self.to_dict()

    async def jump_to_queue_item(self, queue_id: str) -> bool:
        target = None
        async with self._lock:
            for i, item in enumerate(self.items):
                if item["queue_id"] == queue_id:
                    self.current_index = i
                    target = item
                    break
        if not target:
            return False
        await self._emit()
        return await self._schedule_load(target, debounce_sec=0.0)

    async def remove_song_uid(self, song_uid: str) -> Dict[str, Any]:
        """Remove all instances of a permanently deleted song from the active queue."""
        async with self._lock:
            new_items = []
            new_idx = self.current_index
            for i, item in enumerate(self.items):
                if item.get("uid") == song_uid:
                    if i < self.current_index:
                        new_idx -= 1
                    elif i == self.current_index:
                        new_idx = min(new_idx, len(self.items) - 2)
                    continue
                new_items.append(item)
            self.items = new_items
            if not self.items:
                self.current_index = -1
            else:
                self.current_index = max(-1, min(new_idx, len(self.items) - 1))
        await self._emit()
        return self.to_dict()

    async def clear_up_next(self) -> Dict[str, Any]:
        async with self._lock:
            if 0 <= self.current_index < len(self.items):
                self.items = [self.items[self.current_index]]
                self.current_index = 0
            else:
                self.items = []
                self.current_index = -1
        await self._emit()
        return self.to_dict()

    async def set_shuffle(self, enabled: bool) -> Dict[str, Any]:
        async with self._lock:
            self.shuffle = enabled
            if enabled and len(self.items) > 1 and 0 <= self.current_index < len(self.items):
                head = self.items[: self.current_index + 1]
                tail = self.items[self.current_index + 1 :]
                random.shuffle(tail)
                self.items = head + tail
        await self._emit()
        return self.to_dict()

    async def set_repeat_mode(self, mode: str) -> Dict[str, Any]:
        if mode not in ("off", "all", "one"):
            return self.to_dict()
        async with self._lock:
            self.repeat_mode = mode
        # Keep piano's native repeat off when queue is active so our queue owns track transitions cleanly
        if self.items:
            await self.piano.set_repeat("one" if mode == "one" else "off")
        else:
            await self.piano.set_repeat(mode)
        await self._emit()
        return self.to_dict()

    async def next_track(self) -> bool:
        async with self._lock:
            if not self.items:
                # Fallback to piano's built-in next button
                return await self.piano.next_song()
            if self.current_index + 1 < len(self.items):
                self.current_index += 1
                target = self.items[self.current_index]
            elif self.repeat_mode == "all" and self.items:
                self.current_index = 0
                target = self.items[0]
            else:
                return False
        await self._emit()
        return await self._schedule_load(target, debounce_sec=0.85)

    async def prev_track(self) -> bool:
        # If more than 4 seconds into song (and not mid-swipe-burst), restart current song first
        if self.piano.state.playback_status == "play" and self.piano.state.time_ms > 4000:
            return await self.piano.seek(0)
        async with self._lock:
            if not self.items:
                return await self.piano.prev_song()
            if self.current_index > 0:
                self.current_index -= 1
                target = self.items[self.current_index]
            elif self.repeat_mode == "all" and self.items:
                self.current_index = len(self.items) - 1
                target = self.items[self.current_index]
            else:
                target = self.items[0] if self.items else None
        if not target:
            return False
        await self._emit()
        return await self._schedule_load(target, debounce_sec=0.85)

    async def on_piano_track_finished(self) -> None:
        """Called automatically when the piano finishes playing the current track."""
        # If any newly uploaded YouTube/MIDI songs are waiting to be indexed, index them right here
        # in the natural gap between songs so playback is never interrupted and songs are immediately ready.
        if self._before_next_track_fn:
            try:
                await self._before_next_track_fn()
            except Exception:
                pass
        async with self._lock:
            if not self.items or self.current_index < 0:
                return
            if self.repeat_mode == "one":
                target = self.items[self.current_index]
            elif self.current_index + 1 < len(self.items):
                self.current_index += 1
                target = self.items[self.current_index]
            elif self.repeat_mode == "all":
                self.current_index = 0
                target = self.items[0]
            else:
                return
        await self._emit()
        await self._schedule_load(target, debounce_sec=0.0)

    async def _schedule_load(self, song: Dict[str, Any], debounce_sec: float = 0.0) -> bool:
        """Coalesce rapid swipes/skips and NEVER block HTTP requests on slow piano/HTTPDB I/O.
        Any new user choice immediately cancels any prior in-flight verification or load."""
        self._load_seq += 1
        seq = self._load_seq
        if self._pending_load_task and not self._pending_load_task.done():
            self._pending_load_task.cancel()

        # 1. Immediately broadcast loading state for the chosen track so every UI updates at 0ms
        was_playing = self.piano.state.playback_status == "play"
        self.piano.state.playback_status = "load"
        self.piano.state.time_ms = 0
        self.piano.state.source_id = song["source"]
        self.piano.state.album_id = int(song["album_id"])
        self.piano.state.sel_song_no = int(song["display_order"])
        self.piano.state.song_id = int(song["song_id"])
        await self.piano._emit_state()

        # 2. Run stop + optional settle debounce + verify + load in a cancellable background task
        # so the HTTP handler returns immediately and never stalls future user clicks/swipes.
        async def _runner() -> None:
            try:
                if was_playing:
                    await self.piano.stop()
                    if debounce_sec <= 0:
                        await asyncio.sleep(0.15)
                if debounce_sec > 0:
                    await asyncio.sleep(debounce_sec)
                if seq != self._load_seq:
                    return
                await self._commit_load_now(song, seq)
            except asyncio.CancelledError:
                return
            except Exception:
                return

        self._pending_load_task = asyncio.create_task(_runner())
        return True

    async def _commit_load_now(self, song: Dict[str, Any], seq: int) -> bool:
        if seq != self._load_seq:
            return False

        # 3. Live-verify network songs (2.5s cap for on-piano songs; 18s cap if restoring an archived vault song)
        if self._verify_song_fn and song.get("source") == "network":
            verify_timeout = 18.0 if song.get("on_piano", 1) == 0 else 2.5
            try:
                verified = await asyncio.wait_for(self._verify_song_fn(song), timeout=verify_timeout)
                if seq != self._load_seq:
                    return False
                if verified:
                    song.update(
                        {
                            "uid": verified["uid"],
                            "album_id": verified["album_id"],
                            "album_uid": verified["album_uid"],
                            "song_id": verified["song_id"],
                            "display_order": verified["display_order"],
                        }
                    )
            except Exception:
                pass

        if seq != self._load_seq:
            return False

        # Ensure piano repeat is off for multi-track queues so finish triggers cleanly
        if self.repeat_mode != "one" and self.piano.state.playfunc.get("repeat") not in ("off", None):
            await self.piano.set_repeat("off")
        if seq != self._load_seq:
            return False
        self.db.record_play(song["uid"])
        return await self.piano.load_and_play(
            source_id=song["source"],
            album_id=int(song["album_id"]),
            sel_song_no=int(song["display_order"]),
            auto_play=True,
        )
