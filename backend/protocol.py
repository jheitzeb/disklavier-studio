"""Async TCP/XML control client and UPnP discovery for Yamaha Disklavier Mark IV."""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import hashlib
import os
import re
import socket
import time
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional
from xml.sax.saxutils import escape

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

DISKLAVIER_TCP_PORT = 3191
DEFAULT_RC_PASSWORD = "prc"


def openssl_evp_bytes_to_key(password_bytes: bytes, salt: bytes, key_len: int = 16, iv_len: int = 16):
    d = b""
    prev = b""
    while len(d) < key_len + iv_len:
        prev = hashlib.md5(prev + password_bytes + salt).digest()
        d += prev
    return d[:key_len], d[key_len : key_len + iv_len]


def encrypt_rc_challenge(challenge: str, password: str = DEFAULT_RC_PASSWORD) -> str:
    if not challenge or len(challenge) < 50:
        return ""
    tbl = "0123456789abcdefghijklmnopqrstuvwxyz"
    ch = challenge[49].lower()
    start = tbl.index(ch) if ch in tbl else 0
    plain = challenge[start : start + 10].encode("ascii")
    key_txt = challenge[30:40]
    salt = os.urandom(8)
    key, iv = openssl_evp_bytes_to_key((password + key_txt).encode("ascii"), salt, 16, 16)
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plain) + padder.finalize()
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    enc = cipher.encryptor()
    ct = enc.update(padded) + enc.finalize()
    return base64.b64encode(b"Salted__" + salt + ct).decode("ascii")


