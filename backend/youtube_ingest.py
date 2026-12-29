"""Local YouTube URL -> Expressive Disklavier Mark IV (-ym4.MID) sequential queue & 1-click installer."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from .midi_vault import ensure_vault_dir, save_file_to_vault
from .smb_upload import compute_midi_duration_ms, sanitize_folder_name, sanitize_midi_filename, upload_midi_file

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DISKLAVIER_DATA_DIR", str(ROOT_DIR / "data")))
BUNDLED_TOOLKIT_DIR = ROOT_DIR / "tools" / "youtube-to-piano-midi"
LEGACY_SKILL_DIR = Path(os.environ.get("YT_MIDI_SKILL_DIR", "")) if os.environ.get("YT_MIDI_SKILL_DIR") else BUNDLED_TOOLKIT_DIR
CACHE_ROOT = Path(
    os.environ.get(
        "YT_MIDI_CACHE_DIR",
        os.path.expanduser("~/.cache/youtube-to-piano-midi"),
    )
)
VENV_DIR = CACHE_ROOT / "venv"
VENV_PY = Path(
    os.environ.get(
        "YT_MIDI_PYTHON",
        str(VENV_DIR / "bin" / "python"),
    )
)
WORK_ROOT = DATA_DIR / "youtube_jobs"
UPLOADED_AUDIO_DIR = (DATA_DIR / "uploaded_audio").absolute()
CURATED_DIR = Path(os.environ.get("CURATED_PIANO_DIR", "")) if os.environ.get("CURATED_PIANO_DIR") else Path("/nonexistent-curated-dir")
CURATED_JSON = Path(os.environ.get("CURATED_PIANO_JSON", "")) if os.environ.get("CURATED_PIANO_JSON") else Path("/nonexistent-curated.json")

ACTIVE_STATUSES = ("downloading", "separating", "transcribing", "refining", "packaging", "uploading")


@contextmanager
def keep_mac_awake():
    proc = None
    if sys.platform == "darwin":
        try:
            proc = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
        except OSError:
            pass
    try:
        yield
    finally:
        if proc is not None:
            proc.terminate()
            proc.wait()


def conversion_filename(path: Path, job_id: str) -> str:
    # Leave room for the stable ID and suffix on older Mark IV firmware.
    stem = sanitize_midi_filename(path.stem.removesuffix("-ym4"))[:-4][:38].rstrip()
    return f"{stem} - {job_id}-ym4.MID"


def resolve_scripts_dir() -> Path:
    """Prefer bundled toolkit scripts inside disklavier-app, falling back to legacy skill path."""
    if (BUNDLED_TOOLKIT_DIR / "transcribe.py").exists():
        return BUNDLED_TOOLKIT_DIR
    if (LEGACY_SKILL_DIR / "transcribe.py").exists():
        return LEGACY_SKILL_DIR
    if (LEGACY_SKILL_DIR / "scripts" / "transcribe.py").exists():
        return LEGACY_SKILL_DIR / "scripts"
    return BUNDLED_TOOLKIT_DIR


def _build_env() -> Dict[str, str]:
    env = dict(os.environ)
    home = os.path.expanduser("~")
    extra_bins = [
        str(VENV_PY.parent),
        f"{home}/.local/bin",
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
    ]
    existing = env.get("PATH", "")
    env["PATH"] = ":".join(extra_bins + ([existing] if existing else []))
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    return env


def has_ffmpeg() -> bool:
    if (VENV_PY.parent / "ffmpeg").exists():
        return True
    return shutil.which("ffmpeg", path=_build_env()["PATH"]) is not None


def is_pipeline_available() -> bool:
    scripts_dir = resolve_scripts_dir()
    if not VENV_PY.exists() or not (scripts_dir / "transcribe.py").exists():
        return False
    # Quick marker or binary check (avoid spawning python on every status poll)
    yt_dlp = VENV_PY.parent / "yt-dlp"
    return (yt_dlp.exists() or shutil.which("yt-dlp", path=_build_env()["PATH"]) is not None) and has_ffmpeg()


def parse_youtube_urls(raw_text: str) -> List[str]:
    """Extract one or more YouTube URLs from pasted text (one per line or space-separated)."""
    urls: List[str] = []
    seen = set()
    for line in raw_text.replace(",", "\n").splitlines():
        token = line.strip()
        if not token:
            continue
        # Pull URLs if user pasted extra text around a link
        matches = re.findall(r"https?://\S+", token)
        cands = matches if matches else [token]
        for c in cands:
            c = c.strip("<>\"'()[]")
            if c and c not in seen:
                seen.add(c)
                urls.append(c)
    return urls


def fetch_youtube_metadata(url: str) -> Dict[str, str]:
    """Quickly fetch video title, channel/uploader, thumbnail, and duration using yt-dlp."""
    env = _build_env()
    yt_dlp = VENV_PY.parent / "yt-dlp"
    cmd = [
        str(yt_dlp if yt_dlp.exists() else "yt-dlp"),
        "--ignore-config",
        "--no-playlist",
        "--dump-single-json",
        "--no-warnings",
        url,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=env)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "Could not fetch YouTube video metadata")
    info = json.loads(res.stdout)
    raw_title = (info.get("title") or "").strip()
    uploader = (info.get("artist") or info.get("channel") or info.get("uploader") or "").strip()
    track = (info.get("track") or "").strip()
    duration = int(info.get("duration") or 0)

    song_title = track or raw_title
    artist = uploader
    if not track and " - " in raw_title:
        parts = [p.strip() for p in raw_title.split(" - ", 1)]
        if len(parts) == 2 and len(parts[0]) <= 45:
            artist = parts[0]
            song_title = parts[1]
    song_title = re.sub(
        r"\s*[\(\[](?:official\s+(?:video|audio|music\s+video)|lyrics?|hd|4k|live|piano\s+cover|audio)[^\)\]]*[\)\]]",
        "",
        song_title,
        flags=re.IGNORECASE,
    ).strip()

    raw_tags = info.get("tags") or []
    tags_str = ", ".join(str(t).strip() for t in raw_tags[:18] if str(t).strip())
    raw_cats = info.get("categories") or []
    cats_str = ", ".join(str(c).strip() for c in raw_cats[:5] if str(c).strip())
    desc_str = re.sub(r"\s+", " ", (info.get("description") or "").strip())[:280]

    return {
        "video_id": info.get("id") or "",
        "raw_title": raw_title,
        "title": song_title or raw_title or "YouTube Piano Track",
        "artist": artist or "YouTube",
        "composer": artist or "Unknown",
        "duration_sec": str(duration),
        "thumbnail": info.get("thumbnail") or "",
        "tags": tags_str,
        "categories": cats_str,
        "description": desc_str,
    }


class ToolkitInstaller:
    """One-click local installer for the Python 3.11 + Demucs + Transkun + Kong + ffmpeg engine."""

    def __init__(
        self,
        on_update: Optional[Callable[[Dict[str, Any]], Awaitable[None]]] = None,
    ) -> None:
        self._on_update = on_update
        self._task: Optional[asyncio.Task] = None
        self.state: Dict[str, Any] = {
            "status": "idle",  # "idle" | "installing" | "done" | "failed"
            "progress": 0,
            "message": "",
            "error": "",
            "logs": [],
            "started_at": 0.0,
            "finished_at": 0.0,
        }

    def is_installing(self) -> bool:
        return self._task is not None and not self._task.done()

    def to_dict(self) -> Dict[str, Any]:
        return {
            **self.state,
            "logs": list(self.state["logs"][-120:]),
            "available": is_pipeline_available(),
        }

    async def _emit(self) -> None:
        if self._on_update:
            try:
                await self._on_update(self.to_dict())
            except Exception:
                pass

    def _append_log(self, line: str) -> None:
        clean = line.strip()
        if not clean:
            return
        self.state["logs"].append(clean)
        if len(self.state["logs"]) > 200:
            self.state["logs"] = self.state["logs"][-200:]

    async def start_install(self) -> Dict[str, Any]:
        if self.is_installing():
            return self.to_dict()
        self.state = {
            "status": "installing",
            "progress": 5,
            "message": "Preparing local YouTube transcription engine...",
            "error": "",
            "logs": [],
            "started_at": time.time(),
            "finished_at": 0.0,
        }
        await self._emit()
        self._task = asyncio.create_task(self._run_install())
        return self.to_dict()

    async def _run_cmd(self, cmd: List[str], env: Dict[str, str], label: str) -> None:
        self._append_log(f"$ {' '.join(cmd)}")
        await self._emit()
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
        )
        assert proc.stdout is not None
        last_emit = time.time()
        async for raw in proc.stdout:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            self._append_log(line)
            if time.time() - last_emit >= 0.4:
                last_emit = time.time()
                await self._emit()
        rc = await proc.wait()
        if rc != 0:
            tail = "\n".join(self.state["logs"][-8:])
            raise RuntimeError(f"{label} failed (exit {rc}): {tail}")

    async def _run_install(self) -> None:
        env = _build_env()
        scripts_dir = resolve_scripts_dir()
        req_file = scripts_dir / "requirements.txt"
        try:
            if not req_file.exists():
                raise RuntimeError(f"Missing bundled requirements.txt at {req_file}")

            CACHE_ROOT.mkdir(parents=True, exist_ok=True)

            # Step 1: Ensure uv (gives instant standalone Python 3.11 without Homebrew/sudo) or python3.11
            uv_bin = shutil.which("uv", path=env["PATH"])
            py311 = shutil.which("python3.11", path=env["PATH"])

            if not uv_bin and not py311:
                self.state["progress"] = 12
                self.state["message"] = "Installing lightweight uv Python manager (no Homebrew needed)..."
                await self._emit()
                await self._run_cmd(
                    ["/bin/bash", "-lc", "curl -LsSf https://astral.sh/uv/install.sh | sh"],
                    env,
                    "Install uv",
                )
                env = _build_env()
                uv_bin = shutil.which("uv", path=env["PATH"]) or os.path.expanduser("~/.local/bin/uv")

            # Step 2: Create Python 3.11 venv
            if not VENV_PY.exists():
                self.state["progress"] = 24
                self.state["message"] = "Creating isolated Python 3.11 environment..."
                await self._emit()
                if uv_bin and os.path.exists(uv_bin):
                    await self._run_cmd([uv_bin, "venv", "--python", "3.11", str(VENV_DIR)], env, "Create Python 3.11 venv")
                elif py311:
                    await self._run_cmd([py311, "-m", "venv", str(VENV_DIR)], env, "Create Python 3.11 venv")
                else:
                    raise RuntimeError("Could not locate Python 3.11 or uv installer.")

            # Step 3: Install PyTorch + Demucs + Transkun + Kong + yt-dlp + imageio-ffmpeg
            self.state["progress"] = 42
            self.state["message"] = "Downloading AI piano models & packages (PyTorch, Demucs, Transkun, yt-dlp)... this takes 1-3 minutes."
            await self._emit()
            if uv_bin and os.path.exists(uv_bin):
                await self._run_cmd(
                    [uv_bin, "pip", "install", "--python", str(VENV_PY), "-r", str(req_file)],
                    env,
                    "Install Python packages",
                )
            else:
                await self._run_cmd([str(VENV_PY), "-m", "pip", "install", "--upgrade", "pip"], env, "Upgrade pip")
                await self._run_cmd([str(VENV_PY), "-m", "pip", "install", "-r", str(req_file)], env, "Install Python packages")

            # Step 4: Ensure ffmpeg is available in venv/bin/ffmpeg
            self.state["progress"] = 74
            self.state["message"] = "Configuring audio decoder (ffmpeg)..."
            await self._emit()
            sys_ffmpeg = shutil.which("ffmpeg", path=env["PATH"])
            venv_ffmpeg = VENV_PY.parent / "ffmpeg"
            if not venv_ffmpeg.exists():
                if sys_ffmpeg:
                    try:
                        venv_ffmpeg.symlink_to(sys_ffmpeg)
                    except OSError:
                        pass
                else:
                    # Use bundled ffmpeg binary from imageio-ffmpeg
                    res = subprocess.run(
                        [str(VENV_PY), "-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"],
                        capture_output=True,
                        text=True,
                        env=env,
                        check=True,
                    )
                    ff_path = res.stdout.strip().splitlines()[-1]
                    if ff_path and os.path.exists(ff_path):
                        venv_ffmpeg.symlink_to(ff_path)
                        self._append_log(f"Linked bundled ffmpeg: {ff_path}")

            # Step 5: Pre-download & SHA-256 verify Kong high-res piano model weights (~170 MB)
            self.state["progress"] = 84
            self.state["message"] = "Downloading & verifying Kong piano transcription weights (~170 MB)..."
            await self._emit()
            kong_path = CACHE_ROOT / "kong.pth"
            await self._run_cmd(
                [
                    str(VENV_PY),
                    "-c",
                    f"import sys; sys.path.insert(0, {str(scripts_dir)!r}); from pathlib import Path; from performance import checkpoint; checkpoint(Path({str(kong_path)!r})); print('Kong model verified!')",
                ],
                env,
                "Download Kong checkpoint",
            )

            # Step 6: Final import sanity check
            self.state["progress"] = 95
            self.state["message"] = "Verifying installation..."
            await self._emit()
            await self._run_cmd(
                [
                    str(VENV_PY),
                    "-c",
                    "import torch, torchaudio, demucs.api, transkun, piano_transcription_inference, mido, soundfile, soxr; print('All models ready!')",
                ],
                env,
                "Verify model imports",
            )

            self.state["status"] = "done"
            self.state["progress"] = 100
            self.state["message"] = "Local YouTube transcription engine is installed and ready!"
            self.state["finished_at"] = time.time()
            await self._emit()
        except Exception as exc:
            self.state["status"] = "failed"
            self.state["error"] = str(exc)
            self.state["message"] = f"Setup failed: {exc}"
            self.state["finished_at"] = time.time()
            self._append_log(f"ERROR: {exc}")
            await self._emit()


class YouTubeIngestManager:
    """Sequential transcription queue for YouTube links and local audio or video."""

    def __init__(
        self,
        get_host: Callable[[], str],
        on_job_update: Optional[Callable[[Dict[str, Any]], Awaitable[None]]] = None,
        on_piano_uploaded: Optional[Callable[[str, str, Dict[str, Any]], Awaitable[Dict[str, Any]]]] = None,
    ) -> None:
        self._get_host = get_host
        self._on_job_update = on_job_update
        self._on_piano_uploaded = on_piano_uploaded
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self._order: List[str] = []  # newest first for UI display
        self._queue: List[str] = []  # FIFO job IDs waiting to run
        self._wake_event: Optional[asyncio.Event] = None
        self._worker_task: Optional[asyncio.Task] = None
        self._active_job_id: Optional[str] = None
        self._active_proc: Optional[asyncio.subprocess.Process] = None
        self._cancelled_ids: set[str] = set()
        WORK_ROOT.mkdir(parents=True, exist_ok=True)
        self._load_saved_jobs()

    def _jobs_file(self) -> Path:
        return WORK_ROOT / "jobs.json"

    def _load_saved_jobs(self) -> None:
        jf = self._jobs_file()
        if jf.exists():
            try:
                items = json.loads(jf.read_text())
                for j in items:
                    j.setdefault("logs", [])
                    j.setdefault("stage", j.get("status", "queued"))
                    j.setdefault("started_at", 0.0)
                    j.setdefault("needs_index", False)
                    j.setdefault("thumbnail", "")
                    j.setdefault("duration_sec", 0)
                    if j.get("status") in ACTIVE_STATUSES:
                        j["status"] = "failed"
                        j["stage"] = "failed"
                        j["error"] = "Interrupted by server restart. Click Retry to run again."
                        j["message"] = "Interrupted by server restart"
                    elif j.get("status") == "queued":
                        # Preserve queued items in FIFO order so they resume automatically
                        self._queue.append(j["id"])
                    self.jobs[j["id"]] = j
                    self._order.append(j["id"])
                # Reverse queue since _order is newest-first
                self._queue.reverse()
            except Exception:
                pass

    def _save_jobs(self) -> None:
        try:
            items = [self.jobs[jid] for jid in self._order if jid in self.jobs]
            # Keep every pending job and every failed import with a source available for retry.
            retained = [
                job for i, job in enumerate(items)
                if i < 80 or job["status"] in ("queued",) + ACTIVE_STATUSES
                or (job["status"] == "failed" and self.local_source(job) is not None)
                or (job["status"] == "done" and job.get("mac_only"))
            ]
            path = self._jobs_file()
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(retained, indent=2))
            temp.replace(path)
        except Exception:
            pass

    @staticmethod
    def local_source(job: Dict[str, Any]) -> Optional[Path]:
        # Older uploads also used an absolute path under uploaded_audio as their URL.
        path = Path(job.get("url", ""))
        if path.is_absolute() and path.parent == UPLOADED_AUDIO_DIR:
            return path
        return None

    def _remove_local_source(self, job: Dict[str, Any]) -> None:
        path = self.local_source(job)
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                self._log(job, f"Could not remove the temporary import: {exc}")

    def _serialize_job(self, job: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(job)
        local_path = self.local_source(job)
        if local_path is not None:
            out["source_filename"] = job.get("source_filename") or job["title"] or local_path.name
            out["url"] = out["source_filename"]
            out["can_retry"] = local_path.is_file()
        out["logs"] = list(job.get("logs", [])[-150:])
        if job.get("status") == "queued" and job["id"] in self._queue:
            out["queue_position"] = self._queue.index(job["id"]) + 1
        else:
            out["queue_position"] = 0
        return out

    def list_jobs(self) -> List[Dict[str, Any]]:
        return [self._serialize_job(self.jobs[jid]) for jid in self._order if jid in self.jobs]

    def active_count(self) -> int:
        return sum(
            1
            for j in self.jobs.values()
            if j.get("status") in ("queued",) + ACTIVE_STATUSES
        )

    def _ensure_worker(self) -> None:
        if self._wake_event is None:
            self._wake_event = asyncio.Event()
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._worker_loop())

    def _cleanup_stale_work_dirs(self) -> int:
        """Reclaim gigabytes of old WAV stems and downloaded audio left over from completed/failed jobs,
        while preserving tiny (~18 KB) final -ym4.MID copies in DATA_DIR/midi_vault."""
        ensure_vault_dir()
        if not WORK_ROOT.exists():
            return 0
        removed = 0
        for child in list(WORK_ROOT.iterdir()):
            if not child.is_dir():
                continue
            # Never touch the currently running job's scratch folder
            if self._active_job_id and child.name.startswith(self._active_job_id):
                continue
            try:
                for mid in child.glob("Delivery/*-ym4.MID"):
                    save_file_to_vault(mid, mid.name)
            except Exception:
                pass
            try:
                shutil.rmtree(child, ignore_errors=True)
                removed += 1
            except Exception:
                pass
        return removed

    async def start(self) -> None:
        try:
            self._cleanup_stale_work_dirs()
        except Exception:
            pass
        self._ensure_worker()
        if self._queue and self._wake_event is not None:
            self._wake_event.set()

    async def _emit(self, job: Dict[str, Any]) -> None:
        self._save_jobs()
        if self._on_job_update:
            try:
                await self._on_job_update(self._serialize_job(job))
            except Exception:
                pass

    def _log(self, job: Dict[str, Any], line: str) -> None:
        clean = line.strip()
        if not clean:
            return
        ts = time.strftime("%H:%M:%S")
        logs = job.setdefault("logs", [])
        logs.append(f"[{ts}] {clean}")
        if len(logs) > 250:
            job["logs"] = logs[-250:]

    async def start_job(
        self,
        url: str,
        title: str = "",
        artist: str = "",
        composer: str = "",
        solo: bool = False,
        target_folder: str = "YouTube Additions",
        playlist_id: Optional[int] = None,
        source_filename: str = "",
        mac_only: bool = False,
    ) -> Dict[str, Any]:
        if not is_pipeline_available():
            raise RuntimeError(
                "Set up the local transcription engine in Processing first."
            )
        jid = uuid.uuid4().hex[:10]
        clean_folder = sanitize_folder_name(target_folder or "YouTube Additions")
        job: Dict[str, Any] = {
            "id": jid,
            "url": url.strip(),
            "title": title.strip(),
            "artist": artist.strip(),
            "composer": composer.strip(),
            "solo": bool(solo),
            "target_folder": clean_folder,
            "mac_only": mac_only,
            "playlist_id": playlist_id,
            "status": "queued",
            "stage": "queued",
            "progress": 0,
            "message": "Waiting in queue...",
            "midi_filename": "",
            "song_uid": "",
            "needs_index": False,
            "thumbnail": "",
            "duration_sec": 0,
            "created_at": time.time(),
            "started_at": 0.0,
            "finished_at": 0.0,
            "error": "",
            "logs": [],
        }
        if source_filename:
            job["source_filename"] = source_filename
        self._log(job, f"Added to processing queue: {source_filename or job['url']}")
        self.jobs[jid] = job
        self._order.insert(0, jid)
        self._queue.append(jid)
        self._ensure_worker()
        await self._emit(job)
        if self._wake_event is not None:
            self._wake_event.set()
        return self._serialize_job(job)

    async def start_batch(
        self,
        raw_urls: str,
        solo: bool = False,
        target_folder: str = "YouTube Additions",
        playlist_id: Optional[int] = None,
        mac_only: bool = False,
    ) -> List[Dict[str, Any]]:
        urls = parse_youtube_urls(raw_urls)
        if not urls:
            raise RuntimeError("Paste at least one YouTube URL.")
        created: List[Dict[str, Any]] = []
        for u in urls:
            created.append(
                await self.start_job(
                    url=u,
                    solo=solo,
                    target_folder=target_folder,
                    playlist_id=playlist_id,
                    mac_only=mac_only,
                )
            )
        return created

    async def retry_job(self, jid: str) -> Dict[str, Any]:
        job = self.jobs.get(jid)
        if not job:
            raise KeyError("Job not found")
        if job["status"] in ("queued",) + ACTIVE_STATUSES:
            return self._serialize_job(job)
        local_path = self.local_source(job)
        if local_path is not None and not local_path.is_file():
            raise RuntimeError("The temporary import has been removed. Add the original file again.")
        self._cancelled_ids.discard(jid)
        job["status"] = "queued"
        job["stage"] = "queued"
        job["progress"] = 0
        job["error"] = ""
        job["message"] = "Re-queued for retry..."
        job["started_at"] = 0.0
        job["finished_at"] = 0.0
        job["needs_index"] = False
        self._log(job, "Re-queued by user for retry.")
        if jid not in self._queue:
            self._queue.append(jid)
        # Move to top of order
        if jid in self._order:
            self._order.remove(jid)
        self._order.insert(0, jid)
        self._ensure_worker()
        await self._emit(job)
        if self._wake_event is not None:
            self._wake_event.set()
        return self._serialize_job(job)

    @staticmethod
    def _cleanup_job_files(jid: str) -> None:
        """Delete temporary downloaded audio, Demucs stems, and work files for a job."""
        if not jid or not WORK_ROOT.exists():
            return
        for d in WORK_ROOT.glob(f"{jid}_*"):
            try:
                if d.is_dir():
                    shutil.rmtree(d, ignore_errors=True)
                else:
                    d.unlink(missing_ok=True)
            except Exception:
                pass

    @staticmethod
    def _kill_process_tree(proc: asyncio.subprocess.Process) -> None:
        """Terminate an active subprocess and its entire process group (yt-dlp, ffmpeg, demucs, torch)."""
        pid = proc.pid
        if not pid:
            return
        try:
            os.killpg(pid, signal.SIGTERM)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass

        async def _force_kill_if_alive() -> None:
            await asyncio.sleep(1.5)
            if proc.returncode is None:
                try:
                    os.killpg(pid, signal.SIGKILL)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass

        try:
            asyncio.create_task(_force_kill_if_alive())
        except Exception:
            pass

    async def cancel_or_delete_job(self, jid: str, remove_from_history: bool = True) -> bool:
        job = self.jobs.get(jid)
        if not job or job.get("sending_to_piano"):
            return False

        # Case 1: Waiting in queue
        if jid in self._queue:
            self._queue.remove(jid)
            self._cleanup_job_files(jid)
            self._remove_local_source(job)
            if remove_from_history:
                self.jobs.pop(jid, None)
                if jid in self._order:
                    self._order.remove(jid)
                self._save_jobs()
            else:
                job["status"] = "cancelled"
                job["stage"] = "cancelled"
                job["message"] = "Cancelled while waiting in queue"
                job["finished_at"] = time.time()
                self._log(job, "Cancelled by user.")
                await self._emit(job)
            for qid in list(self._queue):
                if qid in self.jobs:
                    await self._emit(self.jobs[qid])
            return True

        # Case 2: Currently running (even during metadata fetch before subprocess spawns)
        if self._active_job_id == jid or job.get("status") in ACTIVE_STATUSES:
            self._cancelled_ids.add(jid)
            job["status"] = "cancelled"
            job["stage"] = "cancelled"
            job["message"] = "Aborting and cleaning up temporary files..."
            self._log(job, "Abort requested by user.")
            if self._active_proc is not None:
                self._kill_process_tree(self._active_proc)
            self._remove_local_source(job)
            if remove_from_history:
                self.jobs.pop(jid, None)
                if jid in self._order:
                    self._order.remove(jid)
                self._save_jobs()
            else:
                await self._emit(job)
            self._cleanup_job_files(jid)
            return True

        # Case 3: Already finished / failed / cancelled -> delete from history & clean temp files
        self.jobs.pop(jid, None)
        if jid in self._order:
            self._order.remove(jid)
        self._cleanup_job_files(jid)
        self._remove_local_source(job)
        self._save_jobs()
        return True

    def clear_history(self) -> int:
        removed = 0
        for jid in list(self._order):
            j = self.jobs.get(jid)
            if j and j.get("status") in ("done", "failed", "cancelled") and not (
                j.get("status") == "done" and j.get("mac_only")
            ):
                self._remove_local_source(j)
                self.jobs.pop(jid, None)
                self._order.remove(jid)
                removed += 1
        self._save_jobs()
        return removed

    async def _worker_loop(self) -> None:
        if self._wake_event is None:
            self._wake_event = asyncio.Event()
        while True:
            while self._queue:
                jid = self._queue.pop(0)
                # Update queue positions for remaining waiting jobs
                for qid in list(self._queue):
                    if qid in self.jobs:
                        await self._emit(self.jobs[qid])
                job = self.jobs.get(jid)
                if not job or job.get("status") != "queued":
                    continue
                self._active_job_id = jid
                try:
                    with keep_mac_awake():
                        await self._run_job(jid)
                finally:
                    self._active_job_id = None
                    self._active_proc = None
            self._wake_event.clear()
            await self._wake_event.wait()

    async def _run_job(self, jid: str) -> None:
        job = self.jobs[jid]
        loop = asyncio.get_running_loop()
        scripts_dir = resolve_scripts_dir()
        env = _build_env()

        # Fresh empty output folder per attempt (transcribe.py requires an empty directory)
        attempt_dir = WORK_ROOT / f"{jid}_{int(time.time())}"
        attempt_dir.mkdir(parents=True, exist_ok=True)
        job["started_at"] = time.time()

        try:
            # Step 1: Metadata lookup (skip if local uploaded audio file)
            local_path = self.local_source(job)
            is_local_file = local_path is not None
            if local_path is not None and not local_path.is_file():
                raise RuntimeError("The temporary import is missing. Add the original file again.")
            job["status"] = "downloading"
            job["stage"] = "downloading"
            job["progress"] = 8
            job["message"] = "Preparing local audio file..." if is_local_file else "Downloading info from YouTube..."
            self._log(job, job["message"])
            await self._emit(job)

            if not is_local_file and (not job["title"] or not job["composer"] or not job["thumbnail"]):
                try:
                    meta = await loop.run_in_executor(None, fetch_youtube_metadata, job["url"])
                    if not job["title"]:
                        job["title"] = meta["title"]
                    if not job["artist"]:
                        job["artist"] = meta["artist"]
                    if not job["composer"]:
                        job["composer"] = meta["composer"] or job["artist"]
                    if meta.get("thumbnail"):
                        job["thumbnail"] = meta["thumbnail"]
                    if meta.get("raw_title"):
                        job["raw_title"] = meta["raw_title"]
                    if meta.get("tags"):
                        job["tags"] = meta["tags"]
                    if meta.get("categories"):
                        job["categories"] = meta["categories"]
                    if meta.get("description"):
                        job["description"] = meta["description"]
                    if meta.get("duration_sec"):
                        try:
                            job["duration_sec"] = int(meta["duration_sec"])
                        except ValueError:
                            pass
                    self._log(job, f"Title: {job['title']} | Artist: {job['artist']}")
                    await self._emit(job)
                except Exception as meta_err:
                    self._log(job, f"Metadata preview note: {meta_err}")

            if job.get("status") == "cancelled" or jid in self._cancelled_ids:
                self._cleanup_job_files(jid)
                return

            # Step 1.5: Ensure deno JS runtime and up-to-date yt-dlp[default] (with yt-dlp-ejs) are installed in VENV_PY
            if not is_local_file and VENV_PY.exists():
                need_deno = not (VENV_PY.parent / "deno").exists()
                need_ytdlp = not (VENV_PY.parent / "yt-dlp").exists()
                need_ejs = not (VENV_PY.parent.parent / "lib").exists() or not list(
                    (VENV_PY.parent.parent / "lib").glob("python*/site-packages/yt_dlp_ejs")
                )
                if need_deno or need_ytdlp or need_ejs:
                    try:
                        self._log(job, "Updating yt-dlp[default] + Deno JS runtime for reliable YouTube downloads (one-time)...")
                        await self._emit(job)
                        uv_bin = shutil.which("uv", path=env["PATH"])
                        if uv_bin:
                            dcmd = [uv_bin, "pip", "install", "--python", str(VENV_PY), "--upgrade", "yt-dlp[default]", "deno"]
                        else:
                            dcmd = [str(VENV_PY), "-m", "pip", "install", "--quiet", "--upgrade", "yt-dlp[default]", "deno"]
                        dproc = await asyncio.create_subprocess_exec(
                            *dcmd,
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.STDOUT,
                            env=env,
                        )
                        await dproc.communicate()
                        self._log(job, "yt-dlp[default] + Deno JS runtime ready.")
                    except Exception as deno_err:
                        self._log(job, f"yt-dlp/Deno update note: {deno_err}")

            # Step 2: Run transcribe.py (download -> decode -> Demucs stem split -> Transkun -> Kong -> PIANO.MID)
            job["status"] = "downloading"
            job["stage"] = "downloading"
            job["progress"] = 14
            job["message"] = "Downloading audio from YouTube..." if not is_local_file else "Decoding audio file..."
            self._log(job, job["message"])
            await self._emit(job)

            kong_ckpt = CACHE_ROOT / "kong.pth"
            cmd = [
                str(VENV_PY),
                str(scripts_dir / "transcribe.py"),
                job["url"],
                str(attempt_dir),
                "--kong",
                str(kong_ckpt),
            ]
            if job["solo"]:
                cmd.append("--solo")

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
                start_new_session=True,
            )
            self._active_proc = proc
            assert proc.stdout is not None
            last_emit = time.time()
            async for raw_line in proc.stdout:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                self._log(job, line)
                low = line.lower()
                changed = False
                if "downloading audio" in low:
                    job["status"] = "downloading"
                    job["stage"] = "downloading"
                    job["progress"] = max(job["progress"], 18)
                    job["message"] = "Downloading audio from YouTube..."
                    changed = True
                elif "decoding stereo audio" in low:
                    job["status"] = "downloading"
                    job["stage"] = "downloading"
                    job["progress"] = max(job["progress"], 24)
                    job["message"] = "Decoding stereo audio..."
                    changed = True
                elif "separating piano" in low or "demucs" in low:
                    job["status"] = "separating"
                    job["stage"] = "separating"
                    job["progress"] = max(job["progress"], 34)
                    job["message"] = "Stemming: isolating piano part with Demucs..."
                    changed = True
                elif "transcribing with transkun" in low:
                    job["status"] = "transcribing"
                    job["stage"] = "transcribing"
                    job["progress"] = max(job["progress"], 54)
                    job["message"] = "Processing: transcribing notes & sustain pedal (Transkun)..."
                    changed = True
                elif "kong model" in low or "cross-checking" in low:
                    job["status"] = "refining"
                    job["stage"] = "refining"
                    job["progress"] = max(job["progress"], 72)
                    job["message"] = "Processing: refining key attacks & dynamics (Kong)..."
                    changed = True
                elif "combining model outputs" in low or "exporting midi" in low:
                    job["status"] = "refining"
                    job["stage"] = "refining"
                    job["progress"] = max(job["progress"], 82)
                    job["message"] = "Combining models and exporting piano MIDI..."
                    changed = True

                if changed or (time.time() - last_emit >= 1.0):
                    last_emit = time.time()
                    await self._emit(job)

            rc = await proc.wait()
            self._active_proc = None
            if job.get("status") == "cancelled" or jid in self._cancelled_ids:
                self._cleanup_job_files(jid)
                if jid in self.jobs:
                    job["message"] = "Aborted and cleaned up"
                    job["finished_at"] = time.time()
                    await self._emit(job)
                return

            piano_mid = attempt_dir / "PIANO.MID"
            if rc != 0 or not piano_mid.exists():
                recent_logs = job.get("logs", [])[-25:]
                reason = ""
                for ln in reversed(recent_logs):
                    low_ln = ln.lower()
                    if "youtube download failed:" in low_ln or "http error" in low_ln or "error:" in low_ln or "runtimeerror:" in low_ln:
                        reason = re.sub(r"^\[\d{2}:\d{2}:\d{2}\]\s*", "", ln).strip()
                        break
                tail = "\n".join(recent_logs[-8:])
                headline = f"Transcription failed: {reason}" if reason else f"Transcription failed (exit {rc})"
                raise RuntimeError(f"{headline}\n{tail}")

            # Step 3: Package into verified 2-hand Disklavier Mark IV -ym4.MID
            job["status"] = "packaging"
            job["stage"] = "packaging"
            job["progress"] = 88
            job["message"] = "Formatting two-hand Disklavier Mark IV file (-ym4.MID)..."
            self._log(job, job["message"])
            await self._emit(job)

            delivery_dir = attempt_dir / "Delivery"
            delivery_dir.mkdir(exist_ok=True)
            pkg_cmd = [
                str(VENV_PY),
                str(scripts_dir / "mark_iv.py"),
                str(piano_mid),
                "--composer",
                job["composer"] or job["artist"] or "Unknown",
                "--title",
                job["title"] or "Untitled",
                "--output",
                str(delivery_dir),
            ]
            pkg_proc = await asyncio.create_subprocess_exec(
                *pkg_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
                start_new_session=True,
            )
            self._active_proc = pkg_proc
            pkg_out, _ = await pkg_proc.communicate()
            self._active_proc = None
            pkg_text = pkg_out.decode("utf-8", errors="replace").strip()
            if pkg_text:
                for pline in pkg_text.splitlines():
                    self._log(job, pline)
            if pkg_proc.returncode != 0:
                raise RuntimeError(f"Mark IV packaging failed:\n{pkg_text}")

            ym4_files = list(delivery_dir.glob("*-ym4.MID"))
            if not ym4_files:
                raise RuntimeError("No -ym4.MID file produced by mark_iv.py")
            ym4_path = ym4_files[0]
            job["midi_filename"] = ym4_path.name
            # Ensure exact duration is recorded on the job for the player scrubber
            if not job.get("duration_sec"):
                try:
                    src_json = attempt_dir / "Reference" / "Source.json"
                    if src_json.exists():
                        sec = float(json.loads(src_json.read_text()).get("seconds") or 0)
                        if sec > 0:
                            job["duration_sec"] = int(round(sec))
                except Exception:
                    pass
            if not job.get("duration_sec"):
                dur_ms = compute_midi_duration_ms(ym4_path.read_bytes())
                if dur_ms > 0:
                    job["duration_sec"] = int(round(dur_ms / 1000.0))

            # Save the result before sending it or cleaning up the working files.
            filename = conversion_filename(ym4_path, jid)
            job["midi_filename"] = save_file_to_vault(ym4_path, filename)
            if not job["midi_filename"]:
                raise RuntimeError("Could not save the converted MIDI to the Mac vault.")

            if job.get("mac_only"):
                job["message"] = "Saved on this Mac. Download the MIDI or send it to your piano."
            else:
                job["status"] = "uploading"
                job["stage"] = "uploading"
                job["progress"] = 94
                job["message"] = f"Sending {filename} to your Disklavier over Wi-Fi..."
                self._log(job, job["message"])
                await self._emit(job)

                uploaded_fname = await asyncio.to_thread(
                    upload_midi_file, self._get_host(), ym4_path, job["target_folder"], filename
                )
                self._log(job, f"Uploaded to piano folder '{job['target_folder']}/{uploaded_fname}'")
                if self._on_piano_uploaded:
                    result = await self._on_piano_uploaded(job["target_folder"], uploaded_fname, job)
                    job["song_uid"] = result.get("song_uid", "")
                    job["needs_index"] = not bool(job["song_uid"])

                if job["needs_index"]:
                    job["message"] = "Uploaded to piano. Play will finish indexing if needed."
                else:
                    job["message"] = f"Ready to play on your Disklavier! ({uploaded_fname})"

            self._remove_local_source(job)
            job["status"] = "done"
            job["stage"] = "done"
            job["progress"] = 100
            job["finished_at"] = time.time()
            self._log(job, job["message"])
            await self._emit(job)
        except Exception as exc:
            if job.get("status") == "cancelled" or jid in self._cancelled_ids:
                self._cleanup_job_files(jid)
                if jid in self.jobs:
                    job["finished_at"] = time.time()
                    await self._emit(job)
                return
            job["status"] = "failed"
            job["stage"] = "failed"
            job["error"] = str(exc)
            first_line = str(exc).splitlines()[0] if str(exc) else "Unknown error"
            job["message"] = first_line[:180]
            job["finished_at"] = time.time()
            self._log(job, f"ERROR: {exc}")
            await self._emit(job)
        finally:
            # Always clean up downloaded audio, uncompressed Demucs WAV stems (~350MB-2GB/song),
            # and intermediate artifacts once transcription finishes, fails, or is cancelled.
            try:
                shutil.rmtree(attempt_dir, ignore_errors=True)
            except Exception:
                pass
            if jid in self._cancelled_ids:
                self._remove_local_source(job)
                self._cancelled_ids.discard(jid)
