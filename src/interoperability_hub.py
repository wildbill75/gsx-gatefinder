import os
import re
import sys
import json
import time
import threading
import urllib.request
import urllib.parse
from enum import Enum, auto
from dataclasses import dataclass, asdict
from typing import Optional, Callable, Dict, Any, Tuple, List

_WIN32_PROC_CACHE_TS: float = 0.0
_WIN32_PROC_CACHE_SET: set = set()
_WIN32_PROC_LOCK = threading.Lock()


def is_process_running_win32(exe_names) -> bool:
    """
    Fast, non-blocking Win32 CreateToolhelp32Snapshot check (cached for 1.5s, zero subprocesses)
    to verify whether an external ATC / pilot client process is actually running in memory.
    """
    global _WIN32_PROC_CACHE_TS, _WIN32_PROC_CACHE_SET
    if sys.platform != "win32":
        return False
    target_set = {str(n).lower() for n in exe_names if n}
    if not target_set:
        return False
    now_t = time.time()
    with _WIN32_PROC_LOCK:
        if now_t - _WIN32_PROC_CACHE_TS > 1.5:
            running = set()
            try:
                import ctypes
                from ctypes import wintypes
                TH32CS_SNAPPROCESS = 0x00000002

                class PROCESSENTRY32W(ctypes.Structure):
                    _fields_ = [
                        ("dwSize", wintypes.DWORD),
                        ("cntUsage", wintypes.DWORD),
                        ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t),
                        ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", wintypes.LONG),
                        ("dwFlags", wintypes.DWORD),
                        ("szExeFile", wintypes.WCHAR * 260),
                    ]

                kernel32 = ctypes.windll.kernel32
                h_snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
                if h_snap != wintypes.HANDLE(-1).value and h_snap is not None:
                    try:
                        pe = PROCESSENTRY32W()
                        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
                        if kernel32.Process32FirstW(h_snap, ctypes.byref(pe)):
                            while True:
                                running.add(pe.szExeFile.lower())
                                if not kernel32.Process32NextW(h_snap, ctypes.byref(pe)):
                                    break
                    finally:
                        kernel32.CloseHandle(h_snap)
            except Exception:
                pass
            _WIN32_PROC_CACHE_SET = running
            _WIN32_PROC_CACHE_TS = now_t
        return bool(target_set & _WIN32_PROC_CACHE_SET)



class GateSource(Enum):
    STANDALONE_GF     = "GateFinder (Airline Match)"
    VATSIM_CLEAN      = "GateFinder (VATSIM Conflict-Free)"
    VATSIM_REASSIGNED = "GateFinder (Pre-TOD VATSIM Reassigned)"
    BEYOND_ATC        = "BeyondATC"
    SAY_INTENTIONS    = "SayIntentions.AI"
    GSX_LIVE          = "GSX Pro"
    USER_MANUAL       = "User Manual Selection"


class HubState(Enum):
    IDLE                 = "IDLE"
    GATE_COMPUTED        = "GATE_COMPUTED"
    ATC_CONFLICT_PENDING = "ATC_CONFLICT_PENDING"
    GATE_LOCKED          = "GATE_LOCKED"
    GSX_INJECTING        = "GSX_INJECTING"
    GSX_SYNCED           = "GSX_SYNCED"


@dataclass
class GateDecision:
    phase: str                  # "departure" | "arrival"
    icao: str                   # e.g. "LEPA"
    gate_id: str                # e.g. "D 92"
    source: GateSource
    lat: Optional[float] = None
    lon: Optional[float] = None
    gsx_synced: bool = False
    batc_handles_gsx: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "phase": self.phase,
            "icao": self.icao,
            "gate_id": self.gate_id,
            "source": self.source.value,
            "source_key": self.source.name,
            "lat": self.lat,
            "lon": self.lon,
            "gsx_synced": self.gsx_synced,
            "batc_handles_gsx": self.batc_handles_gsx,
        }


def clean_gate_token(raw_gate: str) -> str:
    """
    Normalizes any raw gate string ('Gate F 37', 'STAND_D92_NONE', 'Apron 1 North Gate 142', 'Parking 10', 'F37', 'A01')
    into a canonical comparison token (e.g., 'F37', 'D92', '142', '10', 'A1').
    """
    if not raw_gate:
        return ""
    s = str(raw_gate).upper().strip()
    # Strip custom GSX folder prefix if separated by '|'
    if "|" in s:
        s = s.split("|")[-1].strip()
    # Strip parenthetical or hyphenated annotations
    s = re.sub(r'\s*\(.*$', '', s).strip()
    s = re.sub(r'\s+-\s+.*$', '', s).strip()
    # Strip trailing NONE suffix from BATC/BGL identifiers
    s = re.sub(r'[\s_\-]+NONE$', '', s).strip()
    # Strip leading apron/terminal folder when followed by explicit GATE/STAND/PARKING/RAMP/DOCK/SPOT/BAY + stand token
    # e.g. 'APRON 1 NORTH GATE 142' -> '142', 'TERMINAL 2 GATE A 41' -> 'A 41'
    m_comp = re.search(r'\b(?:GATE|STAND|PARKING|RAMP|DOCK|SPOT|BAY)[\s_\-]+([A-Z]{0,4}[\s_\-]*\d+[A-Z]?)\s*$', s)
    if m_comp:
        s = m_comp.group(1).strip()
    else:
        # Strip common leading prefixes
        s = re.sub(r'^(GATE|STAND|PARKING|RAMP|DOCK|SPOT|BAY)[\s_\-]*', '', s)
    # Collapse all spaces, underscores, and hyphens
    s = re.sub(r'[\s_\-]+', '', s)
    m = re.match(r'^([A-Z]{0,3})0+(\d+[A-Z]?)$', s)
    if m:
        s = f"{m.group(1)}{m.group(2)}"
    return s


def strip_redundant_gate_suffix(tok: str) -> str:
    """
    In MSFS 2020/2024 default BGL files (e.g. LFKC), parking records often store
    Name=GATE_P, Number=8, Suffix=GATE_P, which BeyondATC/GSX render as 'Ramp P8P'
    or 'Gate P 8P' ('P8P'), whereas charts/OSM/GateFinder name the stand 'P8'.
    Strips the trailing letter when it duplicates the leading prefix letter.
    """
    if not tok:
        return ""
    m = re.match(r'^([A-Z]+)(\d+)\1$', tok)
    if m:
        return f"{m.group(1)}{m.group(2)}"
    return tok


def gate_tokens_match(raw_a: Optional[str], raw_b: Optional[str]) -> bool:
    """
    Returns True if two gate strings refer to the same stand, accounting for
    duplicated BGL prefix-as-suffix tokens (e.g. 'P8' <-> 'P8P' / 'Gate P 8P' / 'Ramp P8P').
    """
    a = clean_gate_token(raw_a or "")
    b = clean_gate_token(raw_b or "")
    if not a or not b:
        return False
    if a == b:
        return True
    return strip_redundant_gate_suffix(a) == strip_redundant_gate_suffix(b)


def parse_gsx_gate_tokens(gate_str: str) -> Dict[str, str]:
    """
    Splits a gate label (e.g. 'F 37', 'Gate D 92L', 'Apron 1 North Gate 142', '42', 'F33R',
    'Cargo 12', 'Ramp Cargo 5') into prefix ('F'), number ('37'), suffix ('', 'L', 'R'),
    search_query, and is_cargo flag for GSX menu matching.
    """
    if not gate_str:
        return {"prefix": "", "number": "", "suffix": "", "search_query": "", "is_cargo": False}
    s = str(gate_str).upper().strip()
    is_cargo_lbl = bool(re.search(r'\bCARGO\b', s))
    if "|" in s:
        s = s.split("|")[-1].strip()
    s = re.sub(r'[\(\[].*?[\)\]]', '', s).strip()
    s = re.sub(r'[\s_\-]+NONE$', '', s).strip()
    m_cargo = re.search(
        r'\b(?:(?:RAMP|PARKING|STAND|GATE|DOCK|APRON)[\s_\-]+)?CARGO(?:[\s_\-]+(?:APRON|RAMP|STAND|PARKING))?[\s_\-]+([A-Z]{0,3}[\s_\-]*\d+[A-Z]?)\s*$',
        s
    )
    if m_cargo:
        is_cargo_lbl = True
        s = m_cargo.group(1).strip()
    else:
        m_comp = re.search(r'\b(?:GATE|STAND|PARKING|RAMP|DOCK|SPOT|BAY)[\s_\-]+([A-Z]{0,4}[\s_\-]*\d+[A-Z]?)\s*$', s)
        if m_comp:
            s = m_comp.group(1).strip()
        else:
            s = re.sub(r'^(GATE|STAND|PARKING|RAMP|DOCK|SPOT|BAY)[\s_\-]*', '', s).strip()

    m = re.match(r'^([A-Z]{0,3})[\s_\-]*(\d+)[\s_\-]*([A-Z]?)$', s)
    if m:
        prefix, num, suffix = m.group(1), m.group(2), m.group(3)
        base_q = f"{prefix} {num}{suffix}".strip()
        search_q = f"Cargo {base_q}".strip() if is_cargo_lbl else base_q
        return {
            "prefix": prefix,
            "number": num,
            "suffix": suffix,
            "search_query": search_q,
            "is_cargo": is_cargo_lbl,
        }
    return {"prefix": "", "number": s, "suffix": "", "search_query": s, "is_cargo": is_cargo_lbl}


class _CouatlRemoteClient:
    """
    Lightweight, zero-dependency RFC 6455 WebSocket client for FSDT's official
    Couatl Remote API v2 (`ws://127.0.0.1:<port>/`, default port 8744 from
    `%APPDATA%\\Virtuali\\CouatlAddons.ini` -> `[gsx] remote_server_port`).
    """
    def __init__(self, port: Optional[int] = None):
        self.port: int = int(port) if port else self.discover_port()
        self._sock = None
        self._rx_buf = bytearray()

    @staticmethod
    def discover_port() -> int:
        ini_path = os.path.expandvars(r"%APPDATA%\Virtuali\CouatlAddons.ini")
        if os.path.isfile(ini_path):
            try:
                import configparser
                cp = configparser.ConfigParser(interpolation=None, strict=False)
                cp.read(ini_path, encoding="utf-8")
                if cp.has_option("gsx", "remote_server_port"):
                    p = int(str(cp.get("gsx", "remote_server_port")).strip())
                    if 1024 <= p <= 65535:
                        return p
            except Exception:
                pass
        return 8744

    def connect(self, timeout: float = 0.30) -> bool:
        import socket
        import base64
        try:
            sock = socket.create_connection(("127.0.0.1", self.port), timeout=timeout)
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except Exception:
                pass
            ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
            req = (
                f"GET / HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                f"Upgrade: websocket\r\n"
                f"Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {ws_key}\r\n"
                f"Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii")
            sock.sendall(req)
            hdr = bytearray()
            deadline = time.time() + max(0.15, timeout)
            while b"\r\n\r\n" not in hdr:
                rem = deadline - time.time()
                if rem <= 0:
                    sock.close()
                    return False
                sock.settimeout(rem)
                chunk = sock.recv(4096)
                if not chunk:
                    sock.close()
                    return False
                hdr.extend(chunk)
                if len(hdr) > 32768:
                    sock.close()
                    return False
            sep_idx = hdr.index(b"\r\n\r\n")
            status_line = hdr[:sep_idx].split(b"\r\n", 1)[0].decode("latin1", errors="ignore")
            if "101" not in status_line:
                sock.close()
                return False
            self._rx_buf = bytearray(hdr[sep_idx + 4:])
            self._sock = sock
            return True
        except Exception:
            self.close()
            return False

    def _send_frame(self, opcode: int, payload: bytes):
        if not self._sock:
            raise ConnectionError("WebSocket not connected")
        import struct
        mask_key = os.urandom(4)
        plen = len(payload)
        out = bytearray()
        out.append(0x80 | (opcode & 0x0F))
        if plen < 126:
            out.append(0x80 | plen)
        elif plen < 65536:
            out.append(0x80 | 126)
            out.extend(struct.pack("!H", plen))
        else:
            out.append(0x80 | 127)
            out.extend(struct.pack("!Q", plen))
        out.extend(mask_key)
        if plen:
            masked = bytearray(plen)
            for i, b in enumerate(payload):
                masked[i] = b ^ mask_key[i & 3]
            out.extend(masked)
        self._sock.sendall(out)

    def send_json(self, obj: Dict[str, Any]):
        raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        self._send_frame(0x1, raw)

    def _recv_exact(self, n: int, deadline: float) -> bytes:
        while len(self._rx_buf) < n:
            if not self._sock:
                raise EOFError("WebSocket closed")
            rem = deadline - time.time()
            if rem <= 0:
                raise TimeoutError("WebSocket read timed out")
            self._sock.settimeout(max(0.01, rem))
            chunk = self._sock.recv(65536)
            if not chunk:
                raise EOFError("WebSocket closed by peer")
            self._rx_buf.extend(chunk)
        res = bytes(self._rx_buf[:n])
        del self._rx_buf[:n]
        return res

    def recv_json(self, timeout: float = 0.45) -> Dict[str, Any]:
        import struct
        deadline = time.time() + max(0.02, timeout)
        msg_chunks = bytearray()
        in_fragment = False
        while True:
            hdr2 = self._recv_exact(2, deadline)
            fin = bool(hdr2[0] & 0x80)
            opcode = hdr2[0] & 0x0F
            masked = bool(hdr2[1] & 0x80)
            plen = hdr2[1] & 0x7F
            if plen == 126:
                plen = struct.unpack("!H", self._recv_exact(2, deadline))[0]
            elif plen == 127:
                plen = struct.unpack("!Q", self._recv_exact(8, deadline))[0]
            mask_key = self._recv_exact(4, deadline) if masked else b""
            payload = bytearray(self._recv_exact(plen, deadline)) if plen else bytearray()
            if masked and plen:
                for i in range(plen):
                    payload[i] ^= mask_key[i & 3]

            if opcode == 0x8:  # Close
                raise EOFError("WebSocket close frame received")
            if opcode == 0x9:  # Ping -> Pong
                try:
                    self._send_frame(0xA, bytes(payload))
                except Exception:
                    pass
                continue
            if opcode == 0xA:  # Pong
                continue
            if opcode == 0x1:
                msg_chunks = bytearray(payload)
                if fin:
                    return json.loads(msg_chunks.decode("utf-8", errors="replace"))
                in_fragment = True
            elif opcode == 0x0 and in_fragment:
                msg_chunks.extend(payload)
                if fin:
                    in_fragment = False
                    return json.loads(msg_chunks.decode("utf-8", errors="replace"))

    def close(self):
        sock = self._sock
        self._sock = None
        self._rx_buf.clear()
        if sock is not None:
            try:
                sock.settimeout(0.05)
                mask_key = os.urandom(4)
                sock.sendall(bytes([0x88, 0x80]) + mask_key)
            except Exception:
                pass
            try:
                sock.close()
            except Exception:
                pass


