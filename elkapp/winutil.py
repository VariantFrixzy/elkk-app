"""Small Win32 helpers (ctypes only): monitors, foreground program, disk space, priority, hotkeys."""
from __future__ import annotations

import ctypes as C
import logging
import shutil
import sys
import threading
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("elkk")
u32, k32 = C.windll.user32, C.windll.kernel32


def monitors() -> list[dict]:
    """[{x, y, w, h, primary, name}] with the primary display first."""
    out: list[dict] = []

    class MI(C.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]
    PROC = C.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, C.POINTER(wintypes.RECT), wintypes.LPARAM)

    def cb(hm, hdc, rc, lp):
        mi = MI()
        mi.cbSize = C.sizeof(MI)
        u32.GetMonitorInfoW(hm, C.byref(mi))
        r = mi.rcMonitor
        out.append({"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top,
                    "primary": bool(mi.dwFlags & 1), "name": mi.szDevice})
        return True
    u32.EnumDisplayMonitors(None, None, PROC(cb), 0)
    out.sort(key=lambda m: not m["primary"])
    return out


def hdr_sdr_white() -> float | None:
    """Windows' "SDR content brightness" in nits of the first display with HDR on, or None when no display uses HDR."""
    class Header(C.Structure):
        _fields_ = [("type", C.c_uint32), ("size", C.c_uint32), ("adapter", C.c_uint32 * 2), ("id", C.c_uint32)]

    class Color(C.Structure):
        _fields_ = [("h", Header), ("flags", C.c_uint32), ("encoding", C.c_uint32), ("bits", C.c_uint32)]

    class White(C.Structure):
        _fields_ = [("h", Header), ("level", C.c_uint32)]

    n_path, n_mode = C.c_uint32(), C.c_uint32()
    if u32.GetDisplayConfigBufferSizes(2, C.byref(n_path), C.byref(n_mode)):      # 2 = active paths only
        return None
    paths, modes = (C.c_uint32 * (18 * n_path.value))(), (C.c_uint32 * (16 * n_mode.value))()   # 72 / 64 bytes each
    if u32.QueryDisplayConfig(2, C.byref(n_path), paths, C.byref(n_mode), modes, None):
        return None
    for i in range(n_path.value):
        adapter, target = (paths[18 * i + 5], paths[18 * i + 6]), paths[18 * i + 7]
        color = Color(Header(9, C.sizeof(Color), adapter, target))
        if u32.DisplayConfigGetDeviceInfo(C.byref(color)) or not color.flags & 2:  # 2 = HDR enabled
            continue
        white = White(Header(11, C.sizeof(White), adapter, target))
        if not u32.DisplayConfigGetDeviceInfo(C.byref(white)) and white.level:
            return white.level * 80 / 1000
    return None


def style_titlebar(hwnd: int, dark: bool, caption: str, text: str) -> None:
    """Paint the native title bar in the app's colours (Windows 11; older versions just get the dark/light bar)."""
    dwm = C.windll.dwmapi
    def put(attr: int, value: int) -> None:
        v = C.c_int(value)
        dwm.DwmSetWindowAttribute(C.c_void_p(hwnd), attr, C.byref(v), 4)
    def bgr(h: str) -> int:
        return int(h[5:7] + h[3:5] + h[1:3], 16)
    put(20, int(dark))          # DWMWA_USE_IMMERSIVE_DARK_MODE
    put(35, bgr(caption))       # DWMWA_CAPTION_COLOR
    put(34, bgr(caption))       # DWMWA_BORDER_COLOR
    put(36, bgr(text))          # DWMWA_TEXT_COLOR


def foreground_exe() -> str:
    """Lowercase exe name of the focused window's program ('' if unknown)."""
    try:
        hwnd = u32.GetForegroundWindow()
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, C.byref(pid))
        h = k32.OpenProcess(0x1000, False, pid.value)      # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = C.create_unicode_buffer(520)
            n = wintypes.DWORD(520)
            if k32.QueryFullProcessImageNameW(h, 0, buf, C.byref(n)):
                return Path(buf.value).name.lower()
        finally:
            k32.CloseHandle(h)
    except Exception:  # noqa: BLE001
        pass
    return ""


def running_exes() -> set[str]:
    """Lowercase names of all running programs (toolhelp snapshot, no psutil)."""
    class PE(C.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", C.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", C.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260)]
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    names: set[str] = set()
    if snap in (0, -1, C.c_void_p(-1).value):
        return names
    pe = PE()
    pe.dwSize = C.sizeof(PE)
    ok = k32.Process32FirstW(snap, C.byref(pe))
    while ok:
        names.add(pe.szExeFile.lower())
        ok = k32.Process32NextW(snap, C.byref(pe))
    k32.CloseHandle(snap)
    return names


def exclusive_fullscreen() -> bool:
    """True while a game runs in exclusive D3D fullscreen (Windows draws nothing over it)."""
    try:
        st = C.c_int(0)
        if C.windll.shell32.SHQueryUserNotificationState(C.byref(st)) != 0:
            return False
        return st.value == 3
    except Exception:  # noqa: BLE001
        return False


def free_gb(path: Path) -> float:
    try:
        return shutil.disk_usage(str(path)).free / 1e9
    except OSError:
        return 999.0


