"""Core engine for Steam Desktop Auto Translator.

Uses Steam's built-in CEF remote debugging endpoint (127.0.0.1:8080 enabled via
the empty `.cef-enable-remote-debugging` file in the Steam folder) and a pure
Python stdlib WebSocket client (zero external dependencies).
"""

from __future__ import annotations

import base64
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import ctypes
import hashlib
import json
import locale
import os
from pathlib import Path
import re
import socket
import struct
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional
import urllib.error
import urllib.parse
import urllib.request

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None

APP_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = APP_DIR / "settings.json"
CACHE_PATH = APP_DIR / "cache.json"
INJECTED_JS_PATH = APP_DIR / "injected.js"

def detect_default_ui_lang() -> str:
    """Return 'ru' on Russian/Ukrainian Windows UI locales, 'en' everywhere else."""
    try:
        if os.name == "nt":
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            primary = lang_id & 0x3FF
            if primary in (0x19, 0x22, 0x23):  # ru, uk, be
                return "ru"
            return "en"
    except Exception:
        pass
    try:
        loc = (locale.getdefaultlocale()[0] or "").lower()
        if loc.startswith(("ru", "uk", "be")):
            return "ru"
    except Exception:
        pass
    return "en"


DEFAULT_SETTINGS: Dict[str, Any] = {
    "enabled": True,
    "autoTranslate": True,
    "targetLang": "ru" if detect_default_ui_lang() == "ru" else "en",
    "sourceLang": "auto",
    "skipTargetScript": True,
    "showOriginalOnHover": True,
    "showFloatingButton": True,
    "translateAttributes": True,
    "includeClientUI": False,
    "uiLang": detect_default_ui_lang(),
    "cdpPort": 8080,
}

MAX_CACHE_ENTRIES = 10000
MAX_CHUNK_CHARS = 3200
MAX_CHUNK_ITEMS = 38
MIN_REQUEST_INTERVAL_S = 0.25
ENDPOINT_COOLDOWN_S = 60.0
DELIMITER = "\n\n@@7799@@\n\n"
DELIMITER_RE = re.compile(r"\s*@\s*@\s*7799\s*@\s*@\s*")

STEAM_WEB_HOSTS = (
    "store.steampowered.com",
    "steamcommunity.com",
    "help.steampowered.com",
)
SKIP_POPUP_TITLE_SUFFIXES = (
    " Menu",
    " Supernav",
    " Tooltip",
    "Notification",
)


def detect_steam_dir() -> Optional[Path]:
    """Detect the Steam installation directory without touching running processes."""
    if winreg is not None:
        for hive, subkey, value_name in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ):
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, value_name)
                    if val:
                        p = Path(str(val))
                        if (p / "steam.exe").exists():
                            return p
            except OSError:
                continue

    for candidate in (
        Path(r"C:\Program Files (x86)\Steam"),
        Path(r"C:\Program Files\Steam"),
        Path(r"D:\Steam"),
        Path(r"E:\Steam"),
    ):
        if (candidate / "steam.exe").exists():
            return candidate
    return None


def get_debug_flag_path(steam_dir: Optional[Path]) -> Optional[Path]:
    if not steam_dir:
        return None
    return steam_dir / ".cef-enable-remote-debugging"


AUTOSTART_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE_NAME = "SteamAutoTranslator"


def get_autostart_command() -> str:
    """Build the command line that launches the GUI without a console window."""
    app_script = APP_DIR / "SteamAutoTranslator.pyw"
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        pyw = exe.with_name("pythonw.exe")
        if pyw.exists():
            exe = pyw
    return f'"{exe}" "{app_script}" --minimized'


def is_autostart_enabled() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_KEY, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, AUTOSTART_VALUE_NAME)
            return bool(val)
    except OSError:
        return False


def set_autostart(enabled: bool) -> None:
    if winreg is None:
        raise RuntimeError("Автозапуск через реестр поддерживается только в Windows.")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, AUTOSTART_VALUE_NAME, 0, winreg.REG_SZ, get_autostart_command())
        else:
            try:
                winreg.DeleteValue(key, AUTOSTART_VALUE_NAME)
            except FileNotFoundError:
                pass