def _get_local_ipv4() -> str:
    """Return primary LAN IPv4 address (e.g. 192.168.1.25) without requiring internet."""
    for target in ("192.168.1.1", "10.0.0.1", "172.16.0.1", "1.1.1.1"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((target, 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith("127.") and not ip.startswith("100."):
                return ip
        except Exception:
            continue
    return ""


def _probe_disklavier_ip(ip: str, timeout: float = 0.45) -> Optional[Dict[str, str]]:
    """Fast check whether a host has Disklavier port 3191 open and responds with rc_certificate."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        if s.connect_ex((ip, DISKLAVIER_TCP_PORT)) != 0:
            return None
    finally:
        s.close()

    # Verify UPnP XML or port 3191 rc_certificate handshake
    friendly_name = "Disklavier Mark IV"
    model_name = "Disklavier MarkIV"
    try:
        with urllib.request.urlopen(f"http://{ip}:49153/gatedesc.xml", timeout=1.5) as r:
            xml_text = r.read().decode("utf-8", errors="ignore")
        if "YAMAHA" in xml_text.upper() or "DISKLAVIER" in xml_text.upper() or "DKV" in xml_text.upper():
            fn = re.search(r"<friendlyName>(.*?)</friendlyName>", xml_text)
            mn = re.search(r"<modelName>(.*?)</modelName>", xml_text)
            return {
                "ip": ip,
                "friendly_name": fn.group(1).strip() if fn else friendly_name,
                "model_name": mn.group(1).strip() if mn else model_name,
            }
    except Exception:
        pass

    try:
        s2 = socket.create_connection((ip, DISKLAVIER_TCP_PORT), timeout=1.5)
        s2.settimeout(1.5)
        s2.sendall(b'<rc_status rc="TRC-100" version="1130" />\n')
        data = s2.recv(1024).decode("utf-8", errors="ignore")
        s2.close()
        if "rc_certificate" in data or "rcs_status" in data:
            return {"ip": ip, "friendly_name": friendly_name, "model_name": model_name}
    except Exception:
        pass
    return None


def scan_subnet_for_disklavier(hint_ip: str = "") -> Optional[Dict[str, str]]:
    """Fast parallel /24 subnet scan on TCP port 3191 (takes ~1s) as a bulletproof fallback to SSDP."""
    if hint_ip:
        direct = _probe_disklavier_ip(hint_ip, 0.7)
        if direct:
            return direct

    prefixes: List[str] = []
    lan_ip = _get_local_ipv4()
    for ip in (lan_ip, hint_ip):
        if ip and ip.count(".") == 3:
            pfx = ".".join(ip.split(".")[:3])
            if pfx not in prefixes and not pfx.startswith(("127.", "100.")):
                prefixes.append(pfx)
    if not prefixes:
        return None

    for pfx in prefixes:
        candidates = [f"{pfx}.{i}" for i in range(1, 255) if f"{pfx}.{i}" != hint_ip]
        with concurrent.futures.ThreadPoolExecutor(max_workers=96) as ex:
            for res in ex.map(lambda ip: _probe_disklavier_ip(ip, 0.45), candidates):
                if res:
                    return res
    return None


def discover_disklavier_upnp(timeout: float = 2.5, hint_ip: str = "") -> Optional[Dict[str, str]]:
    """Locate a Yamaha Disklavier on the local network via SSDP M-SEARCH, with automatic /24 port-3191 fallback."""
    msg = (
        "M-SEARCH * HTTP/1.1\r\n"
        "HOST: 239.255.255.250:1900\r\n"
        'MAN: "ssdp:discover"\r\n'
        "MX: 2\r\n"
        "ST: ssdp:all\r\n"
        "\r\n"
    ).encode("ascii")

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.settimeout(timeout)
    try:
        lan_ip = _get_local_ipv4()
        if lan_ip:
            try:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(lan_ip))
            except OSError:
                pass
        sock.sendto(msg, ("239.255.255.250", 1900))
        deadline = time.time() + timeout
        seen = set()
        while time.time() < deadline:
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                break
            text = data.decode(errors="ignore")
            loc = next((l.split(":", 1)[1].strip() for l in text.splitlines() if l.lower().startswith("location:")), "")
            if not loc or loc in seen:
                continue
            seen.add(loc)
            try:
                with urllib.request.urlopen(loc, timeout=2.0) as r:
                    xml_text = r.read().decode("utf-8", errors="ignore")
                if "YAMAHA" in xml_text.upper() and ("DISKLAVIER" in xml_text.upper() or "DKV" in xml_text.upper()):
                    fn = re.search(r"<friendlyName>(.*?)</friendlyName>", xml_text)
                    mn = re.search(r"<modelName>(.*?)</modelName>", xml_text)
                    return {
                        "ip": addr[0],
                        "friendly_name": fn.group(1).strip() if fn else "Disklavier",
                        "model_name": mn.group(1).strip() if mn else "Disklavier MarkIV",
                    }
            except Exception:
                continue
    except OSError:
        # Multicast blocked or unavailable on this host; fall through to direct TCP subnet scan
        pass
    finally:
        sock.close()

    # Fallback: fast parallel subnet scan for port 3191
    return scan_subnet_for_disklavier(hint_ip=hint_ip)


@dataclass
class PianoState:
    connected: bool = False
    authenticated: bool = False
    ip: str = ""
    friendly_name: str = "Disklavier Mark IV"
    model_name: str = "Disklavier MarkIV"
    power: str = "on"  # "on" | "standby"
    playback_status: str = "stop"  # "play" | "pause" | "stop" | "load" | "loaded" | "loading"
    source_id: str = ""
    album_id: int = 0
    sel_song_no: int = 0
    song_id: int = 0
    time_ms: int = 0
    quiet_mode: str = "acoustic"  # "acoustic" | "quiet"
    volumes: Dict[str, int] = field(
        default_factory=lambda: {
            "main_acoustic": 60,
            "main_quiet": 12,
            "main_headphone": 80,
            "voice": 100,
            "tg": 100,
            "audio": 64,
            "mic": 0,
        }
    )
    playfunc: Dict[str, Any] = field(
        default_factory=lambda: {
            "trans": 0,
            "repeat": "off",
            "tempo": 100,
            "right_hand": True,
            "left_hand": True,
            "pedal": True,
            "accompaniment": True,
        }
    )
    last_message: str = ""
    last_error: str = ""
    scanning: bool = False
    last_updated: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "connected": self.connected,
            "authenticated": self.authenticated,
            "ip": self.ip,
            "friendly_name": self.friendly_name,
            "model_name": self.model_name,
            "power": self.power,
            "playback_status": self.playback_status,
            "source_id": self.source_id,
            "album_id": self.album_id,
            "sel_song_no": self.sel_song_no,
            "song_id": self.song_id,
            "time_ms": self.time_ms,
            "quiet_mode": self.quiet_mode,
            "volumes": dict(self.volumes),
            "playfunc": dict(self.playfunc),
            "last_message": self.last_message,
            "last_error": self.last_error,
            "scanning": self.scanning,
            "last_updated": self.last_updated,
        }


class DisklavierClient:
    """Manages persistent TCP/XML connection to the Disklavier Mark IV."""

    def __init__(
        self,
        host: str,
        password: str = DEFAULT_RC_PASSWORD,
        on_state_change: Optional[Callable[[Dict[str, Any]], Awaitable[None]]] = None,
        on_track_finished: Optional[Callable[[], Awaitable[None]]] = None,
        on_host_discovered: Optional[Callable[[str, str, str], Awaitable[None]]] = None,
        on_authenticated: Optional[Callable[[], Awaitable[None]]] = None,
        on_network_db_changed: Optional[Callable[[], Awaitable[None]]] = None,
    ) -> None:
        self.host = host
        self.password = password
        self.state = PianoState(ip=host)
        self._on_state_change = on_state_change
        self._on_track_finished = on_track_finished
        self._on_host_discovered = on_host_discovered
        self._on_authenticated = on_authenticated
        self._on_network_db_changed = on_network_db_changed
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._write_lock: Optional[asyncio.Lock] = None
        self._stop_event: Optional[asyncio.Event] = None
        self._wake_event: Optional[asyncio.Event] = None
        self._runner_task: Optional[asyncio.Task] = None
        self._keepalive_task: Optional[asyncio.Task] = None
        self._auto_play_on_loaded = False
        self._manual_stop_at = 0.0
        self._last_play_time_ms = 0
        self._was_playing = False
        self._fileman_event: Optional[asyncio.Event] = None
        self._last_box_ok_event: Optional[asyncio.Event] = None

    def _ensure_primitives(self) -> None:
        """Create asyncio primitives lazily inside the active event loop (Python 3.9 safe)."""
        if self._write_lock is None:
            self._write_lock = asyncio.Lock()
        if self._stop_event is None:
            self._stop_event = asyncio.Event()
        if self._wake_event is None:
            self._wake_event = asyncio.Event()
        if self._fileman_event is None:
            self._fileman_event = asyncio.Event()
            self._fileman_event.set()
        if self._last_box_ok_event is None:
            self._last_box_ok_event = asyncio.Event()

    async def start(self) -> None:
        self._ensure_primitives()
        assert self._stop_event is not None
        self._stop_event.clear()
        if not self._runner_task or self._runner_task.done():
            self._runner_task = asyncio.create_task(self._connection_loop())

    async def stop_client(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._wake_event is not None:
            self._wake_event.set()
        await self._close_socket()
        if self._runner_task:
            self._runner_task.cancel()
            try:
                await self._runner_task
            except asyncio.CancelledError:
                pass

    async def set_host(self, host: str, friendly_name: str = "", model_name: str = "") -> None:
        self._ensure_primitives()
        self.host = host
        self.state.ip = host
        self.state.last_error = ""
        if friendly_name:
            self.state.friendly_name = friendly_name
        if model_name:
            self.state.model_name = model_name
        await self._close_socket()
        if not self._runner_task or self._runner_task.done():
            await self.start()
        elif self._wake_event is not None:
            self._wake_event.set()

    async def reconnect(self) -> None:
        """Force an immediate disconnect + fresh reconnect attempt (restarting runner if needed)."""
        self._ensure_primitives()
        self.state.last_error = ""
        await self._close_socket()
        if not self._runner_task or self._runner_task.done():
            await self.start()
        elif self._wake_event is not None:
            self._wake_event.set()

    async def _close_socket(self) -> None:
        if self._keepalive_task:
            self._keepalive_task.cancel()
            try:
                await self._keepalive_task
            except asyncio.CancelledError:
                pass
            self._keepalive_task = None
        if self._writer:
            try:
                self._writer.close()
                await asyncio.wait_for(self._writer.wait_closed(), timeout=2.0)
            except Exception:
                pass
            self._writer = None
        self._reader = None
        if self.state.connected or self.state.authenticated:
            self.state.connected = False
            self.state.authenticated = False
            await self._emit_state()

    async def _connection_loop(self) -> None:
        self._ensure_primitives()
        assert self._stop_event is not None and self._wake_event is not None
        backoff = 1.5
        consecutive_failures = 0
        last_scan_at = 0.0
        while not self._stop_event.is_set():
            if not self.host:
                consecutive_failures += 1
            else:
                try:
                    self._reader, self._writer = await asyncio.wait_for(
                        asyncio.open_connection(self.host, DISKLAVIER_TCP_PORT), timeout=5.0
                    )
                    self.state.connected = True
                    self.state.ip = self.host
                    self.state.last_error = ""
                    backoff = 1.5
                    consecutive_failures = 0
                    await self._emit_state()

                    # Initial handshake
                    await self.send_raw('<rc_status rc="TRC-100" version="1130" />')
                    self._keepalive_task = asyncio.create_task(self._keepalive_loop())

                    while not self._stop_event.is_set():
                        # Piano sends <active /> every 3s; 15s of silence means half-open dead socket (e.g. Mac wake from sleep)
                        line_bytes = await asyncio.wait_for(self._reader.readline(), timeout=15.0)
                        if not line_bytes:
                            break
                        raw_text = line_bytes.decode("utf-8", errors="replace").replace("\x00", "")
                        for part in raw_text.splitlines():
                            line = part.strip()
                            if line:
                                await self._handle_line(line)
                except asyncio.CancelledError:
                    break
                except asyncio.TimeoutError:
                    consecutive_failures += 1
                    self.state.last_error = f"Connection to {self.host} timed out"
                    await self._emit_state()
                except OSError as exc:
                    consecutive_failures += 1
                    if exc.errno in (65, 1, 13, 32):
                        self.state.last_error = (
                            f"macOS Local Network permission blocked access to the piano ({exc.strerror or exc}). "
                            "Open System Settings -> Privacy & Security -> Local Network and allow Disklavier Studio."
                        )
                    else:
                        self.state.last_error = f"Cannot reach piano at {self.host}: {exc.strerror or exc}"
                    await self._emit_state()
                except Exception as exc:
                    consecutive_failures += 1
                    self.state.last_error = f"Connection error: {exc}"
                    await self._emit_state()
                finally:
                    await self._close_socket()

            if self._stop_event.is_set():
                break

            # Automatically scan the Wi-Fi network immediately if no IP is saved yet,
            # or after 2 failed attempts (handles first-run setup & DHCP IP changes automatically!)
            should_scan = (not self.host and (time.time() - last_scan_at) >= 12.0) or (
                consecutive_failures >= 2 and (time.time() - last_scan_at) >= 20.0
            )
            if should_scan:
                last_scan_at = time.time()
                self.state.scanning = True
                await self._emit_state()
                try:
                    loop = asyncio.get_running_loop()
                    found = await loop.run_in_executor(None, discover_disklavier_upnp, 2.5, self.host)
                    if found and found.get("ip"):
                        new_ip = found["ip"]
                        if new_ip != self.host:
                            self.host = new_ip
                            self.state.ip = new_ip
                        if found.get("friendly_name"):
                            self.state.friendly_name = found["friendly_name"]
                        if found.get("model_name"):
                            self.state.model_name = found["model_name"]
                        if self._on_host_discovered:
                            await self._on_host_discovered(
                                new_ip, self.state.friendly_name, self.state.model_name
                            )
                        consecutive_failures = 0
                        backoff = 1.0
                except Exception:
                    pass
                finally:
                    self.state.scanning = False
                    await self._emit_state()

            self._wake_event.clear()
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=backoff)
                backoff = 1.0
            except asyncio.TimeoutError:
                backoff = min(backoff * 1.5, 8.0)
            except Exception:
                await asyncio.sleep(min(backoff, 3.0))

    async def _keepalive_loop(self) -> None:
        self._ensure_primitives()
        assert self._stop_event is not None
        try:
            while not self._stop_event.is_set() and self.state.connected:
                await asyncio.sleep(3.0)
                ok = await self.send_raw("<active />")
                if not ok:
                    # Socket died; tear down immediately so _connection_loop reconnects
                    if self._writer:
                        try:
                            self._writer.close()
                        except Exception:
                            pass
                    break
        except asyncio.CancelledError:
            pass

    async def send_raw(self, xml_cmd: str) -> bool:
        self._ensure_primitives()
        assert self._write_lock is not None
        async with self._write_lock:
            if not self._writer:
                return False
            try:
                self._writer.write((xml_cmd.strip() + "\n").encode("utf-8"))
                await asyncio.wait_for(self._writer.drain(), timeout=3.0)
                return True
            except Exception:
                # Tear down wedged socket so _connection_loop reconnects cleanly
                try:
                    self._writer.close()
                except Exception:
                    pass
                self._writer = None
                self.state.connected = False
                self.state.authenticated = False
                return False

    async def _emit_state(self) -> None:
        self.state.last_updated = time.time()
        if self._on_state_change:
            try:
                await self._on_state_change(self.state.to_dict())
            except Exception:
                pass

    async def _handle_line(self, line: str) -> None:
        # Some lines can contain multiple tags or non-well-formed wrappers
        if not line.startswith("<"):
            return
        try:
            root = ET.fromstring(line)
        except ET.ParseError:
            # Handle partial message_box tags or multi-tag lines
            if "<finish_play" in line:
                await self._trigger_track_finished()
            return

        tag = root.tag
        attrs = root.attrib

        if tag == "rc_certificate":
            param = attrs.get("param", "")
            result = attrs.get("result", "")
            if param:
                enc = encrypt_rc_challenge(param, self.password)
                await self.send_raw(f'<rc_certificate param="{enc}" />')
                await self.send_raw("<quiet_status />")
                await self.send_raw("<vol_status />")
                await self.send_raw("<playfunc_status />")
                await self.send_raw("<get_rcs_status />")
            elif result == "pass":
                self.state.authenticated = True
                await self._emit_state()
                if self._on_authenticated:
                    asyncio.create_task(self._on_authenticated())
            return

        if tag == "rcs_status":
            status = attrs.get("status", "on")
            self.state.power = status
            await self._emit_state()
            return

        if tag == "quiet_status":
            mode = attrs.get("mode", "")
            if mode:
                self.state.quiet_mode = mode
                await self._emit_state()
            return

        if tag == "vol_status":
            changed = False
            for k in ("main_acoustic", "main_quiet", "main_headphone", "voice", "tg", "audio", "mic"):
                if k in attrs:
                    try:
                        self.state.volumes[k] = int(attrs[k])
                        changed = True
                    except ValueError:
                        pass
            if changed:
                await self._emit_state()
            return

        if tag == "playfunc_status":
            changed = False
            if "trans" in attrs:
                try:
                    self.state.playfunc["trans"] = int(attrs["trans"])
                    changed = True
                except ValueError:
                    pass
            if "tempo" in attrs:
                try:
                    self.state.playfunc["tempo"] = int(attrs["tempo"])
                    changed = True
                except ValueError:
                    pass
            if "repeat" in attrs:
                self.state.playfunc["repeat"] = attrs["repeat"]
                changed = True
            for part in ("right_hand", "left_hand", "pedal", "accompaniment"):
                if part in attrs:
                    self.state.playfunc[part] = attrs[part] == "on"
                    changed = True
            if changed:
                await self._emit_state()
            return

        if tag == "seq_status":
            if "status" not in attrs:
                return
            new_status = attrs.get("status", "").strip().lower()
            prev_status = self.state.playback_status
            self.state.playback_status = new_status
            if "source_id" in attrs:
                self.state.source_id = attrs["source_id"].strip().lower()
            if "album_id" in attrs:
                try:
                    self.state.album_id = int(attrs["album_id"])
                except ValueError:
                    pass
            if "sel_song_no" in attrs:
                try:
                    self.state.sel_song_no = int(attrs["sel_song_no"])
                except ValueError:
                    pass
            if "song_id" in attrs:
                try:
                    self.state.song_id = int(attrs["song_id"])
                except ValueError:
                    pass
            if "time" in attrs:
                try:
                    self.state.time_ms = int(attrs["time"])
                except ValueError:
                    pass

            if new_status == "play":
                self._was_playing = True
                self._auto_play_on_loaded = False
                self._last_play_time_ms = self.state.time_ms
            elif new_status == "loaded" and self._auto_play_on_loaded:
                self._auto_play_on_loaded = False
                await self.send_raw("<play />")
            elif new_status == "stop" and prev_status == "play" and self._was_playing:
                self._was_playing = False
                # If stop wasn't triggered manually within last 3 seconds, track ended naturally!
                if time.time() - self._manual_stop_at > 3.0 and self._last_play_time_ms > 2000:
                    await self._trigger_track_finished()

            await self._emit_state()
            return

        if tag == "finish_play":
            self._was_playing = False
            if time.time() - self._manual_stop_at > 3.0:
                await self._trigger_track_finished()
            return

        if tag == "message_box":
            msgs = [el.text.strip() for el in root.findall(".//message") if el.text]
            if msgs:
                self.state.last_message = " ".join(msgs)
            if attrs.get("button") == "OK" and self._last_box_ok_event is not None:
                self._last_box_ok_event.set()
            await self._emit_state()
            return

        if tag == "remake_db":
            st = (attrs.get("status") or "").lower()
            if st not in ("yet", "doing", "busy", "start", "running"):
                if self._fileman_event is not None:
                    self._fileman_event.set()
                if self._on_network_db_changed:
                    asyncio.create_task(self._on_network_db_changed())
            return

    async def _trigger_track_finished(self) -> None:
        if self._on_track_finished:
            asyncio.create_task(self._on_track_finished())

    # ---------- High-Level Commands ----------
    async def load_and_play(self, source_id: str, album_id: int, sel_song_no: int, auto_play: bool = True) -> bool:
        if self.state.power == "standby":
            await self.set_power("on")
            await asyncio.sleep(1.0)
        self._manual_stop_at = time.time()  # prevent old track's stop from triggering auto-advance
        if self.state.playback_status == "play":
            await self.send_raw("<stop />")
            await asyncio.sleep(0.15)
        self._auto_play_on_loaded = auto_play
        self._was_playing = False
        src = source_id.lower()
        ok = await self.send_raw(f'<load_song source_id="{escape(src)}" album_id="{album_id}" sel_song_no="{sel_song_no}" />')
        return ok

    async def play(self) -> bool:
        if self.state.power == "standby":
            await self.set_power("on")
            await asyncio.sleep(0.8)
        return await self.send_raw("<play />")

    async def pause(self) -> bool:
        self._manual_stop_at = time.time()
        return await self.send_raw("<pause />")

    async def stop(self) -> bool:
        self._manual_stop_at = time.time()
        self._was_playing = False
        return await self.send_raw("<stop />")

    async def next_song(self) -> bool:
        self._manual_stop_at = time.time()
        return await self.send_raw("<next />")

    async def prev_song(self) -> bool:
        self._manual_stop_at = time.time()
        return await self.send_raw("<prev />")

    async def seek(self, position_ms: int) -> bool:
        pos = max(0, int(position_ms))
        return await self.send_raw(f'<search position="{pos}" />')

    async def set_volume(self, kind: str, value: int) -> bool:
        allowed = {"main_acoustic", "main_quiet", "main_headphone", "voice", "tg", "audio", "mic"}
        if kind not in allowed:
            return False
        v = max(0, min(127, int(value)))
        self.state.volumes[kind] = v
        # Note: protocol uses main_headphones in outgoing command for headphones in some versions, main_headphone in others
        ok = await self.send_raw(f'<vol_status {kind}="{v}" />')
        await self._emit_state()
        return ok

    async def set_quiet_mode(self, mode: str) -> bool:
        if mode not in ("acoustic", "quiet"):
            return False
        self.state.quiet_mode = mode
        ok = await self.send_raw(f'<quiet_status mode="{mode}" />')
        await self._emit_state()
        return ok

    async def set_repeat(self, mode: str) -> bool:
        if mode not in ("off", "one", "all", "rnd"):
            return False
        self.state.playfunc["repeat"] = mode
        ok = await self.send_raw(f'<playfunc_status repeat="{mode}" />')
        await self._emit_state()
        return ok

    async def set_tempo(self, tempo: int) -> bool:
        t = max(50, min(150, int(tempo)))
        self.state.playfunc["tempo"] = t
        ok = await self.send_raw(f'<playfunc_status tempo="{t}" />')
        await self._emit_state()
        return ok

    async def set_transpose(self, trans: int) -> bool:
        t = max(-24, min(24, int(trans)))
        self.state.playfunc["trans"] = t
        ok = await self.send_raw(f'<playfunc_status trans="{t}" />')
        await self._emit_state()
        return ok

    async def set_part(self, part: str, enabled: bool) -> bool:
        if part not in ("left_hand", "right_hand", "pedal", "accompaniment"):
            return False
        self.state.playfunc[part] = enabled
        val = "on" if enabled else "off"
        ok = await self.send_raw(f'<playfunc_status {part}="{val}" />')
        await self._emit_state()
        return ok

    async def set_power(self, status: str) -> bool:
        if status not in ("on", "standby"):
            return False
        self._manual_stop_at = time.time()
        ok = await self.send_raw(f'<set_rcs_status status="{status}" />')
        return ok

    # ---------- Native Piano Playlist Operations ----------
    async def create_native_playlist(self, title: str) -> bool:
        self._ensure_primitives()
        assert self._last_box_ok_event is not None
        safe = escape(title.strip() or "New Playlist").replace('"', "&quot;")
        self._last_box_ok_event.clear()
        ok = await self.send_raw(f'<new_album source_id="playlist" title="{safe}" />')
        try:
            await asyncio.wait_for(self._last_box_ok_event.wait(), timeout=6.0)
        except asyncio.TimeoutError:
            pass
        return ok

    async def add_song_to_native_playlist(self, source_id: str, song_id: int, playlist_album_id: int) -> bool:
        self._ensure_primitives()
        assert self._last_box_ok_event is not None
        self._last_box_ok_event.clear()
        ok = await self.send_raw(
            f'<add_to_playlist source_id="{escape(source_id)}" song_id="{song_id}" album_id="{playlist_album_id}" />'
        )
        try:
            await asyncio.wait_for(self._last_box_ok_event.wait(), timeout=6.0)
        except asyncio.TimeoutError:
            pass
        return ok

    async def refresh_network_db(self, wait_timeout: float = 15.0, *, require_confirmation: bool = False) -> bool:
        """Ask the Disklavier to rescan FromToPC and wait until remake_db finishes."""
        self._ensure_primitives()
        assert self._fileman_event is not None
        self._fileman_event.clear()
        ok = await self.send_raw('<refresh_db source_id="network" />')
        if ok and wait_timeout > 0:
            try:
                await asyncio.wait_for(self._fileman_event.wait(), timeout=wait_timeout)
            except asyncio.TimeoutError:
                return not require_confirmation
        return ok
