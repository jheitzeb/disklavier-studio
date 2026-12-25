"""Self-updater for Disklavier Studio using public GitHub Releases (jheitzeb/disklavier-studio)."""

from __future__ import annotations

import asyncio
import datetime
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Optional

from .db import LibraryDB

GITHUB_REPO = os.environ.get("DISKLAVIER_GITHUB_REPO", "jheitzeb/disklavier-studio")
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
CHECK_INTERVAL_SEC = 6 * 3600  # 6 hours

APP_ROOT = Path(__file__).resolve().parent.parent


def _load_build_info() -> Dict[str, str]:
    info = {"version": "v1.0.10", "commit": "dev", "built_at": ""}
    try:
        from . import _build_info  # type: ignore

        info["version"] = getattr(_build_info, "BUILD_VERSION", info["version"])
        info["commit"] = getattr(_build_info, "BUILD_COMMIT", info["commit"])
        info["built_at"] = getattr(_build_info, "BUILD_TIME", info["built_at"])
    except Exception:
        pass
    # If running from a live git checkout, read HEAD commit for display
    if (APP_ROOT / ".git").exists():
        try:
            sha = subprocess.check_output(
                ["git", "-C", str(APP_ROOT), "rev-parse", "--short", "HEAD"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=3,
            ).strip()
            if sha:
                info["commit"] = sha
        except Exception:
            pass
    return info


def _parse_iso(ts: str) -> float:
    if not ts:
        return 0.0
    try:
        s = ts.strip().replace("Z", "+00:00")
        return datetime.datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


def _fetch_latest_release_sync() -> Dict[str, Any]:
    req = urllib.request.Request(
        RELEASES_API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "Disklavier-Studio-Updater/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))

    tag = (data.get("tag_name") or "").strip()
    release_name = (data.get("name") or "").strip() or f"Disklavier Studio {tag}".strip()
    release_notes = (data.get("body") or "").strip()
    html_url = (data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases").strip()
    published_at = (data.get("published_at") or "").strip()
    dmg_url = ""
    dmg_name = ""
    dmg_updated_at = published_at
    dmg_size = 0
    for asset in data.get("assets") or []:
        name = asset.get("name") or ""
        if name.lower().endswith(".dmg"):
            dmg_url = asset.get("browser_download_url") or ""
            dmg_name = name
            dmg_updated_at = asset.get("updated_at") or published_at
            dmg_size = int(asset.get("size") or 0)
            break

    return {
        "tag": tag,
        "release_name": release_name,
        "release_notes": release_notes,
        "html_url": html_url,
        "dmg_url": dmg_url,
        "dmg_name": dmg_name,
        "updated_at": dmg_updated_at,
        "size": dmg_size,
    }


def _download_file_sync(url: str, dest: Path) -> None:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Disklavier-Studio-Updater/1.0"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out)


class AppUpdater:
    """Checks GitHub Releases periodically and can download + apply macOS updates cleanly when idle."""

    def __init__(
        self,
        db: LibraryDB,
        is_busy_fn: Callable[[], bool],
        on_update: Optional[Callable[[Dict[str, Any]], Awaitable[None]]] = None,
    ) -> None:
        self.db = db
        self._is_busy = is_busy_fn
        self._on_update = on_update
        self._build = _load_build_info()
        self._is_dev_checkout = (APP_ROOT / ".git").exists()
        self._bg_task: Optional[asyncio.Task] = None
        self._applying = False
        self._first_seen_update_tag: str = ""
        self.state: Dict[str, Any] = {
            "current_version": self._build["version"],
            "current_commit": self._build["commit"],
            "built_at": self._build["built_at"],
            "is_dev_checkout": self._is_dev_checkout,
            "auto_update": self._read_auto_update_setting(),
            "checking": False,
            "applying": False,
            "update_available": False,
            "latest_tag": "",
            "release_name": "",
            "release_notes": "",
            "latest_updated_at": "",
            "dmg_url": "",
            "release_url": f"https://github.com/{GITHUB_REPO}/releases",
            "last_checked_at": 0.0,
            "status_message": "",
            "error": "",
        }

    async def _emit(self) -> None:
        if self._on_update:
            try:
                await self._on_update(self.to_dict())
            except Exception:
                pass

    def _read_auto_update_setting(self) -> bool:
        raw = self.db.get_setting("auto_update_github", "")
        if raw in ("1", "true", "yes"):
            return True
        if raw in ("0", "false", "no"):
            return False
        # Default ON for installed Macs, OFF for developer git checkouts
        return not self._is_dev_checkout

    def set_auto_update(self, enabled: bool) -> Dict[str, Any]:
        self.db.set_setting("auto_update_github", "1" if enabled else "0")
        self.state["auto_update"] = bool(enabled)
        return self.to_dict()

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.state)

    def start(self) -> None:
        if self._bg_task is None or self._bg_task.done():
            self._bg_task = asyncio.create_task(self._background_loop())

    async def stop(self) -> None:
        if self._bg_task and not self._bg_task.done():
            self._bg_task.cancel()
            try:
                await self._bg_task
            except asyncio.CancelledError:
                pass

    async def _background_loop(self) -> None:
        # Check promptly after startup so the user sees an in-app alert + What's New right away.
        # On the first sighting of a new release, notify in-app so the user can review What's New & click Update;
        # on subsequent idle checks (6h later), auto-install silently if auto_update is enabled.
        await asyncio.sleep(12)
        while True:
            try:
                res = await self.check_for_updates()
                if res.get("update_available") and not self._is_dev_checkout:
                    tag_key = f"{res.get('latest_tag')}:{res.get('latest_updated_at')}"
                    if self._first_seen_update_tag == tag_key:
                        if self.state["auto_update"] and not self._is_busy():
                            await self.apply_update()
                    else:
                        self._first_seen_update_tag = tag_key
            except asyncio.CancelledError:
                break
            except Exception:
                pass
            await asyncio.sleep(CHECK_INTERVAL_SEC)

    async def check_for_updates(self) -> Dict[str, Any]:
        if self.state["checking"]:
            return self.to_dict()
        self.state["checking"] = True
        self.state["error"] = ""
        try:
            loop = asyncio.get_running_loop()
            rel = await loop.run_in_executor(None, _fetch_latest_release_sync)
            self.state["latest_tag"] = rel["tag"]
            self.state["release_name"] = rel["release_name"]
            self.state["release_notes"] = rel["release_notes"]
            self.state["latest_updated_at"] = rel["updated_at"]
            self.state["dmg_url"] = rel["dmg_url"]
            self.state["release_url"] = rel["html_url"]
            self.state["last_checked_at"] = time.time()

            installed_ts_str = self.db.get_setting("installed_release_updated_at", "")
            remote_ts = _parse_iso(rel["updated_at"])
            built_ts = _parse_iso(self._build.get("built_at", ""))
            installed_ts = _parse_iso(installed_ts_str)
            baseline_ts = max(built_ts, installed_ts)

            is_newer = False
            if rel["dmg_url"]:
                if baseline_ts <= 0:
                    # Legacy install without build timestamp -> update available if not yet recorded
                    is_newer = rel["updated_at"] != installed_ts_str
                else:
                    # Allow 120s grace window for build -> upload timing on the same commit
                    is_newer = (remote_ts > baseline_ts + 120.0) and (rel["updated_at"] != installed_ts_str)

            self.state["update_available"] = bool(is_newer)
            if is_newer:
                self.state["status_message"] = f"Update available ({rel['tag'] or 'latest'}) from GitHub"
            else:
                self.state["status_message"] = "Up to date"
        except Exception as exc:
            self.state["error"] = f"Update check failed: {exc}"
        finally:
            self.state["checking"] = False
            await self._emit()
        return self.to_dict()

    async def apply_update(self) -> Dict[str, Any]:
        if self._applying:
            return self.to_dict()
        if self._is_dev_checkout:
            self.state["error"] = "Running from a Git developer checkout; use git pull instead."
            return self.to_dict()
        if not self.state.get("dmg_url"):
            await self.check_for_updates()
        dmg_url = self.state.get("dmg_url") or ""
        if not dmg_url:
            self.state["error"] = "No macOS DMG release found on GitHub."
            return self.to_dict()

        self._applying = True
        self.state["applying"] = True
        self.state["error"] = ""
        self.state["status_message"] = "Downloading latest Disklavier Studio from GitHub..."
        await self._emit()

        loop = asyncio.get_running_loop()
        tmp_dir = Path(tempfile.mkdtemp(prefix="disklavier-update-"))
        dmg_path = tmp_dir / "Disklavier-Studio-latest.dmg"
        mount_dir = tmp_dir / "mnt"
        mount_dir.mkdir(exist_ok=True)
        mounted = False

        try:
            await loop.run_in_executor(None, _download_file_sync, dmg_url, dmg_path)
            if not dmg_path.exists() or dmg_path.stat().st_size < 100_000:
                raise RuntimeError("Downloaded DMG appears incomplete.")

            self.state["status_message"] = "Mounting and verifying update..."
            res = await loop.run_in_executor(
                None,
                lambda: subprocess.run(
                    ["hdiutil", "attach", str(dmg_path), "-nobrowse", "-readonly", "-mountpoint", str(mount_dir)],
                    capture_output=True,
                    text=True,
                    timeout=30,
                ),
            )
            if res.returncode != 0:
                raise RuntimeError(f"Could not mount DMG: {res.stderr.strip()}")
            mounted = True

            new_app = mount_dir / "Disklavier Studio.app"
            embedded_app = new_app / "Contents" / "Resources" / "app"
            if not (embedded_app / "backend" / "serve.py").exists():
                raise RuntimeError("Update DMG is missing expected app bundle contents.")

            # Stage a detached helper script that replaces /Applications/Disklavier Studio.app
            # (and syncs backend/tools/frontend into ~/.disklavier-studio-dir if used) then relaunches!
            staged_app = tmp_dir / "Disklavier Studio.app"
            await loop.run_in_executor(
                None,
                lambda: subprocess.run(["ditto", str(new_app), str(staged_app)], check=True, timeout=60),
            )

            await loop.run_in_executor(
                None,
                lambda: subprocess.run(["hdiutil", "detach", str(mount_dir), "-quiet"], timeout=20),
            )
            mounted = False

            # Record installed release timestamp before relaunching so we don't loop
            if self.state.get("latest_updated_at"):
                self.db.set_setting("installed_release_updated_at", self.state["latest_updated_at"])

            # Detect optional external dir pointer (~/.disklavier-studio-dir, e.g. /Applications/disklavier-app)
            ext_dir = ""
            dot_file = Path.home() / ".disklavier-studio-dir"
            if dot_file.exists():
                cand = dot_file.read_text(encoding="utf-8", errors="ignore").strip()
                if cand and Path(cand).is_dir() and not (Path(cand) / ".git").exists():
                    ext_dir = cand

            helper_sh = tmp_dir / "apply_update.sh"
            helper_sh.write_text(
                f"""#!/bin/bash
set -e
sleep 1.2
pkill -f "Disklavier Studio.app/Contents/MacOS/Disklavier Studio" 2>/dev/null || true
pkill -f "backend.serve" 2>/dev/null || true
sleep 1.0
pkill -9 -f "Disklavier Studio.app/Contents/MacOS/Disklavier Studio" 2>/dev/null || true
pkill -9 -f "backend.serve" 2>/dev/null || true
sleep 0.4
rm -rf "/Applications/Disklavier Studio.app"
ditto "{staged_app}" "/Applications/Disklavier Studio.app"
xattr -dr com.apple.quarantine "/Applications/Disklavier Studio.app" 2>/dev/null || true
if [ -n "{ext_dir}" ] && [ -d "{ext_dir}" ]; then
  SRC="/Applications/Disklavier Studio.app/Contents/Resources/app"
  cp -R "$SRC/backend" "$SRC/tools" "{ext_dir}/"
  rm -rf "{ext_dir}/frontend/dist"
  mkdir -p "{ext_dir}/frontend"
  cp -R "$SRC/frontend/dist" "{ext_dir}/frontend/"
  cp "$SRC/requirements.txt" "{ext_dir}/requirements.txt" 2>/dev/null || true
fi
open "/Applications/Disklavier Studio.app"
rm -rf "{tmp_dir}"
""",
                encoding="utf-8",
            )
            os.chmod(helper_sh, 0o755)

            self.state["status_message"] = "Installing update and restarting Disklavier Studio..."
            self.state["update_available"] = False
            await self._emit()
            subprocess.Popen(
                ["/bin/bash", str(helper_sh)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return self.to_dict()
        except Exception as exc:
            self.state["error"] = f"Update failed: {exc}"
            self.state["status_message"] = ""
            if mounted:
                try:
                    subprocess.run(["hdiutil", "detach", str(mount_dir), "-force", "-quiet"], timeout=15)
                except Exception:
                    pass
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return self.to_dict()
        finally:
            self._applying = False
            self.state["applying"] = False