def load_settings() -> Dict[str, Any]:
    data = dict(DEFAULT_SETTINGS)
    if SETTINGS_PATH.exists():
        try:
            stored = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                data.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
        except (OSError, json.JSONDecodeError):
            pass
    return data


def save_settings(settings: Dict[str, Any]) -> None:
    try:
        SETTINGS_PATH.write_text(
            json.dumps(settings, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass


class SimpleWSClient:
    """Minimal RFC 6455 WebSocket client for loopback CDP using Python stdlib."""

    def __init__(self, ws_url: str, timeout: float = 10.0) -> None:
        parsed = urllib.parse.urlparse(ws_url)
        if parsed.scheme != "ws":
            raise ValueError(f"Unsupported WebSocket scheme: {parsed.scheme}")
        self.host = parsed.hostname or "127.0.0.1"
        self.port = parsed.port or 80
        self.path = parsed.path or "/"
        if parsed.query:
            self.path += f"?{parsed.query}"

        self.sock = socket.create_connection((self.host, self.port), timeout=timeout)
        self.sock.settimeout(None)
        self._buf = bytearray()
        self._send_lock = threading.Lock()
        self._closed = False
        self._handshake()

    def _handshake(self) -> None:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        expected_accept = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")

        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n"
            f"\r\n"
        )
        self.sock.sendall(req.encode("ascii"))

        while b"\r\n\r\n" not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket handshake closed unexpectedly")
            self._buf.extend(chunk)

        header_end = self._buf.index(b"\r\n\r\n") + 4
        header_bytes = bytes(self._buf[:header_end])
        del self._buf[:header_end]

        header_text = header_bytes.decode("latin1")
        status_line = header_text.split("\r\n", 1)[0]
        if "101" not in status_line:
            raise ConnectionError(f"WebSocket handshake failed: {status_line}")

        headers = {}
        for line in header_text.split("\r\n")[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        if headers.get("sec-websocket-accept") != expected_accept:
            raise ConnectionError("Invalid Sec-WebSocket-Accept header")

    def _recv_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise ConnectionError("WebSocket closed")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self._closed:
            return
        mask = os.urandom(4)
        length = len(payload)
        header = bytearray()
        header.append(0x80 | (opcode & 0x0F))
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)

        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        with self._send_lock:
            if not self._closed:
                self.sock.sendall(header + masked)

    def send_text(self, text: str) -> None:
        self._send_frame(0x1, text.encode("utf-8"))

    def recv_text(self) -> Optional[str]:
        fragments: List[bytes] = []
        current_opcode: Optional[int] = None

        while not self._closed:
            b1, b2 = self._recv_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F

            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]

            mask = self._recv_exact(4) if masked else None
            payload = self._recv_exact(length) if length else b""
            if mask:
                payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))

            if opcode == 0x8:  # Close
                self.close()
                return None
            if opcode == 0x9:  # Ping
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # Pong
                continue

            if opcode == 0x0:
                fragments.append(payload)
            else:
                current_opcode = opcode
                fragments = [payload]

            if fin:
                if current_opcode == 0x1:
                    return b"".join(fragments).decode("utf-8", errors="replace")
                fragments = []
                current_opcode = None

        return None

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            with self._send_lock:
                self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class TranslatorService:
    """Batched Google Translate client with native multi-q batching, fallback, pacing, and disk cache."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._net_lock = threading.Lock()
        self._last_req_time = 0.0
        self._cooldown_until: Dict[str, float] = {}
        self._cache: "OrderedDict[str, str]" = OrderedDict()
        self._dirty = False
        self._last_save = time.monotonic()
        self._load_cache()

    def _load_cache(self) -> None:
        if not CACHE_PATH.exists():
            return
        try:
            data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                with self._lock:
                    for k, v in data.items():
                        if isinstance(k, str) and isinstance(v, str):
                            self._cache[k] = v
                    while len(self._cache) > MAX_CACHE_ENTRIES:
                        self._cache.popitem(last=False)
        except (OSError, json.JSONDecodeError):
            pass

    def save_cache(self, force: bool = False) -> None:
        with self._lock:
            if not self._dirty:
                return
            if not force and (time.monotonic() - self._last_save) < 15.0:
                return
            snapshot = dict(self._cache)
            self._dirty = False
            self._last_save = time.monotonic()
        try:
            CACHE_PATH.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def clear_cache(self) -> int:
        with self._lock:
            count = len(self._cache)
            self._cache.clear()
            self._dirty = False
        try:
            if CACHE_PATH.exists():
                CACHE_PATH.unlink()
        except OSError:
            pass
        return count

    @property
    def cache_size(self) -> int:
        with self._lock:
            return len(self._cache)

    @staticmethod
    def _key(text: str, source_lang: str, target_lang: str) -> str:
        return f"{source_lang}|{target_lang}|{text}"

    @staticmethod
    def _preserve_ws(original: str, translated: str) -> str:
        lead = original[: len(original) - len(original.lstrip())]
        trail = original[len(original.rstrip()) :]
        return f"{lead}{translated.strip()}{trail}"

    def _pace_request(self) -> None:
        with self._net_lock:
            now = time.monotonic()
            wait = MIN_REQUEST_INTERVAL_S - (now - self._last_req_time)
            if wait > 0:
                time.sleep(wait)
            self._last_req_time = time.monotonic()

    def _is_cooling_down(self, name: str) -> bool:
        return time.monotonic() < self._cooldown_until.get(name, 0.0)

    def _mark_cooldown(self, name: str, seconds: float = ENDPOINT_COOLDOWN_S) -> None:
        self._cooldown_until[name] = time.monotonic() + seconds

    def _fetch_clients5_batch(self, items: List[str], source_lang: str, target_lang: str) -> List[str]:
        """Primary endpoint: native multi-q array batching (no delimiters, much lower 429 rate)."""
        self._pace_request()
        url = (
            "https://clients5.google.com/translate_a/t?client=dict-chrome-ex"
            f"&sl={urllib.parse.quote(source_lang)}"
            f"&tl={urllib.parse.quote(target_lang)}"
        )
        pairs = [("q", s.strip()) for s in items]
        body = urllib.parse.urlencode(pairs, doseq=True).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                "User-Agent": "Mozilla/5.0",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        if not isinstance(data, list) or len(data) != len(items):
            raise RuntimeError("Неожиданный ответ clients5 переводчика")

        results: List[str] = []
        for orig, entry in zip(items, data):
            if isinstance(entry, list) and entry:
                tr = str(entry[0] or "")
            elif isinstance(entry, str):
                tr = entry
            else:
                tr = orig
            results.append(self._preserve_ws(orig, tr))
        return results

    def _fetch_gtx_single(self, text: str, source_lang: str, target_lang: str) -> str:
        self._pace_request()
        url = (
            "https://translate.googleapis.com/translate_a/single?client=gtx"
            f"&sl={urllib.parse.quote(source_lang)}"
            f"&tl={urllib.parse.quote(target_lang)}"
            "&dt=t"
        )
        body = urllib.parse.urlencode({"q": text}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                "User-Agent": "Mozilla/5.0",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, list) or not data or not isinstance(data[0], list):
            raise RuntimeError("Неожиданный ответ Google Translate")
        return "".join(part[0] or "" for part in data[0] if isinstance(part, list) and part)

    def _fetch_gtx_batch(self, items: List[str], source_lang: str, target_lang: str) -> List[str]:
        if len(items) == 1:
            tr = self._fetch_gtx_single(items[0].strip(), source_lang, target_lang)
            return [self._preserve_ws(items[0], tr)]

        joined = DELIMITER.join(s.strip() for s in items)
        tr_joined = self._fetch_gtx_single(joined, source_lang, target_lang)
        parts = DELIMITER_RE.split(tr_joined)
        if len(parts) == len(items):
            return [self._preserve_ws(orig, part) for orig, part in zip(items, parts)]

        return [
            self._preserve_ws(orig, self._fetch_gtx_single(orig.strip(), source_lang, target_lang))
            for orig in items
        ]

    def _translate_chunk(self, items: List[str], source_lang: str, target_lang: str) -> List[str]:
        endpoints = (
            ("clients5", self._fetch_clients5_batch),
            ("gtx", self._fetch_gtx_batch),
        )
        last_err: Optional[Exception] = None

        for attempt in range(2):
            for name, fn in endpoints:
                if attempt == 0 and self._is_cooling_down(name):
                    continue
                try:
                    return fn(items, source_lang, target_lang)
                except urllib.error.HTTPError as exc:
                    last_err = RuntimeError(f"HTTP {exc.code} от переводчика ({name})")
                    if exc.code == 429:
                        self._mark_cooldown(name, ENDPOINT_COOLDOWN_S)
                    elif exc.code >= 500:
                        self._mark_cooldown(name, 15.0)
                except urllib.error.URLError as exc:
                    last_err = RuntimeError(f"Сеть: {exc.reason}")
                except Exception as exc:
                    last_err = exc
            if attempt == 0:
                time.sleep(1.0)

        if last_err is not None:
            raise last_err
        raise RuntimeError("Не удалось перевести блок")

    @staticmethod
    def _split_chunks(items: List[str]) -> List[List[str]]:
        chunks: List[List[str]] = []
        current: List[str] = []
        cur_len = 0
        for item in items:
            add_len = len(item) + len(DELIMITER)
            if current and (len(current) >= MAX_CHUNK_ITEMS or cur_len + add_len > MAX_CHUNK_CHARS):
                chunks.append(current)
                current = []
                cur_len = 0
            current.append(item)
            cur_len += add_len
        if current:
            chunks.append(current)
        return chunks

    def translate_batch(self, texts: List[str], source_lang: str, target_lang: str) -> List[str]:
        resolved: Dict[str, str] = {}
        missing: List[str] = []
        seen_missing = set()

        with self._lock:
            for t in texts:
                k = self._key(t, source_lang, target_lang)
                if k in self._cache:
                    self._cache.move_to_end(k)
                    resolved[t] = self._cache[k]
                elif t not in seen_missing:
                    seen_missing.add(t)
                    missing.append(t)

        if missing:
            for chunk in self._split_chunks(missing):
                translated_chunk = self._translate_chunk(chunk, source_lang, target_lang)
                with self._lock:
                    for orig, tr in zip(chunk, translated_chunk):
                        resolved[orig] = tr
                        k = self._key(orig, source_lang, target_lang)
                        self._cache[k] = tr
                        self._cache.move_to_end(k)
                        while len(self._cache) > MAX_CACHE_ENTRIES:
                            self._cache.popitem(last=False)
                    self._dirty = True
            self.save_cache(force=False)

        return [resolved.get(t, t) for t in texts]


class SteamTargetSession:
    """Active CDP connection to a single Steam CEF page/tab."""

    def __init__(
        self,
        target_id: str,
        ws_url: str,
        url: str,
        title: str,
        manager: "SteamCDPManager",
    ) -> None:
        self.target_id = target_id
        self.ws_url = ws_url
        self.url = url
        self.title = title
        self.manager = manager

        self.ws: Optional[SimpleWSClient] = None
        self._cmd_id = 0
        self._cmd_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.status: Dict[str, Any] = {
            "url": url,
            "title": title,
            "isTranslatedMode": False,
            "isTranslating": False,
            "translatedCount": 0,
            "pendingCount": 0,
            "lastError": None,
        }

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name=f"CDP-{self.target_id[:8]}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self.ws:
            self.ws.close()

    def send_cdp(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        if not self.ws or self._stop.is_set():
            return
        with self._cmd_lock:
            self._cmd_id += 1
            msg = {"id": self._cmd_id, "method": method}
            if params:
                msg["params"] = params
        try:
            self.ws.send_text(json.dumps(msg))
        except OSError:
            self.stop()

    def evaluate(self, expression: str) -> None:
        self.send_cdp("Runtime.evaluate", {"expression": expression, "awaitPromise": False})

    def _inject_script(self) -> None:
        script_src = self.manager.build_injection_script()
        self.send_cdp("Page.addScriptToEvaluateOnNewDocument", {"source": script_src})
        self.evaluate(script_src)

    def _handle_binding(self, payload_str: str) -> None:
        try:
            payload = json.loads(payload_str)
        except json.JSONDecodeError:
            return
        if not isinstance(payload, dict):
            return

        msg_type = payload.get("type")
        if msg_type == "status":
            self.url = payload.get("url") or self.url
            self.title = payload.get("title") or self.title
            self.status = {
                "url": self.url,
                "title": self.title,
                "isTranslatedMode": bool(payload.get("isTranslatedMode")),
                "isTranslating": bool(payload.get("isTranslating")),
                "translatedCount": int(payload.get("translatedCount") or 0),
                "pendingCount": int(payload.get("pendingCount") or 0),
                "lastError": payload.get("lastError"),
            }
            self.manager.notify_update()
            return

        if msg_type == "translate":
            req_id = payload.get("id")
            texts = payload.get("texts") or []
            source_lang = payload.get("sourceLang") or "auto"
            target_lang = payload.get("targetLang") or "ru"
            self.manager.submit_translation(self, req_id, texts, source_lang, target_lang)

    def _run(self) -> None:
        try:
            self.ws = SimpleWSClient(self.ws_url)
            self.send_cdp("Runtime.enable")
            self.send_cdp("Page.enable")
            self.send_cdp("Runtime.addBinding", {"name": "__satBridge"})
            self._inject_script()

            while not self._stop.is_set():
                raw = self.ws.recv_text()
                if raw is None:
                    break
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue

                if msg.get("method") == "Runtime.bindingCalled":
                    params = msg.get("params") or {}
                    if params.get("name") == "__satBridge":
                        self._handle_binding(params.get("payload", ""))
                elif msg.get("method") == "Runtime.executionContextCreated":
                    pass
        except OSError:
            pass
        except Exception:
            pass
        finally:
            self.stop()
            self.manager.on_session_closed(self.target_id)


class SteamCDPManager:
    """Discovers Steam CEF targets on 127.0.0.1:<port> and manages translation."""

    def __init__(
        self,
        settings: Dict[str, Any],
        translator: TranslatorService,
        on_update: Optional[Callable[[], None]] = None,
    ) -> None:
        self.settings = dict(settings)
        self.translator = translator
        self.on_update = on_update

        self._lock = threading.Lock()
        self._sessions: Dict[str, SteamTargetSession] = {}
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="SAT-Trans")
        self._stop = threading.Event()
        self._poll_thread: Optional[threading.Thread] = None

        self.cdp_reachable = False
        self.last_poll_error: Optional[str] = None
        self._injected_js = INJECTED_JS_PATH.read_text(encoding="utf-8")

    def start(self) -> None:
        if self._poll_thread and self._poll_thread.is_alive():
            return
        self._stop.clear()
        self._poll_thread = threading.Thread(target=self._poll_loop, name="CDP-Poller", daemon=True)
        self._poll_thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            session.stop()
        self.translator.save_cache(force=True)
        self._pool.shutdown(wait=False, cancel_futures=True)

    def notify_update(self) -> None:
        if self.on_update:
            self.on_update()

    def build_injection_script(self) -> str:
        with self._lock:
            cfg = {
                k: self.settings.get(k)
                for k in (
                    "enabled",
                    "autoTranslate",
                    "targetLang",
                    "sourceLang",
                    "skipTargetScript",
                    "showOriginalOnHover",
                    "showFloatingButton",
                    "translateAttributes",
                    "uiLang",
                )
            }
        return f"window.__satInitSettings = {json.dumps(cfg, ensure_ascii=False)};\n{self._injected_js}"

    def _is_target_allowed(self, target: Dict[str, Any]) -> bool:
        t_type = target.get("type", "")
        if t_type not in ("page", "iframe", "webview"):
            return False
        url = target.get("url") or ""
        title = (target.get("title") or "").strip()

        # Steam web views (Store, Community, Workshop, Forums, Help)
        if url.startswith(("http://", "https://")):
            host = (urllib.parse.urlparse(url).hostname or "").lower()
            if any(host == h or host.endswith("." + h) for h in STEAM_WEB_HOSTS):
                return True
            return False

        # Modern Steam Desktop renders its real visible UI inside `about:blank?createflags=...`
        # popup windows (controlled by SharedJSContext, which itself has an empty DOM).
        if self.settings.get("includeClientUI") and url.startswith("about:blank?") and "createflags=" in url:
            if any(title.endswith(suffix) for suffix in SKIP_POPUP_TITLE_SUFFIXES):
                return False
            if title.lower() in ("sharedjscontext", "friends list"):
                return False
            return True

        return False

    def _fetch_targets(self) -> List[Dict[str, Any]]:
        port = int(self.settings.get("cdpPort") or 8080)
        url = f"http://127.0.0.1:{port}/json/list"
        with urllib.request.urlopen(url, timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data if isinstance(data, list) else []

    def _poll_loop(self) -> None:
        while not self._stop.is_set():
            try:
                targets = self._fetch_targets()
                self.cdp_reachable = True
                self.last_poll_error = None

                live_ids = set()
                for t in targets:
                    if not self._is_target_allowed(t):
                        continue
                    tid = t.get("id")
                    ws_url = t.get("webSocketDebuggerUrl")
                    if not tid or not ws_url:
                        continue
                    live_ids.add(tid)
                    with self._lock:
                        already = tid in self._sessions
                    if not already:
                        session = SteamTargetSession(
                            target_id=tid,
                            ws_url=ws_url,
                            url=t.get("url") or "",
                            title=t.get("title") or "",
                            manager=self,
                        )
                        with self._lock:
                            self._sessions[tid] = session
                        session.start()

                with self._lock:
                    stale = [tid for tid in self._sessions if tid not in live_ids]
                    stale_sessions = [self._sessions.pop(tid) for tid in stale]
                for s in stale_sessions:
                    s.evaluate("window.__satRestoreOriginal && window.__satRestoreOriginal();")
                    s.stop()

            except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
                self.cdp_reachable = False
                self.last_poll_error = str(exc)
                with self._lock:
                    old = list(self._sessions.values())
                    self._sessions.clear()
                for s in old:
                    s.stop()

            self.notify_update()
            self._stop.wait(1.5)

    def on_session_closed(self, target_id: str) -> None:
        with self._lock:
            self._sessions.pop(target_id, None)
        self.notify_update()

    def submit_translation(
        self,
        session: SteamTargetSession,
        req_id: Any,
        texts: List[str],
        source_lang: str,
        target_lang: str,
    ) -> None:
        def _work() -> None:
            try:
                translations = self.translator.translate_batch(texts, source_lang, target_lang)
                payload = {"ok": True, "translations": translations}
            except Exception as exc:
                payload = {"ok": False, "error": str(exc)}
            expr = (
                "window.__satOnBridgeResult && "
                f"window.__satOnBridgeResult({json.dumps(req_id)}, {json.dumps(payload, ensure_ascii=False)});"
            )
            session.evaluate(expr)

        try:
            self._pool.submit(_work)
        except RuntimeError:
            pass

    def update_settings(self, new_settings: Dict[str, Any]) -> None:
        with self._lock:
            self.settings = dict(new_settings)
            sessions = list(self._sessions.values())
        cfg_json = json.dumps(
            {
                k: self.settings.get(k)
                for k in (
                    "enabled",
                    "autoTranslate",
                    "targetLang",
                    "sourceLang",
                    "skipTargetScript",
                    "showOriginalOnHover",
                    "showFloatingButton",
                    "translateAttributes",
                    "uiLang",
                )
            },
            ensure_ascii=False,
        )
        script_src = self.build_injection_script()
        for session in sessions:
            session.send_cdp("Page.addScriptToEvaluateOnNewDocument", {"source": script_src})
            session.evaluate(f"window.__satUpdateSettings && window.__satUpdateSettings({cfg_json});")

    def translate_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
        for session in sessions:
            session.evaluate("window.__satTranslateNow && window.__satTranslateNow();")

    def restore_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
        for session in sessions:
            session.evaluate("window.__satRestoreOriginal && window.__satRestoreOriginal();")

    def get_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            tabs = [dict(s.status) for s in self._sessions.values()]
        return {
            "cdp_reachable": self.cdp_reachable,
            "tabs": tabs,
            "cache_size": self.translator.cache_size,
        }