PRIORITY = {"low": 0x4000, "normal": 0x20, "high": 0x80}       # Windows priority classes
chosen_priority = "normal"                                      # Settings > Advanced > Process priority


def set_priority(game_first: bool) -> None:
    """The chosen priority; game-first recording lowers it so a game always wins."""
    try:
        now, put = k32.GetCurrentProcess, k32.SetPriorityClass
        now.restype = wintypes.HANDLE           # without these the handle is cut to 32 bits and nothing happens
        put.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        put(now(), PRIORITY["low" if game_first else chosen_priority if chosen_priority in PRIORITY else "normal"])
    except Exception:  # noqa: BLE001
        pass


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def set_autostart(on: bool) -> None:
    """Start with Windows, minimized to the tray. Only the installed app registers itself."""
    if not getattr(sys, "frozen", False):
        return
    import winreg
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            if on:
                winreg.SetValueEx(k, "Elkk Studio", 0, winreg.REG_SZ, f'"{sys.executable}" --minimized')
            else:
                winreg.DeleteValue(k, "Elkk Studio")
    except OSError:
        pass                # there was nothing to remove


def foreground_name() -> str:
    exe = foreground_exe()
    return exe


# ------------------------------------------------------------------ global hotkeys
VK = {**{f"f{i}": 0x6F + i for i in range(1, 25)}, "space": 0x20, "tab": 0x09, "enter": 0x0D, "esc": 0x1B,
      "backspace": 0x08, "delete": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23, "page_up": 0x21,
      "page_down": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "pause": 0x13,
      "media_play_pause": 0xB3, "media_next": 0xB0, "media_previous": 0xB1, "media_volume_mute": 0xAD}
MOD = {"alt": 0x1, "ctrl": 0x2, "shift": 0x4, "cmd": 0x8}


def parse_hotkey(hk: str) -> tuple[int, int] | None:
    """'<alt>+<shift>+<f10>' / '<ctrl>+<97>' -> (modifiers, virtual key)."""
    mods, vk = 0, 0
    for part in (hk or "").split("+"):
        k = part.strip().strip("<>").lower()
        if not k:
            continue
        if k in MOD:
            mods |= MOD[k]
        elif k in VK:
            vk = VK[k]
        elif k.isdigit() and len(k) > 1:
            vk = int(k)            # raw virtual-key code, e.g. numpad
        elif len(k) == 1:
            vk = ord(k.upper())
        else:
            return None
    return (mods, vk) if vk else None


class Hotkeys:
    """RegisterHotKey on its own message-loop thread. on_fire(name) runs on that thread."""

    def __init__(self, on_fire) -> None:
        self.on_fire = on_fire
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._bind: dict[str, str] = {}
        self._ready = threading.Event()
        self.failed: list[str] = []

    def set(self, bindings: dict[str, str]) -> list[str]:
        """Replace all hotkeys. Returns the names that Windows refused (already used elsewhere)."""
        self.stop()
        self._bind = {k: v for k, v in bindings.items() if parse_hotkey(v)}
        self.failed = []
        if not self._bind:
            return []
        self._ready.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="elkk-hotkeys")
        self._thread.start()
        self._ready.wait(2)
        return self.failed

    def stop(self) -> None:
        if self._thread and self._thread.is_alive() and self._tid:
            u32.PostThreadMessageW(self._tid, 0x0012, 0, 0)   # WM_QUIT
            self._thread.join(1)
        self._thread = None

    def _loop(self) -> None:
        self._tid = k32.GetCurrentThreadId()
        ids: dict[int, str] = {}
        for i, (name, hk) in enumerate(self._bind.items(), 1):
            mods, vk = parse_hotkey(hk)
            if u32.RegisterHotKey(None, i, mods | 0x4000, vk):      # MOD_NOREPEAT
                ids[i] = name
            else:
                self.failed.append(name)
        self._ready.set()
        msg = wintypes.MSG()
        while u32.GetMessageW(C.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and msg.wParam in ids:      # WM_HOTKEY
                try:
                    self.on_fire(ids[msg.wParam])
                except Exception:  # noqa: BLE001
                    log.exception("hotkey %s", ids[msg.wParam])
        for i in ids:
            u32.UnregisterHotKey(None, i)


NUMPAD = {96: "Num 0", 97: "Num 1", 98: "Num 2", 99: "Num 3", 100: "Num 4", 101: "Num 5", 102: "Num 6", 103: "Num 7",
          104: "Num 8", 105: "Num 9", 106: "Num *", 107: "Num +", 109: "Num -", 110: "Num .", 111: "Num /"}


def pretty(hk: str) -> str:
    """'<alt>+<shift>+<f10>' -> 'Alt+Shift+F10', '<97>' -> 'Num 1'"""
    import re
    out = []
    for part in (hk or "").split("+"):
        k = part.strip().strip("<>")
        if not k:
            continue
        if k.isdigit() and int(k) in NUMPAD:
            out.append(NUMPAD[int(k)])
        elif k == "cmd":
            out.append("Win")
        elif len(k) > 1 and not re.fullmatch(r"f\d+", k):
            out.append(k.replace("_", " ").title())
        else:
            out.append(k.upper())
    return "+".join(out)