class GSXArrivalAutomator:
    """
    Automates GSX Pro v3 Arrival Gate Selection + Default Handler Selection + FollowMe=No:
      1. Opens GSX Menu via SimConnect LVars (`L:FSDT_GSX_MENU_OPEN` 0->1 pulse, `L:FSDT_GSX_MENU_CHOICE = -2`).
      2. Navigates from Main Menu ("Select another parking" / "Change parking") if needed.
      3. Selects the assigned Arrival Gate using both GSX Pro v3 Live Gate Search
         (`L:FSDT_GSX_SEARCH_*` + `L:FSDT_GSX_SEARCH_GEN` -> `./menu_live.html`)
         and hierarchical Terminal / Prefix / Numeric-Range navigation (`./menu`).
      4. Automatically selects the `(default)` Handling / Catering Operator when prompted.
      5. Automatically selects `"No"` when GSX prompts `"Request FollowMe?"`.
    """
    def __init__(self, hub: "InteroperabilityHub"):
        self.hub = hub
        self._lock = threading.Lock()
        self._seq_exec_lock = threading.Lock()
        self._active_run_id = 0
        self._running = False
        self._last_start_ts = 0.0
        self._last_finish_ts = 0.0
        self.state = "IDLE"          # IDLE | ARMED | INJECTING | SYNCED | FAILED | DELEGATED_BATC | DISABLED
        self.status_label = "GSX PRO: STANDBY"
        self.status_color = "#64748B"
        self.synced_gate: Optional[str] = None
        self.synced_icao: Optional[str] = None
        self.synced_couatl_icao: Optional[str] = None
        self._couatl_apt_cache: Tuple[float, int, Optional[str]] = (0.0, -1, None)
        self.couatl_err_path: str = os.path.expandvars(r"%APPDATA%\virtuali\Couatl.err")
        self._panel_dir_cache: Optional[str] = None
        self._custom_stand_cache: Dict[str, List[Dict[str, str]]] = {}
        self._re_couatl_enter = re.compile(
            r'\[GSX\]\s+onEnteredAirport\s+([A-Z0-9]{3,4})\b',
            re.IGNORECASE
        )
        self._re_couatl_exit = re.compile(
            r'\bonExitedAirport\s+([A-Z0-9]{3,4})\b',
            re.IGNORECASE
        )
        self._re_live_btn = re.compile(
            r'<button[^>]*\bdata-c="(\d+)"[^>]*>.*?<span\s+class="gl">(.*?)</span>',
            re.IGNORECASE | re.DOTALL
        )
        self._re_range = re.compile(
            r'(?:(?:RAMP|PARKING|STAND)\s+)?(?:GATES?|STANDS?|PARKINGS?|RAMPS?|DOCKS?|CARGO)?\s*\b([A-Z]{0,5})\s*(\d+)\s*(?:\-|to|\.\.)\s*(?:(?:RAMP|PARKING|STAND)\s+)?([A-Z]{0,5})\s*(\d+)\b',
            re.IGNORECASE
        )

    def _log(self, msg: str):
        try:
            sc = getattr(self.hub.backend, "simconnect_manager", None)
            if sc and hasattr(sc, "_log"):
                sc._log(f"[GSXAutomator] {msg}")
        except Exception:
            pass
        print(f"[GSXAutomator] {msg}")

    def _find_gsx_panel_dir(self) -> Optional[str]:
        if self._panel_dir_cache and os.path.isdir(self._panel_dir_cache):
            return self._panel_dir_cache

        candidates = []
        rel_sub = os.path.join("fsdreamteam-gsx-pro", "html_ui", "InGamePanels", "FSDT_GSX_Panel")

        # 1. Registry HKCU\Software\Fsdreamteam -> root
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Fsdreamteam") as k:
                root_val, _ = winreg.QueryValueEx(k, "root")
                if root_val and isinstance(root_val, str):
                    candidates.append(os.path.join(root_val, "MSFS", rel_sub))
        except Exception:
            pass

        # 2. Standard Addon Manager path
        candidates.append(os.path.join(r"C:\Program Files (x86)\Addon Manager\MSFS", rel_sub))
        candidates.append(os.path.join(r"C:\Addon Manager\MSFS", rel_sub))

        # 3. Configured & auto-detected MSFS Community folders
        try:
            comm20 = self.hub.config.settings.get("msfs_community_path", "")
            comm24 = self.hub.config.settings.get("msfs_community2024_path", "")
            if comm20:
                candidates.append(os.path.join(comm20, rel_sub))
            if comm24:
                candidates.append(os.path.join(comm24, rel_sub))
            from config import find_all_possible_community_folders
            for cf in find_all_possible_community_folders():
                candidates.append(os.path.join(cf, rel_sub))
        except Exception:
            pass

        valid_dirs = []
        seen = set()
        for c in candidates:
            norm = os.path.normpath(c)
            if norm in seen:
                continue
            seen.add(norm)
            if os.path.isdir(norm) and (
                os.path.isfile(os.path.join(norm, "FSDT_GSX_Panel.js"))
                or os.path.isfile(os.path.join(norm, "menu"))
            ):
                menu_f = os.path.join(norm, "menu")
                mtime = os.path.getmtime(menu_f) if os.path.exists(menu_f) else 0.0
                valid_dirs.append((mtime, norm))

        if valid_dirs:
            valid_dirs.sort(key=lambda x: x[0], reverse=True)
            self._panel_dir_cache = valid_dirs[0][1]
            return self._panel_dir_cache
        return None

    def is_gsx_installed(self) -> bool:
        """Returns True if the GSX Pro InGamePanel directory is installed on this PC."""
        return self._find_gsx_panel_dir() is not None

    def _read_status_html_airport(self) -> Tuple[float, Optional[str]]:
        """
        Reads the active airport ICAO from `FSDT_GSX_Panel/status.html` when available and recent.
        GSX Pro 4.x keeps `status.html` updated live even after a graceful Couatl restart stops
        writing to `Couatl.err`.
        """
        try:
            pdir = self._find_gsx_panel_dir()
            if not pdir:
                return (0.0, None)
            s_path = os.path.join(pdir, "status.html")
            if not os.path.isfile(s_path):
                return (0.0, None)
            st = os.stat(s_path)
            if (time.time() - st.st_mtime) > 1800.0:
                return (st.st_mtime, None)
            with open(s_path, "r", encoding="utf-8", errors="ignore") as f:
                raw_html = f.read(4096)
            m = re.search(r'<div[^>]*class="status-line"[^>]*>\s*([A-Z0-9]{4})\s*-\s*', raw_html)
            if m:
                return (st.st_mtime, m.group(1).strip().upper())
            return (st.st_mtime, None)
        except Exception:
            return (0.0, None)

    def get_couatl_active_airport(self) -> Optional[str]:
        """
        Determines which airport GSX Pro currently has active using `FSDT_GSX_Panel/status.html`
        and Couatl's session log (`%APPDATA%\\virtuali\\Couatl.err`):
          - Returns 4-letter ICAO (e.g. 'LIRF', 'HECA') when active.
          - Returns '' when Couatl is running in the current session between airports (`onExitedAirport`).
          - Returns None if unavailable, stale from a closed/restarted session, or Couatl stopped.
        Prevents premature arrival GSX injection into a neighboring airport before Couatl transitions,
        without stalling for 60s when `Couatl.err` stops updating after a graceful Couatl restart.
        """
        st_html_mtime, st_html_icao = self._read_status_html_airport()
        c_path = self.couatl_err_path
        if not c_path or not os.path.isfile(c_path):
            return st_html_icao
        try:
            st = os.stat(c_path)
            # If live GSX `status.html` was updated more recently than `Couatl.err` and carries an ICAO,
            # trust `status.html` immediately (handles Couatl 4.x graceful restarts where Couatl.err stops).
            if st_html_icao and st_html_mtime > (st.st_mtime + 1.0):
                return st_html_icao

            age_sec = time.time() - st.st_mtime
            if age_sec > 14400.0 and not is_process_running_win32((
                "Couatl64_MSFS2024.exe", "Couatl64_MSFS.exe", "Couatl.exe"
            )):
                return st_html_icao

            c_mtime, c_size, c_val = self._couatl_apt_cache
            if st.st_mtime == c_mtime and st.st_size == c_size:
                return c_val if c_val is not None else st_html_icao

            read_limit = 1048576
            with open(c_path, "r", encoding="utf-8", errors="ignore") as f:
                if st.st_size > read_limit:
                    f.seek(st.st_size - read_limit)
                text = f.read()

            active_icao = ""
            stopped = False
            saw_session_marker = False
            for raw_ln in text.splitlines():
                if "panic log started" in raw_ln or "Addon GSX loaded" in raw_ln or "GSX SimStart" in raw_ln:
                    active_icao = ""
                    stopped = False
                    saw_session_marker = True
                    continue
                if (
                    "GSX SimStop" in raw_ln
                    or "Stopping Application..." in raw_ln
                    or "Couatl is restarting gracefully" in raw_ln
                    or "onAppQuit: GSX" in raw_ln
                    or "disconnected from SimConnect" in raw_ln
                    or "CleanupDone" in raw_ln
                ):
                    active_icao = ""
                    stopped = True
                    continue
                m_en = self._re_couatl_enter.search(raw_ln)
                if m_en:
                    active_icao = m_en.group(1).strip().upper()
                    stopped = False
                    saw_session_marker = True
                    continue
                m_ex = self._re_couatl_exit.search(raw_ln)
                if m_ex:
                    ex_icao = m_ex.group(1).strip().upper()
                    if not active_icao or active_icao == ex_icao:
                        active_icao = ""
                    saw_session_marker = True

            res: Optional[str] = None if (stopped or not saw_session_marker) else active_icao
            self._couatl_apt_cache = (st.st_mtime, st.st_size, res)
            return res if res is not None else st_html_icao
        except Exception:
            return st_html_icao

    def is_running_or_synced_for(self, icao: str, gate: str) -> bool:
        """Returns True if an arrival sync is currently running or already completed for this exact (icao, gate)."""
        target_tok = clean_gate_token(gate)
        if not target_tok:
            return False
        want_icao_u = (icao or "").strip().upper()
        with self._lock:
            if not self.synced_icao or not self.synced_gate:
                return False
            if self.synced_icao.upper() != want_icao_u:
                return False
            if not gate_tokens_match(self.synced_gate, target_tok):
                return False
            is_running = self._running
            is_synced = (self.state == "SYNCED")
            prev_couatl_icao = self.synced_couatl_icao
        if is_running:
            return True
        if not is_synced:
            return False
        # If the earlier sync executed while Couatl was still inside a neighboring airport (e.g. 'HEAZ')
        # and Couatl has since transitioned into `want_icao_u` ('HECA'), that earlier sync was wiped!
        if prev_couatl_icao is not None and prev_couatl_icao.upper() != want_icao_u:
            cur_couatl = self.get_couatl_active_airport()
            if cur_couatl and cur_couatl.upper() == want_icao_u:
                return False
        return True

    def _read_menu_state(self, panel_dir: str) -> Dict[str, Any]:
        menu_file = os.path.join(panel_dir, "menu")
        live_file = os.path.join(panel_dir, "menu_live.html")
        is_open = False
        title = ""
        options: List[str] = []
        menu_mtime = 0.0
        live_options: List[Tuple[int, str]] = []
        live_mtime = 0.0

        try:
            if os.path.exists(menu_file):
                menu_mtime = os.path.getmtime(menu_file)
                with open(menu_file, "r", encoding="utf-8", errors="ignore") as f:
                    raw = f.read()
                if raw.strip():
                    lines = [ln.strip() for ln in raw.splitlines()]
                    if lines:
                        is_open = True
                        title = lines[0]
                        options = lines[1:11]
        except Exception:
            pass

        try:
            if os.path.exists(live_file):
                live_mtime = os.path.getmtime(live_file)
                if live_mtime >= (menu_mtime - 0.25) and (time.time() - live_mtime < 3.0):
                    with open(live_file, "r", encoding="utf-8", errors="ignore") as f:
                        html_raw = f.read()
                    for m in self._re_live_btn.finditer(html_raw):
                        c_idx = int(m.group(1))
                        lbl = re.sub(r'<[^>]+>', '', m.group(2)).strip()
                        if 0 <= c_idx <= 9 and lbl:
                            live_options.append((c_idx, lbl))
        except Exception:
            pass

        return {
            "is_open": is_open,
            "title": title,
            "options": options,
            "menu_mtime": menu_mtime,
            "live_options": live_options,
            "live_mtime": live_mtime,
        }

    def _is_valid_range_match(self, raw_lbl: str) -> Optional[re.Match]:
        """
        Returns the regex match if `raw_lbl` is a genuine GSX gate range header
        (e.g. 'Gates 1 - 10', 'Stands A 140 - A 160'), excluding individual gates
        whose descriptor contains '- 1x / J', '- 2x / J', or 'Safedock T2 - 1x / J'.
        """
        if not raw_lbl:
            return None
        s = raw_lbl.split("\t")[0].strip()
        if re.search(r'\b(?:with\s+safedock|\d+x\s*/\s*j|small|medium|heavy|walk\s+in|no\s+push)\b', s, re.IGNORECASE):
            return None
        m = self._re_range.search(s)
        if not m:
            return None
        try:
            start_n = int(m.group(2))
            end_n = int(m.group(4))
            if end_n <= start_n:
                return None
        except Exception:
            return None
        return m

    def _extract_gsx_gate_label(self, raw_lbl: str) -> str:
        """
        Strips GSX menu metadata from an individual gate option so that e.g.:
          'Gate 4 - Medium  No Push' -> 'Gate 4'
          'Gate M 1 - Ramp GA Small  - WALK IN, No Bus No Push (too small)' -> 'Gate M 1'
          'Gate T 31 with SafedockD - Small - T.o./2' -> 'Gate T 31'
          'Gate A 142 - 1x / J' -> 'Gate A 142'
          'Stand E 44 (Jetway)' -> 'Stand E 44'
        """
        if not raw_lbl:
            return ""
        s = raw_lbl.split("\t")[0].strip()
        s = re.sub(r'[\(\[].*?[\)\]]', '', s).strip()
        if not self._is_valid_range_match(s):
            s = re.split(r'\s+-\s+', s, maxsplit=1)[0].strip()
            s = re.sub(r'\s+with\s+.*$', '', s, flags=re.IGNORECASE).strip()
        return s

    @staticmethod
    def _extract_change_facility_gate(opt: str) -> Optional[str]:
        """
        Extracts the currently active gate token from a 'Change Facility [...]' option, e.g.:
          'Change Facility [Gate M  Gate M 1]' -> 'M 1'
          'Change Facility [Gate  Gate 4]' -> '4'
          'Change Facility [Terminal 2E  Stand E 44]' -> 'E 44'
          'Change Facility [Apron 1 North Gates | Gate A 142]' -> 'A 142'
        """
        m = re.search(r'change\s+facility\s*\[([^\]]+)\]', opt or "", re.IGNORECASE)
        if not m:
            return None
        inside = m.group(1).strip()
        if not inside:
            return None
        if "|" in inside:
            inside = inside.split("|")[-1].strip()
        explicit = re.findall(
            r'\b(?:Gate|Stand|Parking|Ramp|Dock)s?\s+([A-Z]{0,3}\s*\d+[A-Z]?)\b',
            inside,
            re.IGNORECASE
        )
        if explicit:
            return explicit[-1].strip()
        parts = [p.strip() for p in re.split(r'\s{2,}', inside) if p.strip()]
        return parts[-1] if parts else inside

    def _load_gsx_custom_stands_for_icao(self, icao: str) -> List[Dict[str, str]]:
        """
        Parses `%APPDATA%\\virtuali\\GSX\\MSFS\\<icao>*.py` and `<icao>*.ini` profiles to extract
        custom folder and gate name mappings (e.g. `CustomizedName("Apron 1 North Gates | Gate A #")`
        or `CustomizedName("Pier A (Gates A) |Gate §#")` where `#` is the stand number and `§` is
        the BGL section letter).
        """
        icao_u = (icao or "").strip().upper()
        if not icao_u:
            return []
        if icao_u in self._custom_stand_cache:
            return self._custom_stand_cache[icao_u]

        entries: List[Dict[str, str]] = []
        search_dirs = []
        cfg_gsx = ""
        try:
            cfg_gsx = str(self.hub.config.settings.get("gsx_profile_path") or "").strip()
        except Exception:
            pass
        if cfg_gsx and os.path.isdir(cfg_gsx):
            search_dirs.append(cfg_gsx)
        default_gsx = os.path.expandvars(r"%APPDATA%\virtuali\GSX\MSFS")
        if os.path.isdir(default_gsx) and os.path.normpath(default_gsx) not in [os.path.normpath(d) for d in search_dirs]:
            search_dirs.append(default_gsx)

        icao_l = icao_u.lower()
        py_files = []
        ini_files = []
        for d in search_dirs:
            try:
                for fn in os.listdir(d):
                    fn_l = fn.lower()
                    if re.match(r"^(?:gatefinder_[a-z0-9]{3,4}\.(?:ini|py)|[a-z0-9]{3,4}-gatefinder\.ini)$", fn_l):
                        continue  # GateFinder's own partial profiles hold no stand data
                    if not (fn_l.startswith(icao_l) and (len(fn_l) == 4 or not fn_l[4].isalpha())):
                        if not re.search(rf'(?:^|[_\-\s]){re.escape(icao_l)}(?:[_\-\.\s]|$)', fn_l):
                            continue
                    full_p = os.path.join(d, fn)
                    if fn_l.endswith(".py"):
                        py_files.append(full_p)
                    elif fn_l.endswith(".ini"):
                        ini_files.append(full_p)
            except Exception:
                pass

        # 1. Parse .py GSX profiles (e.g. ebbr_aerosoft_v2.py, LSGG-LimaTangoCH.py)
        for py_path in py_files:
            try:
                with open(py_path, "r", encoding="utf-8", errors="ignore") as f:
                    code = f.read()
                # Normalize Python 2 long-int dictionary keys like `1L :` -> `"1L":`
                code_norm = re.sub(r'\b(\d+[A-Z]+)\s*:', r'"\1":', code)

                class _Dummy:
                    def __init__(self, name="", *a, **kw):
                        self._name = str(name or "")
                    def __str__(self):
                        return self._name
                    def __repr__(self):
                        return self._name
                    def __hash__(self):
                        return hash(("__gsx_dummy__", self._name))
                    def __eq__(self, other):
                        return isinstance(other, _Dummy) and self._name == other._name
                    def __call__(self, *a, **kw):
                        return self
                    def __getattr__(self, name):
                        return _Dummy(f"{self._name}.{name}" if self._name else name)
                    def __getitem__(self, key):
                        return self
                    def __or__(self, other):
                        return self
                    def __ror__(self, other):
                        return self
                    def __add__(self, other):
                        return self
                    def __sub__(self, other):
                        return self
                    def __mul__(self, other):
                        return self

                class _CustName:
                    def __init__(self, text="", priority=0, *a, **kw):
                        self.text = str(text or "")

                env: Dict[str, Any] = {
                    "__builtins__": {
                        "True": True, "False": False, "None": None,
                        "range": range, "len": len, "str": str, "int": int, "float": float,
                        "dict": dict, "list": list, "tuple": tuple, "set": set,
                    },
                    "CustomizedName": _CustName,
                    "Gate": 1, "Parking": 2, "Ramp_GA": 3, "Ramp_Cargo": 4,
                    "WalkIn": 1, "wingtip": 0, "marshaller": 0,
                }
                for m_ident in re.finditer(r'\b([A-Za-z_][A-Za-z0-9_]*)\b', code_norm):
                    ident = m_ident.group(1)
                    if ident not in env:
                        env[ident] = _Dummy(ident)

                exec(compile(code_norm, py_path, "exec"), env)
                parkings = env.get("parkings")
                if isinstance(parkings, dict):
                    for sec_key, sec_dict in parkings.items():
                        if not isinstance(sec_dict, dict):
                            continue
                        sec_str = str(sec_key).upper().strip()
                        sec_letter = ""
                        m_sec = re.match(r'^(?:GATE|PARKING|STAND|RAMP|DOCK)_([A-Z0-9]+)$', sec_str)
                        if m_sec and m_sec.group(1) not in ("EXTRA", "CARGO", "GA", "MILITARY"):
                            sec_letter = m_sec.group(1)
                        for num_key, val in sec_dict.items():
                            cn_obj = None
                            if isinstance(val, (tuple, list)) and len(val) > 0:
                                if isinstance(val[0], _CustName):
                                    cn_obj = val[0]
                            elif isinstance(val, _CustName):
                                cn_obj = val
                            if not cn_obj or not cn_obj.text:
                                continue
                            if num_key is None:
                                raw_tpl = cn_obj.text
                                if "|" in raw_tpl:
                                    f_part, g_part = raw_tpl.split("|", 1)
                                    f_clean = f_part.strip()
                                    g_tpl = g_part.strip()
                                else:
                                    f_clean = ""
                                    g_tpl = raw_tpl.strip()
                                if f_clean and sec_letter:
                                    entries.append({
                                        "folder": f_clean,
                                        "gate_label": "",
                                        "raw_gate_label": g_tpl,
                                        "bgl_id": "",
                                        "num_key": "*",
                                        "sec_letter": sec_letter.upper(),
                                        "is_wildcard": True,
                                    })
                                continue
                            num_str = str(num_key).strip()
                            expanded = cn_obj.text.replace("#", num_str).replace("§", sec_letter)
                            if "|" in expanded:
                                folder_part, gate_part = expanded.split("|", 1)
                                folder_clean = folder_part.strip()
                                gate_clean = gate_part.strip()
                            else:
                                folder_clean = ""
                                gate_clean = expanded.strip()
                            gate_base = re.sub(r'[\(\[].*?[\)\]]', '', gate_clean).strip()
                            entries.append({
                                "folder": folder_clean,
                                "gate_label": gate_base or gate_clean,
                                "raw_gate_label": gate_clean,
                                "bgl_id": f"{sec_letter}{num_str}".upper(),
                                "num_key": num_str.upper(),
                                "sec_letter": sec_letter.upper(),
                                "is_wildcard": False,
                            })
            except Exception as exc:
                self._log(f"Note: could not parse GSX .py profile '{os.path.basename(py_path)}': {exc}")

        # 2. Parse .ini GSX profiles for `customname = Folder | Gate` if any
        for ini_path in ini_files:
            try:
                import configparser
                cp = configparser.ConfigParser(interpolation=None, strict=False)
                cp.read(ini_path, encoding="utf-8")
                for sec in cp.sections():
                    cname = cp.get(sec, "customname", fallback="").strip()
                    if not cname:
                        continue
                    sec_u = sec.upper().strip()
                    m_s = re.match(r'^(?:GATE|PARKING|STAND|RAMP|DOCK)(?:_([A-Z0-9]+))?\s+(\S+)$', sec_u)
                    sec_letter = (m_s.group(1) or "") if m_s else ""
                    num_str = m_s.group(2) if m_s else sec_u
                    expanded = cname.replace("#", num_str).replace("§", sec_letter)
                    if "|" in expanded:
                        folder_part, gate_part = expanded.split("|", 1)
                        folder_clean = folder_part.strip()
                        gate_clean = gate_part.strip()
                    else:
                        folder_clean = ""
                        gate_clean = expanded.strip()
                    gate_base = re.sub(r'[\(\[].*?[\)\]]', '', gate_clean).strip()
                    entries.append({
                        "folder": folder_clean,
                        "gate_label": gate_base or gate_clean,
                        "raw_gate_label": gate_clean,
                        "bgl_id": f"{sec_letter}{num_str}".upper(),
                        "num_key": num_str.upper(),
                        "sec_letter": sec_letter.upper(),
                    })
            except Exception:
                pass

        self._custom_stand_cache[icao_u] = entries
        return entries

    def _resolve_gsx_py_custom_stand(
        self,
        icao: str,
        target_gate: str,
        tokens: Dict[str, str],
        bgl_gate_hint: Optional[str] = None
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        Returns `(custom_folder, custom_gate_label)` for `(icao, target_gate)` if defined in a
        local GSX `.py` or `.ini` profile (e.g. `("Apron 1 North Gates", "Gate A 142")` for `EBBR` `A 142`,
        or `("Terminal 4 G Gates", "Gate G8B")` for `WSSS` `GB 8` / `G 8`).
        """
        entries = self._load_gsx_custom_stands_for_icao(icao)
        if not entries:
            return None, None

        for cand_gate in ([target_gate, bgl_gate_hint] if bgl_gate_hint and bgl_gate_hint != target_gate else [target_gate]):
            if not cand_gate:
                continue
            c_toks = tokens if cand_gate == target_gate else parse_gsx_gate_tokens(cand_gate)
            target_tok = clean_gate_token(cand_gate)
            want_pre = (c_toks.get("prefix") or "").upper()
            want_num = (c_toks.get("number") or "").upper()
            want_suf = (c_toks.get("suffix") or "").upper()
            want_num_suf = f"{want_num}{want_suf}".upper()

            # Pass 1: Exact token match on expanded custom `gate_label`
            for e in entries:
                if e.get("is_wildcard"):
                    continue
                if e["gate_label"] and gate_tokens_match(e["gate_label"], target_tok):
                    return (e["folder"] or None), (e["gate_label"] or None)

            # Pass 2: Exact match on underlying BGL ID
            bgl_matches = []
            for e in entries:
                if e.get("is_wildcard"):
                    continue
                if e["bgl_id"] == target_tok or (want_num_suf and e["num_key"] == want_num_suf) or (want_num and not want_suf and e["num_key"] == want_num):
                    bgl_matches.append(e)
            if len(bgl_matches) == 1:
                e = bgl_matches[0]
                return (e["folder"] or None), (e["gate_label"] or None)
            elif len(bgl_matches) > 1 and want_pre:
                for e in bgl_matches:
                    t_e = parse_gsx_gate_tokens(e["gate_label"])
                    if (t_e.get("prefix") or "").upper() == want_pre or e["sec_letter"] == want_pre:
                        return (e["folder"] or None), (e["gate_label"] or None)

            # Pass 3: Wildcard section rule (`GATE_G: { None: CustomizedName("Terminal 4 G Gates | Gate G#§") }`)
            if want_pre and want_num:
                primary_pre = want_pre[0] if len(want_pre) == 2 else want_pre
                mars_suf = want_pre[1] if (len(want_pre) == 2 and not want_suf) else want_suf
                for e in entries:
                    if not e.get("is_wildcard"):
                        continue
                    if e["sec_letter"] in (want_pre, primary_pre):
                        tpl = e.get("raw_gate_label") or ""
                        exp_lbl = re.sub(r'[\(\[].*?[\)\]]', '', tpl.replace("#", want_num).replace("§", mars_suf)).strip()
                        return (e["folder"] or None), (exp_lbl or None)

        return None, None

    @staticmethod
    def _is_forbidden_couatl_ui_option(opt_str: str) -> bool:
        """
        Hard firewall against any GSX menu option that launches an external Couatl wxPython
        desktop window (`AirportViewerDialog` / `"Select Parking"`, `ParkingEditor`, `AircraftEditor`),
        saves/edits positions, or restarts Couatl.
        """
        if not opt_str:
            return False
        ol = opt_str.lower()
        return bool(
            re.search(
                r'reposition\s+from\s+map|\bfrom\s+map\b|\bon\s+map\b|\bview\s+map\b'
                r'|\bcustomize\b|\bsave\s+location\b|\bsaved\s+location\b'
                r'|\btowing\b|\bprogressive\s+taxi\b|\breset\s+position\b|\brestart\s+couatl\b',
                ol
            )
        )

    def _is_individual_gate_option(self, label: str) -> bool:
        """
        Returns True if `label` is an individual selectable gate/stand option
        (e.g. 'Gate 4 - Medium  No Push', 'Gate M 1 - Ramp GA Small...') rather than
        a group/folder header ('Gate \\t(11 suitable parkings)', 'Terminal 2A', 'Gates 1 - 10').
        """
        s = (label or "").strip()
        if not s:
            return False
        if self._is_forbidden_couatl_ui_option(s):
            return False
        sl = s.lower()
        if "suitable parking" in sl or "change facility" in sl:
            return False
        if re.search(r'\b(?:next\s*page|previous|more|request\s+|revoke\s+|free\s+this|just\s+warp|show\s+me|reposition\s+here|reposition\s+aircraft|reset\s+position|customize|back)\b', sl):
            return False
        if self._is_valid_range_match(s):
            return False
        base = self._extract_gsx_gate_label(s)
        u = base.upper()
        if re.match(r'^(?:(?:RAMP|PARKING|STAND|APRON)\s+)?CARGO\s+[A-Z]{0,3}\s*\d+[A-Z]?$', u):
            return True
        if re.match(r'^(GATES|STANDS|PARKINGS|RAMPS|DOCKS|TERMINAL|APRON|CONCOURSE|PIER|SECTOR|AREA|CARGO|NORTH|SOUTH|EAST|WEST|MAIN|ALL)\b', u):
            return False
        if " - " in s:
            t = parse_gsx_gate_tokens(base)
            if t.get("number"):
                return True
        if re.match(r'^(?:GATE|STAND|PARKING|RAMP|DOCK)\s+[A-Z]{0,3}\s*\d+[A-Z]?$', u):
            return True
        return False

    def _is_group_or_range_label(self, label: str) -> bool:
        s = (label or "").strip()
        if not s:
            return True
        if self._is_forbidden_couatl_ui_option(s):
            return True
        sl = s.lower()
        if "suitable parking" in sl or "change facility" in sl:
            return True
        if re.search(r'\b(?:next\s*page|previous|more|request\s+|revoke\s+|free\s+this|just\s+warp|show\s+me|reposition\s+here|reposition\s+aircraft|reset\s+position|customize|back)\b', sl):
            return True
        if self._is_valid_range_match(s):
            return True
        base_u = self._extract_gsx_gate_label(s).upper()
        if re.match(r'^(?:(?:RAMP|PARKING|STAND|APRON)\s+)?CARGO\s+[A-Z]{0,3}\s*\d+[A-Z]?$', base_u):
            return False
        if re.match(r'^(GATES|STANDS|PARKINGS|RAMPS|DOCKS|TERMINAL|APRON|CONCOURSE|PIER|SECTOR|AREA|CARGO|NORTH|SOUTH|EAST|WEST|MAIN|ALL\b|NEXT\b|MORE\b|PREVIOUS\b)', base_u):
            return True
        return False

    def _find_exact_gate_option(
        self,
        indexed_opts: List[Tuple[int, str]],
        target_gate: str,
        tokens: Dict[str, str],
        custom_gate_label: Optional[str] = None,
        bgl_gate_hint: Optional[str] = None
    ) -> Optional[int]:
        target_tok = clean_gate_token(target_gate)
        custom_tok = clean_gate_token(custom_gate_label) if custom_gate_label else ""
        bgl_tok = clean_gate_token(bgl_gate_hint) if bgl_gate_hint else ""
        if not target_tok and not custom_tok and not bgl_tok:
            return None

        # 1. Primary pass: prioritize custom .py GSX rename -> MSFS BGL raw_name (when distinct
        #    from OSM ref, e.g. LFRB OSM Stand '15' = MSFS BGL 'Parking 21') -> target_gate token.
        custom_hit: Optional[int] = None
        bgl_hit: Optional[int] = None
        target_hit: Optional[int] = None
        prefer_bgl_over_target = bool(
            bgl_tok
            and not custom_tok
            and target_tok
            and not gate_tokens_match(bgl_tok, target_tok)
        )
        for idx, raw_lbl in indexed_opts:
            if not raw_lbl or self._is_group_or_range_label(raw_lbl):
                continue
            base_lbl = self._extract_gsx_gate_label(raw_lbl)
            cand_tok = clean_gate_token(base_lbl)
            if not cand_tok:
                continue
            if custom_hit is None and custom_tok and gate_tokens_match(cand_tok, custom_tok):
                custom_hit = idx
            if bgl_hit is None and bgl_tok and gate_tokens_match(cand_tok, bgl_tok):
                bgl_hit = idx
            if target_hit is None and target_tok and gate_tokens_match(cand_tok, target_tok):
                target_hit = idx
        if custom_hit is not None:
            return custom_hit
        if prefer_bgl_over_target and bgl_hit is not None:
            return bgl_hit
        if target_hit is not None:
            return target_hit
        if bgl_hit is not None:
            return bgl_hit

        # 2. Secondary pass: if target_gate has no distinct suffix (e.g. 'P8' or 'P8P' where suffix==prefix),
        # OR if target_gate has an OSM sub-stand letter suffix (e.g. 'P2A' / 'P2B' at LFKC) or 2-letter MARS
        # prefix (e.g. 'GB 8' at WSSS -> 'Gate G8B' or 'Gate G8')
        want_pre = (tokens.get("prefix") or "").upper()
        want_num = (tokens.get("number") or "").upper()
        want_suf = (tokens.get("suffix") or "").upper()
        want_is_cargo = bool(tokens.get("is_cargo") or ("CARGO" in target_tok))
        if want_num:
            pre_num_matches = []
            for idx, raw_lbl in indexed_opts:
                if not raw_lbl or self._is_group_or_range_label(raw_lbl):
                    continue
                base_lbl = self._extract_gsx_gate_label(raw_lbl)
                t = parse_gsx_gate_tokens(base_lbl)
                cand_is_cargo = bool(t.get("is_cargo"))
                if cand_is_cargo != want_is_cargo:
                    if not want_is_cargo or re.match(r'^GATE\b', base_lbl, re.IGNORECASE):
                        continue
                if (t.get("prefix") or "").upper() == want_pre and (t.get("number") or "").upper() == want_num:
                    pre_num_matches.append((idx, (t.get("suffix") or "").upper()))
            if len(pre_num_matches) == 1:
                return pre_num_matches[0][0]
            elif len(pre_num_matches) > 1 and (not want_suf or want_suf == want_pre):
                for idx_m, suf_m in pre_num_matches:
                    if not suf_m or suf_m == want_pre:
                        return idx_m

            # 2B. Two-letter OSM MARS prefix (e.g. 'GB 8' <-> BGL 'Gate G8B' or 'Gate G8')
            if len(want_pre) == 2 and not want_suf:
                mars_pre = want_pre[0]
                mars_suf = want_pre[1]
                mars_cands = []
                for idx, raw_lbl in indexed_opts:
                    if not raw_lbl or self._is_group_or_range_label(raw_lbl):
                        continue
                    base_lbl = self._extract_gsx_gate_label(raw_lbl)
                    t = parse_gsx_gate_tokens(base_lbl)
                    if (t.get("prefix") or "").upper() == mars_pre and (t.get("number") or "").upper() == want_num:
                        mars_cands.append((idx, (t.get("suffix") or "").upper()))
                for idx_m, suf_m in mars_cands:
                    if suf_m == mars_suf:
                        return idx_m
                for idx_m, suf_m in mars_cands:
                    if not suf_m or suf_m == mars_pre:
                        return idx_m
                if len(mars_cands) == 1:
                    return mars_cands[0][0]

        # 3. Tertiary check: if target_gate is purely numeric (e.g. '214') and GSX lists 'Gate B 214',
        # OR if target_gate has a prefix ('B 214') and GSX lists 'Stand 214' (unprefixed) when only 1 stand with that number exists on screen
        if tokens.get("number"):
            want_num_suf = f"{tokens['number']}{tokens.get('suffix', '')}".upper()
            matches = []
            for idx, raw_lbl in indexed_opts:
                if not raw_lbl or self._is_group_or_range_label(raw_lbl):
                    continue
                base_lbl = self._extract_gsx_gate_label(raw_lbl)
                t = parse_gsx_gate_tokens(base_lbl)
                cand_is_cargo = bool(t.get("is_cargo"))
                if cand_is_cargo != want_is_cargo:
                    if not want_is_cargo or re.match(r'^GATE\b', base_lbl, re.IGNORECASE):
                        continue
                cand_pre = (t.get("prefix") or "").upper()
                if not want_pre or not cand_pre or cand_pre == want_pre:
                    if f"{t['number']}{t['suffix']}".upper() == want_num_suf:
                        matches.append(idx)
            if len(matches) == 1:
                return matches[0]
        return None

    def _find_group_or_range_option(
        self,
        options: List[str],
        tokens: Dict[str, str],
        terminal_hint: str,
        visited_labels: set,
        cur_sig: Any = None,
        custom_folder: Optional[str] = None
    ) -> Optional[Tuple[int, str]]:
        want_prefix = (tokens.get("prefix") or "").upper()
        want_num_str = tokens.get("number") or ""
        want_num = int(want_num_str) if want_num_str.isdigit() else None

        def _is_visited(opt_str: str, is_pagination: bool = False) -> bool:
            if not opt_str:
                return True
            if is_pagination and cur_sig is not None:
                return (cur_sig, opt_str) in visited_labels
            return (opt_str in visited_labels) or (cur_sig is not None and (cur_sig, opt_str) in visited_labels)

        def _is_candidate_group(opt_str: str) -> bool:
            if not opt_str or _is_visited(opt_str, is_pagination=False):
                return False
            if self._is_forbidden_couatl_ui_option(opt_str):
                return False
            if self._is_individual_gate_option(opt_str):
                return False
            ol = opt_str.lower()
            if (
                "change facility" in ol
                or re.search(
                    r'\b(?:request\s+|revoke\s+|free\s+this|just\s+warp|show\s+me|reposition\s+here|reposition\s+from\s+map|reposition\s+aircraft|reset\s+position|customize|previous\s*page|next\s*page|more|back)\b',
                    ol
                )
            ):
                return False
            return True

        def _clean_group_title(opt_str: str) -> str:
            return re.sub(r'[\(\[].*?[\)\]]', '', opt_str.split("\t")[0]).strip()

        def _find_generic_unprefixed() -> Optional[Tuple[int, str]]:
            # Generic unprefixed "Gate" / "Gates" / "Stand" / "Stands" / "Parking" / "All Gates" group
            # Strictly requires no trailing letter prefix so 'Gate H' or 'Gate M' is NEVER matched when want_prefix == ""
            for allow_zero_suitable in (False, True):
                for idx, opt in enumerate(options):
                    if not _is_candidate_group(opt):
                        continue
                    if self._is_valid_range_match(opt):
                        continue
                    if not allow_zero_suitable and "(0 suitable parking" in opt.lower():
                        continue
                    grp_title = _clean_group_title(opt)
                    if re.match(r'^(?:ALL\s+)?(?:GATES?|STANDS?|PARKINGS?|RAMPS?|DOCKS?)$', grp_title, re.IGNORECASE):
                        return idx, opt
            return None

        def _find_next_page() -> Optional[Tuple[int, str]]:
            for idx, opt in enumerate(options):
                if not opt or _is_visited(opt, is_pagination=True):
                    continue
                if re.search(r'\b(?:NEXT\s*PAGE|MORE|NEXT)\b', opt, re.IGNORECASE):
                    return idx, opt
            return None

        def _find_back_or_prev_page() -> Optional[Tuple[int, str]]:
            # Prefer '↑ Back' when inside a subfolder that has exhausted its options/pages,
            # then '← Previous Page' when on Page 2+ of a menu list.
            for pat_b in (r'\bback\b', r'\bprevious\s*page\b|\bprevious\b'):
                for idx, opt in enumerate(options):
                    if not opt or _is_visited(opt, is_pagination=True):
                        continue
                    if re.search(pat_b, opt, re.IGNORECASE):
                        return idx, opt
            return None

        # 0. "Show all positions" inside an airline-filtered terminal submenu
        # (e.g. "Gate T positions for your airline (CCM)" -> [0] "Show all positions")
        # Since Step 7A (_find_exact_gate_option) runs before _find_group_or_range_option,
        # reaching here means the target gate was not in the airline-filtered subset.
        for idx, opt in enumerate(options):
            if not opt or _is_visited(opt, is_pagination=True):
                continue
            if re.search(r'\bshow\s+all\s+positions\b', opt, re.IGNORECASE):
                return idx, opt

        # 0B. Exact or substring match against custom GSX profile folder name (from `<icao>*.py` / `<icao>*.ini`)
        # e.g. "Apron 1 North Gates" for EBBR A 142, "Apron 2 North Gates" for EBBR B 214, "Pier A (Gates A)" for LSGG A1
        if custom_folder:
            cf_raw_u = custom_folder.split("\t")[0].strip().upper()
            cf_clean_u = re.sub(r'[\(\[].*?[\)\]]', '', cf_raw_u).strip()
            for idx, opt in enumerate(options):
                if not _is_candidate_group(opt):
                    continue
                raw_title_u = opt.split("\t")[0].strip().upper()
                grp_u = _clean_group_title(opt).upper()
                if raw_title_u == cf_raw_u or (cf_clean_u and grp_u == cf_clean_u):
                    return idx, opt
            for idx, opt in enumerate(options):
                if not _is_candidate_group(opt):
                    continue
                grp_u = _clean_group_title(opt).upper()
                if cf_clean_u and len(cf_clean_u) >= 4 and len(grp_u) >= 4 and (cf_clean_u in grp_u or grp_u in cf_clean_u):
                    return idx, opt

        # 1. Numeric range match (e.g. "Gates E 1 - E 67", "Gates 40 - 49", "Stands 1 - 50")
        if want_num is not None:
            for idx, opt in enumerate(options):
                if not _is_candidate_group(opt):
                    continue
                m = self._is_valid_range_match(opt)
                if m:
                    p1 = (m.group(1) or "").upper()
                    n1 = int(m.group(2))
                    p2 = (m.group(3) or p1).upper()
                    n2 = int(m.group(4))
                    if p1 in ("GATE", "GATES", "STAND", "STANDS", "PARKING", "RAMP", "DOCK", "CARGO"):
                        p1 = ""
                    if p2 in ("GATE", "GATES", "STAND", "STANDS", "PARKING", "RAMP", "DOCK", "CARGO"):
                        p2 = p1
                    if want_prefix:
                        if p1 and p1 != want_prefix and p2 != want_prefix:
                            continue
                    else:
                        if p1 and not re.match(r'^(GATE|STAND|PARKING|RAMP|DOCK|CARGO)S?$', p1):
                            continue
                    if min(n1, n2) <= want_num <= max(n1, n2):
                        return idx, opt

        # 1B. Dedicated Cargo folder match when targeting a Cargo stand (e.g. 'Cargo', 'Ramp Cargo', 'Cargo Apron')
        if tokens.get("is_cargo"):
            for idx, opt in enumerate(options):
                if not _is_candidate_group(opt):
                    continue
                if "(0 suitable parking" in opt.lower():
                    continue
                grp_u = _clean_group_title(opt).upper()
                if re.search(r'\bCARGO\b', grp_u):
                    return idx, opt

        # 2. Explicit Prefix group match (e.g. "Gate E", "Gates E", "Stand E", "Pier E", "Concourse E", "Terminal E",
        # "Terminal 4 G Gates", or parenthetical hint like "Pier A (Gates A)")
        if want_prefix:
            pref_cands = [want_prefix]
            if len(want_prefix) == 2 and want_prefix[0] not in pref_cands:
                pref_cands.append(want_prefix[0])
            for wp_cand in pref_cands:
                pat = re.compile(
                    rf'^(?:GATES?|STANDS?|PARKINGS?|RAMPS?|DOCKS?|PIER|CONCOURSE|TERMINAL|APRON|SECTOR|AREA)\s+{re.escape(wp_cand)}$'
                    rf'|^{re.escape(wp_cand)}\s+(?:GATES?|STANDS?|PARKINGS?|PIER|CONCOURSE|APRON)$'
                    rf'|^(?:TERMINAL|PIER|CONCOURSE|APRON|SECTOR|AREA)\s+[A-Z0-9]+\s+{re.escape(wp_cand)}\s+(?:GATES?|STANDS?|PARKINGS?|RAMPS?)$'
                    rf'|^{re.escape(wp_cand)}$',
                    re.IGNORECASE
                )
                paren_pat = re.compile(
                    rf'\(\s*(?:GATES?|STANDS?|PARKINGS?|RAMPS?|PIER|CONCOURSE|APRON)?\s*{re.escape(wp_cand)}\s*\)',
                    re.IGNORECASE
                )
                for idx, opt in enumerate(options):
                    if not _is_candidate_group(opt):
                        continue
                    grp_title = _clean_group_title(opt)
                    raw_head = opt.split("\t")[0].strip()
                    if pat.search(grp_title) or paren_pat.search(raw_head):
                        return idx, opt

        # If a specific `custom_folder` is known from the airport's GSX profile and was not on this page,
        # paginate via "Next Page ►" before guessing generic zone/terminal numbers!
        if custom_folder:
            nxt_cf = _find_next_page()
            if nxt_cf is not None:
                return nxt_cf

        # 2B. Apron / Terminal / Pier / Concourse Number Correlation:
        # Many custom sceneries (e.g. EBBR Aerosoft) group Gate A (100-series) into "Apron 1 North/South Gates"
        # and Gate B (200-series) into "Apron 2 North/South Gates".
        zone_nums: List[int] = []
        if want_num is not None and want_num >= 100:
            hundreds = want_num // 100
            if 1 <= hundreds <= 9:
                zone_nums.append(hundreds)
        if len(want_prefix) == 1 and "A" <= want_prefix <= "F":
            p_num = ord(want_prefix) - ord("A") + 1
            if p_num not in zone_nums:
                zone_nums.append(p_num)
        sub_gate_letter_re = re.compile(r'\b([A-Z])\s+(?:GATES?|STANDS?|PARKINGS?|RAMPS?)$', re.IGNORECASE)
        for z_num in zone_nums:
            z_pat = re.compile(
                rf'^(?:APRON|TERMINAL|PIER|CONCOURSE|SECTOR|AREA)\s+0*{z_num}\b',
                re.IGNORECASE
            )
            for idx, opt in enumerate(options):
                if not _is_candidate_group(opt):
                    continue
                if "(0 suitable parking" in opt.lower():
                    continue
                grp_title = _clean_group_title(opt)
                m_sgl = sub_gate_letter_re.search(grp_title)
                if m_sgl and want_prefix and m_sgl.group(1).upper() != want_prefix[0]:
                    continue
                if z_pat.search(grp_title):
                    return idx, opt

        # 3. Terminal hint match from GateFinder airport DB (e.g. "Terminal 2A", "Terminal 1")
        if terminal_hint:
            t_clean = re.sub(r'\(.*?\)', '', terminal_hint).strip().upper()
            ignored_Generic = (
                "MAIN APRON", "APRON", "GATE", "GATES", "STAND", "STANDS",
                "PARKING", "RAMP", "RAMPS", "ALL PARKING POSITIONS", "PARKING POSITIONS"
            )
            if t_clean and t_clean not in ignored_Generic:
                other_prefix_re = re.compile(
                    r'^(?:GATES?|STANDS?|PARKINGS?|RAMPS?|DOCKS?|APRON)\s+([A-Z]{1,3})$',
                    re.IGNORECASE
                )
                for idx, opt in enumerate(options):
                    if not _is_candidate_group(opt):
                        continue
                    grp_u = _clean_group_title(opt).upper()
                    if not grp_u or grp_u in ignored_Generic:
                        continue
                    m_op = other_prefix_re.match(grp_u)
                    if m_op and want_prefix and m_op.group(1).upper() != want_prefix:
                        continue
                    m_sgl = sub_gate_letter_re.search(grp_u)
                    if m_sgl and want_prefix and m_sgl.group(1).upper() != want_prefix[0]:
                        continue
                    if t_clean == grp_u or (len(grp_u) >= 5 and (t_clean in grp_u or grp_u in t_clean)):
                        return idx, opt

        # 4 & 5. When looking for a letter-prefixed gate (e.g. "U 3" -> want_prefix="U"),
        # paginate via "Next Page ►" FIRST so we reach Page 2 / Page 3 where "Gate U" lives,
        # before falling back to generic unprefixed "Gate" / "Parking" / "Ramp" folders.
        if want_prefix:
            nxt = _find_next_page()
            if nxt is not None:
                return nxt
            gen = _find_generic_unprefixed()
            if gen is not None:
                return gen
        else:
            gen = _find_generic_unprefixed()
            if gen is not None:
                return gen
            nxt = _find_next_page()
            if nxt is not None:
                return nxt

        # 6. If Next Page is exhausted on the current page, try any remaining unvisited candidate
        # group folder (preferring specific named folders over "All parking positions").
        for allow_all_pos in (False, True):
            for idx, opt in enumerate(options):
                if not _is_candidate_group(opt):
                    continue
                if "(0 suitable parking" in opt.lower():
                    continue
                grp_u = _clean_group_title(opt).upper()
                is_all_pos = ("ALL PARKING" in grp_u or "ALL POSITIONS" in grp_u)
                if is_all_pos != allow_all_pos:
                    continue
                return idx, opt

        # 7. Backtrack via '↑ Back' (out of an exhausted subfolder) or '← Previous Page' (back to Page 1)
        back_or_prev = _find_back_or_prev_page()
        if back_or_prev is not None:
            return back_or_prev

        return None

    def set_armed(self, icao: str, gate: str, note: Optional[str] = None):
        with self._lock:
            self._active_run_id += 1
            self._running = False
            self.state = "ARMED"
            self.synced_icao = icao
            self.synced_gate = gate
            self.status_label = note if note else f"GSX PRO: ARMED FOR TOUCHDOWN ({gate})"
            self.status_color = "#38BDF8"

    def set_delegated_batc(self, icao: str, gate: str):
        with self._lock:
            self._active_run_id += 1
            self._running = False
            self.state = "DELEGATED_BATC"
            self.synced_icao = icao
            self.synced_gate = gate
            self.status_label = "GSX PRO: MANAGED BY BEYONDATC"
            self.status_color = "#38BDF8"

    def set_disabled(self):
        with self._lock:
            self._active_run_id += 1
            self._running = False
            self.state = "DISABLED"
            self.status_label = "GSX PRO: AUTO-SYNC OFF"
            self.status_color = "#64748B"

    def set_not_installed(self):
        with self._lock:
            self._active_run_id += 1
            self._running = False
            self.state = "NOT_INSTALLED"
            self.status_label = "GSX PRO: NOT INSTALLED"
            self.status_color = "#64748B"

    def get_status_dict(self) -> Dict[str, Any]:
        installed = self.is_gsx_installed()
        auto_enabled = bool(self.hub.config.settings.get("auto_inject_gsx", True))
        with self._lock:
            if not installed:
                return {
                    "state": "NOT_INSTALLED",
                    "label": "GSX PRO: NOT INSTALLED",
                    "color": "#64748B",
                    "synced": False,
                    "running": False,
                    "gate": self.synced_gate,
                    "icao": self.synced_icao,
                    "installed": False,
                    "visible": False,
                }
            if not auto_enabled and not self._running:
                return {
                    "state": "DISABLED",
                    "label": "GSX PRO: AUTO-SYNC OFF",
                    "color": "#64748B",
                    "synced": False,
                    "running": False,
                    "gate": self.synced_gate,
                    "icao": self.synced_icao,
                    "installed": True,
                    "visible": False,
                }
            return {
                "state": self.state,
                "label": self.status_label,
                "color": self.status_color,
                "synced": (self.state == "SYNCED"),
                "running": self._running,
                "gate": self.synced_gate,
                "icao": self.synced_icao,
                "installed": True,
                "visible": True,
            }

    def start_arrival_sync(
        self,
        icao: str,
        target_gate: str,
        terminal_hint: str = "",
        manual: bool = False,
        initial_delay_sec: float = 0.0,
        wait_for_batc_gsx: bool = False,
        warp: bool = False,
        fallback_warp_coords: Optional[Tuple[Optional[float], Optional[float], Optional[float]]] = None,
        bgl_gate_hint: Optional[str] = None,
        target_coords: Optional[Tuple[Optional[float], Optional[float]]] = None
    ):
        if not target_gate or target_gate in ("N/A", "No Gate Found", "No Suitable Stand"):
            return
        if not self.is_gsx_installed():
            self.set_not_installed()
            return
        now_t = time.time()
        with self._lock:
            # Debounce rapid duplicate clicks (< 2.0s) for the exact same (icao, gate) while already running
            if (
                not warp
                and self._running
                and self.synced_icao
                and self.synced_gate
                and self.synced_icao.upper() == (icao or "").upper()
                and gate_tokens_match(self.synced_gate, target_gate)
                and (now_t - self._last_start_ts) < 2.0
            ):
                return
            self._active_run_id += 1
            run_id = self._active_run_id
            self._running = True
            self._last_start_ts = now_t
            self.state = "INJECTING"
            self.synced_icao = icao
            self.synced_gate = target_gate
            self.status_label = (
                f"GSX PRO: REPOSITIONING TO {target_gate}..."
                if warp
                else f"GSX PRO: SELECTING STAND {target_gate}..."
            )
            self.status_color = "#38BDF8" if warp else "#F59E0B"

        t = threading.Thread(
            target=self._run_sequence,
            args=(
                run_id, icao, target_gate, terminal_hint, manual,
                initial_delay_sec, wait_for_batc_gsx, warp,
                fallback_warp_coords, bgl_gate_hint, target_coords
            ),
            daemon=True
        )
        t.start()

    def _finish(self, run_id: int, success: bool, label: str, color: str, toast_event_type: str = "GSX_SYNCED"):
        with self._lock:
            if run_id != self._active_run_id:
                return
            self._running = False
            self._last_finish_ts = time.time()
            self.state = "SYNCED" if success else "FAILED"
            self.status_label = label
            self.status_color = color
            task = self.hub.gsx_injection_task
            task_id = task.get("task_id") if isinstance(task, dict) else None

        if task_id is not None:
            self.hub.acknowledge_gsx_injection(task_id, success)
        if success and self.synced_icao and self.synced_gate and hasattr(self.hub, "_emit_gate_toast"):
            try:
                task_ph = (task.get("phase") if isinstance(task, dict) else None) or "arrival"
                dec = self.hub.active_decision.get(task_ph)
                src = dec.source if dec else GateSource.GSX_LIVE
                self.hub._emit_gate_toast(
                    phase=task_ph,
                    icao=self.synced_icao,
                    gate_id=self.synced_gate,
                    source=src,
                    event_type=toast_event_type
                )
            except Exception:
                pass

    def _run_sequence(
        self,
        run_id: int,
        icao: str,
        target_gate: str,
        terminal_hint: str,
        manual: bool,
        initial_delay_sec: float = 0.0,
        wait_for_batc_gsx: bool = False,
        warp: bool = False,
        fallback_warp_coords: Optional[Tuple[Optional[float], Optional[float], Optional[float]]] = None,
        bgl_gate_hint: Optional[str] = None,
        target_coords: Optional[Tuple[Optional[float], Optional[float]]] = None
    ):
        if wait_for_batc_gsx:
            with self._lock:
                if run_id != self._active_run_id:
                    return
                self.status_label = f"GSX PRO: SYNCING WITH BEYONDATC ({target_gate})..."
            # Stage 1: Wait up to 5.0s for BeyondATC to start '[GSX] Execute Gate Assignment Flow'
            # (BeyondATC triggers this right after pilot readback, ~3.5s after the taxi clearance).
            start_deadline = time.time() + 5.0
            while time.time() < start_deadline:
                with self._lock:
                    if run_id != self._active_run_id:
                        return
                if getattr(self.hub, "batc_gsx_flow_started_event", None) and self.hub.batc_gsx_flow_started_event.is_set():
                    break
                if self.hub.batc_gsx_flow_done_event.is_set():
                    break
                time.sleep(0.05)

            # Stage 2: If BeyondATC started its GSX flow, wait up to 9.0s for '[GSX] Completed Gate Assignment Flow'
            if getattr(self.hub, "batc_gsx_flow_started_event", None) and self.hub.batc_gsx_flow_started_event.is_set():
                done_deadline = time.time() + 9.0
                while time.time() < done_deadline:
                    with self._lock:
                        if run_id != self._active_run_id:
                            return
                    if self.hub.batc_gsx_flow_done_event.is_set():
                        break
                    time.sleep(0.05)

            # Fast-Path Check: Did BeyondATC already select the exact matching stand and 'No' for FollowMe?
            batc_sel = getattr(self.hub.batc_watcher, "batc_gsx_selected_gate", "")
            batc_fm_no = getattr(self.hub.batc_watcher, "batc_gsx_followme_no", False)
            if batc_sel and gate_tokens_match(batc_sel, target_gate) and batc_fm_no:
                self._log(
                    f"BeyondATC GSX flow already selected matching gate '{batc_sel}' (FollowMe=No) "
                    f"for {icao} Stand '{target_gate}'; instant sync complete!"
                )
                self._finish(run_id, True, f"GSX PRO: STAND {target_gate} SYNCED ✓", "#10B981")
                return

            # Fast 0.30s settle (critical for short-taxi airports like LFKC) before overriding GSX
            settle_end = time.time() + 0.30
            while time.time() < settle_end:
                with self._lock:
                    if run_id != self._active_run_id:
                        return
                time.sleep(0.05)
        elif initial_delay_sec > 0.0:
            end_wait = time.time() + initial_delay_sec
            while time.time() < end_wait:
                with self._lock:
                    if run_id != self._active_run_id:
                        return
                time.sleep(0.05)

        with self._seq_exec_lock:
            with self._lock:
                if run_id != self._active_run_id:
                    return
            self._run_sequence_locked(
                run_id, icao, target_gate, terminal_hint, manual,
                warp=warp, fallback_warp_coords=fallback_warp_coords,
                bgl_gate_hint=bgl_gate_hint, target_coords=target_coords
            )

    @staticmethod
    def _apply_ws_state_msg(state: Dict[str, Any], msg: Dict[str, Any]) -> Optional[bool]:
        """
        Applies an incoming Couatl Remote API v2 frame (`hello`, `snapshot`, `patch`, `event`)
        to the flat `state` dictionary (matching FSDT's `remoteClient/js/store.js` semantics).
        Returns an updated `gsxRunning` boolean if carried by the frame, else None.
        """
        if not isinstance(msg, dict):
            return None
        mtype = msg.get("type")
        if mtype == "hello":
            return bool(msg.get("gsxRunning", True))
        if mtype == "snapshot":
            nested = msg.get("state")
            if isinstance(nested, dict) and "menu" not in msg and "menuShown" not in msg:
                state.clear()
                state.update(nested)
            else:
                state.clear()
                for k, v in msg.items():
                    if k not in ("v", "type", "ts", "id", "seq"):
                        state[k] = v
            return None
        if mtype == "patch":
            def _apply_one(path_str: str, val: Any, op_str: str = "replace"):
                p = str(path_str or "").lstrip("/")
                if not p:
                    if isinstance(val, dict):
                        state.clear()
                        state.update(val)
                    return
                parts = [seg.replace("~1", "/").replace("~0", "~") for seg in p.split("/")]
                if len(parts) == 1:
                    k0 = parts[0]
                    if op_str == "remove" or val is None:
                        state.pop(k0, None)
                    else:
                        state[k0] = val
                    return
                cur: Any = state
                for seg in parts[:-1]:
                    if isinstance(cur, dict):
                        if seg not in cur or not isinstance(cur[seg], (dict, list)):
                            cur[seg] = {}
                        cur = cur[seg]
                    elif isinstance(cur, list) and seg.isdigit():
                        idx_s = int(seg)
                        if 0 <= idx_s < len(cur):
                            cur = cur[idx_s]
                        else:
                            return
                    else:
                        return
                leaf = parts[-1]
                if isinstance(cur, dict):
                    if op_str == "remove" or val is None:
                        cur.pop(leaf, None)
                    else:
                        cur[leaf] = val
                elif isinstance(cur, list) and leaf.isdigit():
                    idx_l = int(leaf)
                    if 0 <= idx_l < len(cur):
                        if op_str == "remove":
                            cur.pop(idx_l)
                        else:
                            cur[idx_l] = val

            if "path" in msg:
                _apply_one(msg.get("path", ""), msg.get("value"), str(msg.get("op") or "replace"))
            elif isinstance(msg.get("ops"), list):
                for op_it in msg["ops"]:
                    if isinstance(op_it, dict):
                        _apply_one(op_it.get("path", ""), op_it.get("value"), str(op_it.get("op") or "replace"))
            return None
        if mtype == "event":
            topic = msg.get("topic")
            if topic == "engine" and "gsxRunning" in msg:
                return bool(msg.get("gsxRunning"))
            if topic == "startup":
                state["startup"] = msg.get("model") or {"active": False}
        return None

    def _match_parking_in_handler_data(
        self,
        parkings: List[Dict[str, Any]],
        target_gate: str,
        tokens: Dict[str, str],
        custom_gate_label: Optional[str] = None,
        bgl_gate_hint: Optional[str] = None,
        target_coords: Optional[Tuple[Optional[float], Optional[float]]] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Matches `target_gate` against `state['handlerData']['airport']['parkings']` from
        Couatl Remote API v2 using custom/BGL/OSM token matching reinforced by physical GPS
        proximity (prevents selecting an identically numbered BGL stand 100m+ away when OSM
        and default MSFS BGL numbering diverge, e.g. LFRB OSM Stand 15 == BGL Parking 21).
        """
        if not parkings:
            return None

        def _extract_p_coords(p_obj: Dict[str, Any]) -> Optional[Tuple[float, float]]:
            try:
                la = p_obj.get("lat") if p_obj.get("lat") is not None else p_obj.get("latitude")
                lo = p_obj.get("lon") if p_obj.get("lon") is not None else p_obj.get("longitude")
                if la is None or lo is None:
                    pos = p_obj.get("pos") or p_obj.get("position")
                    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
                        la, lo = pos[0], pos[1]
                    elif isinstance(pos, dict):
                        la = pos.get("lat") if pos.get("lat") is not None else pos.get("latitude")
                        lo = pos.get("lon") if pos.get("lon") is not None else pos.get("longitude")
                if la is not None and lo is not None:
                    return (float(la), float(lo))
            except Exception:
                pass
            return None

        t_lat, t_lon = (None, None)
        if target_coords and target_coords[0] is not None and target_coords[1] is not None:
            try:
                t_lat, t_lon = float(target_coords[0]), float(target_coords[1])
            except Exception:
                t_lat, t_lon = (None, None)

        indexed_cands: List[Tuple[int, str]] = []
        for idx, p in enumerate(parkings):
            if not isinstance(p, dict):
                continue
            seen_for_p = set()
            for key in ("uiGateName", "gate", "uiName", "bglName"):
                val = str(p.get(key) or "").strip()
                if val and val.upper() not in seen_for_p:
                    seen_for_p.add(val.upper())
                    indexed_cands.append((idx, val))
            if p.get("number") is not None:
                raw_nm = str(p.get("name") or p.get("prefix") or "Gate").strip()
                raw_nm = re.sub(r'^GATE[_\-\s]+', 'Gate ', raw_nm, flags=re.IGNORECASE)
                comp = f"{raw_nm} {p.get('number')}{p.get('suffix') or ''}".strip()
                if comp and comp.upper() not in seen_for_p:
                    indexed_cands.append((idx, comp))
        if not indexed_cands:
            return None

        m_idx = self._find_exact_gate_option(
            indexed_cands, target_gate, tokens,
            custom_gate_label=custom_gate_label, bgl_gate_hint=bgl_gate_hint
        )
        matched_p = parkings[m_idx] if (m_idx is not None and 0 <= m_idx < len(parkings)) else None

        # Spatial sanity check: if the matched GSX parking is far (> 45m) from target_coords
        # (or no name matched) and another GSX parking sits directly on target_coords (<= 18m),
        # prefer the physically co-located GSX parking so the marshaller waits where the pilot parks.
        if t_lat is not None and t_lon is not None:
            try:
                from network import haversine
                matched_d: Optional[float] = None
                if isinstance(matched_p, dict):
                    mc = _extract_p_coords(matched_p)
                    if mc is not None:
                        matched_d = haversine(t_lat, t_lon, mc[0], mc[1])
                if matched_p is None or (matched_d is not None and matched_d > 45.0):
                    best_spatial: Optional[Tuple[float, Dict[str, Any]]] = None
                    for p in parkings:
                        if not isinstance(p, dict):
                            continue
                        pc = _extract_p_coords(p)
                        if pc is None:
                            continue
                        d_m = haversine(t_lat, t_lon, pc[0], pc[1])
                        if d_m <= 18.0 and (best_spatial is None or d_m < best_spatial[0]):
                            best_spatial = (d_m, p)
                    if best_spatial is not None:
                        return best_spatial[1]
            except Exception:
                pass

        return matched_p

    def _build_gsx_search_queries(
        self,
        target_gate: str,
        tokens: Dict[str, str],
        matched_parking: Optional[Dict[str, Any]] = None,
        custom_gate_label: Optional[str] = None,
        bgl_gate_hint: Optional[str] = None
    ) -> List[str]:
        """
        Builds a concise, deduplicated list of live-search queries (`menu.search`) ordered
        from exact stand identifier down to the bare gate number so Couatl filters the entire
        airport parking list without paginating folders.
        """
        def _clean_q(raw_s: Optional[str]) -> str:
            if not raw_s:
                return ""
            s = self._extract_gsx_gate_label(str(raw_s))
            s = re.sub(r'^(?:GATE|STAND|PARKING|RAMP|DOCK)[_\-\s]+', '', s.strip(), flags=re.IGNORECASE).strip()
            s = s.replace("_", " ").strip()
            return s

        raw_list: List[str] = []
        if isinstance(matched_parking, dict):
            for k in ("uiGateName", "gate", "bglName"):
                if matched_parking.get(k):
                    raw_list.append(_clean_q(str(matched_parking[k])))
        if custom_gate_label:
            raw_list.append(_clean_q(custom_gate_label))
        if bgl_gate_hint:
            raw_list.append(_clean_q(bgl_gate_hint))
        raw_list.append(_clean_q(target_gate))

        pre = (tokens.get("prefix") or "").strip().upper()
        num = str(tokens.get("number") or "").strip()
        suf = (tokens.get("suffix") or "").strip().upper()
        if num:
            if pre or suf:
                raw_list.append(f"{pre}{num}{suf}")
                if pre:
                    raw_list.append(f"{pre} {num}{suf}")
                if len(pre) == 2 and not suf:
                    raw_list.append(f"{pre[0]}{num}{pre[1]}")
                    raw_list.append(f"{pre[0]} {num}{pre[1]}")
            raw_list.append(num)

        dedup: List[str] = []
        seen_u = set()
        for q in raw_list:
            q_clean = re.sub(r'\s+', ' ', q).strip()
            if not q_clean:
                continue
            qu = q_clean.upper()
            if qu not in seen_u:
                seen_u.add(qu)
                dedup.append(q_clean)

        if len(dedup) > 4:
            if num and num.upper() not in {x.upper() for x in dedup[:3]}:
                dedup = dedup[:3] + [num]
            else:
                dedup = dedup[:4]
        return dedup

    def _try_remote_api_v2_sync(
        self,
        run_id: int,
        sc: Any,
        icao: str,
        target_gate: str,
        target_tok: str,
        tokens: Dict[str, str],
        terminal_hint: str,
        custom_folder: Optional[str],
        custom_gate_label: Optional[str],
        bgl_gate_hint: Optional[str],
        warp: bool,
        fallback_warp_coords: Optional[Tuple[Optional[float], Optional[float], Optional[float]]],
        try_native_warp_fallback_fn: Callable[[str], bool],
        ws_port: Optional[int] = None,
        target_coords: Optional[Tuple[Optional[float], Optional[float]]] = None,
    ) -> str:
        """
        Drives GSX Pro headlessly over FSDT's official Couatl Remote API v2 (`ws://127.0.0.1:8744/`):
          - Returns `'done'` if the sync/warp (or instant native Slew/SimVars fallback) completed.
          - Returns `'fallback'` if the WebSocket server is unreachable/disabled so the LVar engine runs.
        """
        ws = _CouatlRemoteClient(port=ws_port)
        if not ws.connect(timeout=0.28):
            return "fallback"

        cmd_seq = 0
        state: Dict[str, Any] = {}
        gsx_running: Optional[bool] = None
        auth_required = False
        capabilities = set()
        got_snapshot = False

        def _is_cancelled() -> bool:
            with self._lock:
                return run_id != self._active_run_id

        def _menu_sig() -> Any:
            m = state.get("menu") if isinstance(state.get("menu"), dict) else {}
            ents = m.get("entries") if isinstance(m.get("entries"), list) else []
            dis = m.get("disabled") if isinstance(m.get("disabled"), list) else []
            return (
                bool(state.get("menuShown")),
                str(m.get("title") or ""),
                tuple(str(x or "") for x in ents),
                tuple(bool(x) for x in dis),
            )

        def _send_cmd(verb: str, args: Optional[Dict[str, Any]] = None) -> str:
            nonlocal cmd_seq
            cmd_seq += 1
            cid = f"gf_{run_id}_{cmd_seq}"
            payload: Dict[str, Any] = {"type": "command", "id": cid, "verb": verb}
            if args is not None:
                payload["args"] = args
            ws.send_json(payload)
            return cid

        def _pump_for_cmd_or_state(
            wait_cmd_id: Optional[str] = None,
            prev_sig: Any = None,
            timeout_s: float = 0.50,
            wait_for_menu_change: bool = False,
        ) -> Optional[Dict[str, Any]]:
            nonlocal gsx_running, auth_required, got_snapshot
            deadline = time.time() + max(0.03, timeout_s)
            coalesce_deadline: Optional[float] = None
            cmd_res: Optional[Dict[str, Any]] = None
            while True:
                eff_deadline = coalesce_deadline if coalesce_deadline is not None else deadline
                rem = eff_deadline - time.time()
                if rem <= 0 or _is_cancelled():
                    break
                try:
                    msg = ws.recv_json(timeout=rem)
                except TimeoutError:
                    break
                except Exception:
                    raise
                if not isinstance(msg, dict):
                    continue
                mtype = msg.get("type")
                if mtype == "hello":
                    auth_required = bool(msg.get("authRequired", False))
                    caps = msg.get("capabilities")
                    if isinstance(caps, list):
                        capabilities.update(str(c) for c in caps)
                elif mtype == "snapshot":
                    got_snapshot = True
                elif mtype == "result" and wait_cmd_id and msg.get("id") == wait_cmd_id:
                    cmd_res = msg
                    if not wait_for_menu_change or msg.get("ok") is False:
                        break
                upd_run = self._apply_ws_state_msg(state, msg)
                if upd_run is not None:
                    gsx_running = upd_run
                if wait_cmd_id is None and not wait_for_menu_change and gsx_running is not None and got_snapshot:
                    break
                if wait_for_menu_change and prev_sig is not None and _menu_sig() != prev_sig:
                    # Coalesce any companion patches (`/search`, `/menu`, `/menuShown`) sent in the same Couatl tick
                    if coalesce_deadline is None:
                        coalesce_deadline = min(deadline, time.time() + 0.018)
            return cmd_res

        def _try_gate_select_ws(matched_p: Optional[Dict[str, Any]]) -> Tuple[bool, str]:
            gate_cands: List[str] = []
            if isinstance(matched_p, dict):
                for k in ("uiGateName", "gate", "uiName", "bglName"):
                    v = str(matched_p.get(k) or "").strip()
                    if v and v not in gate_cands:
                        gate_cands.append(v)
            for extra in (custom_gate_label, bgl_gate_hint, target_gate):
                if extra and str(extra).strip() and str(extra).strip() not in gate_cands:
                    gate_cands.append(str(extra).strip())
            for g_arg in gate_cands[:3]:
                cid = _send_cmd("gate.select", {"gate": g_arg, "revokeServices": True, "force": True})
                res = _pump_for_cmd_or_state(wait_cmd_id=cid, timeout_s=0.45, wait_for_menu_change=False)
                if isinstance(res, dict):
                    if res.get("ok") is True:
                        return True, g_arg
                    err = res.get("error") if isinstance(res.get("error"), dict) else {}
                    ecode = str(err.get("code") or "").lower()
                    if ecode in ("already_parked", "already_selected"):
                        return True, g_arg
                    if ecode in ("unknown_verb", "not_supported", "unauthorized"):
                        return False, ""
            return False, ""

        def _warp_slew_and_force_gate_select(reason_str: str, matched_p: Optional[Dict[str, Any]]) -> bool:
            if not warp or not fallback_warp_coords:
                return False
            fb_lat, fb_lon, fb_hdg = fallback_warp_coords
            if fb_lat is None or fb_lon is None or not hasattr(sc, "warp_user_aircraft"):
                return False
            try:
                if state.get("menuShown"):
                    _send_cmd("menu.close")
            except Exception:
                pass
            if not sc.warp_user_aircraft(fb_lat, fb_lon, heading=fb_hdg):
                return False
            self.hub._last_native_warp_ts = time.time()
            self.hub._last_ground_gps = (float(fb_lat), float(fb_lon))
            gsx_prepared = False
            if matched_p is not None and (not capabilities or "gate" in capabilities):
                try:
                    gsx_prepared, _ = _try_gate_select_ws(matched_p)
                except Exception:
                    gsx_prepared = False
            if gsx_prepared:
                self._log(
                    f"GSX Remote API v2 ({reason_str}) -> native Slew/SimVars repositioned aircraft to "
                    f"{icao} Stand '{target_gate}' AND force-selected GSX gate services."
                )
                self._finish(run_id, True, f"GSX PRO: REPOSITIONED TO {target_gate} ✓", "#10B981")
            else:
                self._log(
                    f"GSX Remote API v2 ({reason_str}) -> native Slew/SimVars repositioned aircraft to "
                    f"{icao} Stand '{target_gate}' (lat={fb_lat:.6f}, lon={fb_lon:.6f}, hdg={fb_hdg})."
                )
                self._finish(
                    run_id, True,
                    f"REPOSITIONED TO {target_gate} (SIMCONNECT) ✓",
                    "#10B981",
                    toast_event_type="SIMCONNECT_WARP"
                )
            return True

        try:
            ws.send_json({"type": "subscribe", "channels": ["state"]})
            sub_deadline = time.time() + 0.55
            while (gsx_running is None or not got_snapshot) and time.time() < sub_deadline:
                if _is_cancelled():
                    return "done"
                _pump_for_cmd_or_state(timeout_s=max(0.04, sub_deadline - time.time()))
                if auth_required:
                    return "fallback"

            if auth_required or not got_snapshot:
                return "fallback"

            startup_obj = state.get("startup") if isinstance(state.get("startup"), dict) else {}
            if gsx_running is False or bool(startup_obj.get("active")):
                self._log(f"Couatl Remote API v2 reports gsxRunning={gsx_running}, startup={startup_obj.get('active')}.")
                if warp and try_native_warp_fallback_fn("couatl_ws_gsx_not_ready"):
                    return "done"
                return "fallback"

            hd = state.get("handlerData") if isinstance(state.get("handlerData"), dict) else {}
            apt_hd = hd.get("airport") if isinstance(hd.get("airport"), dict) else {}
            ws_icao = str(apt_hd.get("icao") or "").strip().upper()
            if ws_icao:
                with self._lock:
                    if run_id == self._active_run_id:
                        self.synced_couatl_icao = ws_icao

            parkings = apt_hd.get("parkings") if isinstance(apt_hd.get("parkings"), list) else []
            matched_parking: Optional[Dict[str, Any]] = None
            same_apt_parkings = bool(parkings and (not ws_icao or ws_icao == icao.strip().upper()))
            if same_apt_parkings:
                matched_parking = self._match_parking_in_handler_data(
                    parkings, target_gate, tokens,
                    custom_gate_label=custom_gate_label,
                    bgl_gate_hint=bgl_gate_hint,
                    target_coords=target_coords,
                )

            # 1. Fast atomic 1-shot `gate.select` when NOT warping (`warp=False`)
            if not warp and (not capabilities or "gate" in capabilities):
                sel_ok, sel_gate_arg = _try_gate_select_ws(matched_parking)
                if sel_ok:
                    # Wait briefly (~0.45s) for any follow-up Handling Operator or FollowMe? prompt
                    # that GSX Pro 4.x may open right after `gate.select`, and answer it automatically
                    # instead of blindly cancelling it with `menu.close`.
                    def_op_re = re.compile(
                        r'\[\s*gsx\s+choice\s*\]|\bgsx\s+choice\b|\(\s*default\s*\)|\bdefault\b',
                        re.IGNORECASE
                    )
                    fu_deadline = time.time() + 0.45
                    fu_answers = 0
                    last_fu_sig: Any = None
                    while time.time() < fu_deadline and fu_answers < 3 and not _is_cancelled():
                        if not state.get("menuShown"):
                            _pump_for_cmd_or_state(
                                prev_sig=_menu_sig(),
                                timeout_s=max(0.05, min(0.20, fu_deadline - time.time())),
                                wait_for_menu_change=True,
                            )
                        if not state.get("menuShown"):
                            continue
                        cur_fu_sig = _menu_sig()
                        if last_fu_sig is not None and cur_fu_sig == last_fu_sig:
                            _pump_for_cmd_or_state(prev_sig=cur_fu_sig, timeout_s=0.15, wait_for_menu_change=True)
                            if _menu_sig() == last_fu_sig:
                                break
                            continue
                        m_obj = state.get("menu") if isinstance(state.get("menu"), dict) else {}
                        m_title_l = str(m_obj.get("title") or "").lower()
                        m_ents = m_obj.get("entries") if isinstance(m_obj.get("entries"), list) else []
                        m_dis = m_obj.get("disabled") if isinstance(m_obj.get("disabled"), list) else []
                        en_opts = [
                            (i_e, str(lbl_e or "").strip())
                            for i_e, lbl_e in enumerate(m_ents)
                            if str(lbl_e or "").strip()
                            and not bool(i_e < len(m_dis) and m_dis[i_e])
                            and not self._is_forbidden_couatl_ui_option(str(lbl_e or ""))
                        ]
                        if not en_opts:
                            break
                        is_fm = (
                            "followme" in m_title_l or "follow me" in m_title_l or "follow-me" in m_title_l
                            or (
                                len(en_opts) == 2
                                and bool(re.match(r'^yes\b', en_opts[0][1], re.IGNORECASE))
                                and bool(re.match(r'^no\b', en_opts[1][1], re.IGNORECASE))
                            )
                        )
                        is_op = (
                            "operator" in m_title_l or "handler" in m_title_l
                            or "handling" in m_title_l or "catering" in m_title_l
                            or (any(def_op_re.search(o) for _, o in en_opts) and "parking" not in m_title_l and "desired service" not in m_title_l)
                        )
                        if is_fm:
                            pick_i = next((i_o for i_o, o_t in en_opts if re.match(r'^no\b', o_t, re.IGNORECASE)), en_opts[-1][0])
                            last_fu_sig = cur_fu_sig
                            cid_fu = _send_cmd("menu.pick", {"index": pick_i})
                            _pump_for_cmd_or_state(wait_cmd_id=cid_fu, prev_sig=cur_fu_sig, timeout_s=0.45, wait_for_menu_change=True)
                            fu_answers += 1
                            fu_deadline = time.time() + 0.55
                        elif is_op:
                            pick_i = next((i_o for i_o, o_t in en_opts if def_op_re.search(o_t)), en_opts[0][0])
                            last_fu_sig = cur_fu_sig
                            cid_fu = _send_cmd("menu.pick", {"index": pick_i})
                            _pump_for_cmd_or_state(wait_cmd_id=cid_fu, prev_sig=cur_fu_sig, timeout_s=0.45, wait_for_menu_change=True)
                            fu_answers += 1
                            fu_deadline = time.time() + 0.55
                        else:
                            break
                    if state.get("menuShown"):
                        try:
                            _send_cmd("menu.close")
                        except Exception:
                            pass
                    self._log(
                        f"Couatl Remote API v2 atomic gate.select succeeded for {icao} Stand '{target_gate}' "
                        f"(gsx_arg='{sel_gate_arg}', bgl_hint='{bgl_gate_hint}', follow_ups={fu_answers})."
                    )
                    self._finish(run_id, True, f"GSX PRO: STAND {target_gate} SYNCED ✓", "#10B981")
                    return "done"

            # 2. Instant pre-menu check when `warp=True`: if GSX has loaded this airport's parkings
            #    and `target_gate` is not in `handlerData.airport.parkings` (OSM-only stand), warp immediately!
            if warp and same_apt_parkings and matched_parking is None:
                if try_native_warp_fallback_fn("stand_not_in_gsx_parkings"):
                    return "done"

            # 3. Drive invisible GSX menu over WebSocket (`menu.open` -> `menu.search` -> `menu.pick` -> `menu.close`)
            search_queries = self._build_gsx_search_queries(
                target_gate, tokens,
                matched_parking=matched_parking,
                custom_gate_label=custom_gate_label,
                bgl_gate_hint=bgl_gate_hint,
            )
            tried_queries_for_session: Dict[Any, List[str]] = {}
            visited_groups = set()
            gate_picked = False
            warp_picked = False
            operator_picked = False
            followme_picked = False
            last_gate_pick_ts = 0.0
            last_picked_sig: Any = None
            last_picked_ts = 0.0
            open_attempts = 0
            ws_budget = 5.5 if warp else 7.5
            ws_start = time.time()

            def _pick_ws_index(idx_to_pick: int, wait_s: float = 0.55):
                nonlocal last_picked_sig, last_picked_ts
                sig0 = _menu_sig()
                last_picked_sig = sig0
                last_picked_ts = time.time()
                cid_p = _send_cmd("menu.pick", {"index": idx_to_pick})
                _pump_for_cmd_or_state(wait_cmd_id=cid_p, prev_sig=sig0, timeout_s=wait_s, wait_for_menu_change=True)

            default_handler_re = re.compile(
                r'\[\s*gsx\s+choice\s*\]|\bgsx\s+choice\b|\(\s*default\s*\)|\bdefault\b',
                re.IGNORECASE
            )

            while (time.time() - ws_start) < ws_budget:
                if _is_cancelled():
                    return "done"

                menu_shown = bool(state.get("menuShown"))
                menu_obj = state.get("menu") if isinstance(state.get("menu"), dict) else {}
                raw_entries = menu_obj.get("entries") if isinstance(menu_obj.get("entries"), list) else []
                disabled_arr = menu_obj.get("disabled") if isinstance(menu_obj.get("disabled"), list) else []
                title = str(menu_obj.get("title") or "")
                title_l = title.lower()

                enabled_opts: List[Tuple[int, str]] = []
                for idx, raw_lbl in enumerate(raw_entries):
                    lbl = str(raw_lbl or "").strip()
                    if not lbl:
                        continue
                    is_dis = bool(idx < len(disabled_arr) and disabled_arr[idx])
                    if is_dis:
                        continue
                    if self._is_forbidden_couatl_ui_option(lbl):
                        continue
                    enabled_opts.append((idx, lbl))

                srch_active_now = bool((state.get("search") or {}).get("active")) if isinstance(state.get("search"), dict) else False
                has_any_raw_entry = any(str(x or "").strip() for x in raw_entries)
                if not menu_shown or (not enabled_opts and not srch_active_now and not has_any_raw_entry):
                    if warp and warp_picked:
                        self._log(f"Couatl Remote API v2 warp complete for {icao} Stand '{target_gate}'.")
                        self._finish(run_id, True, f"GSX PRO: REPOSITIONED TO {target_gate} ✓", "#10B981")
                        return "done"
                    if not warp and gate_picked:
                        wait_after = 0.35 if followme_picked else (0.50 if operator_picked else 0.70)
                        if (time.time() - last_gate_pick_ts) >= wait_after:
                            self._log(f"Couatl Remote API v2 arrival sync complete for {icao} Stand '{target_gate}'.")
                            self._finish(run_id, True, f"GSX PRO: STAND {target_gate} SYNCED ✓", "#10B981")
                            return "done"
                        _pump_for_cmd_or_state(prev_sig=_menu_sig(), timeout_s=0.20, wait_for_menu_change=True)
                        continue
                    if open_attempts >= 3:
                        if warp and _warp_slew_and_force_gate_select("ws_menu_not_opening", matched_parking):
                            return "done"
                        return "fallback"
                    open_attempts += 1
                    last_picked_sig = None
                    sig0 = _menu_sig()
                    cid_open = _send_cmd("menu.open")
                    _pump_for_cmd_or_state(wait_cmd_id=cid_open, prev_sig=sig0, timeout_s=0.75, wait_for_menu_change=True)
                    continue

                # Never double-pick an un-transitioned menu snapshot while Couatl is building the next submenu!
                cur_m_sig = _menu_sig()
                if last_picked_sig is not None and cur_m_sig == last_picked_sig and (time.time() - last_picked_ts) < 0.90:
                    _pump_for_cmd_or_state(prev_sig=cur_m_sig, timeout_s=0.25, wait_for_menu_change=True)
                    continue

                # 3A. "Just warp me there" after gate selection (or inside Change Facility / FollowMe)
                if warp and gate_picked:
                    warp_idx = None
                    for idx, opt in enabled_opts:
                        if re.search(r'just\s+warp|warp\s+me', opt, re.IGNORECASE):
                            warp_idx = idx
                            break
                    if warp_idx is not None:
                        warp_picked = True
                        _pick_ws_index(warp_idx, wait_s=0.35)
                        try:
                            if state.get("menuShown"):
                                _send_cmd("menu.close")
                        except Exception:
                            pass
                        self._log(f"Couatl Remote API v2 repositioned aircraft to {icao} Stand '{target_gate}'.")
                        self._finish(run_id, True, f"GSX PRO: REPOSITIONED TO {target_gate} ✓", "#10B981")
                        return "done"

                # 3B. FollowMe Car prompt
                is_followme = (
                    "followme" in title_l
                    or "follow me" in title_l
                    or "follow-me" in title_l
                    or (
                        len(enabled_opts) == 2
                        and bool(re.match(r'^yes\b', enabled_opts[0][1], re.IGNORECASE))
                        and bool(re.match(r'^no\b', enabled_opts[1][1], re.IGNORECASE))
                    )
                )
                if is_followme:
                    if warp:
                        for idx, opt in enabled_opts:
                            if re.search(r'just\s+warp|warp\s+me', opt, re.IGNORECASE):
                                warp_picked = True
                                _pick_ws_index(idx, wait_s=0.35)
                                try:
                                    if state.get("menuShown"):
                                        _send_cmd("menu.close")
                                except Exception:
                                    pass
                                self._log(f"Couatl Remote API v2 repositioned aircraft to {icao} Stand '{target_gate}'.")
                                self._finish(run_id, True, f"GSX PRO: REPOSITIONED TO {target_gate} ✓", "#10B981")
                                return "done"
                    no_idx = None
                    for idx, opt in enabled_opts:
                        if re.match(r'^no\b', opt.strip(), re.IGNORECASE):
                            no_idx = idx
                            break
                    if no_idx is None:
                        no_idx = enabled_opts[-1][0]
                    followme_picked = True
                    last_gate_pick_ts = time.time()
                    _pick_ws_index(no_idx, wait_s=0.45)
                    continue

                # 3C. Handling / Catering Operator selection prompt
                has_def_tag = any(default_handler_re.search(opt) for _, opt in enabled_opts)
                is_op_prompt = (
                    "operator" in title_l
                    or "handler" in title_l
                    or "handling" in title_l
                    or "catering" in title_l
                    or (has_def_tag and "parking" not in title_l and "desired service" not in title_l)
                )
                if is_op_prompt:
                    op_idx = enabled_opts[0][0]
                    for idx, opt in enabled_opts:
                        if default_handler_re.search(opt):
                            op_idx = idx
                            break
                    operator_picked = True
                    last_gate_pick_ts = time.time()
                    _pick_ws_index(op_idx, wait_s=0.50)
                    continue

                # 3D. "Change Facility [...]" submenu
                cf_idx = None
                cf_opt = ""
                for idx, opt in enabled_opts:
                    if "change facility" in opt.lower():
                        cf_idx = idx
                        cf_opt = opt
                        break
                if cf_idx is not None:
                    active_fac_gate = self._extract_change_facility_gate(cf_opt)
                    active_fac_tok = clean_gate_token(active_fac_gate) if active_fac_gate else ""
                    fac_matches = bool(active_fac_tok and gate_tokens_match(active_fac_tok, target_tok))
                    if gate_clicked_ws := (gate_picked or fac_matches):
                        if warp:
                            for idx, opt in enabled_opts:
                                if re.search(r'just\s+warp|warp\s+me|reposition\s+here', opt, re.IGNORECASE):
                                    warp_picked = True
                                    _pick_ws_index(idx, wait_s=0.35)
                                    try:
                                        if state.get("menuShown"):
                                            _send_cmd("menu.close")
                                    except Exception:
                                        pass
                                    self._finish(run_id, True, f"GSX PRO: REPOSITIONED TO {target_gate} ✓", "#10B981")
                                    return "done"
                        else:
                            _send_cmd("menu.close")
                            self._finish(run_id, True, f"GSX PRO: STAND {target_gate} SYNCED ✓", "#10B981")
                            return "done"
                    if not gate_picked:
                        _pick_ws_index(cf_idx, wait_s=0.55)
                        continue

                # 3E. Main GSX Service Menu
                is_main_menu = (
                    "select desired service" in title_l
                    or any(
                        re.search(
                            r'request\s+(?:deboarding|boarding|catering|pushback|refuel)|select\s+another\s+parking|change\s+parking|activate\s+services|reposition\s+aircraft',
                            opt,
                            re.IGNORECASE
                        )
                        for _, opt in enabled_opts
                    )
                )
                if is_main_menu:
                    if gate_picked and not warp:
                        _send_cmd("menu.close")
                        self._finish(run_id, True, f"GSX PRO: STAND {target_gate} SYNCED ✓", "#10B981")
                        return "done"
                    main_idx = None
                    if warp:
                        for idx, opt in enabled_opts:
                            if re.search(r'reposition\s+aircraft', opt, re.IGNORECASE):
                                main_idx = idx
                                break
                    if main_idx is None:
                        for idx, opt in enabled_opts:
                            if re.search(
                                r'change\s+parking|select\s+another\s+parking|another\s+gate|change\s+gate|arrival\s+gate|select\s+gate|activate\s+services|change\s+facility|reposition\s+aircraft|\bparking\s+or\s+service\b',
                                opt,
                                re.IGNORECASE
                            ):
                                main_idx = idx
                                break
                    if main_idx is not None:
                        _pick_ws_index(main_idx, wait_s=0.65)
                        continue

                # 3F. Parking / Gate Selection Menu (`not gate_picked`)
                if not gate_picked:
                    # Also handle "[0] Reposition here [Gate ...]" when already on the target stand
                    if warp:
                        for idx, opt in enabled_opts:
                            m_rh = re.search(r'^reposition\s+here\s*(?:\[\s*(.+?)\s*\])?', opt, re.IGNORECASE)
                            if m_rh and m_rh.group(1):
                                rh_tok = clean_gate_token(m_rh.group(1))
                                if rh_tok and gate_tokens_match(rh_tok, target_tok):
                                    gate_picked = True
                                    warp_picked = True
                                    _pick_ws_index(idx, wait_s=0.35)
                                    try:
                                        if state.get("menuShown"):
                                            _send_cmd("menu.close")
                                    except Exception:
                                        pass
                                    self._finish(run_id, True, f"GSX PRO: REPOSITIONED TO {target_gate} ✓", "#10B981")
                                    return "done"

                    direct_idx = self._find_exact_gate_option(
                        enabled_opts, target_gate, tokens,
                        custom_gate_label=custom_gate_label, bgl_gate_hint=bgl_gate_hint
                    )
                    if direct_idx is not None:
                        gate_picked = True
                        last_gate_pick_ts = time.time()
                        _pick_ws_index(direct_idx, wait_s=0.65)
                        continue

                    # Live search via `menu.search` (bypasses all terminal folders & pagination!)
                    srch_obj = state.get("search") if isinstance(state.get("search"), dict) else {}
                    if bool(srch_obj.get("active")) and search_queries:
                        sess_key = srch_obj.get("session", 0)
                        tried_q = tried_queries_for_session.setdefault(sess_key, [])
                        next_q = next((q for q in search_queries if q not in tried_q), None)
                        if next_q is not None:
                            tried_q.append(next_q)
                            last_picked_sig = None
                            sig0 = _menu_sig()
                            cid_s = _send_cmd("menu.search", {"text": next_q})
                            _pump_for_cmd_or_state(wait_cmd_id=cid_s, prev_sig=sig0, timeout_s=0.22, wait_for_menu_change=True)
                            continue
                        # All search queries exhausted in this active search session without finding `target_gate`
                        # (e.g., narrowbody stand `GF 30` wingspan-filtered for widebody `A350-900`, or MARS overlap):
                        if warp and _warp_slew_and_force_gate_select("filtered_in_gsx_ws_search", matched_parking):
                            return "done"
                        try:
                            _send_cmd("menu.close")
                        except Exception:
                            pass
                        self._finish(run_id, False, f"GSX PRO: STAND {target_gate} UNAVAILABLE", "#F59E0B")
                        return "done"

                    # Fallback folder navigation over WS if `state.search.active` is False
                    safe_options = [
                        (str(raw_entries[i] or "") if (
                            not (i < len(disabled_arr) and disabled_arr[i])
                            and not self._is_forbidden_couatl_ui_option(str(raw_entries[i] or ""))
                        ) else "")
                        for i in range(len(raw_entries))
                    ]
                    cur_ws_sig = (title, tuple(safe_options))
                    grp = self._find_group_or_range_option(
                        safe_options, tokens, terminal_hint, visited_groups,
                        cur_sig=cur_ws_sig, custom_folder=custom_folder
                    )
                    if grp is not None:
                        g_idx, g_lbl = grp
                        visited_groups.add((cur_ws_sig, g_lbl))
                        if not re.search(r'\b(?:NEXT\s*PAGE|PREVIOUS\s*PAGE|PREVIOUS|MORE|NEXT|BACK)\b', g_lbl, re.IGNORECASE):
                            visited_groups.add(g_lbl)
                        _pick_ws_index(g_idx, wait_s=0.55)
                        continue

                    # Folder tree exhausted over WS
                    if warp and _warp_slew_and_force_gate_select("stand_not_in_gsx_ws_tree", matched_parking):
                        return "done"
                    try:
                        _send_cmd("menu.close")
                    except Exception:
                        pass
                    return "fallback"

                _pump_for_cmd_or_state(prev_sig=_menu_sig(), timeout_s=0.20, wait_for_menu_change=True)

            try:
                if state.get("menuShown"):
                    _send_cmd("menu.close")
            except Exception:
                pass
            if warp and _warp_slew_and_force_gate_select("gsx_ws_timeout", matched_parking):
                return "done"
            return "fallback"
        except Exception as exc:
            self._log(f"Couatl Remote API v2 session fallback ({exc}).")
            return "fallback"
        finally:
            ws.close()

    def _run_sequence_locked(
        self,
        run_id: int,
        icao: str,
        target_gate: str,
        terminal_hint: str,
        manual: bool,
        warp: bool = False,
        fallback_warp_coords: Optional[Tuple[Optional[float], Optional[float], Optional[float]]] = None,
        bgl_gate_hint: Optional[str] = None,
        target_coords: Optional[Tuple[Optional[float], Optional[float]]] = None
    ):
        sc = getattr(self.hub.backend, "simconnect_manager", None)
        if not sc or not sc.connected:
            self._log(f"Cannot sync GSX for {icao} Stand {target_gate}: SimConnect not connected.")
            self._finish(run_id, False, "GSX PRO: SIMCONNECT STANDBY (CLICK SYNC)", "#F59E0B")
            return

        def _try_native_warp_fallback(reason_str: str) -> bool:
            if not warp or not fallback_warp_coords:
                return False
            fb_lat, fb_lon, fb_hdg = fallback_warp_coords
            if fb_lat is None or fb_lon is None or not hasattr(sc, "warp_user_aircraft"):
                return False
            if sc.warp_user_aircraft(fb_lat, fb_lon, heading=fb_hdg):
                self.hub._last_native_warp_ts = time.time()
                self.hub._last_ground_gps = (float(fb_lat), float(fb_lon))
                self._log(
                    f"GSX warp fallback ({reason_str}) -> native SimConnect repositioned aircraft to "
                    f"{icao} Stand '{target_gate}' (lat={fb_lat:.6f}, lon={fb_lon:.6f}, hdg={fb_hdg})."
                )
                self._finish(
                    run_id, True,
                    f"REPOSITIONED TO {target_gate} (SIMCONNECT) ✓",
                    "#10B981",
                    toast_event_type="SIMCONNECT_WARP"
                )
                return True
            return False

        panel_dir = self._find_gsx_panel_dir()
        if not panel_dir:
            self._log("GSX Panel directory not found on this PC.")
            if _try_native_warp_fallback("panel_dir_missing"):
                return
            self._finish(run_id, False, "GSX PRO: ADDON NOT FOUND", "#EF4444")
            return

        tokens = parse_gsx_gate_tokens(target_gate)
        target_tok = clean_gate_token(target_gate)
        if not tokens.get("number") or not target_tok:
            if _try_native_warp_fallback("non_numeric_stand"):
                return
            self._finish(run_id, False, f"GSX PRO: INVALID STAND ({target_gate})", "#EF4444")
            return

        custom_folder, custom_gate_label = self._resolve_gsx_py_custom_stand(
            icao, target_gate, tokens, bgl_gate_hint=bgl_gate_hint
        )
        if custom_gate_label:
            c_tokens = parse_gsx_gate_tokens(custom_gate_label)
            if c_tokens.get("prefix") and not tokens.get("prefix"):
                tokens = c_tokens
        elif bgl_gate_hint:
            b_tokens = parse_gsx_gate_tokens(bgl_gate_hint)
            if (
                not gate_tokens_match(bgl_gate_hint, target_gate)
                or (b_tokens.get("prefix") and (not tokens.get("prefix") or len(tokens.get("prefix", "")) == 2))
            ):
                tokens = b_tokens

        couatl_apt_init = self.get_couatl_active_airport()
        with self._lock:
            if run_id == self._active_run_id:
                self.synced_couatl_icao = couatl_apt_init

        self._log(
            f"Starting GSX sync (run={run_id}, manual={manual}, warp={warp}) for {icao} Stand '{target_gate}' "
            f"(token='{target_tok}', bgl_hint='{bgl_gate_hint}', couatl_airport='{couatl_apt_init}', "
            f"custom_folder='{custom_folder}', custom_gate='{custom_gate_label}', panel_dir='{panel_dir}')"
        )

        # Engage FSDT's official headless remote-control flag (`L:FSDT_GSX_SET_REMOTECONTROL = 1`)
        # so MSFS's in-game `FSDT_GSX_Panel.js` hides its window and tooltips while GateFinder
        # drives Couatl invisibly, then cleanly release it to `0` once no automation is running.
        try:
            sc.set_lvar("L:FSDT_GSX_SET_REMOTECONTROL", 1.0)
        except Exception:
            pass

        try:
            ws_status = self._try_remote_api_v2_sync(
                run_id=run_id,
                sc=sc,
                icao=icao,
                target_gate=target_gate,
                target_tok=target_tok,
                tokens=tokens,
                terminal_hint=terminal_hint,
                custom_folder=custom_folder,
                custom_gate_label=custom_gate_label,
                bgl_gate_hint=bgl_gate_hint,
                warp=warp,
                fallback_warp_coords=fallback_warp_coords,
                try_native_warp_fallback_fn=_try_native_warp_fallback,
                ws_port=getattr(self, "_ws_port_override", None),
                target_coords=target_coords,
            )
            if ws_status == "done":
                return

            self._run_sequence_lvar_fallback(
                run_id=run_id,
                sc=sc,
                panel_dir=panel_dir,
                icao=icao,
                target_gate=target_gate,
                target_tok=target_tok,
                tokens=tokens,
                terminal_hint=terminal_hint,
                custom_folder=custom_folder,
                custom_gate_label=custom_gate_label,
                bgl_gate_hint=bgl_gate_hint,
                warp=warp,
                fallback_warp_coords=fallback_warp_coords,
                _try_native_warp_fallback=_try_native_warp_fallback,
            )
        except Exception as exc:
            import traceback
            self._log(
                f"Unexpected error during GSX sync (run={run_id}) for {icao} Stand '{target_gate}': "
                f"{exc}\n{traceback.format_exc().strip()}"
            )
            self._finish(run_id, False, "GSX PRO: SYNC ERROR (CLICK RETRY)", "#EF4444")
        finally:
            # Guarantee `self._running` is never left stuck True if this run exits early or unexpectedly,
            # so `L:FSDT_GSX_SET_REMOTECONTROL` is ALWAYS cleanly released back to 0.0!
            with self._lock:
                if run_id == self._active_run_id and self._running:
                    self._running = False
                    self._last_finish_ts = time.time()

            def _release_remote_control_flag():
                try:
                    with self._lock:
                        if self._running and self._active_run_id != run_id:
                            return
                    if sc and sc.connected:
                        sc.set_lvar("L:FSDT_GSX_SET_REMOTECONTROL", 0.0)
                except Exception:
                    pass

            t_rc = threading.Timer(0.25, _release_remote_control_flag)
            t_rc.daemon = True
            t_rc.start()

    def _run_sequence_lvar_fallback(
        self,
        run_id: int,
        sc: Any,
        panel_dir: str,
        icao: str,
        target_gate: str,
        target_tok: str,
        tokens: Dict[str, str],
        terminal_hint: str,
        custom_folder: Optional[str],
        custom_gate_label: Optional[str],
        bgl_gate_hint: Optional[str],
        warp: bool,
        fallback_warp_coords: Optional[Tuple[Optional[float], Optional[float], Optional[float]]],
        _try_native_warp_fallback: Callable[[str], bool],
    ):

        start_ts = time.time()
        timeout_sec = 26.0
        last_open_attempt_ts = 0.0
        last_action_ts = 0.0
        last_clicked_sig = None
        last_observed_sig = None

        gate_clicked = False
        warp_clicked = False
        hop_in_progress = False
        hop_done = False
        handler_answered = False
        followme_answered = False
        first_menu_opened = False
        visited_groups = set()
        pending_group_lbl: Optional[str] = None
        pending_group_sig: Any = None
        pending_group_tries: int = 0
        exhausted_tree_passes: int = 0

        # Track the last `./menu` file modification timestamp so we NEVER click on a stale
        # `./menu` file left on disk from an earlier menu session or previous submenu page.
        init_st = self._read_menu_state(panel_dir)
        init_mtime = init_st["menu_mtime"]
        wait_for_mtime_after: Optional[float] = None
        if not init_st["is_open"] or (time.time() - init_mtime) >= 2.0:
            wait_for_mtime_after = init_mtime
        open_pulse_count = 0

        def _reset_navigation_state():
            nonlocal gate_clicked, hop_in_progress, pending_group_lbl, pending_group_sig, pending_group_tries, last_observed_sig
            gate_clicked = False
            hop_in_progress = False
            visited_groups.clear()
            pending_group_lbl = None
            pending_group_sig = None
            pending_group_tries = 0
            last_observed_sig = None

        def open_gsx_menu(cur_mtime: float):
            nonlocal last_open_attempt_ts, last_action_ts, wait_for_mtime_after, open_pulse_count
            with self._lock:
                if run_id != self._active_run_id:
                    return
            if open_pulse_count >= 1 and not warp_clicked:
                _reset_navigation_state()
            open_pulse_count += 1
            self._log(
                f"Opening GSX Menu via L:FSDT_GSX_MENU_OPEN pulse #{open_pulse_count} (CHOICE_REQUEST_MENU = -2)..."
            )
            sc.set_lvar("L:FSDT_GSX_MENU_OPEN", 0.0)
            time.sleep(0.15)
            sc.set_lvars_batch([
                ("L:FSDT_GSX_MENU_CHOICE", -2.0),
                ("L:FSDT_GSX_MENU_OPEN", 1.0),
            ])
            last_open_attempt_ts = time.time()
            last_action_ts = last_open_attempt_ts
            wait_for_mtime_after = cur_mtime

        def select_menu_choice(choice_idx: int, reason: str, sig: Any, cur_mtime: float):
            nonlocal last_action_ts, last_clicked_sig, wait_for_mtime_after
            with self._lock:
                if run_id != self._active_run_id:
                    return
            try:
                sig_opts = sig[1] if isinstance(sig, tuple) and len(sig) > 1 else ()
                if 0 <= choice_idx < len(sig_opts) and self._is_forbidden_couatl_ui_option(str(sig_opts[choice_idx] or "")):
                    self._log(f"BLOCKED forbidden Couatl desktop UI option [{choice_idx}] '{sig_opts[choice_idx]}' ({reason})")
                    return
            except Exception:
                pass
            self._log(f"Selecting menu choice [{choice_idx}] ({reason})")
            # IMPORTANT: Never send -1.0 before choice_idx! In GSX Pro (FSDT_GSX_Panel.js),
            # -1 is CHOICE_CANCEL which immediately dismisses the active menu in Couatl!
            sc.set_lvar("L:FSDT_GSX_MENU_CHOICE", float(choice_idx))
            # Couatl writes `./menu` ~80-130ms before setting `menuWaiting = True` in `emulateMenu_MSFS`.
            # Send a confirmation write 140ms later if `./menu` has not yet transitioned to a newer mtime.
            time.sleep(0.14)
            with self._lock:
                if run_id != self._active_run_id:
                    return
            st_chk = self._read_menu_state(panel_dir)
            if st_chk["menu_mtime"] <= cur_mtime:
                sc.set_lvar("L:FSDT_GSX_MENU_CHOICE", float(choice_idx))
            last_action_ts = time.time()
            last_clicked_sig = sig
            wait_for_mtime_after = cur_mtime

        def close_gsx_menu_window(cancel_choice: bool = False, post_warp: bool = False):
            with self._lock:
                if run_id != self._active_run_id:
                    return
                self._last_finish_ts = time.time()
            if hasattr(sc, "close_gsx_panel"):
                sc.close_gsx_panel(cancel_choice=cancel_choice)
            else:
                if cancel_choice:
                    sc.set_lvar("L:FSDT_GSX_MENU_CHOICE", -1.0)
                sc.set_lvar("L:FSDT_GSX_MENU_OPEN", 0.0)
            if post_warp:
                time.sleep(0.28)
                with self._lock:
                    if run_id != self._active_run_id:
                        return
                    self._last_finish_ts = time.time()
                if hasattr(sc, "close_gsx_panel"):
                    sc.close_gsx_panel(cancel_choice=True)
                else:
                    sc.set_lvar("L:FSDT_GSX_MENU_CHOICE", -1.0)
                    sc.set_lvar("L:FSDT_GSX_MENU_OPEN", 0.0)

        while time.time() - start_ts < timeout_sec:
            with self._lock:
                if run_id != self._active_run_id:
                    return

            if not sc.connected:
                self._finish(run_id, False, "GSX PRO: SIMCONNECT DISCONNECTED", "#EF4444")
                return

            now = time.time()
            st = self._read_menu_state(panel_dir)
            is_open = st["is_open"]
            title = st["title"]
            title_l = title.lower()
            options = st["options"]
            menu_mtime = st["menu_mtime"]
            non_empty_opts = [(i, o) for i, o in enumerate(options) if o]
            live_opts = st["live_options"]

            # --------------------------------------------------------------
            # 1. MENU CLOSED OR AWAITING FRESH `./menu` UPDATE FROM COUATL
            # --------------------------------------------------------------
            if wait_for_mtime_after is not None:
                if is_open and non_empty_opts and menu_mtime > wait_for_mtime_after:
                    # Couatl just wrote a fresh `./menu` page!
                    wait_for_mtime_after = None
                    if not first_menu_opened:
                        first_menu_opened = True
                        cur_c_open = self.get_couatl_active_airport()
                        with self._lock:
                            if run_id == self._active_run_id and cur_c_open is not None:
                                self.synced_couatl_icao = cur_c_open
                        # Refresh timeout budget once Couatl finishes loading the airport profile
                        # (e.g. `[GSX] onEnteredAirport EHAM` on distant runways like 18R).
                        start_ts = max(start_ts, time.time() - 2.0)
                else:
                    if warp and warp_clicked:
                        if now - last_action_ts >= 0.35:
                            close_gsx_menu_window(cancel_choice=False, post_warp=True)
                            self._log(f"GSX Reposition (warp) sequence complete for {icao} Stand {target_gate}.")
                            self._finish(run_id, True, f"GSX PRO: REPOSITIONED TO {target_gate} ✓", "#10B981")
                            return
                    elif gate_clicked and not warp:
                        # We already clicked the target gate (and any handler / follow-me prompt).
                        # If Couatl hasn't written a new `./menu` page within `closed_wait`, the menu
                        # closed because the arrival stand activation sequence is complete!
                        closed_wait = 0.55 if followme_answered else (0.85 if handler_answered else 1.25)
                        if now - last_action_ts >= closed_wait:
                            close_gsx_menu_window(cancel_choice=False, post_warp=False)
                            self._log(
                                f"GSX Arrival sequence complete for {icao} Stand {target_gate} "
                                f"(handler={handler_answered}, followme_no={followme_answered})."
                            )
                            self._finish(run_id, True, f"GSX PRO: STAND {target_gate} SYNCED ✓", "#10B981")
                            return
                    else:
                        if open_pulse_count >= 4 and (now - start_ts) >= 8.0 and (now - last_open_attempt_ts) >= 1.4:
                            gsx_lv = getattr(sc, "gsx_lvars", {}) or {}
                            couatl_val = gsx_lv.get("couatl_started")
                            if couatl_val is not None and float(couatl_val) == 0.0 and menu_mtime <= 0.0:
                                self._log("Couatl engine is not running in MSFS (L:FSDT_GSX_COUATL_STARTED == 0); aborting sync.")
                                if _try_native_warp_fallback("couatl_not_running"):
                                    return
                                self._finish(run_id, False, "GSX PRO: COUATL NOT RUNNING", "#64748B")
                                return
                        reopen_wait = 2.4 if (gate_clicked or last_clicked_sig is not None) else 1.1
                        if (now - last_action_ts) >= reopen_wait and (now - last_open_attempt_ts) >= 1.2:
                            open_gsx_menu(menu_mtime)
                    time.sleep(0.04)
                    continue

            if not is_open or not non_empty_opts:
                if warp and warp_clicked:
                    if now - last_action_ts >= 0.35:
                        close_gsx_menu_window(cancel_choice=False, post_warp=True)
                        self._log(f"GSX Reposition (warp) sequence complete for {icao} Stand {target_gate}.")
                        self._finish(run_id, True, f"GSX PRO: REPOSITIONED TO {target_gate} ✓", "#10B981")
                        return
                elif gate_clicked and not warp:
                    closed_wait = 0.55 if followme_answered else (0.85 if handler_answered else 1.25)
                    if now - last_action_ts >= closed_wait:
                        close_gsx_menu_window(cancel_choice=False, post_warp=False)
                        self._log(
                            f"GSX Arrival sequence complete for {icao} Stand {target_gate} "
                            f"(handler={handler_answered}, followme_no={followme_answered})."
                        )
                        self._finish(run_id, True, f"GSX PRO: STAND {target_gate} SYNCED ✓", "#10B981")
                        return
                else:
                    if now - last_open_attempt_ts >= 1.2:
                        open_gsx_menu(menu_mtime)
                time.sleep(0.04)
                continue

            if not first_menu_opened:
                first_menu_opened = True
                cur_c_open = self.get_couatl_active_airport()
                with self._lock:
                    if run_id == self._active_run_id and cur_c_open is not None:
                        self.synced_couatl_icao = cur_c_open
                start_ts = max(start_ts, time.time() - 2.0)

            cur_sig = (title, tuple(options))
            if cur_sig != last_observed_sig:
                # Menu page just transitioned; if we had clicked a group folder on the previous menu,
                # mark that group as visited now that its submenu has opened.
                # IMPORTANT: For pagination / navigation options ("Next Page ►" / "Previous Page" / "↑ Back"),
                # only record (pending_group_sig, pending_group_lbl) so subsequent pages can also paginate!
                if pending_group_lbl and pending_group_sig is not None and cur_sig != pending_group_sig:
                    visited_groups.add((pending_group_sig, pending_group_lbl))
                    if not re.search(r'\b(?:NEXT\s*PAGE|PREVIOUS\s*PAGE|PREVIOUS|MORE|NEXT|BACK)\b', pending_group_lbl, re.IGNORECASE):
                        visited_groups.add(pending_group_lbl)
                    pending_group_lbl = None
                    pending_group_sig = None
                    pending_group_tries = 0
                last_observed_sig = cur_sig
                # Wait 160ms after `./menu` is written on disk so Couatl has finished entering
                # `emulateMenu_MSFS` and set `menuWaiting = True` (~80-120ms after file write).
                time.sleep(0.16)
                now = time.time()

            # --------------------------------------------------------------
            # 1B. WARP MODE ("Just warp me there") AFTER GATE SELECTION
            # --------------------------------------------------------------
            # In GSX Pro, the flow is:
            #   Main Menu -> [0] "Reposition Aircraft" -> Gate selection ->
            #   "Request FollowMe?" menu -> [7] "Just warp me there"
            # Because "Just warp me there" lives inside the "Request FollowMe?" menu,
            # we must intercept and click it BEFORE the Follow-Me "No" handler below!
            if warp and gate_clicked:
                warp_idx = None
                for idx, opt in non_empty_opts:
                    if re.search(r'just\s+warp|warp\s+me', opt, re.IGNORECASE):
                        warp_idx = idx
                        break
                if warp_idx is not None:
                    if hop_in_progress:
                        self._log(f"Executing intermediate hop warp via '{options[warp_idx]}' to clear overlapping MARS radius for '{target_gate}'...")
                        select_menu_choice(warp_idx, f"Intermediate Hop Warp -> '{options[warp_idx]}'", cur_sig, menu_mtime)
                        hop_done = True
                        _reset_navigation_state()
                        start_ts = time.time()
                        time.sleep(1.65)
                        st_after = self._read_menu_state(panel_dir)
                        open_gsx_menu(st_after["menu_mtime"])
                        continue
                    warp_clicked = True
                    with self._lock:
                        if run_id == self._active_run_id:
                            self.status_label = f"GSX PRO: WARPING TO {target_gate}..."
                    select_menu_choice(warp_idx, f"Warp Aircraft -> '{options[warp_idx]}'", cur_sig, menu_mtime)
                    time.sleep(0.22)
                    self._finish(run_id, True, f"GSX PRO: REPOSITIONED TO {target_gate} ✓", "#10B981")
                    close_gsx_menu_window(cancel_choice=False, post_warp=True)
                    return

            # --------------------------------------------------------------
            # 2. FOLLOW-ME CAR PROMPT -> SELECT "Just warp me there" (IF WARP) OR "NO"
            # --------------------------------------------------------------
            is_followme_prompt = (
                "followme" in title_l
                or "follow me" in title_l
                or "follow-me" in title_l
                or (
                    len(non_empty_opts) == 2
                    and re.match(r'^yes\b', non_empty_opts[0][1], re.IGNORECASE)
                    and re.match(r'^no\b', non_empty_opts[1][1], re.IGNORECASE)
                )
            )
            if is_followme_prompt:
                if warp:
                    warp_idx = None
                    for idx, opt in non_empty_opts:
                        if re.search(r'just\s+warp|warp\s+me', opt, re.IGNORECASE):
                            warp_idx = idx
                            break
                    if warp_idx is not None:
                        if hop_in_progress:
                            self._log(f"Executing intermediate hop warp via '{options[warp_idx]}' to clear overlapping MARS radius for '{target_gate}'...")
                            select_menu_choice(warp_idx, f"Intermediate Hop Warp -> '{options[warp_idx]}'", cur_sig, menu_mtime)
                            hop_done = True
                            _reset_navigation_state()
                            start_ts = time.time()
                            time.sleep(1.65)
                            st_after = self._read_menu_state(panel_dir)
                            open_gsx_menu(st_after["menu_mtime"])
                            continue
                        warp_clicked = True
                        with self._lock:
                            if run_id == self._active_run_id:
                                self.status_label = f"GSX PRO: WARPING TO {target_gate}..."
                        select_menu_choice(warp_idx, f"FollowMe Menu Warp -> '{options[warp_idx]}'", cur_sig, menu_mtime)
                        time.sleep(0.22)
                        self._finish(run_id, True, f"GSX PRO: REPOSITIONED TO {target_gate} ✓", "#10B981")
                        close_gsx_menu_window(cancel_choice=False, post_warp=True)
                        return
                no_idx = None
                for idx, opt in non_empty_opts:
                    if re.match(r'^no\b', opt.strip(), re.IGNORECASE):
                        no_idx = idx
                        break
                if no_idx is None:
                    no_idx = 1 if len(options) > 1 else 0
                followme_answered = True
                with self._lock:
                    if run_id == self._active_run_id:
                        self.status_label = f"GSX PRO: SKIPPING FOLLOW-ME ({target_gate})..."
                select_menu_choice(no_idx, "FollowMe -> No", cur_sig, menu_mtime)
                time.sleep(0.06)
                continue

            # --------------------------------------------------------------
            # 3. HANDLER / OPERATOR SELECTION PROMPT -> SELECT "[GSX choice]" / "(default)"
            # --------------------------------------------------------------
            default_handler_re = re.compile(
                r'\[\s*gsx\s+choice\s*\]|\bgsx\s+choice\b|\(\s*default\s*\)|\bdefault\b',
                re.IGNORECASE
            )
            has_default_tag = any(default_handler_re.search(opt) for _, opt in non_empty_opts)
            is_operator_prompt = (
                "operator" in title_l
                or "handler" in title_l
                or "handling" in title_l
                or "catering" in title_l
                or (has_default_tag and "parking" not in title_l and "desired service" not in title_l)
            )
            if is_operator_prompt:
                chosen_idx = None
                chosen_lbl = ""
                for idx, opt in non_empty_opts:
                    if default_handler_re.search(opt):
                        chosen_idx = idx
                        chosen_lbl = opt
                        break
                if chosen_idx is None:
                    chosen_idx, chosen_lbl = non_empty_opts[0]
                handler_answered = True
                with self._lock:
                    if run_id == self._active_run_id:
                        self.status_label = f"GSX PRO: DEFAULT HANDLER SELECTED ({target_gate})..."
                select_menu_choice(chosen_idx, f"Handler -> '{chosen_lbl}'", cur_sig, menu_mtime)
                time.sleep(0.06)
                continue

            # --------------------------------------------------------------
            # 4. "CHANGE PARKING OR SERVICE" SUBMENU ("Change Facility [...]")
            # --------------------------------------------------------------
            cf_idx = None
            cf_opt = ""
            for idx, opt in non_empty_opts:
                if "change facility" in opt.lower():
                    cf_idx = idx
                    cf_opt = opt
                    break

            if cf_idx is not None:
                active_fac_gate = self._extract_change_facility_gate(cf_opt)
                active_fac_tok = clean_gate_token(active_fac_gate) if active_fac_gate else ""
                fac_matches = bool(active_fac_tok and gate_tokens_match(active_fac_tok, target_tok))
                if not fac_matches and active_fac_gate and tokens.get("number"):
                    af_t = parse_gsx_gate_tokens(active_fac_gate)
                    if (
                        (af_t.get("prefix") or "").upper() == (tokens.get("prefix") or "").upper()
                        and (af_t.get("number") or "").upper() == (tokens.get("number") or "").upper()
                        and (not af_t.get("suffix") or af_t.get("suffix", "").upper() in ((tokens.get("prefix") or "").upper(), "P", "G"))
                    ):
                        fac_matches = True

                if gate_clicked or fac_matches:
                    if warp:
                        warp_idx = None
                        for idx, opt in non_empty_opts:
                            if re.search(r'just\s+warp|warp\s+me', opt, re.IGNORECASE):
                                warp_idx = idx
                                break
                        if warp_idx is not None:
                            if hop_in_progress:
                                self._log(f"Executing intermediate hop warp via '{options[warp_idx]}' to clear overlapping MARS radius for '{target_gate}'...")
                                select_menu_choice(warp_idx, f"Intermediate Hop Warp -> '{options[warp_idx]}'", cur_sig, menu_mtime)
                                hop_done = True
                                _reset_navigation_state()
                                start_ts = time.time()
                                time.sleep(1.65)
                                st_after = self._read_menu_state(panel_dir)
                                open_gsx_menu(st_after["menu_mtime"])
                                continue
                            warp_clicked = True
                            with self._lock:
                                if run_id == self._active_run_id:
                                    self.status_label = f"GSX PRO: WARPING TO {target_gate}..."
                            select_menu_choice(warp_idx, f"Warp Aircraft -> '{options[warp_idx]}'", cur_sig, menu_mtime)
                            time.sleep(0.25)
                            close_gsx_menu_window(cancel_choice=False, post_warp=True)
                            self._finish(run_id, True, f"GSX PRO: REPOSITIONED TO {target_gate} ✓", "#10B981")
                            return
                    else:
                        # Target gate is already selected and active in GSX! Close menu and finish.
                        close_gsx_menu_window(cancel_choice=True, post_warp=False)
                        self._log(
                            f"GSX already has target Stand '{target_gate}' active in '{cf_opt}'; closing menu."
                        )
                        self._finish(run_id, True, f"GSX PRO: STAND {target_gate} SYNCED ✓", "#10B981")
                        return
                if not gate_clicked:
                    select_menu_choice(cf_idx, f"Change Facility -> '{cf_opt}'", cur_sig, menu_mtime)
                    time.sleep(0.06)
                    continue
                else:
                    close_gsx_menu_window(cancel_choice=True, post_warp=False)
                    self._finish(run_id, True, f"GSX PRO: STAND {target_gate} SYNCED ✓", "#10B981")
                    return

            # --------------------------------------------------------------
            # 5. MAIN GSX SERVICE MENU
            # --------------------------------------------------------------
            is_main_menu = (
                "select desired service" in title_l
                or any(
                    re.search(
                        r'request\s+(?:deboarding|boarding|catering|pushback|refuel)|select\s+another\s+parking|change\s+parking|activate\s+services|reposition\s+aircraft',
                        opt,
                        re.IGNORECASE
                    )
                    for _, opt in non_empty_opts
                )
            )
            if is_main_menu:
                if gate_clicked and not warp:
                    # Returned to main service menu after gate + handler + follow-me selection -> close menu & finish!
                    close_gsx_menu_window(cancel_choice=True, post_warp=False)
                    self._log(f"Returned to main GSX menu after selecting Stand {target_gate}; closing menu.")
                    self._finish(run_id, True, f"GSX PRO: STAND {target_gate} SYNCED ✓", "#10B981")
                    return

                # Check if GSX main menu already says "Activate Services at <target_gate>" while parked at the gate
                if not warp:
                    for idx, opt in non_empty_opts:
                        m_act = re.search(r'activate\s+services\s+at\s+(.+)$', opt, re.IGNORECASE)
                        if m_act:
                            act_tok = clean_gate_token(m_act.group(1))
                            if act_tok and gate_tokens_match(act_tok, target_tok):
                                close_gsx_menu_window(cancel_choice=True, post_warp=False)
                                self._log(f"GSX Main Menu already active at '{opt}'; closing menu.")
                                self._finish(run_id, True, f"GSX PRO: STAND {target_gate} SYNCED ✓", "#10B981")
                                return

                # Find the "Reposition Aircraft" (button 0 on Main Menu) or "Change parking" / "Select another parking" entry.
                # NEVER match "Customize this Parking position" or "Customize Airport positions" (button 9), which launches
                # the external Windows desktop GSX Customization editor!
                parking_idx = None
                if warp:
                    for idx, opt in non_empty_opts:
                        if re.search(r'reposition\s+aircraft', opt, re.IGNORECASE):
                            parking_idx = idx
                            break
                if parking_idx is None:
                    for idx, opt in non_empty_opts:
                        if re.search(
                            r'customize|warp|revoke|free\s+this|towing|progressive|show\s+me|reset\s+position',
                            opt,
                            re.IGNORECASE
                        ):
                            continue
                        if re.search(
                            r'change\s+parking|select\s+another\s+parking|another\s+gate|change\s+gate|arrival\s+gate|select\s+gate|activate\s+services|change\s+facility|reposition\s+aircraft|\bparking\s+or\s+service\b',
                            opt,
                            re.IGNORECASE
                        ):
                            parking_idx = idx
                            break
                if parking_idx is not None:
                    if not warp_clicked:
                        _reset_navigation_state()
                    select_menu_choice(parking_idx, f"Main Menu -> '{options[parking_idx]}'", cur_sig, menu_mtime)
                    time.sleep(0.06)
                    continue

            # --------------------------------------------------------------
            # 6. SAFETY GUARD AGAINST 2-OPTION "CUSTOMIZE AIRPORT" SUBMENU
            # --------------------------------------------------------------
            if (
                not is_main_menu
                and len(non_empty_opts) <= 2
                and any(re.search(r'customize\s+airport', opt, re.IGNORECASE) for _, opt in non_empty_opts)
            ):
                safe_idx = None
                for idx, opt in non_empty_opts:
                    if not re.search(r'customize', opt, re.IGNORECASE) and not self._is_forbidden_couatl_ui_option(opt):
                        safe_idx = idx
                        break
                if safe_idx is not None and not gate_clicked:
                    gate_clicked = True
                    select_menu_choice(safe_idx, f"Confirm Gate Action -> '{options[safe_idx]}'", cur_sig, menu_mtime)
                    time.sleep(0.06)
                    continue
                else:
                    close_gsx_menu_window(cancel_choice=True, post_warp=False)
                    if warp and not warp_clicked:
                        if _try_native_warp_fallback("customize_submenu_aborted"):
                            return
                        self._finish(run_id, False, f"GSX PRO: RETRY SYNC ({target_gate})", "#F59E0B")
                        return
                    self._finish(run_id, True, f"GSX PRO: STAND {target_gate} SYNCED ✓", "#10B981")
                    return

            # --------------------------------------------------------------
            # 7. PARKING / TERMINAL / GATE SELECTION MENU
            # --------------------------------------------------------------
            if not gate_clicked:
                # 7A. Check if target gate is directly in `./menu` options
                direct_idx = self._find_exact_gate_option(
                    non_empty_opts, target_gate, tokens,
                    custom_gate_label=custom_gate_label, bgl_gate_hint=bgl_gate_hint
                )
                if direct_idx is not None:
                    gate_clicked = True
                    with self._lock:
                        if run_id == self._active_run_id:
                            self.status_label = f"GSX PRO: STAND {target_gate} SELECTED..."
                    select_menu_choice(direct_idx, f"Direct Menu Gate Match -> '{options[direct_idx]}'", cur_sig, menu_mtime)
                    time.sleep(0.06)
                    continue

                # 7B. Check if target gate is in `./menu_live.html`
                if live_opts:
                    live_idx = self._find_exact_gate_option(
                        live_opts, target_gate, tokens,
                        custom_gate_label=custom_gate_label, bgl_gate_hint=bgl_gate_hint
                    )
                    if live_idx is not None:
                        gate_clicked = True
                        with self._lock:
                            if run_id == self._active_run_id:
                                self.status_label = f"GSX PRO: STAND {target_gate} SELECTED..."
                        select_menu_choice(live_idx, f"Live Search Gate Match -> choice {live_idx}", cur_sig, menu_mtime)
                        time.sleep(0.06)
                        continue

                # 7C. Hierarchical Terminal / Prefix / Numeric Range Navigation in `./menu`
                if pending_group_lbl and pending_group_sig == cur_sig:
                    if pending_group_tries >= 2:
                        visited_groups.add((cur_sig, pending_group_lbl))
                        if not re.search(r'\b(?:NEXT\s*PAGE|PREVIOUS\s*PAGE|PREVIOUS|MORE|NEXT|BACK)\b', pending_group_lbl, re.IGNORECASE):
                            visited_groups.add(pending_group_lbl)
                        pending_group_lbl = None
                        pending_group_sig = None
                        pending_group_tries = 0

                grp = self._find_group_or_range_option(
                    options, tokens, terminal_hint, visited_groups, cur_sig=cur_sig, custom_folder=custom_folder
                )
                if grp is not None:
                    g_idx, g_lbl = grp
                    if pending_group_lbl == g_lbl and pending_group_sig == cur_sig:
                        pending_group_tries += 1
                    else:
                        pending_group_lbl = g_lbl
                        pending_group_sig = cur_sig
                        pending_group_tries = 1
                    select_menu_choice(g_idx, f"Group/Range Drilldown -> '{g_lbl}' (try {pending_group_tries})", cur_sig, menu_mtime)
                    time.sleep(0.06)
                    continue

                # 7D. Overlapping MARS / Current-Stand Proximity Fallback (when `warp=True`):
                # ONLY trigger an intermediate hop when the user aircraft is genuinely parked right on/overlapping
                # `fallback_warp_coords` (<= 55m), NEVER when parked far away (where a missing stand means
                # Couatl wingspan-filtered it out or the stand is OSM-only!).
                is_overlapping_current_stand = False
                if warp and fallback_warp_coords and fallback_warp_coords[0] is not None and fallback_warp_coords[1] is not None:
                    u_lat = getattr(sc, "user_lat", None)
                    u_lon = getattr(sc, "user_lon", None)
                    if u_lat is not None and u_lon is not None:
                        try:
                            from network import haversine
                            if haversine(float(u_lat), float(u_lon), float(fallback_warp_coords[0]), float(fallback_warp_coords[1])) <= 55.0:
                                is_overlapping_current_stand = True
                        except Exception:
                            pass

                if warp and not hop_done and is_overlapping_current_stand and len(visited_groups) > 0:
                    hop_idx = None
                    hop_lbl = ""
                    for idx_h, opt_h in non_empty_opts:
                        if self._is_individual_gate_option(opt_h):
                            cand_h = clean_gate_token(self._extract_gsx_gate_label(opt_h))
                            if cand_h and not gate_tokens_match(cand_h, target_tok):
                                hop_idx = idx_h
                                hop_lbl = opt_h
                                break
                    if hop_idx is not None:
                        hop_in_progress = True
                        gate_clicked = True
                        with self._lock:
                            if run_id == self._active_run_id:
                                self.status_label = f"GSX PRO: CLEARING OVERLAP FOR {target_gate}..."
                        self._log(
                            f"Target stand '{target_gate}' hidden by GSX proximity filter (<55m); "
                            f"selecting intermediate hop stand [{hop_idx}] '{hop_lbl}' first..."
                        )
                        select_menu_choice(hop_idx, f"Intermediate Hop Stand -> '{hop_lbl}'", cur_sig, menu_mtime)
                        time.sleep(0.06)
                        continue

                # 7E. If all options on the current menu page have been exhausted (`grp is None`),
                # immediately fall back to native Slew/SimVars warp when `warp=True` (`exhausted_tree_passes >= 1`),
                # or re-open the GSX root menu after 1.8s for non-warp arrival sync.
                exhaust_wait_s = 0.65 if warp else 1.8
                if (now - last_action_ts) >= exhaust_wait_s and (warp or (now - last_open_attempt_ts) >= 1.5):
                    exhausted_tree_passes += 1
                    if warp and not warp_clicked and exhausted_tree_passes >= 1:
                        close_gsx_menu_window(cancel_choice=True, post_warp=False)
                        if _try_native_warp_fallback("stand_not_in_gsx_menu"):
                            return
                    open_gsx_menu(menu_mtime)
                    time.sleep(0.06)
                    continue

            time.sleep(0.05)

        close_gsx_menu_window(cancel_choice=True, post_warp=False)
        if not warp_clicked and _try_native_warp_fallback("gsx_timeout"):
            return
        self._log(f"GSX Arrival sync timed out after {timeout_sec:.0f}s for {icao} Stand {target_gate}.")
        self._finish(run_id, False, f"GSX PRO: RETRY SYNC ({target_gate})", "#F59E0B")


class BeyondATCWatcher:
    """
    Real-time incremental tail watcher on BeyondATC's Player.log:
      %USERPROFILE%\\AppData\\LocalLow\\Skirmish Mode Games, Inc\\BeyondATC\\Player.log
    """
    def __init__(self, hub: "InteroperabilityHub"):
        self.hub = hub
        self.log_path = os.path.join(
            os.environ.get("USERPROFILE", ""),
            "AppData", "LocalLow", "Skirmish Mode Games, Inc", "BeyondATC", "Player.log"
        )
        self._last_size = -1
        self._last_mtime = 0.0
        self._file_offset = 0
        self._pending_gsx_block: List[str] = []
        self._expecting_taxi_instruction = False
        self._expecting_dep_taxi_instruction = False
        self.gsx_departure_handling = False
        self.gsx_arrival_handling = False
        self.is_active = False

        # Current BATC flight session state
        self.player_callsign: str = ""
        self.batc_dep_icao: str = ""
        self.batc_arr_icao: str = ""
        self.batc_dep_rwy: str = ""
        self.batc_arr_rwy: str = ""
        self.batc_dep_gate: str = ""
        self.batc_arr_gate: str = ""
        self.batc_dep_via: List[str] = []
        self.batc_arr_via: List[str] = []
        self.batc_gsx_awaiting_stand_choice: bool = False
        self.batc_gsx_selected_gate: str = ""
        self.batc_gsx_followme_no: bool = False
        self._re_gsx_menu_choice = re.compile(
            r'\[GSX\]\s*Setting menu choice to:\s*\d+\s*\(Title:\s*(.*?)\s*\)',
            re.IGNORECASE
        )

        # Pre-compiled regex patterns matching real BeyondATC Player.log output
        self._re_gsx_cfg = re.compile(
            r'\[GSX\]\s*Integration enabled\.\.\s*Departure Handling:\s*(True|False)\s*\|\s*Arrival Handling:\s*(True|False)',
            re.IGNORECASE
        )
        self._re_gsx_alloc_cfg = re.compile(
            r'Allocate Gates with GSX:\s*(True|False)',
            re.IGNORECASE
        )
        self._re_callsign = re.compile(r'^Player Callsign:\s*(\S+)$', re.IGNORECASE)
        self._re_dep_apt = re.compile(r'^Departure Airport:\s*([A-Z0-9]{4})$', re.IGNORECASE)
        self._re_arr_apt = re.compile(r'^Destination Airport:\s*([A-Z0-9]{4})$', re.IGNORECASE)
        self._re_dep_rwy = re.compile(r'^Departure Runway:\s*(\d{2}[LRC]?)$', re.IGNORECASE)
        self._re_arr_rwy = re.compile(r'^Arrival Runway:\s*(\d{2}[LRC]?)$', re.IGNORECASE)
        self._re_sid_rwy = re.compile(r'\[Procedures\]\s*SID is \S+.*?using runway\s+(\d{2}[LRC]?)\b', re.IGNORECASE)
        self._re_star_rwy = re.compile(r'\[Procedures\]\s*(?:STAR|Approach) is .*?runway\s+(\d{2}[LRC]?)\b', re.IGNORECASE)
        self._re_rwy_alloc = re.compile(r'\[RunwayAlloc\]\s*(\S+)\s+.*?result=(\d{2}[LRC]?)\b', re.IGNORECASE)

        self._re_cpdlc_stand = re.compile(r'^\s*Stand Number:\s*([A-Z0-9\s\-_]+)$', re.IGNORECASE)
        self._re_clearance_req_stand = re.compile(
            r'\[Instruction\].*?\b(?:(?:(?:Gate|Stand|Ramp|Parking|Dock)\s+)+((?:Cargo\s+)?[A-Z]{0,4}\s*\d+[A-Z]?)|(Cargo\s+[A-Z]{0,3}\s*\d+[A-Z]?))\s*,\s*request\s+(?:IFR\s+clearance|pushback|startup|taxi)',
            re.IGNORECASE
        )
        self._re_instruction_gate = re.compile(
            r'\[Instruction\].*?\b(?:(?:(?:Gate|Stand|Ramp|Parking|Dock)\s+)+((?:Cargo\s+)?[A-Z]{0,4}\s*\d+[A-Z]?)|(Cargo\s+[A-Z]{0,3}\s*\d+[A-Z]?))\b.*?\btaxi\b',
            re.IGNORECASE
        )
        self._re_taxi_to_gate = re.compile(
            r'\[Instruction\].*?\b(?:taxi|proceed|continue|reassigned|assigned|change|expect|approved)\s+(?:to\s+|for\s+)?(?:(?:Terminal|Apron|Pier|Concourse|North|South|East|West|Main|Cargo)\s+[A-Z0-9]{1,3}\s+)*(?:(?:(?:Gate|Stand|Ramp|Parking|Dock)\s+)+((?:Cargo\s+)?[A-Z]{0,4}\s*\d+[A-Z]?)|(Cargo\s+[A-Z]{0,3}\s*\d+[A-Z]?))\b',
            re.IGNORECASE
        )
        self._re_gate_approved = re.compile(
            r'\[Instruction\].*?\b(?:(?:(?:Gate|Stand|Ramp|Parking|Dock)\s+)+((?:Cargo\s+)?[A-Z]{0,4}\s*\d+[A-Z]?)|(Cargo\s+[A-Z]{0,3}\s*\d+[A-Z]?))\s+(?:is\s+)?(?:approved|assigned|confirmed)\b',
            re.IGNORECASE
        )
        self._re_instruction_rwy = re.compile(
            r'\[Instruction\].*?(?<!\bcross\s)(?<!\bcrossing\s)\brunway\s+(\d{2}[LRC]?)\b',
            re.IGNORECASE
        )
        self._re_taxi_via = re.compile(
            r'\[Instruction\].*?\btaxi\b.*?\bvia\s+([^.]+)',
            re.IGNORECASE
        )
        self._re_twy_token = re.compile(
            r'^(?:(?:INNER|OUTER|NORTH|SOUTH|EAST|WEST|MAIN|LOOP|INN|OUT)(?:[\s\-]*\d+)?|LINK[\s\-]*[A-Z0-9]+|[A-Z]{1,4}(?:[\s\-]*\d{1,3}[A-Z]?)?)$',
            re.IGNORECASE
        )
        self._re_gate_evict_player = re.compile(
            r'\[GateEvict\].*?\bremoved\s+from\s+([A-Z0-9_\-]+)\s+by\s+PLAYER\b',
            re.IGNORECASE
        )
        self._re_player_req_arr_gate = re.compile(
            r'\[Instruction\].*?\brequest\s+(?:progressive\s+)?taxi\s+to\s+(?!allocated\b)(?:(?:(?:Gate|Stand|Ramp|Parking|Dock)\s+)+((?:Cargo\s+)?[A-Z]{0,4}[\s_\-]*\d+[A-Z]?)|(Cargo\s+[A-Z]{0,3}[\s_\-]*\d+[A-Z]?))\b',
            re.IGNORECASE
        )

    def is_process_running(self) -> bool:
        return is_process_running_win32(("BeyondATC.exe",))

    def poll(self):
        if not self.is_process_running() or not os.path.exists(self.log_path):
            if self.is_active or self._last_size != -1 or self.batc_dep_icao or self.batc_arr_icao:
                self.is_active = False
                self._last_size = -1
                self._file_offset = 0
                self._pending_gsx_block.clear()
                self.player_callsign = ""
                self.batc_dep_icao = ""
                self.batc_arr_icao = ""
                self.batc_dep_rwy = ""
                self.batc_arr_rwy = ""
                self.batc_dep_gate = ""
                self.batc_arr_gate = ""
                self.batc_dep_via = []
                self.batc_arr_via = []
                self.hub.clear_inactive_atc_source(GateSource.BEYOND_ATC)
            else:
                self.is_active = False
            return

        try:
            st = os.stat(self.log_path)
            age_sec = time.time() - st.st_mtime
            # Consider BATC active if BeyondATC.exe is running and Player.log was modified within the last 3 hours
            self.is_active = (age_sec < 10800)

            # Handle initial attach or file truncation (new BATC launch)
            if st.st_size < self._file_offset or self._last_size == -1:
                self._pending_gsx_block.clear()
                with open(self.log_path, "r", encoding="utf-8", errors="ignore") as f:
                    full_text = f.read()
                    self._file_offset = f.tell()
                    self._last_size = st.st_size
                    self._last_mtime = st.st_mtime

                # 1. Check GSX integration flags from startup header
                for m in self._re_gsx_cfg.finditer(full_text):
                    self.gsx_departure_handling = (m.group(1).lower() == "true")
                    self.gsx_arrival_handling = (m.group(2).lower() == "true")
                    self.hub.set_batc_gsx_flags(self.gsx_departure_handling, self.gsx_arrival_handling)
                for m2 in self._re_gsx_alloc_cfg.finditer(full_text):
                    alloc_on = (m2.group(1).lower() == "true")
                    self.gsx_arrival_handling = alloc_on
                    self.hub.set_batc_gsx_flags(self.gsx_departure_handling, self.gsx_arrival_handling)

                # 2. Process from the latest "**********FLIGHT STARTS BELOW***********" marker
                marker = "**********FLIGHT STARTS BELOW***********"
                idx = full_text.rfind(marker)
                session_text = full_text[idx:] if idx != -1 else full_text[-65536:]
                for raw_line in session_text.splitlines():
                    self._process_line(raw_line.strip())
                return

            if st.st_size == self._file_offset:
                return

            with open(self.log_path, "r", encoding="utf-8", errors="ignore") as f:
                f.seek(self._file_offset)
                new_text = f.read()
                self._file_offset = f.tell()
                self._last_size = st.st_size
                self._last_mtime = st.st_mtime

            for raw_line in new_text.splitlines():
                self._process_line(raw_line.strip())

        except Exception as exc:
            print(f"[BeyondATCWatcher] Poll warning: {exc}")

    def _is_matching_active_flight(self) -> bool:
        """Returns True only if the current Player.log session matches GateFinder's loaded departure & arrival ICAOs."""
        gf_dep = self.hub.get_phase_icao("departure")
        gf_arr = self.hub.get_phase_icao("arrival")
        if not gf_dep or not gf_arr:
            return False
        if not self.batc_dep_icao or not self.batc_arr_icao:
            return False
        return self.batc_dep_icao == gf_dep and self.batc_arr_icao == gf_arr

    def _extract_taxi_via_tokens(self, line: str) -> List[str]:
        if not line or not re.search(r'\b(?:taxi|hold\s+short|holding\s+point)\b', line, re.IGNORECASE):
            return []
        if re.search(r'\b(?:cleared\s+to\b.*?\bdeparture|climb\s+via\s+sid|descend\s+via\s+star)\b', line, re.IGNORECASE):
            return []

        tokens: List[str] = []
        stop_words = {
            "TAXI", "HOLD", "HOLDING", "RUNWAY", "RWY", "RAMP", "GATE", "STAND", "DOCK",
            "PARKING", "TO", "VIA", "CROSS", "CONTACT", "MONITOR", "WHEN", "READY",
            "DEPARTURE", "ARRIVAL", "SID", "STAR", "CONTINUE", "SHORT", "OF"
        }
        cs_norm = self.player_callsign.replace(" ", "").upper() if self.player_callsign else ""

        for m in re.finditer(r'\bvia\s+([^.]+)', line, re.IGNORECASE):
            raw_tail = m.group(1).strip()
            for raw_part in re.split(r'[,;]+|\band\b', raw_tail, flags=re.IGNORECASE):
                part = re.split(
                    r'\b(?:taxi|hold\s+short|holding\s+point|cross\s+runway|runway|rwy|to\s+holding|to\s+gate|to\s+stand|to\s+ramp|to\s+parking|contact|when\s+ready)\b',
                    raw_part,
                    maxsplit=1,
                    flags=re.IGNORECASE
                )[0].strip()
                tok = re.sub(r'\s+', ' ', part).upper()
                if not tok:
                    if raw_part.strip():
                        break
                    continue
                if cs_norm and tok.replace(" ", "") == cs_norm:
                    break
                first_word = tok.split()[0]
                if first_word in stop_words:
                    break
                if self._re_twy_token.match(tok):
                    m_lnk = re.match(r'^LINK\s*([A-Z0-9]+)$', tok)
                    if m_lnk:
                        tok = f"LINK {m_lnk.group(1)}"
                    if not tokens or tokens[-1] != tok:
                        tokens.append(tok)
                else:
                    break

        m_hp = re.search(r'\bholding\s+point\s+([A-Z]{1,3}\d{0,2}[A-Z]?)\b', line, re.IGNORECASE)
        if m_hp:
            hp_tok = m_hp.group(1).strip().upper()
            if hp_tok not in stop_words and self._re_twy_token.match(hp_tok):
                if not tokens or tokens[-1] != hp_tok:
                    tokens.append(hp_tok)

        return tokens

    def resync_current_flight(self):
        """Re-applies cached BATC runway and gate ONLY if BeyondATC.exe is running and its active flight matches the loaded flight plan."""
        if not self.is_process_running() or not self._is_matching_active_flight():
            return
        dep_icao = self.hub.get_phase_icao("departure")
        arr_icao = self.hub.get_phase_icao("arrival")
        if dep_icao and self.batc_dep_icao == dep_icao:
            if self.batc_dep_rwy:
                self.hub.on_external_atc_runway_detected("departure", dep_icao, self.batc_dep_rwy, GateSource.BEYOND_ATC)
            if self.batc_dep_via:
                self.hub.on_external_atc_taxi_via_detected("departure", dep_icao, self.batc_dep_via, GateSource.BEYOND_ATC)
            dep_dec = self.hub.active_decision.get("departure")
            if self.batc_dep_gate and not (dep_dec and dep_dec.source == GateSource.USER_MANUAL):
                self.hub.on_external_atc_gate_detected("departure", dep_icao, self.batc_dep_gate, GateSource.BEYOND_ATC)
        if arr_icao and self.batc_arr_icao == arr_icao:
            if self.batc_arr_rwy:
                self.hub.on_external_atc_runway_detected("arrival", arr_icao, self.batc_arr_rwy, GateSource.BEYOND_ATC)
            if self.batc_arr_via:
                self.hub.on_external_atc_taxi_via_detected("arrival", arr_icao, self.batc_arr_via, GateSource.BEYOND_ATC)
            arr_dec = self.hub.active_decision.get("arrival")
            if self.batc_arr_gate and not (arr_dec and arr_dec.source == GateSource.USER_MANUAL):
                self.hub.on_external_atc_gate_detected("arrival", arr_icao, self.batc_arr_gate, GateSource.BEYOND_ATC)

    def _process_line(self, line: str):
        if not line:
            return

        if "**********FLIGHT STARTS BELOW***********" in line or "--------------------FLIGHT INFORMATION--------------------" in line:
            self.player_callsign = ""
            self.batc_dep_icao = ""
            self.batc_arr_icao = ""
            self.batc_dep_rwy = ""
            self.batc_arr_rwy = ""
            self.batc_dep_gate = ""
            self.batc_arr_gate = ""
            self.batc_dep_via = []
            self.batc_arr_via = []
            self._pending_gsx_block.clear()
            return

        # 1. Detect BATC's internal GSX integration setting
        m_cfg = self._re_gsx_cfg.search(line)
        if m_cfg:
            self.gsx_departure_handling = (m_cfg.group(1).lower() == "true")
            self.gsx_arrival_handling = (m_cfg.group(2).lower() == "true")
            self.hub.set_batc_gsx_flags(self.gsx_departure_handling, self.gsx_arrival_handling)
            return

        m_alloc_cfg = self._re_gsx_alloc_cfg.search(line)
        if m_alloc_cfg:
            self.gsx_arrival_handling = (m_alloc_cfg.group(1).lower() == "true")
            self.hub.set_batc_gsx_flags(self.gsx_departure_handling, self.gsx_arrival_handling)
            return

        # 1b. Flight Information Header & Procedure Runways
        m_cs = self._re_callsign.match(line)
        if m_cs:
            self.player_callsign = m_cs.group(1).strip().upper()
            return

        m_da = self._re_dep_apt.match(line)
        if m_da:
            self.batc_dep_icao = m_da.group(1).strip().upper()
            return

        m_aa = self._re_arr_apt.match(line)
        if m_aa:
            self.batc_arr_icao = m_aa.group(1).strip().upper()
            return

        # NOTE: We intentionally do NOT trigger on_external_atc_runway_detected on BATC's
        # internal startup header ("Departure Runway:", "Arrival Runway:", "[Procedures]", "[RunwayAlloc]")
        # so that GateFinder stays on SimBrief's predicted runway until the exact moment
        # the ATC controller actually issues the clearance via [Instruction] or CPDLC!
        if "Departure Clearance" in line:
            self._in_cpdlc_pdc = True
            return
        if getattr(self, "_in_cpdlc_pdc", False):
            m_cpdlc_rwy = self._re_dep_rwy.match(line)
            if m_cpdlc_rwy:
                rwy = m_cpdlc_rwy.group(1).strip().upper()
                self.batc_dep_rwy = rwy
                if self._is_matching_active_flight() and self.batc_dep_icao:
                    self.hub.on_external_atc_runway_detected("departure", self.batc_dep_icao, rwy, GateSource.BEYOND_ATC)
                self._in_cpdlc_pdc = False
                return

        # 2. Multi-line block:
        #    [GSX] Execute Gate Assignment Flow for gate:
        #    Name:F
        #    Number:37
        #    Suffix:NONE
        if "[GSX] Execute Gate Assignment Flow for gate:" in line:
            self._pending_gsx_block = ["START"]
            self.batc_gsx_awaiting_stand_choice = False
            self.batc_gsx_selected_gate = ""
            self.batc_gsx_followme_no = False
            if hasattr(self.hub, "batc_gsx_flow_started_event"):
                self.hub.batc_gsx_flow_started_event.set()
            if hasattr(self.hub, "batc_gsx_flow_done_event"):
                self.hub.batc_gsx_flow_done_event.clear()
            return

        if "[GSX] Found gate menu." in line:
            self.batc_gsx_awaiting_stand_choice = True
            return

        if "[GSX] Setting menu choice to:" in line:
            m_gsx_ch = self._re_gsx_menu_choice.search(line)
            if m_gsx_ch:
                ch_title = m_gsx_ch.group(1).strip()
                if self.batc_gsx_awaiting_stand_choice:
                    self.batc_gsx_awaiting_stand_choice = False
                    self.batc_gsx_selected_gate = re.split(r'\s+-\s+', ch_title, maxsplit=1)[0].strip()
                elif ch_title.lower() == "no":
                    self.batc_gsx_followme_no = True
            return

        if any(k in line for k in (
            "[GSX] Completed Gate Assignment Flow",
            "[GSX] Gate not found",
            "[GSX] Could not find",
            "[GSX] Failed",
            "[GSX] Aborting",
            "[GSX] Error",
        )):
            if any(err_k in line for err_k in ("[GSX] Gate not found", "[GSX] Could not find", "[GSX] Failed", "[GSX] Error")):
                self.batc_gsx_awaiting_stand_choice = False
            if hasattr(self.hub, "batc_gsx_flow_done_event"):
                self.hub.batc_gsx_flow_done_event.set()
            return

        if self._pending_gsx_block:
            if line.startswith(("Name:", "Number:", "Suffix:")):
                self._pending_gsx_block.append(line)
                if len(self._pending_gsx_block) >= 4:
                    self._finalize_gsx_block()
                return
            else:
                self._pending_gsx_block.clear()

        # 2b. Detect BeyondATC pre-allocation of player's arrival stand on approach ([GateEvict] ... removed from GATE_140_NONE by PLAYER ...)
        m_evict = self._re_gate_evict_player.search(line)
        if m_evict:
            raw_token = m_evict.group(1).strip()
            t_parts = parse_gsx_gate_tokens(raw_token)
            gate_str = t_parts.get("search_query") or clean_gate_token(raw_token)
            if gate_str:
                self.batc_arr_gate = gate_str
                if self._is_matching_active_flight() and self.batc_arr_icao:
                    self.hub.on_external_atc_gate_detected(
                        phase="arrival",
                        icao=self.batc_arr_icao,
                        raw_gate=gate_str,
                        source=GateSource.BEYOND_ATC,
                        force_override=True
                    )
            return

        # 3. Detect arrival or departure taxi clearance script trigger
        if "AICommunicationSystem.IFR.TaxiToGateInstructionFinal" in line:
            self._expecting_taxi_instruction = True
            self._expecting_dep_taxi_instruction = False
            return
        if "TaxiToRunwayInstruction" in line or "RunwayCrossingScript" in line:
            self._expecting_dep_taxi_instruction = True
            self._expecting_taxi_instruction = False
            return

        if "[Instruction]" in line:
            # 3a. Check if player is requesting IFR clearance from a specific stand
            m_req_stand = self._re_clearance_req_stand.search(line)
            if m_req_stand:
                gate_raw = (m_req_stand.group(1) or m_req_stand.group(2) or "").strip()
                self.batc_dep_gate = gate_raw
                if self._is_matching_active_flight() and self.batc_dep_icao and gate_raw:
                    self.hub.on_external_atc_gate_detected(
                        phase="departure",
                        icao=self.batc_dep_icao,
                        raw_gate=gate_raw,
                        source=GateSource.BEYOND_ATC,
                        force_override=True
                    )

            # 3a-bis. Check if player selected a specific arrival gate from BeyondATC's dropdown menu
            # ('[Instruction] Beeline 3033, request taxi to Gate 142.')
            m_req_arr = self._re_player_req_arr_gate.search(line)
            if m_req_arr:
                gate_raw = (m_req_arr.group(1) or m_req_arr.group(2) or "").strip()
                if gate_raw and self.batc_arr_icao:
                    self.batc_arr_gate = gate_raw
                    self._expecting_taxi_instruction = True
                    if self._is_matching_active_flight():
                        self.hub.on_external_atc_gate_detected(
                            phase="arrival",
                            icao=self.batc_arr_icao,
                            raw_gate=gate_raw,
                            source=GateSource.BEYOND_ATC,
                            force_override=True
                        )
                    return

            # 3b. Check if ATC is giving a Runway instruction (Clearance, Taxi to Runway, Approach, Landing)
            m_taxi_to_gate = self._re_taxi_to_gate.search(line)
            m_rwy = None if m_taxi_to_gate else self._re_instruction_rwy.search(line)
            if m_rwy:
                rwy = m_rwy.group(1).strip().upper()
                line_low = line.lower()
                if any(k in line_low for k in ("departure", "holding point", "hold short", "backtrack", "line up", "takeoff", "squawk")) or getattr(self, "_expecting_dep_taxi_instruction", False):
                    rwy_phase = "departure"
                elif any(k in line_low for k in ("approach", "arrival", "expect", "vectors", "descend", "cleared to land", "landing")):
                    rwy_phase = "arrival"
                else:
                    rwy_phase = self.hub.infer_active_phase()
                if rwy_phase == "departure":
                    self.batc_dep_rwy = rwy
                    rwy_icao = self.batc_dep_icao
                else:
                    self.batc_arr_rwy = rwy
                    rwy_icao = self.batc_arr_icao
                if self._is_matching_active_flight() and rwy_icao:
                    self.hub.on_external_atc_runway_detected(rwy_phase, rwy_icao, rwy, GateSource.BEYOND_ATC)

            # 3c. Check if ATC is giving a Taxi instruction with explicit 'via ...' routing or Gate assignment
            via_tokens = self._extract_taxi_via_tokens(line)
            m_taxi = m_taxi_to_gate or self._re_instruction_gate.search(line) or self._re_gate_approved.search(line)
            if via_tokens and not m_taxi:
                line_low = line.lower()
                if any(k in line_low for k in ("holding point", "hold short", "runway", "line up", "backtrack")) or getattr(self, "_expecting_dep_taxi_instruction", False):
                    via_phase = "departure"
                elif self._expecting_taxi_instruction:
                    via_phase = "arrival"
                else:
                    via_phase = self.hub.infer_active_phase()
                self._expecting_dep_taxi_instruction = False
                via_icao = self.batc_dep_icao if via_phase == "departure" else self.batc_arr_icao
                if via_phase == "departure":
                    self.batc_dep_via = via_tokens
                else:
                    self.batc_arr_via = via_tokens
                if self._is_matching_active_flight() and via_icao:
                    self.hub.on_external_atc_taxi_via_detected(via_phase, via_icao, via_tokens, GateSource.BEYOND_ATC)

            if m_taxi:
                gate_raw = (m_taxi.group(1) or m_taxi.group(2) or "").strip()
                # If preceded by TaxiToGateInstructionFinal, or matches 'taxi to Stand/Gate', or aircraft is near arrival, treat as arrival
                if self._expecting_taxi_instruction or m_taxi_to_gate:
                    phase = "arrival"
                else:
                    phase = self.hub.infer_active_phase()
                self._expecting_taxi_instruction = False
                if phase == "arrival":
                    self.batc_arr_gate = gate_raw
                    if via_tokens:
                        self.batc_arr_via = via_tokens
                    icao = self.batc_arr_icao
                    if self.gsx_arrival_handling and hasattr(self.hub, "batc_gsx_flow_done_event"):
                        # BeyondATC initiates [GSX] Execute Gate Assignment Flow ~3-4s after issuing the taxi instruction
                        self.batc_gsx_awaiting_stand_choice = False
                        self.batc_gsx_selected_gate = ""
                        self.batc_gsx_followme_no = False
                        if hasattr(self.hub, "batc_gsx_flow_started_event"):
                            self.hub.batc_gsx_flow_started_event.clear()
                        self.hub.batc_gsx_flow_done_event.clear()
                else:
                    self.batc_dep_gate = gate_raw
                    if via_tokens:
                        self.batc_dep_via = via_tokens
                    icao = self.batc_dep_icao
                if self._is_matching_active_flight() and icao:
                    if via_tokens:
                        self.hub.on_external_atc_taxi_via_detected(phase, icao, via_tokens, GateSource.BEYOND_ATC)
                    if gate_raw:
                        self.hub.on_external_atc_gate_detected(
                            phase=phase,
                            icao=icao,
                            raw_gate=gate_raw,
                            source=GateSource.BEYOND_ATC,
                            force_override=True
                        )
                return

        # 4. Detect CPDLC Pre-Departure Clearance Stand confirmation
        m_cpdlc = self._re_cpdlc_stand.match(line)
        if m_cpdlc:
            gate_raw = m_cpdlc.group(1).strip()
            self.batc_dep_gate = gate_raw
            if self._is_matching_active_flight() and self.batc_dep_icao and gate_raw:
                self.hub.on_external_atc_gate_detected(
                    phase="departure",
                    icao=self.batc_dep_icao,
                    raw_gate=gate_raw,
                    source=GateSource.BEYOND_ATC,
                    force_override=True
                )

    def _finalize_gsx_block(self):
        name_val, num_val, suf_val = "", "", ""
        for item in self._pending_gsx_block[1:]:
            if item.startswith("Name:"):
                name_val = item.split(":", 1)[1].strip()
            elif item.startswith("Number:"):
                num_val = item.split(":", 1)[1].strip()
            elif item.startswith("Suffix:"):
                suf_val = item.split(":", 1)[1].strip()
        self._pending_gsx_block.clear()

        if name_val.upper() in ("NONE", "PARKING", "GATE", "STAND"):
            name_val = ""
        if suf_val.upper() == "NONE":
            suf_val = ""

        gate_str = f"{name_val} {num_val}{suf_val}".strip()
        if gate_str:
            self.batc_arr_gate = gate_str
            if self._is_matching_active_flight() and self.batc_arr_icao:
                self.hub.on_external_atc_gate_detected(
                    phase="arrival",
                    icao=self.batc_arr_icao,
                    raw_gate=gate_str,
                    source=GateSource.BEYOND_ATC,
                    force_override=True
                )


class SayIntentionsWatcher:
    """
    Watches %LOCALAPPDATA%\\SayIntentionsAI\\flight.json (and SAPI getCommsHistory) for:
      - `flight_details.api_key` (used for outbound SAPI `assignGate` calls & comms polling)
      - `flight_details.runway` / `user_locked_runway` / `departure_wx` / `arrival_wx`
      - `flight_details.current_flight.flight_plan_departing_runway` / `flight_plan_arriving_runway`
      - `flight_details.current_flight.flight_plan_origin_runway_entry_lat/lon` & `hold_point_lat/lon`
      - `flight_details.current_flight.taxi_path` (exact GPS polyline of cleared taxi route -> `via_tokens`)
      - `flight_details.current_flight.assigned_gate` (+ `assigned_gate_lat` / `assigned_gate_lon`)
      - SAPI `getCommsHistory` radio transcript for live clearance & taxi instructions
    """
    def __init__(self, hub: "InteroperabilityHub"):
        self.hub = hub
        self.json_path = os.path.join(
            os.environ.get("LOCALAPPDATA", ""),
            "SayIntentionsAI", "flight.json"
        )
        self._last_mtime = 0.0
        self.api_key: str = ""
        self.is_active: bool = False
        self._cached_flight_json: Optional[Dict[str, Any]] = None
        self._last_observed_gate: Dict[str, str] = {"departure": "", "arrival": ""}
        self._last_json_assigned_gate: Dict[str, str] = {"departure": "", "arrival": ""}
        self._last_observed_rwy: Dict[str, str] = {"departure": "", "arrival": ""}
        self._last_observed_via: Dict[str, List[str]] = {"departure": [], "arrival": []}
        self._last_full_taxi_path: Dict[str, List[List[float]]] = {"departure": [], "arrival": []}
        self._last_taxi_path_tail_by_phase: Dict[str, Any] = {"departure": None, "arrival": None}
        self._last_taxi_path_sig: Any = None
        self._last_sapi_pushed: Dict[str, str] = {"departure": "", "arrival": ""}
        self._sapi_confirmed_gate: Dict[str, str] = {"departure": "", "arrival": ""}
        self._sapi_push_attempts: Dict[str, int] = {"departure": 0, "arrival": 0}
        self._last_sapi_retry_ts: float = 0.0
        self._last_cf_flight_id: str = ""
        self._last_comm_id: int = 0
        self._last_comms_poll_ts: float = 0.0
        self._comms_poll_busy: bool = False
        self._active_flight_id: str = ""
        self._re_twy_token = re.compile(
            r'^(?:(?:INNER|OUTER|NORTH|SOUTH|EAST|WEST|MAIN|LOOP|INN|OUT)(?:[\s\-]*\d+)?|LINK[\s\-]*[A-Z0-9]+|[A-Z]{1,4}(?:[\s\-]*\d{1,3}[A-Z]?)?)$',
            re.IGNORECASE
        )

    def record_outbound_sapi_gate(self, phase: str, icao: str, raw_gate: str):
        if phase in ("departure", "arrival") and icao and raw_gate:
            tok = clean_gate_token(raw_gate)
            if tok:
                self._last_sapi_pushed[phase] = f"{icao.strip().upper()}:{tok}"

    def _mark_current_json_gate_seen(self, phase: str, icao: str):
        """
        Records whatever `assigned_gate` string is currently sitting in `flight.json` as already
        observed/superseded for `phase` so a stale, un-updated `flight.json` field (e.g. SayIntentions
        leaving `'Terminal 2 Gate E12'` in `flight.json` after SAPI / Ground ATC cleared `'Gate 10'`)
        never ping-pongs and overwrites the active gate.
        """
        if phase not in ("departure", "arrival") or not icao:
            return
        try:
            data = self._cached_flight_json
            if isinstance(data, dict):
                cf = (data.get("flight_details") or {}).get("current_flight") or {}
                ag = str(cf.get("assigned_gate") or "").strip()
                if ag:
                    tok = clean_gate_token(ag)
                    if tok:
                        self._last_json_assigned_gate[phase] = f"{icao.strip().upper()}:{tok}"
        except Exception:
            pass

    def get_api_key(self) -> str:
        cfg_key = str(self.hub.config.settings.get("sayintentions_api_key") or "").strip()
        if cfg_key:
            self.api_key = cfg_key
            return self.api_key
        if self.api_key:
            return self.api_key
        if os.path.exists(self.json_path):
            try:
                with open(self.json_path, "r", encoding="utf-8", errors="ignore") as f:
                    data = json.load(f)
                fd = data.get("flight_details") or {}
                self.api_key = str(fd.get("api_key") or "").strip()
                if self.api_key and not str(self.hub.config.settings.get("sayintentions_api_key") or "").strip():
                    self.hub.config.settings["sayintentions_api_key"] = self.api_key
                    try:
                        self.hub.config.save()
                    except Exception:
                        pass
            except Exception:
                pass
        return self.api_key

    def resync_current_flight(self):
        """Force re-read of flight.json when a new flight is loaded in GateFinder."""
        self._last_mtime = 0.0
        self._cached_flight_json = None
        self._last_observed_gate = {"departure": "", "arrival": ""}
        self._last_json_assigned_gate = {"departure": "", "arrival": ""}
        self._last_observed_rwy = {"departure": "", "arrival": ""}
        self._last_observed_via = {"departure": [], "arrival": []}
        self._last_full_taxi_path = {"departure": [], "arrival": []}
        self._last_taxi_path_tail_by_phase = {"departure": None, "arrival": None}
        self._sapi_confirmed_gate = {"departure": "", "arrival": ""}
        self._sapi_push_attempts = {"departure": 0, "arrival": 0}
        self._last_sapi_retry_ts = 0.0
        self._last_taxi_path_sig = None
        self._in_resync = True
        try:
            self.poll()
        finally:
            self._in_resync = False

    def _resolve_gate_phase_and_icao(
        self,
        assigned_gate: str,
        gate_lat: Optional[float],
        gate_lon: Optional[float],
        cur_apt: str,
        dep_icao: str,
        arr_icao: str,
        dest_icao: str
    ) -> Tuple[str, str]:
        gate_tok = clean_gate_token(assigned_gate)
        # 1. If SayIntentions provides non-zero GPS coordinates for assigned_gate, match against airport centers
        if gate_lat is not None and gate_lon is not None and (abs(gate_lat) > 0.01 or abs(gate_lon) > 0.01):
            try:
                from network import haversine
                fd = self.hub.backend.current_flight_data or {}
                dep_d = fd.get("departure") or {}
                arr_d = fd.get("arrival") or {}
                dep_c = (dep_d.get("chart_data") or {})
                arr_c = (arr_d.get("chart_data") or {})
                d_lat = dep_c.get("center_lat") if dep_c.get("center_lat") is not None else dep_d.get("lat")
                d_lon = dep_c.get("center_lon") if dep_c.get("center_lon") is not None else dep_d.get("lon")
                a_lat = arr_c.get("center_lat") if arr_c.get("center_lat") is not None else arr_d.get("lat")
                a_lon = arr_c.get("center_lon") if arr_c.get("center_lon") is not None else arr_d.get("lon")
                matched_dep = (
                    d_lat is not None and d_lon is not None and dep_icao
                    and haversine(gate_lat, gate_lon, float(d_lat), float(d_lon)) < 25000.0
                )
                matched_arr = (
                    a_lat is not None and a_lon is not None and arr_icao
                    and haversine(gate_lat, gate_lon, float(a_lat), float(a_lon)) < 25000.0
                )
                if matched_dep and matched_arr and dep_icao == arr_icao:
                    return self.hub.infer_active_phase(), dep_icao
                if matched_arr:
                    return "arrival", arr_icao
                if matched_dep:
                    return "departure", dep_icao
                # Coordinates are >25km away from both loaded airports -> stale gate from another airport!
                return "", ""
            except Exception:
                pass

        # 2. Check if this gate matches an outbound SAPI push from GateFinder
        if arr_icao and self._last_sapi_pushed.get("arrival") == f"{arr_icao}:{gate_tok}":
            if not dep_icao or self._last_sapi_pushed.get("departure") != f"{dep_icao}:{gate_tok}":
                return "arrival", arr_icao
        if dep_icao and self._last_sapi_pushed.get("departure") == f"{dep_icao}:{gate_tok}":
            if not arr_icao or self._last_sapi_pushed.get("arrival") != f"{arr_icao}:{gate_tok}":
                return "departure", dep_icao

        # 3. Use current_airport and live aircraft phase inference
        inferred = self.hub.infer_active_phase()
        if inferred == "arrival" or (arr_icao and cur_apt == arr_icao):
            return "arrival", (arr_icao or dest_icao)
        if dep_icao and cur_apt == dep_icao:
            return "departure", dep_icao

        return "arrival", (arr_icao or dest_icao)

    def _clean_rwy_token(self, raw_rwy: Any) -> str:
        if not raw_rwy:
            return ""
        s = str(raw_rwy).strip().upper()
        if "," in s:
            parts = [p.strip() for p in s.split(",") if p.strip()]
            s = parts[0] if parts else ""
        s = re.sub(r'^RWY\s*', '', s).strip()
        m = re.match(r'^(\d{1,2}[LRC]?)$', s)
        if m:
            tok = m.group(1)
            if len(tok) == 1 or (len(tok) == 2 and tok[-1] in "LRC"):
                tok = "0" + tok
            return tok
        return ""

    def _pick_rwy_from_wx_list(self, raw_list: Any, phase: str) -> str:
        if not raw_list:
            return ""
        parts = [self._clean_rwy_token(p) for p in str(raw_list).split(",") if p.strip()]
        valid = [p for p in parts if p]
        if not valid:
            return ""
        fd = self.hub.backend.current_flight_data or {}
        apt = fd.get(phase) or {}
        cur_rwy = self._clean_rwy_token(apt.get("selected_runway"))
        if cur_rwy and cur_rwy in valid:
            return cur_rwy
        return valid[0]

    def _match_runway_from_coords(self, phase: str, icao: str, lat: float, lon: float, entry_hdg: Optional[float] = None) -> str:
        """
        Matches a threshold/entry/hold-short GPS coordinate (`flight_plan_origin_runway_entry_lat/lon`
        or `taxi_path[-1]`) to the specific runway end (e.g. '25R' vs '19' at EBBR) at `icao`,
        incorporating `entry_hdg` when available to disambiguate adjacent thresholds.
        """
        try:
            from taxi_router import haversine_m, bearing_deg
            fd = self.hub.backend.current_flight_data or {}
            apt = fd.get(phase) or {}
            if str(apt.get("icao") or "").strip().upper() != icao:
                return ""
            chart = apt.get("chart_data") or {}
            runways = chart.get("runways") or []
            best_rwy = ""
            best_score = 320.0
            for r in runways:
                ref = str(r.get("ref") or "").strip().upper()
                pts = r.get("points") or []
                if not ref or len(pts) < 2:
                    continue
                p0, p1 = pts[0], pts[-1]
                d0 = haversine_m(lat, lon, float(p0[0]), float(p0[1]))
                d1 = haversine_m(lat, lon, float(p1[0]), float(p1[1]))
                parts = [p.strip() for p in re.split(r'[/\-]', ref) if p.strip()]
                if len(parts) == 2:
                    # Determine which end is p0->p1 vs p1->p0 via runway bearing
                    brg_01 = bearing_deg(float(p0[0]), float(p0[1]), float(p1[0]), float(p1[1]))
                    brg_10 = (brg_01 + 180.0) % 360.0
                    m0 = re.match(r'^(\d{1,2})', parts[0])
                    if m0:
                        hdg0 = int(m0.group(1)) * 10.0
                        diff0 = abs((brg_01 - hdg0 + 180.0) % 360.0 - 180.0)
                        if diff0 <= 90.0:
                            end0_tok, end0_brg = parts[0], brg_01
                            end1_tok, end1_brg = parts[1], brg_10
                        else:
                            end0_tok, end0_brg = parts[1], brg_01
                            end1_tok, end1_brg = parts[0], brg_10
                        pen0 = 0.0
                        pen1 = 0.0
                        if entry_hdg is not None:
                            hd0 = abs((float(entry_hdg) - end0_brg + 180.0) % 360.0 - 180.0)
                            hd1 = abs((float(entry_hdg) - end1_brg + 180.0) % 360.0 - 180.0)
                            pen0 = hd0 * 4.0 if hd0 <= 75.0 else 500.0
                            pen1 = hd1 * 4.0 if hd1 <= 75.0 else 500.0
                        if d0 <= 280.0 and (d0 + pen0) < best_score:
                            best_score = d0 + pen0
                            best_rwy = self._clean_rwy_token(end0_tok)
                        if d1 <= 280.0 and (d1 + pen1) < best_score:
                            best_score = d1 + pen1
                            best_rwy = self._clean_rwy_token(end1_tok)
                elif len(parts) == 1:
                    if min(d0, d1) < best_score:
                        best_score = min(d0, d1)
                        best_rwy = self._clean_rwy_token(parts[0])
            return best_rwy
        except Exception:
            return ""

    def _process_si_taxi_path(self, cf: Dict[str, Any], dep_icao: str, arr_icao: str, cur_apt: str, fd: Optional[Dict[str, Any]] = None):
        """
        Converts SayIntentions's `current_flight.taxi_path` GPS breadcrumb array into:
          1. Clean ordered `via_tokens` (e.g. ['W2', 'LJS', 'W22', 'W21']) using heading-aligned
             projection onto the airport's taxiway graph + sandwich crossing collapse.
          2. Automatic target runway detection (on departure) or target stand detection (on arrival).
        """
        tp = cf.get("taxi_path")
        if not isinstance(tp, list) or len(tp) < 2:
            return
        try:
            p0 = (tp[0] or {}).get("point") or {}
            pn = (tp[-1] or {}).get("point") or {}
            lat0, lon0 = float(p0["lat"]), float(p0["lon"])
            latn, lonn = float(pn["lat"]), float(pn["lon"])
            hdgn = float(tp[-1]["heading"]) if (tp[-1] or {}).get("heading") is not None else None
        except (KeyError, ValueError, TypeError):
            return

        pn_prev = (tp[-2] or {}).get("point") if len(tp) >= 2 else None
        tail_sig = (
            round(latn, 5),
            round(lonn, 5),
            round(float(pn_prev["lat"]), 5) if isinstance(pn_prev, dict) and pn_prev.get("lat") is not None else None,
            round(float(pn_prev["lon"]), 5) if isinstance(pn_prev, dict) and pn_prev.get("lon") is not None else None,
        )
        sig = (len(tp), round(lat0, 5), round(lon0, 5), round(latn, 5), round(lonn, 5))
        if not getattr(self, "_in_resync", False):
            if sig == self._last_taxi_path_sig:
                return
            # When SayIntentions trims passed breadcrumbs or slides tp[0] forward during taxiing,
            # ignore prefix-only shrink if the destination tail signature is unchanged.
            prev_tail = getattr(self, "_last_taxi_path_tail_sig", None)
            prev_len = getattr(self, "_last_taxi_path_len", 0)
            if prev_tail is not None and tail_sig == prev_tail and 0 < len(tp) < prev_len:
                self._last_taxi_path_sig = sig
                self._last_taxi_path_len = len(tp)
                return
        self._last_taxi_path_sig = sig
        self._last_taxi_path_tail_sig = tail_sig
        self._last_taxi_path_len = len(tp)

        try:
            from taxi_router import haversine_m, bearing_deg
            fd_gf = self.hub.backend.current_flight_data or {}
            dep_d = fd_gf.get("departure") or {}
            arr_d = fd_gf.get("arrival") or {}
            dep_c = dep_d.get("chart_data") or {}
            arr_c = arr_d.get("chart_data") or {}

            d_lat = dep_c.get("center_lat") if dep_c.get("center_lat") is not None else dep_d.get("lat")
            d_lon = dep_c.get("center_lon") if dep_c.get("center_lon") is not None else dep_d.get("lon")
            a_lat = arr_c.get("center_lat") if arr_c.get("center_lat") is not None else arr_d.get("lat")
            a_lon = arr_c.get("center_lon") if arr_c.get("center_lon") is not None else arr_d.get("lon")

            near_dep = (
                d_lat is not None and d_lon is not None and dep_icao
                and haversine_m(lat0, lon0, float(d_lat), float(d_lon)) < 18000.0
            )
            near_arr = (
                a_lat is not None and a_lon is not None and arr_icao
                and haversine_m(lat0, lon0, float(a_lat), float(a_lon)) < 18000.0
            )
            if not near_dep and not near_arr:
                return

            if near_dep and near_arr and dep_icao == arr_icao:
                # Same-airport VFR/local flight: check if path ends at a runway (departure) or at a stand (arrival)
                rwy_end = self._match_runway_from_coords("departure", dep_icao, latn, lonn, entry_hdg=hdgn)
                rwy_start = self._match_runway_from_coords("arrival", arr_icao, lat0, lon0)
                if rwy_end and not rwy_start:
                    phase, target_icao, chart = "departure", dep_icao, dep_c
                elif rwy_start and not rwy_end:
                    phase, target_icao, chart = "arrival", arr_icao, arr_c
                else:
                    phase = self.hub.infer_active_phase()
                    target_icao = dep_icao if phase == "departure" else arr_icao
                    chart = dep_c if phase == "departure" else arr_c
            elif near_dep and (not near_arr or self.hub.infer_active_phase() == "departure"):
                phase, target_icao, chart = "departure", dep_icao, dep_c
            else:
                phase, target_icao, chart = "arrival", arr_icao, arr_c

            # 1. If departure taxi_path ends at a runway threshold, ensure that runway is selected
            if phase == "departure":
                explicit_rwy = (
                    self._clean_rwy_token(cf.get("flight_plan_departing_runway"))
                    or self._clean_rwy_token((fd or {}).get("user_locked_runway"))
                    or self._clean_rwy_token((fd or {}).get("runway"))
                )
                rwy_from_tp = explicit_rwy or self._match_runway_from_coords("departure", target_icao, latn, lonn, entry_hdg=hdgn)
                if rwy_from_tp:
                    rwy_key = f"{target_icao}:{rwy_from_tp}"
                    if self._last_observed_rwy.get("departure") != rwy_key:
                        self._last_observed_rwy["departure"] = rwy_key
                        self.hub.on_external_atc_runway_detected("departure", target_icao, rwy_from_tp, GateSource.SAY_INTENTIONS)

            # 2. If arrival taxi_path ends at a stand, detect that stand when either:
            #    - `assigned_gate` in `flight.json` is empty, OR
            #    - `assigned_gate` in `flight.json` is stale and points >80m away from the active
            #      ground taxi clearance endpoint (e.g. `Terminal 2 Gate E12` left in `flight.json`
            #      while Ground cleared `taxi_path` directly to Terminal 1 Stand `10`).
            elif phase == "arrival":
                best_st_ref = ""
                best_st_d = 32.0
                for st in (chart.get("stands") or []):
                    if st.get("lat") is not None and st.get("lon") is not None:
                        d_st = haversine_m(latn, lonn, float(st["lat"]), float(st["lon"]))
                        if d_st < best_st_d:
                            best_st_d = d_st
                            best_st_ref = str(st.get("ref") or "").strip()
                if best_st_ref:
                    raw_ag = str(cf.get("assigned_gate") or "").strip()
                    ag_is_stale = False
                    if not raw_ag:
                        ag_is_stale = True
                    elif not gate_tokens_match(raw_ag, best_st_ref):
                        ag_dist: Optional[float] = None
                        try:
                            if cf.get("assigned_gate_lat") and cf.get("assigned_gate_lon"):
                                ag_dist = haversine_m(
                                    latn, lonn,
                                    float(cf["assigned_gate_lat"]),
                                    float(cf["assigned_gate_lon"])
                                )
                        except (ValueError, TypeError):
                            ag_dist = None
                        if ag_dist is None and target_icao:
                            _, ag_coords, _ = self.hub.backend.resolve_stand_in_airport_db(target_icao, raw_ag)
                            if ag_coords and ag_coords[0] is not None and ag_coords[1] is not None:
                                ag_dist = haversine_m(latn, lonn, float(ag_coords[0]), float(ag_coords[1]))
                        if ag_dist is not None and ag_dist > 80.0:
                            ag_is_stale = True

                    if ag_is_stale:
                        if raw_ag and target_icao:
                            ag_tok = clean_gate_token(raw_ag)
                            if ag_tok:
                                self._last_json_assigned_gate["arrival"] = f"{target_icao}:{ag_tok}"
                        tp_gate_key = f"{target_icao}:{clean_gate_token(best_st_ref)}"
                        self._sapi_confirmed_gate["arrival"] = tp_gate_key
                        self._last_observed_gate["arrival"] = tp_gate_key
                        cur_arr_dec = self.hub.active_decision.get("arrival")
                        if not cur_arr_dec or not gate_tokens_match(cur_arr_dec.gate_id, best_st_ref):
                            self.hub.on_external_atc_gate_detected(
                                phase="arrival",
                                icao=target_icao,
                                raw_gate=best_st_ref,
                                source=GateSource.SAY_INTENTIONS,
                                lat=latn,
                                lon=lonn,
                                force_override=True
                            )

            # 3. Extract raw GPS polyline of `taxi_path` and guard against mid-taxi sliding-nose / partial overwrites
            raw_tp_pts: List[Tuple[float, float, Optional[float]]] = []
            for idx_p, pt_obj in enumerate(tp):
                pt = (pt_obj or {}).get("point") or {}
                if pt.get("lat") is None or pt.get("lon") is None:
                    continue
                plat = float(pt["lat"])
                plon = float(pt["lon"])
                phdg = float(pt_obj["heading"]) if (pt_obj or {}).get("heading") is not None else None
                if not raw_tp_pts or haversine_m(raw_tp_pts[-1][0], raw_tp_pts[-1][1], plat, plon) >= 1.5:
                    raw_tp_pts.append((plat, plon, phdg))
            if len(raw_tp_pts) < 2:
                return

            prev_full_pts = self._last_full_taxi_path.get(phase) or []
            prev_phase_tail = self._last_taxi_path_tail_by_phase.get(phase)
            if (
                not getattr(self, "_in_resync", False)
                and prev_full_pts
                and prev_phase_tail == tail_sig
                and self._last_observed_via.get(phase)
                and len(raw_tp_pts) <= len(prev_full_pts) + 1
            ):
                # Check if all current points still lie along the already-captured full SayIntentions corridor (<= 38m).
                # This protects the full ordered `via` sequence even when SayIntentions slides `tp[0]` forward at constant length!
                from taxi_router import point_to_segment_projection
                is_sub_corridor = True
                for plat_chk, plon_chk, _ in raw_tp_pts[::max(1, len(raw_tp_pts) // 12)]:
                    min_d_prev = min(
                        point_to_segment_projection(
                            plat_chk, plon_chk,
                            prev_full_pts[k_p][0], prev_full_pts[k_p][1],
                            prev_full_pts[k_p + 1][0], prev_full_pts[k_p + 1][1]
                        )[3]
                        for k_p in range(len(prev_full_pts) - 1)
                    )
                    if min_d_prev > 38.0:
                        is_sub_corridor = False
                        break
                if is_sub_corridor:
                    return

            # 4. Project densified `taxi_path` samples onto connected taxiway graph edges (ignoring stand bays & dead-ends)
            all_twys = chart.get("taxiways") or []
            if not any(str(t.get("ref") or "").strip() for t in all_twys):
                return

            import math
            cos_ref = max(0.15, math.cos(math.radians(lat0)))
            lon_pad = 0.00038 / cos_ref
            seg_candidates = []

            tr_inst = getattr(self.hub.backend, "taxi_router", None)
            graph = tr_inst._get_or_build_graph(chart) if (tr_inst and chart.get("runways")) else None
            if graph and graph.get("nodes") and graph.get("adj"):
                g_nodes = graph["nodes"]
                g_adj = graph["adj"]
                g_bay_nodes = graph.get("stand_bay_nodes") or set()
                for u_g, edges_g in g_adj.items():
                    la0_s, lo0_s = g_nodes[u_g]
                    deg_u = len(edges_g)
                    for v_g, _, _, raw_ref_g, etype_g in edges_g:
                        if u_g >= v_g or etype_g == "runway":
                            continue
                        la1_s, lo1_s = g_nodes[v_g]
                        deg_v = len(g_adj.get(v_g, ()))
                        near_ends = (
                            min(haversine_m(la0_s, lo0_s, lat0, lon0), haversine_m(la0_s, lo0_s, latn, lonn)) <= 90.0
                        )
                        if not near_ends:
                            if u_g in g_bay_nodes or v_g in g_bay_nodes:
                                continue
                            if deg_u <= 1 or deg_v <= 1:
                                continue
                        r_str = str(raw_ref_g or "").strip().upper()
                        ref = "" if (etype_g == "taxilane" and r_str.isdigit()) else r_str
                        seg_brg = bearing_deg(la0_s, lo0_s, la1_s, lo1_s)
                        seg_candidates.append((
                            ref, la0_s, lo0_s, la1_s, lo1_s, seg_brg,
                            min(la0_s, la1_s) - 0.00038, max(la0_s, la1_s) + 0.00038,
                            min(lo0_s, lo1_s) - lon_pad, max(lo0_s, lo1_s) + lon_pad,
                        ))
            else:
                for t in all_twys:
                    if t.get("is_stand_leadin"):
                        continue
                    raw_ref = str(t.get("ref") or "").strip().upper()
                    tw_type = str(t.get("type") or "taxiway").strip().lower()
                    ref = "" if (tw_type == "taxilane" and raw_ref.isdigit()) else raw_ref
                    pts = t.get("points") or []
                    for i in range(len(pts) - 1):
                        la0_s, lo0_s = float(pts[i][0]), float(pts[i][1])
                        la1_s, lo1_s = float(pts[i + 1][0]), float(pts[i + 1][1])
                        seg_brg = bearing_deg(la0_s, lo0_s, la1_s, lo1_s)
                        seg_candidates.append((
                            ref, la0_s, lo0_s, la1_s, lo1_s, seg_brg,
                            min(la0_s, la1_s) - 0.00038, max(la0_s, la1_s) + 0.00038,
                            min(lo0_s, lo1_s) - lon_pad, max(lo0_s, lo1_s) + lon_pad,
                        ))

            # Densify `raw_tp_pts` every ~20m so short intermediate connector links between BGL nodes are never skipped
            dense_samples: List[Tuple[float, float, float, float]] = []
            for k_tp in range(len(raw_tp_pts) - 1):
                la_a, lo_a, hdg_a = raw_tp_pts[k_tp]
                la_b, lo_b, _ = raw_tp_pts[k_tp + 1]
                seg_d = haversine_m(la_a, lo_a, la_b, lo_b)
                seg_hdg = bearing_deg(la_a, lo_a, la_b, lo_b) if seg_d >= 1.5 else (hdg_a or 0.0)
                n_sub = max(1, int(math.ceil(seg_d / 20.0)))
                step_d = seg_d / float(n_sub)
                for s_i in range(n_sub):
                    fr = s_i / float(n_sub)
                    dense_samples.append((la_a + fr * (la_b - la_a), lo_a + fr * (lo_b - lo_a), seg_hdg, step_d))
            last_la, last_lo, last_h = raw_tp_pts[-1]
            dense_samples.append((last_la, last_lo, last_h if last_h is not None else (dense_samples[-1][2] if dense_samples else 0.0), 0.0))

            runs: List[List[Any]] = []  # [[ref_str, span_m, hit_count], ...]
            prev_best_ref: str = ""
            for plat, plon, hdg, step_m in dense_samples:
                best_ref = None
                best_score = 26.0
                for ref, la0_s, lo0_s, la1_s, lo1_s, seg_brg, min_la, max_la, min_lo, max_lo in seg_candidates:
                    if plat < min_la or plat > max_la or plon < min_lo or plon > max_lo:
                        continue
                    diff = abs((hdg - seg_brg + 180.0) % 360.0 - 180.0)
                    axial_diff = min(diff, 180.0 - diff)
                    if axial_diff > 58.0:
                        continue
                    dx_s = (lo1_s - lo0_s) * cos_ref
                    dy_s = la1_s - la0_s
                    seg_l2 = dx_s * dx_s + dy_s * dy_s
                    if seg_l2 > 1e-16:
                        t_proj = ((plon - lo0_s) * cos_ref * dx_s + (plat - la0_s) * dy_s) / seg_l2
                        t_proj = 0.0 if t_proj < 0.0 else (1.0 if t_proj > 1.0 else t_proj)
                    else:
                        t_proj = 0.0
                    slat = la0_s + t_proj * dy_s
                    slon = lo0_s + t_proj * (lo1_s - lo0_s)
                    d = haversine_m(plat, plon, slat, slon)
                    cont_bonus = -2.8 if (ref and ref == prev_best_ref) else 0.0
                    sc = d + axial_diff * 0.14 + (0.0 if ref else 2.4) + cont_bonus
                    if sc < best_score:
                        best_score = sc
                        best_ref = ref
                if best_ref:
                    prev_best_ref = best_ref
                    if runs and runs[-1][0] == best_ref:
                        runs[-1][1] += step_m
                        runs[-1][2] += 1
                    else:
                        runs.append([best_ref, step_m, 1])

            # Collapse ONLY genuine short perpendicular intersection spikes (A -> X -> A where X is 1 ref & <34m),
            # while preserving legitimate re-entries (e.g. A -> Q -> S2 -> A or INNER -> LINK2 -> OUTER -> LINK5 -> INNER)
            changed_runs = True
            while changed_runs and len(runs) >= 3:
                changed_runs = False
                for idx_r in range(len(runs) - 2):
                    if runs[idx_r][0] == runs[idx_r + 2][0] and runs[idx_r + 1][1] < 34.0 and runs[idx_r + 1][2] <= 2:
                        runs[idx_r][1] += runs[idx_r + 1][1] + runs[idx_r + 2][1]
                        runs[idx_r][2] += runs[idx_r + 1][2] + runs[idx_r + 2][2]
                        del runs[idx_r + 1:idx_r + 3]
                        changed_runs = True
                        break

            via_tokens: List[str] = [r_item[0] for r_item in runs if r_item[0]]
            si_path_coords: List[List[float]] = [[round(p[0], 6), round(p[1], 6)] for p in raw_tp_pts]

            if via_tokens:
                self._last_full_taxi_path[phase] = si_path_coords
                self._last_taxi_path_tail_by_phase[phase] = tail_sig
                if self._last_observed_via.get(phase) != via_tokens or getattr(self, "_in_resync", False):
                    self._last_observed_via[phase] = list(via_tokens)
                    self.hub.on_external_atc_taxi_via_detected(
                        phase, target_icao, via_tokens, GateSource.SAY_INTENTIONS,
                        taxi_path_coords=si_path_coords
                    )
        except Exception as exc:
            print(f"[SayIntentionsWatcher] taxi_path parse warning: {exc}")

    def _poll_comms_history_async(self, dep_icao: str, arr_icao: str):
        """
        Polls SayIntentions SAPI `getCommsHistory` in the background (at most once every 3.0s)
        to intercept spoken ATC runway clearances, taxiway `via ...` clearances, and gate assignments.
        """
        now = time.time()
        if self._comms_poll_busy or (now - self._last_comms_poll_ts) < 3.0:
            return
        api_key = self.api_key
        if not api_key:
            return
        self._comms_poll_busy = True
        self._last_comms_poll_ts = now

        def _worker():
            try:
                url = (
                    f"https://apipri.sayintentions.ai/sapi/getCommsHistory?"
                    f"api_key={urllib.parse.quote(api_key)}&client_version=SiComLink_3.0.0"
                )
                req = urllib.request.Request(url, headers={"User-Agent": "GateFinder/2.0"})
                with urllib.request.urlopen(req, timeout=3.5) as resp:
                    payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
                history = payload.get("comm_history") or []
                if not isinstance(history, list) or not history:
                    return

                flight_id = str(payload.get("flight_id") or "")
                if flight_id and flight_id != self._active_flight_id:
                    self._active_flight_id = flight_id
                    # On initial attach to an active flight, process the last 5 ATC messages
                    min_id = 0
                    recent = sorted(history, key=lambda x: int(x.get("id") or 0))[-5:]
                else:
                    min_id = self._last_comm_id
                    recent = [
                        e for e in sorted(history, key=lambda x: int(x.get("id") or 0))
                        if int(e.get("id") or 0) > min_id
                    ]

                for entry in recent:
                    cid = int(entry.get("id") or 0)
                    if cid > self._last_comm_id:
                        self._last_comm_id = cid
                    chan = str(entry.get("channel") or "").strip().upper()
                    station = str(entry.get("station_name") or "").strip()
                    # Ignore cabin crew / co-pilot intercom checklist chatter
                    if chan.startswith("INTERCOM") or station.lower() in ("co-pilot", "cabin crew", "ramp crew", "guide", "tour guide"):
                        continue

                    ident = str(entry.get("ident") or "").strip().upper()
                    in_msg = re.sub(r'<[^>]+>', ' ', str(entry.get("incoming_message_english") or entry.get("incoming_message") or "")).strip()
                    out_msg = re.sub(r'<[^>]+>', ' ', str(entry.get("outgoing_message_english") or entry.get("outgoing_message") or "")).strip()

                    # Determine phase from ident or active phase
                    if ident and ident == dep_icao and ident != arr_icao:
                        msg_phase, msg_icao = "departure", dep_icao
                    elif ident and ident == arr_icao and ident != dep_icao:
                        msg_phase, msg_icao = "arrival", arr_icao
                    else:
                        msg_phase = self.hub.infer_active_phase()
                        msg_icao = dep_icao if msg_phase == "departure" else arr_icao

                    if not msg_icao:
                        continue

                    # 1. Check pilot request for a specific gate (e.g. "request taxi to Terminal 1 Gate 10")
                    if in_msg:
                        m_pil_gate = re.search(
                            r'\brequest\s+(?:progressive\s+)?taxi\s+to\s+(?:(?:terminal|apron|pier|concourse|north|south|east|west|main|cargo)\s+[A-Z0-9]{1,3}\s+)*(?:(?:gate|stand|ramp|parking|dock)\s+)+([A-Z]{0,4}[\s_\-]*\d+[A-Z]?)\b',
                            in_msg,
                            re.IGNORECASE
                        )
                        if m_pil_gate:
                            g_req = m_pil_gate.group(1).strip()
                            g_req_key = f"{msg_icao}:{clean_gate_token(g_req)}"
                            self._mark_current_json_gate_seen(msg_phase, msg_icao)
                            self._sapi_confirmed_gate[msg_phase] = g_req_key
                            self._last_observed_gate[msg_phase] = g_req_key
                            self.hub.on_external_atc_gate_detected(
                                phase=msg_phase,
                                icao=msg_icao,
                                raw_gate=g_req,
                                source=GateSource.SAY_INTENTIONS,
                                force_override=True
                            )

                    if not out_msg:
                        continue

                    # 2. Check ATC runway assignment in outgoing_message
                    m_rwy = re.search(r'\brunway\s+(\d{1,2}\s*(?:left|right|center|[LRC])?)\b', out_msg, re.IGNORECASE)
                    if m_rwy and not re.search(r'\bcross\s+runway\s+' + re.escape(m_rwy.group(1)), out_msg, re.IGNORECASE):
                        raw_r = m_rwy.group(1).strip().upper()
                        raw_r = re.sub(r'\s+LEFT$', 'L', raw_r)
                        raw_r = re.sub(r'\s+RIGHT$', 'R', raw_r)
                        raw_r = re.sub(r'\s+CENTER$', 'C', raw_r)
                        r_clean = self._clean_rwy_token(raw_r)
                        if r_clean:
                            out_low = out_msg.lower()
                            if any(k in out_low for k in ("departure", "holding point", "hold short", "line up", "takeoff", "cleared for takeoff", "initial climb", "squawk")):
                                r_phase = "departure"
                            elif any(k in out_low for k in ("approach", "cleared to land", "expect", "landing", "vacate")):
                                r_phase = "arrival"
                            else:
                                r_phase = msg_phase
                            r_icao = dep_icao if r_phase == "departure" else arr_icao
                            if r_icao:
                                rwy_key = f"{r_icao}:{r_clean}"
                                if self._last_observed_rwy.get(r_phase) != rwy_key:
                                    self._last_observed_rwy[r_phase] = rwy_key
                                    self.hub.on_external_atc_runway_detected(r_phase, r_icao, r_clean, GateSource.SAY_INTENTIONS)

                    # 3. Check ATC gate assignment in outgoing_message ("Taxi to Terminal 1 Gate 10 via ...")
                    m_gate = re.search(
                        r'\b(?:taxi|proceed|continue|assigned|expect|approved)\s+(?:to\s+|for\s+)?(?:(?:terminal|apron|pier|concourse|north|south|east|west|main|cargo)\s+[A-Z0-9]{1,3}\s+)*(?:(?:gate|stand|ramp|parking|dock)\s+)+([A-Z]{0,4}[\s_\-]*\d+[A-Z]?)\b',
                        out_msg,
                        re.IGNORECASE
                    )
                    if m_gate:
                        g_raw = m_gate.group(1).strip()
                        g_raw_key = f"{msg_icao}:{clean_gate_token(g_raw)}"
                        self._mark_current_json_gate_seen(msg_phase, msg_icao)
                        self._sapi_confirmed_gate[msg_phase] = g_raw_key
                        self._last_observed_gate[msg_phase] = g_raw_key
                        self.hub.on_external_atc_gate_detected(
                            phase=msg_phase,
                            icao=msg_icao,
                            raw_gate=g_raw,
                            source=GateSource.SAY_INTENTIONS,
                            force_override=True
                        )

                    # 4. Check explicit 'via ...' in outgoing_message without overwriting a fuller active sequence with a partial continuation
                    if "taxi" in out_msg.lower() and "via " in out_msg.lower():
                        via_toks = self.hub.batc_watcher._extract_taxi_via_tokens(out_msg)
                        if via_toks:
                            cur_via = self._last_observed_via.get(msg_phase) or []
                            has_tp_corridor = bool(self._last_full_taxi_path.get(msg_phase))
                            cur_norms = [re.sub(r'[\s_\-]+', '', str(x).upper()) for x in cur_via]
                            new_norms = [re.sub(r'[\s_\-]+', '', str(x).upper()) for x in via_toks]
                            # Ignore partial mid-taxi subset/suffix reminders ("continue taxi via S7") when full route is already active
                            is_partial_subset = bool(
                                cur_norms
                                and len(new_norms) < len(cur_norms)
                                and all(n in cur_norms for n in new_norms)
                            )
                            if not is_partial_subset and (not has_tp_corridor or new_norms != cur_norms):
                                if not has_tp_corridor:
                                    self._last_observed_via[msg_phase] = list(via_toks)
                                    self.hub.on_external_atc_taxi_via_detected(
                                        msg_phase, msg_icao, via_toks, GateSource.SAY_INTENTIONS
                                    )
            except Exception:
                pass
            finally:
                self._comms_poll_busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def is_process_running(self) -> bool:
        return is_process_running_win32((
            "SayIntentionsAI.exe",
            "SayIntentions.exe",
            "SayIntentionsPilot.exe",
            "si_dispatcher.exe",
            "si_sidecar.exe"
        ))

    def poll(self):
        if not self.is_process_running() or not os.path.exists(self.json_path):
            if self.is_active or any(self._last_observed_gate.values()) or any(self._last_observed_rwy.values()):
                self.is_active = False
                self._last_mtime = 0.0
                self._cached_flight_json = None
                self._last_observed_gate = {"departure": "", "arrival": ""}
                self._last_json_assigned_gate = {"departure": "", "arrival": ""}
                self._last_observed_rwy = {"departure": "", "arrival": ""}
                self._last_observed_via = {"departure": [], "arrival": []}
                self._last_full_taxi_path = {"departure": [], "arrival": []}
                self._last_taxi_path_tail_by_phase = {"departure": None, "arrival": None}
                self._last_taxi_path_sig = None
                self.hub.clear_inactive_atc_source(GateSource.SAY_INTENTIONS)
            else:
                self.is_active = False
            return

        try:
            was_active = self.is_active
            st = os.stat(self.json_path)
            age_sec = time.time() - st.st_mtime
            self.is_active = (age_sec < 10800)

            if self.is_active and not was_active:
                self._last_mtime = 0.0
                self._cached_flight_json = None
                self._last_observed_rwy = {"departure": "", "arrival": ""}
                self._last_observed_via = {"departure": [], "arrival": []}
                self._last_full_taxi_path = {"departure": [], "arrival": []}
                self._last_taxi_path_tail_by_phase = {"departure": None, "arrival": None}
                self._last_taxi_path_sig = None
                self.hub._user_overridden_rwy = {"departure": None, "arrival": None}

            arr_icao = self.hub.get_phase_icao("arrival")
            dep_icao = self.hub.get_phase_icao("departure")

            # Poll SAPI getCommsHistory periodically even between flight.json writes
            if self.is_active and self.api_key and (dep_icao or arr_icao):
                self._poll_comms_history_async(dep_icao, arr_icao)

            if st.st_mtime > self._last_mtime or self._cached_flight_json is None:
                with open(self.json_path, "r", encoding="utf-8", errors="ignore") as f:
                    data = json.load(f)
                self._last_mtime = st.st_mtime
                self._cached_flight_json = data
            else:
                data = self._cached_flight_json

            if not isinstance(data, dict):
                return

            fd = data.get("flight_details") or {}
            ak = str(fd.get("api_key") or "").strip()
            if ak:
                self.api_key = ak

            cf = fd.get("current_flight") or {}
            cf_flight_id = str(cf.get("flight_id") or "").strip()
            if cf_flight_id and cf_flight_id != self._last_cf_flight_id:
                self._last_cf_flight_id = cf_flight_id
                # A new flight just started in SayIntentions (`flight.json`); reset confirmation
                # state so GateFinder pushes its smart arrival stand via `sapi/assignGate` instead
                # of letting SayIntentions' un-synced initial default stand overwrite GateFinder!
                self._last_json_assigned_gate["arrival"] = ""
                self._sapi_confirmed_gate["arrival"] = ""
                self._sapi_push_attempts["arrival"] = 0
                self._last_sapi_retry_ts = 0.0

            dest_icao = str(cf.get("flight_destination") or "").strip().upper()
            orig_icao = str(cf.get("flight_origin") or cf.get("flight_plan_origin") or "").strip().upper()
            cur_apt = str(fd.get("current_airport") or "").strip().upper()

            # Check whether flight.json's origin/destination match our loaded flight,
            # OR if the aircraft in SayIntentions (`cur_apt`) is currently at our departure/arrival airport (VFR / local flight)
            orig_matches_dep = bool(dep_icao and (orig_icao == dep_icao or (not orig_icao and cur_apt == dep_icao) or cur_apt == dep_icao))
            dest_matches_arr = bool(
                arr_icao and (
                    dest_icao == arr_icao
                    or (not dest_icao and (cur_apt == arr_icao or orig_matches_dep))
                    or cur_apt == arr_icao
                )
            )

            if not orig_matches_dep and not dest_matches_arr:
                return

            # 1. Check SayIntentions Runways (Departure & Arrival — IFR + VFR)
            if dep_icao and orig_matches_dep:
                si_dep_rwy = self._clean_rwy_token(cf.get("flight_plan_departing_runway")) if orig_icao == dep_icao else ""
                if not si_dep_rwy and cur_apt == dep_icao and self.hub.infer_active_phase() == "departure":
                    si_dep_rwy = self._clean_rwy_token(fd.get("user_locked_runway")) or self._clean_rwy_token(fd.get("runway"))
                if not si_dep_rwy and orig_icao == dep_icao:
                    try:
                        elat = cf.get("flight_plan_origin_runway_entry_lat") or cf.get("flight_plan_origin_hold_point_lat")
                        elon = cf.get("flight_plan_origin_runway_entry_lon") or cf.get("flight_plan_origin_hold_point_lon")
                        ehdg_raw = cf.get("flight_plan_origin_runway_entry_heading") or cf.get("flight_plan_origin_hold_point_heading")
                        ehdg = float(ehdg_raw) if ehdg_raw not in (None, "") else None
                        if elat and elon:
                            si_dep_rwy = self._match_runway_from_coords("departure", dep_icao, float(elat), float(elon), entry_hdg=ehdg)
                    except (ValueError, TypeError):
                        pass
                if not si_dep_rwy:
                    dep_wx = fd.get("departure_wx") or {}
                    if str(dep_wx.get("airport") or "").strip().upper() == dep_icao:
                        si_dep_rwy = (
                            self._pick_rwy_from_wx_list(dep_wx.get("active_runways_departing"), "departure")
                            or self._clean_rwy_token(dep_wx.get("preferred_runway_ga_departing"))
                        )
                if si_dep_rwy:
                    rwy_key = f"{dep_icao}:{si_dep_rwy}"
                    if self._last_observed_rwy.get("departure") != rwy_key:
                        self._last_observed_rwy["departure"] = rwy_key
                        self.hub.on_external_atc_runway_detected("departure", dep_icao, si_dep_rwy, GateSource.SAY_INTENTIONS)

            if arr_icao and dest_matches_arr:
                si_arr_rwy = self._clean_rwy_token(cf.get("flight_plan_arriving_runway")) if dest_icao == arr_icao else ""
                if not si_arr_rwy and cur_apt == arr_icao and self.hub.infer_active_phase() == "arrival":
                    si_arr_rwy = self._clean_rwy_token(fd.get("user_locked_runway")) or self._clean_rwy_token(fd.get("runway"))
                if not si_arr_rwy:
                    arr_wx = fd.get("arrival_wx") or {}
                    if str(arr_wx.get("airport") or "").strip().upper() == arr_icao:
                        si_arr_rwy = (
                            self._pick_rwy_from_wx_list(arr_wx.get("active_runways_arriving"), "arrival")
                            or self._clean_rwy_token(arr_wx.get("preferred_runway_ga_arriving"))
                        )
                if si_arr_rwy and (self.hub.infer_active_phase() == "arrival" or dest_icao == arr_icao):
                    rwy_key = f"{arr_icao}:{si_arr_rwy}"
                    if self._last_observed_rwy.get("arrival") != rwy_key:
                        self._last_observed_rwy["arrival"] = rwy_key
                        self.hub.on_external_atc_runway_detected("arrival", arr_icao, si_arr_rwy, GateSource.SAY_INTENTIONS)

            # 2. Check SayIntentions Taxi Clearance Path (`current_flight.taxi_path`)
            self._process_si_taxi_path(cf, dep_icao, arr_icao, cur_apt, fd=fd)

            # 3. Trigger Comms History check for spoken clearances
            if self.api_key:
                self._poll_comms_history_async(dep_icao, arr_icao)

            # 4. Outbound SAPI sync FIRST for matched phases (and retry pushing arrival stand until
            # SayIntentions confirms it via SAPI when an active flight starts in SayIntentions)
            now_poll = time.time()
            if not self.hub.batc_watcher.is_active:
                for ph, matched in (("departure", orig_matches_dep), ("arrival", dest_matches_arr)):
                    if not matched:
                        continue
                    c_dec = self.hub.active_decision.get(ph)
                    if not c_dec or not c_dec.gate_id or c_dec.gate_id in ("N/A", "No Gate Found", "No Suitable Stand"):
                        continue
                    if c_dec.source in (
                        GateSource.STANDALONE_GF,
                        GateSource.VATSIM_CLEAN,
                        GateSource.USER_MANUAL,
                        GateSource.GSX_LIVE
                    ):
                        self.hub._sync_gate_to_sayintentions_on_change(c_dec, previous_gate=None, force_sapi=True)
                        self._last_sapi_retry_ts = now_poll
                    elif ph == "arrival":
                        want_arr_key = f"{c_dec.icao.strip().upper()}:{clean_gate_token(c_dec.gate_id)}"
                        if (
                            self._sapi_confirmed_gate.get("arrival") != want_arr_key
                            and (now_poll - self._last_sapi_retry_ts) >= 8.0
                        ):
                            self._last_sapi_retry_ts = now_poll
                            self.hub._sync_gate_to_sayintentions_on_change(c_dec, previous_gate=None, force_sapi=True)

            # 5. Check SayIntentions Assigned Gate (`assigned_gate` + `assigned_gate_lat`/`lon`)
            assigned_gate = str(cf.get("assigned_gate") or "").strip()
            if assigned_gate:
                gate_lat, gate_lon = None, None
                try:
                    if cf.get("assigned_gate_lat"):
                        gate_lat = float(cf["assigned_gate_lat"])
                    if cf.get("assigned_gate_lon"):
                        gate_lon = float(cf["assigned_gate_lon"])
                except (ValueError, TypeError):
                    gate_lat, gate_lon = None, None

                target_phase, target_icao = self._resolve_gate_phase_and_icao(
                    assigned_gate=assigned_gate,
                    gate_lat=gate_lat,
                    gate_lon=gate_lon,
                    cur_apt=cur_apt,
                    dep_icao=dep_icao,
                    arr_icao=arr_icao,
                    dest_icao=dest_icao
                )

                if target_icao and not (target_phase == "departure" and dep_icao and arr_icao and dep_icao != arr_icao):
                    cur_dec = self.hub.active_decision.get(target_phase)
                    obs_key = f"{target_icao}:{clean_gate_token(assigned_gate)}"
                    if cur_dec and clean_gate_token(cur_dec.gate_id) == clean_gate_token(assigned_gate):
                        # `flight.json` already matches our current gate decision -> mark confirmed!
                        self._last_json_assigned_gate[target_phase] = obs_key
                        self._sapi_confirmed_gate[target_phase] = obs_key
                        self._last_observed_gate[target_phase] = obs_key
                    else:
                        # Do NOT let SayIntentions' un-synced initial default `assigned_gate` in `flight.json`
                        # (e.g. random remote/cargo-adjacent stand `Gate A51` at EHAM) overwrite GateFinder's
                        # airline/GSX gate (`B35`) before our outbound `sapi/assignGate` push has been confirmed!
                        cur_has_valid_gate = bool(
                            cur_dec
                            and cur_dec.gate_id
                            and cur_dec.gate_id not in ("N/A", "No Gate Found", "No Suitable Stand")
                        )
                        cur_want_key = f"{target_icao}:{clean_gate_token(cur_dec.gate_id)}" if cur_has_valid_gate else ""
                        awaiting_sapi_sync = bool(
                            target_phase == "arrival"
                            and cur_has_valid_gate
                            and self._sapi_confirmed_gate.get("arrival") != cur_want_key
                            and (
                                self._sapi_push_attempts.get("arrival", 0) < 2
                                or (cur_apt != target_icao and self.hub.infer_active_phase() == "departure")
                            )
                        )
                        if awaiting_sapi_sync:
                            if (now_poll - self._last_sapi_retry_ts) >= 3.0:
                                self._last_sapi_retry_ts = now_poll
                                self.hub._sync_gate_to_sayintentions_on_change(cur_dec, previous_gate=None, force_sapi=True)
                        elif not (getattr(self, "_in_resync", False) and cur_dec and cur_dec.source == GateSource.USER_MANUAL):
                            # Only react if `assigned_gate` inside `flight.json` actually changed to a NEW value
                            # (prevents infinite ping-pong when SAPI / `getCommsHistory` / `taxi_path` confirmed
                            # a different gate while `flight.json` kept an older stale `assigned_gate` string).
                            if (
                                self._last_json_assigned_gate.get(target_phase) != obs_key
                                and self._last_observed_gate.get(target_phase) != obs_key
                            ):
                                # Safety lock: if the aircraft is already parked & stationary at the active arrival
                                # stand (<55m) and `flight.json` carries a distant stand (>100m away), never hijack
                                # GSX mid-deboarding!
                                parked_hijack = False
                                if target_phase == "arrival" and cur_has_valid_gate:
                                    sc_live = getattr(self.hub.backend, "simconnect_manager", None)
                                    if (
                                        sc_live
                                        and sc_live.connected
                                        and sc_live.user_on_ground is True
                                        and sc_live.user_lat is not None
                                        and sc_live.user_lon is not None
                                        and float(sc_live.user_gs or 0.0) < 3.0
                                        and cur_dec.lat is not None
                                        and cur_dec.lon is not None
                                    ):
                                        from network import haversine
                                        d_cur_m = haversine(
                                            sc_live.user_lat, sc_live.user_lon,
                                            float(cur_dec.lat), float(cur_dec.lon)
                                        )
                                        if d_cur_m <= 55.0:
                                            d_new_m: Optional[float] = None
                                            if gate_lat is not None and gate_lon is not None:
                                                d_new_m = haversine(sc_live.user_lat, sc_live.user_lon, gate_lat, gate_lon)
                                            else:
                                                _, ag_c, _ = self.hub.backend.resolve_stand_in_airport_db(target_icao, assigned_gate)
                                                if ag_c and ag_c[0] is not None and ag_c[1] is not None:
                                                    d_new_m = haversine(
                                                        sc_live.user_lat, sc_live.user_lon,
                                                        float(ag_c[0]), float(ag_c[1])
                                                    )
                                            if d_new_m is None or d_new_m > 100.0:
                                                parked_hijack = True

                                self._last_json_assigned_gate[target_phase] = obs_key
                                if not parked_hijack:
                                    self._last_observed_gate[target_phase] = obs_key
                                    self._sapi_confirmed_gate[target_phase] = obs_key
                                    self.hub.on_external_atc_gate_detected(
                                        phase=target_phase,
                                        icao=target_icao,
                                        raw_gate=assigned_gate,
                                        source=GateSource.SAY_INTENTIONS,
                                        lat=gate_lat,
                                        lon=gate_lon,
                                        force_override=True
                                    )

        except Exception as exc:
            print(f"[SayIntentionsWatcher] Poll warning: {exc}")


class InteroperabilityHub:
    """
    Central Event-Driven Interoperability Hub for GateFinder V2.0:
      - Scenario 1: Standalone GateFinder matching
      - Scenario 2: Silent GSX Pro Gate Auto-Injection (with menu-hash wait states & Follow-Me setting)
      - Scenario 3: BeyondATC & SayIntentions AI ATC Gate Interception + Conflict Arbitrator
      - Scenario 4: Live VATSIM pre-filtering + 150-200 NM Pre-TOD Refresh & UI Alert
      - Global Event Bus: ON_GATE_CHANGED -> SayIntentions SAPI & GSX Auto-Injector
    """
    def __init__(self, backend, config):
        self.backend = backend
        self.config = config
        self.lock = threading.RLock()

        self.state: Dict[str, HubState] = {
            "departure": HubState.IDLE,
            "arrival": HubState.IDLE
        }
        self.active_decision: Dict[str, Optional[GateDecision]] = {
            "departure": None,
            "arrival": None
        }

        self.pending_conflict: Optional[Dict[str, Any]] = None
        self.midflight_alert: Optional[Dict[str, Any]] = None
        self.gsx_injection_task: Optional[Dict[str, Any]] = None
        self.last_sapi_sync_status: Optional[Dict[str, Any]] = None
        self.last_gate_toast: Optional[Dict[str, Any]] = None
        self._toast_seq: int = 0

        self._pre_tod_vatsim_checked: bool = False
        self._approach_vatsim_checked: bool = False
        self._vatsim_refresh_in_progress: bool = False
        self._batc_gsx_dep: bool = False
        self._batc_gsx_arr: bool = False
        self.batc_gsx_flow_started_event = threading.Event()
        self.batc_gsx_flow_done_event = threading.Event()
        self.batc_gsx_flow_done_event.set()
        self._user_overridden_rwy: Dict[str, Optional[str]] = {"departure": None, "arrival": None}
        self._sapi_lock = threading.Lock()
        self._last_sapi_call_ts: float = 0.0
        self._gsx_watch_menu_mtime: float = 0.0
        self._couatl_err_offset: Optional[int] = None
        self._couatl_transition_offset: Optional[int] = None
        self._last_gsx_warp_ts: float = 0.0
        self._last_native_warp_ts: float = 0.0
        self._last_user_manual_gate_ts: float = 0.0
        self._last_ground_gps: Optional[Tuple[float, float]] = None
        self._was_airborne_for_arrival: bool = False
        self._has_landed_at_arrival: bool = False

        # Watchers & GSX Arrival Automator
        self.batc_watcher = BeyondATCWatcher(self)
        self.si_watcher = SayIntentionsWatcher(self)
        self.gsx_automator = GSXArrivalAutomator(self)

        # Global ON_GATE_CHANGED Event Subscribers
        self._on_gate_changed_listeners: List[Callable[[GateDecision, Optional[str]], None]] = [
            self._sync_gate_to_sayintentions_on_change,
            self._queue_gsx_injection_on_change,
        ]

        # Start background watcher daemon thread (polls BATC at 5 Hz / 0.20s for short-taxi reactivity)
        self._stop_event = threading.Event()
        self._watcher_thread = threading.Thread(target=self._watcher_loop, daemon=True)
        self._watcher_thread.start()

    def _watcher_loop(self):
        tick = 0
        while not self._stop_event.is_set():
            try:
                if self.backend.current_flight_data:
                    self.batc_watcher.poll()
                    if tick % 2 == 0:
                        self._poll_gsx_live_gate_changes()
                        self.si_watcher.poll()
                    if tick % 5 == 0:
                        sc = getattr(self.backend, "simconnect_manager", None)
                        if sc:
                            d_arr = self._get_distance_to_arrival_m()
                            self.check_arrival_gsx_auto_trigger(
                                d_arr_m=d_arr,
                                on_ground=sc.user_on_ground,
                                gs_kt=sc.user_gs,
                                in_menu=bool(getattr(sc, "in_menu", False)),
                                sc_connected=bool(sc.connected),
                            )
                    tick += 1
            except Exception as e:
                print(f"[InteroperabilityHub] Watcher loop error: {e}")
            time.sleep(0.20)

    # ------------------------------------------------------------------
    # HELPER METHODS & PHASE RESOLUTION
    # ------------------------------------------------------------------
    def set_batc_gsx_flags(self, dep_handling: bool, arr_handling: bool):
        with self.lock:
            self._batc_gsx_dep = dep_handling
            self._batc_gsx_arr = arr_handling
            if self.active_decision.get("departure") and self.active_decision["departure"].source == GateSource.BEYOND_ATC:
                self.active_decision["departure"].batc_handles_gsx = dep_handling
            if self.active_decision.get("arrival") and self.active_decision["arrival"].source == GateSource.BEYOND_ATC:
                self.active_decision["arrival"].batc_handles_gsx = arr_handling

    def get_phase_icao(self, phase: str) -> str:
        fd = self.backend.current_flight_data
        if not fd or phase not in fd or not fd[phase]:
            return ""
        return str(fd[phase].get("icao") or "").strip().upper()

    def infer_active_phase(self) -> str:
        fd = self.backend.current_flight_data
        if not fd:
            return "departure"
        sc = getattr(self.backend, "simconnect_manager", None)
        if sc and sc.connected and sc.user_lat is not None and sc.user_lon is not None:
            arr = fd.get("arrival") or {}
            if arr.get("lat") is not None and arr.get("lon") is not None:
                from network import haversine
                if haversine(sc.user_lat, sc.user_lon, arr["lat"], arr["lon"]) < 15000.0:
                    return "arrival"
        return "departure"

    # ------------------------------------------------------------------
    # GLOBAL EVENT BUS: ON_GATE_CHANGED
    # ------------------------------------------------------------------
    def subscribe_on_gate_changed(self, callback: Callable[[GateDecision, Optional[str]], None]):
        if callback not in self._on_gate_changed_listeners:
            self._on_gate_changed_listeners.append(callback)

    def _emit_on_gate_changed(self, decision: GateDecision, previous_gate: Optional[str]):
        for listener in list(self._on_gate_changed_listeners):
            try:
                listener(decision, previous_gate)
            except Exception as exc:
                print(f"[InteroperabilityHub] ON_GATE_CHANGED listener exception: {exc}")

    def _emit_gate_toast(
        self,
        phase: str,
        icao: str,
        gate_id: str,
        source: GateSource,
        event_type: str = "GATE_CHANGED",
        custom_msg: Optional[str] = None
    ):
        """
        Generates a compact, concise single-line Map Toast event confirming that the gate
        selection/change (User, BeyondATC, SayIntentions, or GSX) is active in GSX Pro.
        """
        if not icao or not gate_id or gate_id in ("N/A", "No Gate Found", "No Suitable Stand"):
            return
        icao_u = str(icao).strip().upper()
        gate_disp = re.sub(r'^(?:STAND|GATE|PARKING|RAMP|DOCK)[\s_\-]*', '', str(gate_id).strip(), flags=re.IGNORECASE).strip() or str(gate_id).strip()
        phase_lbl = "ARRIVAL" if phase == "arrival" else "DEPARTURE"

        gsx_installed = self.gsx_automator.is_gsx_installed()
        gsx_state = getattr(self.gsx_automator, "state", "IDLE")

        src_prefix = ""
        if source == GateSource.BEYOND_ATC:
            src_prefix = "BeyondATC  •  "
        elif source == GateSource.SAY_INTENTIONS:
            src_prefix = "SayIntentions  •  "
        elif source == GateSource.VATSIM_REASSIGNED:
            src_prefix = "Traffic Sync  •  "

        if event_type == "SIMCONNECT_WARP":
            gsx_tag = "Aircraft Repositioned"
        elif event_type == "STAND_SELECTED":
            gsx_tag = "Gate Active"
        elif event_type == "GSX_WARP" and gsx_installed:
            gsx_tag = "GSX Pro Reposition"
        elif not gsx_installed:
            gsx_tag = "Gate Active"
        elif event_type == "GSX_SYNCED" or source == GateSource.GSX_LIVE or (
            gsx_state == "SYNCED" and gate_tokens_match(getattr(self.gsx_automator, "synced_gate", ""), gate_id)
        ):
            gsx_tag = "GSX Pro Synced"
        elif event_type == "GSX_MANUAL_START" or gsx_state == "INJECTING":
            gsx_tag = "GSX Pro Active"
        else:
            gsx_tag = "GSX Pro Armed"

        text_line = custom_msg if custom_msg else f"{src_prefix}Stand {gate_disp}  •  {gsx_tag}"

        with self.lock:
            self._toast_seq += 1
            self.last_gate_toast = {
                "id": int(time.time() * 1000) * 100 + (self._toast_seq % 100),
                "timestamp": time.time(),
                "phase": phase,
                "phase_label": phase_lbl,
                "icao": icao_u,
                "gate": gate_disp,
                "text": text_line,
                "title": f"Stand {gate_disp}",
                "message": text_line,
            }

    # ------------------------------------------------------------------
    # FLIGHT REGISTRATION (SCENARIO 1 & 4 INITIALIZATION)
    # ------------------------------------------------------------------
    def on_flight_loaded(self, flight_data: Dict[str, Any]):
        """
        Called by GateFinderBackend.get_flight_data() right after departure and arrival
        gates have been computed (with VATSIM occupied gates filtered out).
        """
        with self.lock:
            self._pre_tod_vatsim_checked = False
            self._approach_vatsim_checked = False
            self._vatsim_refresh_in_progress = False
            self._has_landed_at_arrival = False
            self._user_overridden_rwy = {"departure": None, "arrival": None}
            self.pending_conflict = None
            self.midflight_alert = None

            vatsim_checked = bool(self.config.settings.get("check_online_traffic", True))
            default_source = GateSource.VATSIM_CLEAN if vatsim_checked else GateSource.STANDALONE_GF

            initial_decisions: Dict[str, GateDecision] = {}
            for phase in ("departure", "arrival"):
                apt = flight_data.get(phase)
                if apt and apt.get("icao") and apt.get("gate") and apt.get("gate") != "N/A":
                    batc_handles = self._batc_gsx_arr if phase == "arrival" else self._batc_gsx_dep
                    user_new = bool(apt.get("user_requested_new_stand"))
                    init_source = GateSource.USER_MANUAL if user_new else default_source
                    dec = GateDecision(
                        phase=phase,
                        icao=apt["icao"],
                        gate_id=apt["gate"],
                        source=init_source,
                        lat=apt.get("lat"),
                        lon=apt.get("lon"),
                        gsx_synced=False,
                        batc_handles_gsx=batc_handles
                    )
                    self.active_decision[phase] = dec
                    initial_decisions[phase] = dec
                    self.state[phase] = HubState.GATE_LOCKED if user_new else HubState.GATE_COMPUTED
                    if user_new:
                        apt["gate_source"] = GateSource.USER_MANUAL.value
                    elif apt.get("turnaround_locked"):
                        if apt.get("turnaround_reason") == "msfs_live":
                            apt["gate_source"] = "GateFinder"
                        else:
                            apt["gate_source"] = "GateFinder (Turnaround Stand)"
                    elif apt.get("fallback_tier"):
                        apt["gate_source"] = f"GateFinder ({apt['fallback_tier']})"
                    else:
                        apt["gate_source"] = dec.source.value
                    apt["gate_source_key"] = dec.source.name
                    apt["gsx_synced"] = False
                else:
                    self.active_decision[phase] = None
                    self.state[phase] = HubState.IDLE

            # Immediately sync with BeyondATC or SayIntentions if already active for this flight
            # BEFORE emitting initial ON_GATE_CHANGED so we never fire two conflicting GSX runs 5ms apart.
            try:
                self.batc_watcher.poll()
                self.batc_watcher.resync_current_flight()
                self.si_watcher.resync_current_flight()
            except Exception as exc:
                print(f"[InteroperabilityHub] Initial ATC resync warning: {exc}")

            for phase, init_dec in initial_decisions.items():
                cur_dec = self.active_decision.get(phase)
                # If resync_current_flight did not replace `init_dec` via `_apply_gate_decision`,
                # emit ON_GATE_CHANGED now for the active decision.
                if cur_dec is init_dec:
                    self._emit_on_gate_changed(cur_dec, previous_gate=None)
                    if cur_dec.source == GateSource.USER_MANUAL:
                        self._emit_gate_toast(
                            phase=phase,
                            icao=cur_dec.icao,
                            gate_id=cur_dec.gate_id,
                            source=cur_dec.source,
                            event_type="GATE_CHANGED"
                        )

    # ------------------------------------------------------------------
    # EDGE CASE 2: SAYINTENTIONS SAPI HOOKED TO GLOBAL ON_GATE_CHANGED
    # ------------------------------------------------------------------
    def _sync_gate_to_sayintentions_on_change(
        self,
        decision: GateDecision,
        previous_gate: Optional[str],
        force_sapi: bool = False
    ):
        """
        Whenever a gate changes in GateFinder (initial load, manual gate change,
        Pre-TOD VATSIM reassignment, or conflict resolution keeping GateFinder's gate),
        push the gate to SayIntentions via SAPI (`assignGate`) if an API key is available.
        Also tags pre-assigned stands with the SayIntentions.AI badge when SayIntentions is active.
        """
        if decision.source == GateSource.SAY_INTENTIONS and not force_sapi:
            # Avoid echoing back a gate that came from SayIntentions itself
            return

        orig_source = decision.source
        if orig_source in (GateSource.USER_MANUAL, GateSource.GSX_LIVE):
            self.si_watcher._mark_current_json_gate_seen(decision.phase, decision.icao)

        if (
            self.si_watcher.is_active
            and not self.batc_watcher.is_active
            and decision.source in (
                GateSource.STANDALONE_GF,
                GateSource.VATSIM_CLEAN,
                GateSource.USER_MANUAL,
                GateSource.GSX_LIVE
            )
        ):
            decision.source = GateSource.SAY_INTENTIONS
            fd = self.backend.current_flight_data
            if fd and isinstance(fd.get(decision.phase), dict):
                fd[decision.phase]["gate_source"] = GateSource.SAY_INTENTIONS.value
                fd[decision.phase]["gate_source_key"] = GateSource.SAY_INTENTIONS.name

        # SayIntentions only stores a single `assigned_gate` for the destination/arrival airport;
        # never push departure stands to `sapi/assignGate` (which would overwrite the arrival gate).
        if decision.phase != "arrival":
            return

        if not self.si_watcher.is_process_running():
            return

        api_key = self.si_watcher.get_api_key()
        if not api_key or not decision.icao or not decision.gate_id:
            return

        # Clean gate identifier for SayIntentions SAPI (e.g. "D 92" -> "D92" or "42")
        gate_param = re.sub(r'^(GATE|STAND|PARKING|RAMP)\s*', '', str(decision.gate_id), flags=re.IGNORECASE).strip()
        want_key = f"{decision.icao.strip().upper()}:{clean_gate_token(gate_param)}"
        if self.si_watcher._sapi_confirmed_gate.get("arrival") != want_key:
            self.si_watcher._sapi_confirmed_gate["arrival"] = ""
        self.si_watcher.record_outbound_sapi_gate(decision.phase, decision.icao, gate_param)

        def _sapi_push():
            with self._sapi_lock:
                elapsed = time.time() - self._last_sapi_call_ts
                if elapsed < 0.35:
                    time.sleep(0.35 - elapsed)
                try:
                    query = urllib.parse.urlencode({
                        "api_key": api_key,
                        "airport": decision.icao,
                        "gate": gate_param
                    })
                    url = f"https://apipri.sayintentions.ai/sapi/assignGate?{query}"
                    req = urllib.request.Request(url, headers={"User-Agent": "GateFinder/2.0"})
                    with urllib.request.urlopen(req, timeout=5.0) as resp:
                        body = resp.read().decode("utf-8", errors="ignore")
                    self._last_sapi_call_ts = time.time()
                    sapi_ok = True
                    sapi_err = ""
                    try:
                        resp_json = json.loads(body)
                        if isinstance(resp_json, dict):
                            if resp_json.get("error"):
                                sapi_ok = False
                                sapi_err = str(resp_json.get("error"))
                                if "no active flight" not in sapi_err.lower():
                                    self.si_watcher._sapi_push_attempts["arrival"] = (
                                        self.si_watcher._sapi_push_attempts.get("arrival", 0) + 1
                                    )
                            else:
                                self.si_watcher._mark_current_json_gate_seen("arrival", decision.icao)
                                self.si_watcher._sapi_confirmed_gate["arrival"] = want_key
                                self.si_watcher._last_observed_gate["arrival"] = want_key
                                self.si_watcher._sapi_push_attempts["arrival"] = 0
                                if resp_json.get("assigned_gate_name"):
                                    assigned_nm = str(resp_json["assigned_gate_name"])
                                    self.si_watcher.record_outbound_sapi_gate(
                                        decision.phase, decision.icao, assigned_nm
                                    )
                                    conf_k = f"{decision.icao.strip().upper()}:{clean_gate_token(assigned_nm)}"
                                    self.si_watcher._last_observed_gate["arrival"] = conf_k
                    except Exception:
                        pass
                    with self.lock:
                        self.last_sapi_sync_status = {
                            "timestamp": int(time.time()),
                            "phase": decision.phase,
                            "icao": decision.icao,
                            "gate": decision.gate_id,
                            "ok": sapi_ok,
                            "error": sapi_err,
                            "response": body[:120]
                        }
                except Exception as exc:
                    self._last_sapi_call_ts = time.time()
                    with self.lock:
                        self.last_sapi_sync_status = {
                            "timestamp": int(time.time()),
                            "phase": decision.phase,
                            "icao": decision.icao,
                            "gate": decision.gate_id,
                            "ok": False,
                            "error": str(exc)
                        }

        threading.Thread(target=_sapi_push, daemon=True).start()

    # ------------------------------------------------------------------
    # SCENARIO 2: QUEUE GSX AUTO-INJECTION ON GATE CHANGE & LIVE GSX SYNC
    # ------------------------------------------------------------------
    def _is_aircraft_on_ground_at_phase(self, phase: str) -> bool:
        sc = getattr(self.backend, "simconnect_manager", None)
        if not sc or not sc.connected or getattr(sc, "in_menu", False):
            return False
        if sc.user_on_ground is not True or sc.user_lat is None or sc.user_lon is None:
            return False
        if float(sc.user_gs or 0.0) >= 65.0:
            return False
        fd = self.backend.current_flight_data or {}
        apt = fd.get(phase) or {}
        chart = apt.get("chart_data") or {}
        a_lat = apt.get("lat") if apt.get("lat") is not None else chart.get("center_lat")
        a_lon = apt.get("lon") if apt.get("lon") is not None else chart.get("center_lon")
        if a_lat is None or a_lon is None:
            return False
        from network import haversine
        dist_m = haversine(sc.user_lat, sc.user_lon, float(a_lat), float(a_lon))
        return dist_m < 12000.0

    def _is_aircraft_on_ground_at_arrival(self) -> bool:
        return self._is_aircraft_on_ground_at_phase("arrival")

    def _get_current_ground_phase(self) -> Optional[str]:
        sc = getattr(self.backend, "simconnect_manager", None)
        if not sc or not sc.connected or getattr(sc, "in_menu", False):
            return None
        if sc.user_on_ground is not True or sc.user_lat is None or sc.user_lon is None:
            return None
        fd = self.backend.current_flight_data or {}
        dep = fd.get("departure") or {}
        arr = fd.get("arrival") or {}
        dep_c = dep.get("chart_data") or {}
        arr_c = arr.get("chart_data") or {}
        dep_lat = dep.get("lat") if dep.get("lat") is not None else dep_c.get("center_lat")
        dep_lon = dep.get("lon") if dep.get("lon") is not None else dep_c.get("center_lon")
        arr_lat = arr.get("lat") if arr.get("lat") is not None else arr_c.get("center_lat")
        arr_lon = arr.get("lon") if arr.get("lon") is not None else arr_c.get("center_lon")
        from network import haversine
        d_dep = (
            haversine(sc.user_lat, sc.user_lon, float(dep_lat), float(dep_lon))
            if (dep_lat is not None and dep_lon is not None)
            else None
        )
        d_arr = (
            haversine(sc.user_lat, sc.user_lon, float(arr_lat), float(arr_lon))
            if (arr_lat is not None and arr_lon is not None)
            else None
        )
        if d_arr is not None and d_arr < 12000.0 and (d_dep is None or d_arr < d_dep):
            return "arrival"
        if d_dep is not None and d_dep < 12000.0:
            return "departure"
        return None

    def _poll_gsx_live_gate_changes(self):
        """
        Watches GSX Pro (`FSDT_GSX_Panel/menu`, `%APPDATA%\\virtuali\\Couatl.err`, and live ground
        reposition/warp events) so that whenever the user changes stand or repositions the aircraft
        via GSX Pro, GateFinder automatically updates its stand and taxi route to match.
        """
        panel_dir = self.gsx_automator._find_gsx_panel_dir()
        if not panel_dir:
            return
        couatl_err = self.gsx_automator.couatl_err_path

        # 0. Always watch `Couatl.err` for `[GSX] onEnteredAirport <ICAO>` transitions (even while
        #    automator is running or within 6.0s of finishing!): if an arrival sync executed while
        #    Couatl was still inside a neighboring airport (e.g. Almaza `HEAZ` right next to Cairo
        #    `HECA` RWY 05C) and Couatl subsequently enters `HECA` (wiping GSX's selected gate),
        #    immediately re-sync `HECA`'s arrival stand!
        if couatl_err and os.path.isfile(couatl_err):
            try:
                sz_tr = os.path.getsize(couatl_err)
                if self._couatl_transition_offset is None:
                    self._couatl_transition_offset = sz_tr
                else:
                    if sz_tr < self._couatl_transition_offset:
                        self._couatl_transition_offset = 0
                    if sz_tr > self._couatl_transition_offset:
                        with open(couatl_err, "r", encoding="utf-8", errors="ignore") as f_tr:
                            f_tr.seek(self._couatl_transition_offset)
                            tr_chunk = f_tr.read(sz_tr - self._couatl_transition_offset)
                        self._couatl_transition_offset = sz_tr
                        entered_arr_icao = ""
                        arr_icao_want = self.get_phase_icao("arrival")
                        for ln_tr in tr_chunk.splitlines():
                            m_en = self.gsx_automator._re_couatl_enter.search(ln_tr)
                            if m_en and arr_icao_want and m_en.group(1).strip().upper() == arr_icao_want:
                                entered_arr_icao = arr_icao_want
                        if entered_arr_icao and bool(self.config.settings.get("auto_inject_gsx", True)):
                            should_resync = False
                            resync_gate = ""
                            resync_term = ""
                            resync_batc = False
                            with self.lock:
                                arr_dec = self.active_decision.get("arrival")
                                prev_c_icao = (self.gsx_automator.synced_couatl_icao or "").strip().upper()
                                gsx_st = self.gsx_automator.state
                                gsx_s_icao = (self.gsx_automator.synced_icao or "").strip().upper()
                                on_arr_gnd = (
                                    self._has_landed_at_arrival
                                    or self._is_aircraft_on_ground_at_arrival()
                                    or self._get_current_ground_phase() == "arrival"
                                )
                                if (
                                    on_arr_gnd
                                    and arr_dec
                                    and arr_dec.gate_id
                                    and arr_dec.gate_id not in ("N/A", "No Gate Found", "No Suitable Stand")
                                    and gsx_s_icao == entered_arr_icao
                                    and gsx_st in ("SYNCED", "INJECTING", "FAILED")
                                    and prev_c_icao != entered_arr_icao
                                ):
                                    should_resync = True
                                    resync_gate = arr_dec.gate_id
                                    arr_dec.gsx_synced = False
                                    fd_cur = self.backend.current_flight_data or {}
                                    arr_apt_cur = fd_cur.get("arrival") or {}
                                    arr_apt_cur["gsx_synced"] = False
                                    resync_term = str(arr_apt_cur.get("terminal") or "")
                                    resync_batc = bool(
                                        arr_dec.source == GateSource.BEYOND_ATC
                                        and (arr_dec.batc_handles_gsx or self._batc_gsx_arr)
                                    )
                                    self.state["arrival"] = HubState.GSX_INJECTING
                                    if isinstance(self.gsx_injection_task, dict) and self.gsx_injection_task.get("phase") == "arrival":
                                        self.gsx_injection_task["status"] = "INJECTING"
                            if should_resync and resync_gate:
                                self.gsx_automator._log(
                                    f"Couatl just entered arrival airport {entered_arr_icao} "
                                    f"(previous GSX sync ran under '{prev_c_icao or 'NONE'}'); "
                                    f"re-syncing Stand '{resync_gate}' for {entered_arr_icao}!"
                                )
                                self.gsx_automator.start_arrival_sync(
                                    icao=entered_arr_icao,
                                    target_gate=resync_gate,
                                    terminal_hint=resync_term,
                                    manual=False,
                                    initial_delay_sec=1.0,
                                    wait_for_batc_gsx=resync_batc
                                )
                                return
            except Exception:
                pass

        # While GateFinder's own GSX automator is running (or within 6.0s of finishing, or 8.0s of native SimConnect warp),
        # keep file cursors and GPS baseline synced so we never mistake our own automation/warp for an external change.
        if (
            self.gsx_automator._running
            or (time.time() - getattr(self.gsx_automator, "_last_finish_ts", 0.0)) < 6.0
            or (time.time() - getattr(self, "_last_native_warp_ts", 0.0)) < 8.0
        ):
            if panel_dir:
                mf = os.path.join(panel_dir, "menu")
                if os.path.exists(mf):
                    try:
                        self._gsx_watch_menu_mtime = os.path.getmtime(mf)
                    except Exception:
                        pass
            if os.path.isfile(couatl_err):
                try:
                    self._couatl_err_offset = os.path.getsize(couatl_err)
                except Exception:
                    pass
            self._last_gsx_warp_ts = 0.0
            sc_cur = getattr(self.backend, "simconnect_manager", None)
            if sc_cur and sc_cur.connected and sc_cur.user_lat is not None and sc_cur.user_lon is not None:
                self._last_ground_gps = (sc_cur.user_lat, sc_cur.user_lon)
            return

        ground_phase = self._get_current_ground_phase()
        if not ground_phase:
            return
        icao = self.get_phase_icao(ground_phase)
        if not icao:
            return

        detected_gate_raw: Optional[str] = None

        # 1. Watch FSDT_GSX_Panel/menu for user-selected facility ('Change Facility [...]' or 'Activate Services at ...')
        if panel_dir:
            mf = os.path.join(panel_dir, "menu")
            if os.path.exists(mf):
                try:
                    mtime = os.path.getmtime(mf)
                    if self._gsx_watch_menu_mtime == 0.0:
                        self._gsx_watch_menu_mtime = mtime
                    elif mtime > self._gsx_watch_menu_mtime:
                        self._gsx_watch_menu_mtime = mtime
                        st = self.gsx_automator._read_menu_state(panel_dir)
                        if st["is_open"]:
                            for opt in st["options"]:
                                if not opt:
                                    continue
                                if "change facility" in opt.lower():
                                    fac_g = self.gsx_automator._extract_change_facility_gate(opt)
                                    if fac_g:
                                        detected_gate_raw = fac_g
                                        break
                                m_act = re.search(r'activate\s+services\s+at\s+(.+)$', opt, re.IGNORECASE)
                                if m_act:
                                    detected_gate_raw = m_act.group(1).strip()
                                    break
                except Exception:
                    pass

        # 2. Watch %APPDATA%\virtuali\Couatl.err for 'Requested assistance services at ...' and warp events
        if os.path.isfile(couatl_err):
            try:
                sz = os.path.getsize(couatl_err)
                if self._couatl_err_offset is None:
                    self._couatl_err_offset = sz
                else:
                    if sz < self._couatl_err_offset:
                        self._couatl_err_offset = 0
                    if sz > self._couatl_err_offset:
                        with open(couatl_err, "r", encoding="utf-8", errors="ignore") as f:
                            f.seek(self._couatl_err_offset)
                            chunk = f.read(sz - self._couatl_err_offset)
                        self._couatl_err_offset = sz
                        for ln in chunk.splitlines():
                            m_srv = re.search(r'Requested\s+assistance\s+services\s+at\s+(.+)$', ln, re.IGNORECASE)
                            if m_srv:
                                detected_gate_raw = m_srv.group(1).strip()
                            if "aircraftDisengaged" in ln or "aircraftEngaged" in ln:
                                self._last_gsx_warp_ts = time.time()
            except Exception:
                pass

        # 3. Detect GPS warp/reposition on the ground (> 12m instant jump or recent Couatl aircraftDisengaged/Engaged)
        sc = getattr(self.backend, "simconnect_manager", None)
        if sc and sc.connected and sc.user_on_ground is True and sc.user_lat is not None and sc.user_lon is not None:
            from network import haversine
            if self._last_ground_gps is not None:
                jump_m = haversine(self._last_ground_gps[0], self._last_ground_gps[1], sc.user_lat, sc.user_lon)
                if jump_m > 12.0 and float(sc.user_gs or 0.0) < 5.0:
                    self._last_gsx_warp_ts = time.time()
            self._last_ground_gps = (sc.user_lat, sc.user_lon)

            if (
                not detected_gate_raw
                and self._last_gsx_warp_ts > 0.0
                and (time.time() - self._last_gsx_warp_ts) < 10.0
                and float(sc.user_gs or 0.0) < 2.5
            ):
                fd = self.backend.current_flight_data or {}
                apt = fd.get(ground_phase) or {}
                live_info = self.backend.detect_live_msfs_parked_stand(
                    icao,
                    default_lat=apt.get("lat"),
                    default_lon=apt.get("lon"),
                    extra_chart_data=apt.get("chart_data")
                )
                live_g = live_info.get("gate") if isinstance(live_info, dict) else live_info
                if live_g:
                    detected_gate_raw = str(live_g).strip()
                    self._last_gsx_warp_ts = 0.0

        if not detected_gate_raw:
            return

        with self.lock:
            fd = self.backend.current_flight_data or {}
            apt = fd.get(ground_phase) or {}
            cur_gate = str(apt.get("gate") or "").strip()
            canon_g, coords, meta = self.backend.resolve_stand_in_airport_db(icao, detected_gate_raw)
            if not canon_g:
                return

            if gate_tokens_match(canon_g, cur_gate):
                return

            # If the user manually selected an OSM sub-stand (e.g. 'P2A' or 'P2B') recently and GSX reports
            # the shared BGL base stand ('Gate P 2P' -> 'P2'), preserve the user's sub-stand selection.
            cur_t = parse_gsx_gate_tokens(cur_gate)
            det_t = parse_gsx_gate_tokens(detected_gate_raw)
            if (
                (time.time() - self._last_user_manual_gate_ts) < 25.0
                and cur_t.get("number")
                and (cur_t.get("prefix") or "").upper() == (det_t.get("prefix") or "").upper()
                and (cur_t.get("number") or "").upper() == (det_t.get("number") or "").upper()
            ):
                return

            self.gsx_automator._log(
                f"Detected live GSX stand change at {icao} ({ground_phase}): '{detected_gate_raw}' -> Stand '{canon_g}'"
            )
            with self.gsx_automator._lock:
                self.gsx_automator.state = "SYNCED"
                self.gsx_automator.synced_icao = icao
                self.gsx_automator.synced_gate = canon_g
                self.gsx_automator.status_label = f"GSX PRO: STAND {canon_g} SYNCED ✓"
                self.gsx_automator.status_color = "#10B981"

            dec = self._apply_gate_decision(
                phase=ground_phase,
                icao=icao,
                gate_id=canon_g,
                source=GateSource.GSX_LIVE,
                coords=coords,
                gate_meta=meta,
                batc_handles_gsx=False
            )
            dec.gsx_synced = True
            if self.backend.current_flight_data and self.backend.current_flight_data.get(ground_phase):
                self.backend.current_flight_data[ground_phase]["gsx_synced"] = True

    def _is_waiting_for_batc_arrival_gate(self, dec: Optional[GateDecision]) -> bool:
        """
        Returns True if BeyondATC is actively managing the current flight and
        prioritize_ai_atc is enabled, but BeyondATC has not yet issued the arrival gate
        (which BeyondATC assigns upon vacating the landing runway).
        """
        if not dec or dec.phase != "arrival":
            return False
        if dec.source in (GateSource.BEYOND_ATC, GateSource.SAY_INTENTIONS, GateSource.USER_MANUAL):
            return False
        if not bool(self.config.settings.get("prioritize_ai_atc", True)):
            return False
        if self.batc_watcher.is_active and self.batc_watcher._is_matching_active_flight():
            if not self.batc_watcher.batc_arr_gate:
                return True
        return False

    def _queue_gsx_injection_on_change(self, decision: GateDecision, previous_gate: Optional[str]):
        # Never echo back a gate change that originated from GSX itself
        if decision.source == GateSource.GSX_LIVE:
            return

        if not self.gsx_automator.is_gsx_installed():
            self.gsx_automator.set_not_installed()
            return

        if not self.config.settings.get("auto_inject_gsx", True):
            self.gsx_automator.set_disabled()
            return

        # On Departure: do not auto-open the GSX window on passive stand selection ('Select Stand Only');
        # the user triggers GSX reposition explicitly via 'Reposition Aircraft to ...' or the GSX Pro button.
        if decision.phase == "departure":
            return

        if decision.phase != "arrival":
            return

        # Do not abort an in-progress or already-completed GSX sync for the exact same (icao, gate)
        # when triggered automatically (e.g. when BeyondATC logs the pilot's readback 8s after the controller instruction).
        # However, if the user explicitly selected a gate manually (USER_MANUAL), ALWAYS trigger GSX!
        if decision.source != GateSource.USER_MANUAL and self.gsx_automator.is_running_or_synced_for(decision.icao, decision.gate_id):
            return

        tokens = parse_gsx_gate_tokens(decision.gate_id)
        if not tokens["number"]:
            return

        fd = self.backend.current_flight_data or {}
        arr_apt = fd.get("arrival") or {}
        term_hint = str(arr_apt.get("terminal") or "")

        with self.lock:
            self.gsx_injection_task = {
                "task_id": int(time.time() * 1000),
                "phase": "arrival",
                "icao": decision.icao,
                "target_gate": decision.gate_id,
                "terminal_hint": term_hint,
                "prefix": tokens["prefix"],
                "number": tokens["number"],
                "suffix": tokens["suffix"],
                "search_query": tokens["search_query"],
                "request_follow_me": False,
                "status": "ARMED"
            }

        if self._is_aircraft_on_ground_at_arrival() and (
            self._was_airborne_for_arrival
            or self._has_landed_at_arrival
            or self._get_current_ground_phase() == "arrival"
        ):
            couatl_apt = self.gsx_automator.get_couatl_active_airport()
            want_icao_u = str(decision.icao or "").strip().upper()
            if (
                decision.source != GateSource.USER_MANUAL
                and couatl_apt is not None
                and want_icao_u
                and couatl_apt != want_icao_u
            ):
                self.gsx_automator._log(
                    f"Deferring immediate arrival GSX sync for {want_icao_u} Stand '{decision.gate_id}': "
                    f"Couatl active airport is '{couatl_apt or 'NONE'}' (waiting for [GSX] onEnteredAirport {want_icao_u})."
                )
                self.gsx_automator.set_armed(
                    decision.icao,
                    decision.gate_id,
                    note=f"GSX PRO: ARMED — WAITING FOR {want_icao_u}..."
                )
                return

            with self.lock:
                self._was_airborne_for_arrival = False
                self._has_landed_at_arrival = True
                self.state["arrival"] = HubState.GSX_INJECTING
                if self.gsx_injection_task:
                    self.gsx_injection_task["status"] = "INJECTING"
            wait_batc = bool(decision.source == GateSource.BEYOND_ATC and (decision.batc_handles_gsx or self._batc_gsx_arr))
            bgl_hint, t_coords = self._resolve_gsx_bgl_hint_and_coords("arrival", decision.icao, decision.gate_id)
            self.gsx_automator.start_arrival_sync(
                icao=decision.icao,
                target_gate=decision.gate_id,
                terminal_hint=term_hint,
                manual=(decision.source == GateSource.USER_MANUAL),
                initial_delay_sec=0.0,
                wait_for_batc_gsx=wait_batc,
                bgl_gate_hint=bgl_hint,
                target_coords=t_coords,
            )
        else:
            self.gsx_automator.set_armed(decision.icao, decision.gate_id)

    def _resolve_gsx_bgl_hint_and_coords(
        self,
        phase: str,
        icao: str,
        gate_id: str,
    ) -> Tuple[Optional[str], Optional[Tuple[float, float]]]:
        """
        Resolves the underlying MSFS BGL stand name (`raw_name`, e.g. '21' for LFRB OSM Stand '15')
        and physical stand GPS coordinates so GSX Pro always prepares the exact concrete stand
        where the pilot will park rather than a same-numbered BGL stand elsewhere on the apron.
        """
        bgl_hint: Optional[str] = None
        t_coords: Optional[Tuple[float, float]] = None
        try:
            fd = self.backend.current_flight_data or {}
            apt = fd.get(phase) or {}
            fb_lat = apt.get("lat")
            fb_lon = apt.get("lon")
            if fb_lat is not None and fb_lon is not None:
                t_coords = (float(fb_lat), float(fb_lon))
            if hasattr(self.backend, "resolve_stand_in_airport_db"):
                _, r_coords, g_meta = self.backend.resolve_stand_in_airport_db(
                    icao, gate_id, fallback_lat=fb_lat, fallback_lon=fb_lon
                )
                if r_coords and r_coords[0] is not None and r_coords[1] is not None:
                    t_coords = (float(r_coords[0]), float(r_coords[1]))
                if isinstance(g_meta, dict) and g_meta.get("raw_name"):
                    raw_n = str(g_meta.get("raw_name") or "").strip()
                    if raw_n:
                        bgl_hint = raw_n
        except Exception:
            pass
        return bgl_hint, t_coords

    def _get_distance_to_arrival_m(self) -> Optional[float]:
        sc = getattr(self.backend, "simconnect_manager", None)
        if not sc or not sc.connected or getattr(sc, "in_menu", False):
            return None
        if sc.user_lat is None or sc.user_lon is None:
            return None
        fd = self.backend.current_flight_data or {}
        arr = fd.get("arrival") or {}
        arr_c = arr.get("chart_data") or {}
        a_lat = arr.get("lat") if arr.get("lat") is not None else arr_c.get("center_lat")
        a_lon = arr.get("lon") if arr.get("lon") is not None else arr_c.get("center_lon")
        if a_lat is None or a_lon is None:
            return None
        from network import haversine
        return haversine(sc.user_lat, sc.user_lon, float(a_lat), float(a_lon))

    def check_arrival_gsx_auto_trigger(
        self,
        d_arr_m: Optional[float],
        on_ground: Optional[bool],
        gs_kt: Optional[float],
        in_menu: bool,
        sc_connected: bool
    ):
        """
        Automatically triggers the armed Arrival GSX Gate & Default Handler sequence
        as soon as the aircraft touches down and decelerates (< 55 kt) at the arrival airport.
        Always injects the currently assigned arrival stand (whether default GateFinder, BeyondATC,
        SayIntentions, or manual) so the stand is guaranteed to be prepared in GSX Pro even if
        AI ATC does not issue a post-landing gate (e.g. ignored Go-Around or standalone flight).
        If AI ATC subsequently assigns a different arrival stand on runway vacation, `_queue_gsx_injection_on_change`
        immediately updates GSX Pro to the new stand.
        """
        if not self.gsx_automator.is_gsx_installed():
            self.gsx_automator.set_not_installed()
            return
        if not self.config.settings.get("auto_inject_gsx", True):
            return
        if not sc_connected or in_menu:
            return

        is_truly_airborne = (on_ground is False and gs_kt is not None and float(gs_kt) >= 35.0)
        if is_truly_airborne:
            self._was_airborne_for_arrival = True
            self._has_landed_at_arrival = False

        # While still far from the arrival airport (> 15 km) or genuinely airborne, ensure any IDLE/FAILED state re-arms
        if (d_arr_m is not None and d_arr_m >= 15000.0) or is_truly_airborne:
            with self.lock:
                task = self.gsx_injection_task
                if task and task.get("phase") == "arrival" and task.get("status") in ("IDLE", "FAILED"):
                    task["status"] = "ARMED"
                    task.pop("touchdown_wait_ts", None)
                    task.pop("couatl_apt_wait_ts", None)
                    self.gsx_automator.set_armed(task.get("icao", ""), task.get("target_gate", ""))
            return

        if on_ground is not True:
            return
        if d_arr_m is None or d_arr_m >= 12000.0:
            return
        if not (self._was_airborne_for_arrival or self._has_landed_at_arrival or self._get_current_ground_phase() == "arrival"):
            return
        if gs_kt is not None and float(gs_kt) >= 55.0:
            return

        couatl_apt = self.gsx_automator.get_couatl_active_airport()

        with self.lock:
            task = self.gsx_injection_task
            if not task or task.get("phase") != "arrival" or task.get("status") != "ARMED":
                return
            icao = task.get("icao", "")
            icao_u = str(icao or "").strip().upper()
            target_gate = task.get("target_gate", "")

            # Wait for Couatl to finish exiting any neighboring airport (e.g. Almaza `HEAZ` on short
            # final to Cairo `HECA` RWY 05C) and log `[GSX] onEnteredAirport <icao_u>` before opening GSX!
            if couatl_apt is not None and icao_u and couatl_apt != icao_u:
                now_w = time.time()
                wait_ts = task.get("couatl_apt_wait_ts")
                if wait_ts is None:
                    wait_ts = now_w
                    task["couatl_apt_wait_ts"] = wait_ts
                    self.gsx_automator._log(
                        f"Holding touchdown GSX sync for {icao_u} Stand '{target_gate}': "
                        f"Couatl active airport is '{couatl_apt or 'NONE'}' (waiting for [GSX] onEnteredAirport {icao_u})..."
                    )
                max_wait = 60.0 if couatl_apt else 35.0
                still_in_neighbor = (
                    couatl_apt != ""
                    and (d_arr_m > 3500.0 or (gs_kt is not None and float(gs_kt) >= 25.0))
                )
                if (now_w - wait_ts) < max_wait or (still_in_neighbor and (now_w - wait_ts) < 120.0):
                    self._was_airborne_for_arrival = False
                    self._has_landed_at_arrival = True
                    self.gsx_automator.set_armed(
                        icao_u,
                        target_gate,
                        note=f"GSX PRO: ARMED — WAITING FOR {icao_u}..."
                    )
                    return

            task.pop("couatl_apt_wait_ts", None)
            dec = self.active_decision.get("arrival")
            self._was_airborne_for_arrival = False
            self._has_landed_at_arrival = True
            task["status"] = "INJECTING"
            self.state["arrival"] = HubState.GSX_INJECTING
            term_hint = task.get("terminal_hint", "")
            wait_batc = bool(dec and dec.source == GateSource.BEYOND_ATC and (dec.batc_handles_gsx or self._batc_gsx_arr))

        if icao and target_gate:
            bgl_hint, t_coords = self._resolve_gsx_bgl_hint_and_coords("arrival", icao, target_gate)
            self.gsx_automator.start_arrival_sync(
                icao=icao,
                target_gate=target_gate,
                terminal_hint=term_hint,
                manual=False,
                initial_delay_sec=1.5,
                wait_for_batc_gsx=wait_batc,
                bgl_gate_hint=bgl_hint,
                target_coords=t_coords,
            )

    def trigger_manual_gsx_sync(self, phase: str = "arrival") -> Dict[str, Any]:
        """
        Manually triggers (or re-triggers) GSX Pro Gate + Default Handler + FollowMe=No selection.
        Works on both Departure (when on the ground at departure) and Arrival.
        If the aircraft is still far from the arrival airport (> 20 km), GSX Pro in MSFS has not loaded
        the destination airport yet, so we arm/re-arm it for landing instead of failing on the departure menu.
        """
        if phase not in ("departure", "arrival"):
            phase = "arrival"
        if not self.gsx_automator.is_gsx_installed():
            self.gsx_automator.set_not_installed()
            return {"status": "gsx_not_installed"}
        fd = self.backend.current_flight_data or {}
        apt = fd.get(phase) or {}
        icao = str(apt.get("icao") or "").strip().upper()
        gate_id = str(apt.get("gate") or "").strip()
        term_hint = str(apt.get("terminal") or "")
        if not icao or not gate_id or gate_id in ("N/A", "No Gate Found", "No Suitable Stand"):
            return {"status": "no_gate"}

        if phase == "departure":
            if not self._is_aircraft_on_ground_at_phase("departure"):
                return {"status": "not_at_departure"}
            bgl_hint, t_coords = self._resolve_gsx_bgl_hint_and_coords("departure", icao, gate_id)
            self.gsx_automator.start_arrival_sync(
                icao=icao,
                target_gate=gate_id,
                terminal_hint=term_hint,
                manual=True,
                warp=False,
                bgl_gate_hint=bgl_hint,
                target_coords=t_coords,
            )
            self._emit_gate_toast(
                phase="departure",
                icao=icao,
                gate_id=gate_id,
                source=GateSource.USER_MANUAL,
                event_type="GSX_MANUAL_START"
            )
            return {"status": "started", "icao": icao, "gate": gate_id}

        tokens = parse_gsx_gate_tokens(gate_id)
        dist_m = self._get_distance_to_arrival_m()
        if dist_m is not None and dist_m > 20000.0:
            with self.lock:
                self.gsx_injection_task = {
                    "task_id": int(time.time() * 1000),
                    "phase": "arrival",
                    "icao": icao,
                    "target_gate": gate_id,
                    "terminal_hint": term_hint,
                    "prefix": tokens["prefix"],
                    "number": tokens["number"],
                    "suffix": tokens["suffix"],
                    "search_query": tokens["search_query"],
                    "request_follow_me": False,
                    "status": "ARMED"
                }
            self.gsx_automator.set_armed(
                icao,
                gate_id,
                note=f"GSX PRO: ARMED — WAIT FOR {icao} (<10 NM)"
            )
            self._emit_gate_toast(
                phase="arrival",
                icao=icao,
                gate_id=gate_id,
                source=GateSource.USER_MANUAL,
                event_type="GSX_MANUAL_ARMED"
            )
            return {"status": "armed_waiting_for_arrival", "icao": icao, "gate": gate_id, "dist_km": round(dist_m / 1000.0, 1)}

        with self.lock:
            self.state["arrival"] = HubState.GSX_INJECTING
            self.gsx_injection_task = {
                "task_id": int(time.time() * 1000),
                "phase": "arrival",
                "icao": icao,
                "target_gate": gate_id,
                "terminal_hint": term_hint,
                "prefix": tokens["prefix"],
                "number": tokens["number"],
                "suffix": tokens["suffix"],
                "search_query": tokens["search_query"],
                "request_follow_me": False,
                "status": "INJECTING"
            }

        bgl_hint, t_coords = self._resolve_gsx_bgl_hint_and_coords("arrival", icao, gate_id)
        self.gsx_automator.start_arrival_sync(
            icao=icao,
            target_gate=gate_id,
            terminal_hint=term_hint,
            manual=True,
            warp=False,
            bgl_gate_hint=bgl_hint,
            target_coords=t_coords,
        )
        self._emit_gate_toast(
            phase="arrival",
            icao=icao,
            gate_id=gate_id,
            source=GateSource.USER_MANUAL,
            event_type="GSX_MANUAL_START"
        )
        return {"status": "started", "icao": icao, "gate": gate_id}

    def get_arrival_gsx_status(self) -> Dict[str, Any]:
        return self.gsx_automator.get_status_dict()

    def on_gsx_setting_changed(self):
        """Synchronizes GSXArrivalAutomator immediately when the user toggles auto_inject_gsx in Settings."""
        if not self.gsx_automator.is_gsx_installed():
            self.gsx_automator.set_not_installed()
            return
        if not bool(self.config.settings.get("auto_inject_gsx", True)):
            self.gsx_automator.set_disabled()
            return
        if self.gsx_automator.state in ("DISABLED", "IDLE", "NOT_INSTALLED"):
            arr_dec = self.active_decision.get("arrival")
            if arr_dec and arr_dec.gate_id:
                self._queue_gsx_injection_on_change(arr_dec, previous_gate=arr_dec.gate_id)

    def acknowledge_gsx_injection(self, task_id: int, success: bool):
        with self.lock:
            if self.gsx_injection_task and self.gsx_injection_task.get("task_id") == task_id:
                phase = self.gsx_injection_task.get("phase", "arrival")
                self.gsx_injection_task["status"] = "DONE" if success else "FAILED"
                if success:
                    self.state[phase] = HubState.GSX_SYNCED
                    dec = self.active_decision.get(phase)
                    if dec:
                        dec.gsx_synced = True
                    fd = self.backend.current_flight_data
                    if fd and fd.get(phase):
                        fd[phase]["gsx_synced"] = True

    # ------------------------------------------------------------------
    # SCENARIO 3: AI ATC INTERCEPTION & ARBITRATION
    # ------------------------------------------------------------------
    def on_user_runway_selected(self, phase: str, rwy_id: str):
        """
        Records when the user manually selects a runway so the 1s ATC watcher loop
        respects the user's manual override unless ATC later issues a new runway.
        """
        if phase not in ("departure", "arrival") or not rwy_id:
            return
        rwy_clean = str(rwy_id).strip().upper()
        with self.lock:
            fd = self.backend.current_flight_data
            if not fd or not fd.get(phase):
                return
            apt = fd[phase]
            icao = str(apt.get("icao") or "").strip().upper()
            atc_rwy = str(apt.get("atc_runway") or "").strip().upper()
            if atc_rwy and rwy_clean != atc_rwy:
                self._user_overridden_rwy[phase] = f"{icao}:{atc_rwy}"
                apt["runway_manual_override"] = True
            else:
                self._user_overridden_rwy[phase] = None
                apt["runway_manual_override"] = False

    def clear_inactive_atc_source(self, source: GateSource):
        """
        Clears stale AI ATC source labels / taxiway overrides when the external AI ATC
        process (BeyondATC or SayIntentions) is not running.
        """
        with self.lock:
            fd = self.backend.current_flight_data
            if not fd:
                return
            src_val_u = source.value.upper()
            for phase in ("departure", "arrival"):
                apt = fd.get(phase)
                if not isinstance(apt, dict):
                    continue
                changed_route = False
                if str(apt.get("atc_runway_source") or "").upper() == src_val_u:
                    apt["atc_runway_source"] = None
                    apt["atc_runway"] = None
                if str(apt.get("runway_source") or "").upper() == src_val_u:
                    apt["runway_source"] = None
                if src_val_u in str(apt.get("gate_source") or "").upper():
                    apt["gate_source"] = "GateFinder"
                    apt["gate_source_key"] = GateSource.STANDALONE_GF.name
                cur_dec = self.active_decision.get(phase)
                if cur_dec and cur_dec.source == source:
                    cur_dec.source = GateSource.STANDALONE_GF
                if not apt.get("custom_taxi_mode") and apt.get("atc_taxi_via") and source in (GateSource.BEYOND_ATC, GateSource.SAY_INTENTIONS):
                    apt["atc_taxi_via"] = None
                    apt["atc_taxi_path"] = None
                    changed_route = True
                if changed_route:
                    self.backend.set_active_runway(phase, apt.get("selected_runway"), manual=False)

    def on_external_atc_runway_detected(self, phase: str, icao: str, raw_rwy: str, source: GateSource):
        """
        Invoked when BeyondATC or SayIntentions assigns or changes the active runway
        (at Flight Plan init, IFR Clearance, Taxi, or Approach). AI ATC always wins
        unless the user explicitly confirmed a manual override for this exact ATC runway.
        """
        if not raw_rwy or phase not in ("departure", "arrival"):
            return
        rwy_clean = str(raw_rwy).strip().upper()
        if rwy_clean.startswith("RWY"):
            rwy_clean = rwy_clean[3:].strip()
        if not rwy_clean:
            return

        with self.lock:
            fd = self.backend.current_flight_data
            if not fd or not fd.get(phase):
                return
            apt = fd[phase]
            icao_u = str(apt.get("icao") or "").strip().upper()
            if icao and icao_u != icao.strip().upper():
                return

            apt["atc_runway"] = rwy_clean
            apt["atc_runway_source"] = source.value
            apt["runway_source"] = source.value
            cur_dec = self.active_decision.get(phase)
            apt["gate_source"] = source.value
            apt["gate_source_key"] = source.name
            if cur_dec:
                cur_dec.source = source

            # If user explicitly overrode this exact ATC runway, keep atc_runway metadata but don't revert their choice
            if self._user_overridden_rwy.get(phase) == f"{icao_u}:{rwy_clean}":
                return

            self._user_overridden_rwy[phase] = None
            apt["runway_manual_override"] = False
            cur_rwy = str(apt.get("selected_runway") or "").strip().upper()
            if cur_rwy != rwy_clean:
                self.backend.set_active_runway(phase, rwy_clean, manual=False)

    def on_external_atc_taxi_via_detected(
        self,
        phase: str,
        icao: str,
        via_tokens: List[str],
        source: GateSource,
        taxi_path_coords: Optional[List[List[float]]] = None,
    ):
        """
        Invoked when BeyondATC or SayIntentions issues a ground taxi clearance with explicit 'via ...'
        taxiways/links or GPS `taxi_path`. Updates apt['atc_taxi_via'] / apt['atc_taxi_path'] and recomputes A* route.
        """
        if not via_tokens or phase not in ("departure", "arrival"):
            return
        with self.lock:
            fd = self.backend.current_flight_data
            if not fd or not fd.get(phase):
                return
            apt = fd[phase]
            icao_u = str(apt.get("icao") or "").strip().upper()
            if icao and icao_u != icao.strip().upper():
                return
            route_lock = getattr(self.backend, "_route_calc_lock", None)
            if route_lock is None:
                self.backend._route_calc_lock = threading.RLock()
                route_lock = self.backend._route_calc_lock
            with route_lock:
                if apt.get("custom_taxi_mode"):
                    # Do not let BeyondATC / SayIntentions overwrite manual user taxiway picks
                    return
                apt["atc_runway_source"] = source.value
                apt["runway_source"] = source.value
                cur_dec = self.active_decision.get(phase)
                apt["gate_source"] = source.value
                apt["gate_source_key"] = source.name
                if cur_dec:
                    cur_dec.source = source
                new_path = list(taxi_path_coords) if taxi_path_coords else None
                if apt.get("atc_taxi_via") == via_tokens and apt.get("atc_taxi_path") == new_path and not apt.get("custom_taxi_mode"):
                    return
                apt["custom_taxi_mode"] = False
                apt["atc_taxi_via"] = list(via_tokens)
                apt["atc_taxi_path"] = new_path
                self.backend.set_active_runway(phase, apt.get("selected_runway"), manual=False)

    def on_external_atc_gate_detected(self, phase: str, icao: str, raw_gate: str,
                                      source: GateSource,
                                      lat: Optional[float] = None,
                                      lon: Optional[float] = None,
                                      force_override: bool = False):
        """
        Invoked when BeyondATC or SayIntentions assigns a gate.
        """
        with self.lock:
            fd = self.backend.current_flight_data
            if not fd or not fd.get(phase):
                return
            apt = fd[phase]
            icao_u = str(apt.get("icao") or "").strip().upper()
            if icao and icao_u != icao.strip().upper():
                return

            resolved_gate, resolved_coords, gate_meta = self.backend.resolve_stand_in_airport_db(
                icao_u, raw_gate, fallback_lat=lat, fallback_lon=lon
            )
            # Safety guard: never override a valid stand with a stand whose coordinates could not be resolved
            # at this airport (or are more than 25 km away from the airport center)
            if not resolved_coords or resolved_coords[0] is None or resolved_coords[1] is None:
                return
            chart = apt.get("chart_data") or {}
            c_lat = chart.get("center_lat")
            c_lon = chart.get("center_lon")
            if c_lat is not None and c_lon is not None:
                if abs(float(resolved_coords[0]) - float(c_lat)) > 0.25 or abs(float(resolved_coords[1]) - float(c_lon)) > 0.35:
                    return

            current = self.active_decision.get(phase)

            batc_handles = False
            if source == GateSource.BEYOND_ATC:
                batc_handles = self._batc_gsx_arr if phase == "arrival" else self._batc_gsx_dep

            # Check if the ATC gate is already identical to GateFinder's active gate
            if current and gate_tokens_match(current.gate_id, resolved_gate):
                prev_src = current.source
                current.source = source
                current.batc_handles_gsx = batc_handles
                self.state[phase] = HubState.GATE_LOCKED
                fd = self.backend.current_flight_data
                if fd and fd.get(phase):
                    fd[phase]["gate_source"] = source.value
                    fd[phase]["gate_source_key"] = source.name
                if phase == "arrival" and not current.gsx_synced:
                    self._queue_gsx_injection_on_change(current, previous_gate=current.gate_id)
                if prev_src != source:
                    self._emit_gate_toast(
                        phase=phase,
                        icao=icao_u,
                        gate_id=resolved_gate,
                        source=source,
                        event_type="ATC_CONFIRMED"
                    )
                return

            prioritize_atc = bool(self.config.settings.get("prioritize_ai_atc", True))

            # Protect Cargo flights from silent AI ATC overwrites onto passenger jetway gates
            # (very common for Cargo VAs using fictional callsigns unrecognized by BeyondATC / SayIntentions)
            cargo_jetway_conflict = False
            is_cargo_fl = bool(
                fd.get("is_cargo_flight")
                or self.config.settings.get("force_cargo_mode", False)
            )
            if is_cargo_fl and not force_override and current is not None:
                atc_meta = gate_meta or {}
                atc_has_jw = bool(atc_meta.get("has_jetway", False))
                atc_term_l = str(atc_meta.get("terminal") or "").lower()
                atc_is_cargo = bool(
                    atc_meta.get("is_cargo", False)
                    or "cargo" in str(resolved_gate or "").lower()
                    or "cargo" in atc_term_l
                    or "freight" in atc_term_l
                    or "fret" in atc_term_l
                )
                cur_term_l = str(apt.get("terminal") or "").lower()
                cur_is_cargo_safe = bool(
                    not bool(apt.get("has_jetway", False))
                    or apt.get("is_cargo", False)
                    or "cargo" in str(current.gate_id or "").lower()
                    or "cargo" in cur_term_l
                )
                if atc_has_jw and not atc_is_cargo and cur_is_cargo_safe:
                    cargo_jetway_conflict = True

            if (force_override or prioritize_atc or current is None) and not cargo_jetway_conflict:
                self._apply_gate_decision(
                    phase=phase,
                    icao=icao,
                    gate_id=resolved_gate,
                    source=source,
                    coords=resolved_coords,
                    gate_meta=gate_meta,
                    batc_handles_gsx=batc_handles
                )
            else:
                # Prioritize_AI_ATC is False OR Cargo Mode protected against a passenger jetway override
                self.state[phase] = HubState.ATC_CONFLICT_PENDING
                self.pending_conflict = {
                    "id": int(time.time() * 1000),
                    "phase": phase,
                    "icao": icao,
                    "gf_gate": current.gate_id,
                    "atc_gate": resolved_gate,
                    "atc_source": source.value,
                    "atc_source_key": source.name,
                    "atc_lat": resolved_coords[0] if resolved_coords else lat,
                    "atc_lon": resolved_coords[1] if resolved_coords else lon,
                    "batc_handles_gsx": batc_handles,
                    "cargo_protection": cargo_jetway_conflict,
                }
                if cargo_jetway_conflict:
                    self._emit_gate_toast(
                        phase=phase,
                        icao=icao_u,
                        gate_id=current.gate_id,
                        source=current.source,
                        event_type="CARGO_PROTECTED",
                        custom_msg=f"Cargo Mode kept Stand {current.gate_id} (ignored {source.value} jetway {resolved_gate})",
                    )

    def resolve_conflict(self, choice: str) -> Dict[str, Any]:
        """
        Resolves a pending AI ATC vs GateFinder gate conflict.
        `choice`: 'atc' (accept AI ATC gate) or 'gf' (keep GateFinder gate).
        """
        with self.lock:
            if not self.pending_conflict:
                return {"status": "no_conflict"}

            c = self.pending_conflict
            self.pending_conflict = None
            phase = c["phase"]
            icao = c["icao"]

            if choice.lower() == "atc":
                source = GateSource[c["atc_source_key"]]
                resolved_gate, resolved_coords, gate_meta = self.backend.resolve_stand_in_airport_db(
                    icao, c["atc_gate"], fallback_lat=c.get("atc_lat"), fallback_lon=c.get("atc_lon")
                )
                self._apply_gate_decision(
                    phase=phase,
                    icao=icao,
                    gate_id=resolved_gate,
                    source=source,
                    coords=resolved_coords,
                    gate_meta=gate_meta,
                    batc_handles_gsx=bool(c.get("batc_handles_gsx", False))
                )
                return {"status": "accepted_atc", "gate": resolved_gate}
            else:
                # Keep GateFinder gate and fire ON_GATE_CHANGED so SayIntentions SAPI & GSX sync to it
                current = self.active_decision.get(phase)
                self.state[phase] = HubState.GATE_LOCKED
                if current:
                    self._emit_on_gate_changed(current, previous_gate=c["atc_gate"])
                    self._emit_gate_toast(
                        phase=phase,
                        icao=icao,
                        gate_id=current.gate_id,
                        source=GateSource.USER_MANUAL,
                        event_type="CONFLICT_KEPT_GF"
                    )
                return {"status": "kept_gf", "gate": current.gate_id if current else ""}

    # ------------------------------------------------------------------
    # SCENARIO 4: LIVE VATSIM / IVAO PRE-TOD (~180 NM) & APPROACH (~19 NM) REFRESH
    # ------------------------------------------------------------------
    def check_vatsim_arrival_refresh(self, d_arr_m: Optional[float], is_airborne: bool):
        """
        Automatically triggers a non-blocking background VATSIM/IVAO stand occupancy check
        for the arrival airport at two key in-flight checkpoints:
          1. Pre-TOD (~180 NM / 330 km from destination)
          2. Approach (~19 NM / 35 km from destination)
        """
        if not is_airborne or d_arr_m is None:
            return
        if not bool(self.config.settings.get("check_online_traffic", True)):
            return

        checkpoint_to_run = None
        with self.lock:
            if self._vatsim_refresh_in_progress:
                return
            if 40000.0 <= float(d_arr_m) <= 330000.0 and not self._pre_tod_vatsim_checked:
                self._pre_tod_vatsim_checked = True
                self._vatsim_refresh_in_progress = True
                checkpoint_to_run = "Pre-TOD"
            elif 8000.0 <= float(d_arr_m) <= 35000.0 and not self._approach_vatsim_checked:
                self._approach_vatsim_checked = True
                self._vatsim_refresh_in_progress = True
                checkpoint_to_run = "Approach"

        if not checkpoint_to_run:
            return

        def _worker():
            try:
                self.backend.refresh_arrival_vatsim_stand_if_occupied(checkpoint_label=checkpoint_to_run)
            except Exception as exc:
                print(f"[InteroperabilityHub] VATSIM/IVAO {checkpoint_to_run} refresh warning: {exc}")
            finally:
                with self.lock:
                    self._vatsim_refresh_in_progress = False

        threading.Thread(target=_worker, daemon=True).start()

    def on_vatsim_arrival_stand_reassigned(
        self,
        icao: str,
        old_gate: str,
        new_gate: str,
        coords: Optional[Tuple[float, float]],
        gate_meta: Optional[Dict[str, Any]] = None,
        occupying_pilot: Optional[Dict[str, Any]] = None,
        checkpoint_label: str = "Pre-TOD"
    ):
        """
        Called when the Pre-TOD or Approach VATSIM/IVAO refresh detects that the predicted
        arrival stand is now occupied by another online pilot and reassigns a conflict-free stand.
        """
        with self.lock:
            net_name = (occupying_pilot or {}).get("network", "VATSIM")
            cs_name = (occupying_pilot or {}).get("callsign", "Online Traffic")
            self.midflight_alert = {
                "timestamp": int(time.time()),
                "icao": icao,
                "old_gate": old_gate,
                "new_gate": new_gate,
                "network": net_name,
                "callsign": cs_name,
                "checkpoint": checkpoint_label,
                "message": f"{checkpoint_label} {net_name} Check: Stand {old_gate} occupied by {cs_name} -> Reassigned to Stand {new_gate}"
            }
            self._apply_gate_decision(
                phase="arrival",
                icao=icao,
                gate_id=new_gate,
                source=GateSource.VATSIM_REASSIGNED,
                coords=coords,
                gate_meta=gate_meta,
                batc_handles_gsx=False
            )

    # ------------------------------------------------------------------
    # MANUAL GATE OVERRIDE & GSX REPOSITION AIRCRAFT
    # ------------------------------------------------------------------
    def set_manual_gate(self, phase: str, raw_gate: str) -> Optional[GateDecision]:
        with self.lock:
            self._last_user_manual_gate_ts = time.time()
            icao = self.get_phase_icao(phase)
            if not icao or not raw_gate:
                return None
            resolved_gate, resolved_coords, gate_meta = self.backend.resolve_stand_in_airport_db(
                icao, raw_gate
            )
            return self._apply_gate_decision(
                phase=phase,
                icao=icao,
                gate_id=resolved_gate,
                source=GateSource.USER_MANUAL,
                coords=resolved_coords,
                gate_meta=gate_meta,
                batc_handles_gsx=False
            )

    def reposition_aircraft_to_gate(self, phase: str, raw_gate: str) -> Optional[GateDecision]:
        """
        Selects `raw_gate` in GateFinder AND physically repositions the user aircraft onto that stand:
          1. When GSX Pro is installed AND Couatl is actively running on the ground at that airport,
             executes GSX Pro's headless 'Reposition Aircraft' -> 'Just warp me there' flow via
             Couatl Remote API v2 / `L:FSDT_GSX_SET_REMOTECONTROL` (with instant fallback to native
             SimConnect Slew/SimVars ground warp if the stand is OSM-only or filtered out by GSX).
          2. When GSX Pro is NOT installed or Couatl is not running, repositions the aircraft directly
             via native SimConnect Slew/SimVars ground warp without any GSX messaging or flight reload.
        """
        with self.lock:
            self._last_user_manual_gate_ts = time.time()
            self._was_airborne_for_arrival = False
            if phase not in ("departure", "arrival"):
                phase = self._get_current_ground_phase() or "departure"
            icao = self.get_phase_icao(phase)
            if not icao or not raw_gate:
                return None
            resolved_gate, resolved_coords, gate_meta = self.backend.resolve_stand_in_airport_db(
                icao, raw_gate
            )
            prev_gate = self.active_decision[phase].gate_id if self.active_decision.get(phase) else None
            lat = resolved_coords[0] if resolved_coords else None
            lon = resolved_coords[1] if resolved_coords else None
            dec = GateDecision(
                phase=phase,
                icao=icao,
                gate_id=resolved_gate,
                source=GateSource.USER_MANUAL,
                lat=lat,
                lon=lon,
                gsx_synced=False,
                batc_handles_gsx=False
            )
            self.active_decision[phase] = dec
            self.backend.apply_hub_gate_override(phase, resolved_gate, resolved_coords, gate_meta, GateSource.USER_MANUAL)
            self._sync_gate_to_sayintentions_on_change(dec, previous_gate=prev_gate)

            fd = self.backend.current_flight_data or {}
            apt = fd.get(phase) or {}
            term_hint = str(apt.get("terminal") or "")
            stand_hdg = None
            if hasattr(self.backend, "resolve_stand_heading"):
                stand_hdg = self.backend.resolve_stand_heading(
                    icao, resolved_gate, lat=lat, lon=lon, apt=apt, gate_meta=gate_meta
                )
            elif isinstance(gate_meta, dict) and gate_meta.get("heading") is not None:
                stand_hdg = gate_meta.get("heading")
            bgl_raw_hint = (
                str(gate_meta.get("raw_name") or "").strip()
                if isinstance(gate_meta, dict) and gate_meta.get("raw_name")
                else None
            )

            sc = getattr(self.backend, "simconnect_manager", None)
            gsx_installed = self.gsx_automator.is_gsx_installed()
            couatl_proc = is_process_running_win32((
                "couatl64_msfs2024.exe", "couatl64_msfs.exe", "couatl64.exe", "couatl.exe"
            ))
            couatl_lvar_ok = bool(
                sc and sc.connected and float((getattr(sc, "gsx_lvars", {}) or {}).get("couatl_started", 0.0) or 0.0) > 0.0
            )
            can_phys_warp = True
            if sc and hasattr(sc, "can_warp_user_aircraft_to") and lat is not None and lon is not None:
                can_phys_warp, _ = sc.can_warp_user_aircraft_to(lat, lon)
            elif not sc or not sc.connected or getattr(sc, "user_on_ground", None) is False:
                can_phys_warp = False

            use_gsx_warp = bool(gsx_installed and (couatl_proc or couatl_lvar_ok) and can_phys_warp)
            if use_gsx_warp:
                self.state[phase] = HubState.GSX_INJECTING
                tokens = parse_gsx_gate_tokens(resolved_gate)
                if phase == "arrival" or (self.gsx_injection_task and self.gsx_injection_task.get("phase") == phase):
                    self.gsx_injection_task = {
                        "task_id": int(time.time() * 1000),
                        "phase": phase,
                        "icao": icao,
                        "target_gate": resolved_gate,
                        "terminal_hint": term_hint,
                        "prefix": tokens["prefix"],
                        "number": tokens["number"],
                        "suffix": tokens["suffix"],
                        "search_query": tokens["search_query"],
                        "request_follow_me": False,
                        "status": "INJECTING"
                    }
            else:
                self.state[phase] = HubState.GATE_LOCKED
                if not gsx_installed:
                    self.gsx_automator.set_not_installed()

        if use_gsx_warp:
            self.gsx_automator.start_arrival_sync(
                icao=icao,
                target_gate=resolved_gate,
                terminal_hint=term_hint,
                manual=True,
                initial_delay_sec=0.0,
                wait_for_batc_gsx=False,
                warp=True,
                fallback_warp_coords=(lat, lon, stand_hdg),
                bgl_gate_hint=bgl_raw_hint,
                target_coords=(lat, lon) if (lat is not None and lon is not None) else None,
            )
            self._emit_gate_toast(
                phase=phase,
                icao=icao,
                gate_id=resolved_gate,
                source=GateSource.USER_MANUAL,
                event_type="GSX_WARP"
            )
        else:
            warped_native = False
            if sc and hasattr(sc, "warp_user_aircraft") and lat is not None and lon is not None:
                warped_native = bool(sc.warp_user_aircraft(lat, lon, heading=stand_hdg))
                if warped_native:
                    self._last_native_warp_ts = time.time()
                    self._last_ground_gps = (float(lat), float(lon))
            if not warped_native and phase == "arrival":
                self._queue_gsx_injection_on_change(dec, previous_gate=prev_gate)
            self._emit_gate_toast(
                phase=phase,
                icao=icao,
                gate_id=resolved_gate,
                source=GateSource.USER_MANUAL,
                event_type="SIMCONNECT_WARP" if warped_native else "STAND_SELECTED"
            )
        return dec

    def _apply_gate_decision(self, phase: str, icao: str, gate_id: str,
                             source: GateSource,
                             coords: Optional[Tuple[float, float]],
                             gate_meta: Optional[Dict[str, Any]] = None,
                             batc_handles_gsx: bool = False) -> GateDecision:
        prev_gate = self.active_decision[phase].gate_id if self.active_decision.get(phase) else None
        lat = coords[0] if coords else None
        lon = coords[1] if coords else None

        dec = GateDecision(
            phase=phase,
            icao=icao,
            gate_id=gate_id,
            source=source,
            lat=lat,
            lon=lon,
            gsx_synced=False,
            batc_handles_gsx=batc_handles_gsx
        )
        self.active_decision[phase] = dec
        self.state[phase] = HubState.GATE_LOCKED

        # Keep SayIntentions watcher's observed gate baseline synced with active GateFinder gate
        # so if the user later asks SayIntentions to switch back to an earlier stand, it is detected.
        if source != GateSource.SAY_INTENTIONS and hasattr(self, "si_watcher") and self.si_watcher:
            tok_obs = clean_gate_token(gate_id)
            if tok_obs and icao:
                self.si_watcher._last_observed_gate[phase] = f"{icao.strip().upper()}:{tok_obs}"

        # Update backend flight data & recompute A* ground taxi routing
        self.backend.apply_hub_gate_override(phase, gate_id, coords, gate_meta, source)

        # Fire global ON_GATE_CHANGED event (updates SayIntentions SAPI & queues GSX injection)
        self._emit_on_gate_changed(dec, previous_gate=prev_gate)

        # Emit centered Map Toast confirming the gate change & GSX Pro activation
        self._emit_gate_toast(
            phase=phase,
            icao=icao,
            gate_id=gate_id,
            source=source,
            event_type="GATE_CHANGED"
        )
        return dec

    # ------------------------------------------------------------------
    # SNAPSHOT FOR FRONTEND (GUI + MSFS IN-GAME PANEL)
    # ------------------------------------------------------------------
    def get_hub_status_payload(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "states": {k: v.value for k, v in self.state.items()},
                "decisions": {
                    k: (v.to_dict() if v else None)
                    for k, v in self.active_decision.items()
                },
                "addons_detected": {
                    "beyond_atc": self.batc_watcher.is_active,
                    "say_intentions": self.si_watcher.is_active,
                    "say_intentions_sapi_ready": bool(self.si_watcher.api_key),
                },
                "pending_conflict": self.pending_conflict,
                "midflight_alert": self.midflight_alert,
                "gsx_injection_task": self.gsx_injection_task,
                "last_sapi_sync": self.last_sapi_sync_status,
                "last_gate_toast": self.last_gate_toast,
            }
