"""Settings, profiles and scene collections on disk (%APPDATA%\\Elkk App). No telemetry, no network."""
from __future__ import annotations

import base64
import copy
import ctypes as C
import json
import logging
import re
from ctypes import wintypes
from pathlib import Path

from .engine import data_dir

log = logging.getLogger("elkk")

CLIP_DEFAULTS = {
    "replay": False, "length": 30, "res": "1080", "fps": 60, "quality": "medium", "codec": "h264",
    "container": "mp4", "encoder": "auto", "monitor": 0, "game_audio": True, "mic": "", "mic_volume": 1.0,
    "audio_exclude": [], "game_volume": 1.0, "tracks": False, "mic_muted": False, "bitrate": 0,
    "sync_ms": 0, "popup": True, "popup_pos": "top-left", "perf_mode": False,
    "folder": "", "cursor": True, "capture": "auto",
    "auto_replay": False, "auto_games": [], "auto_quality": False,
    "mic_gate": False, "mic_gate_db": -45.0, "mic_denoise": False,
    "hotkeys": {"save": "<alt>+<f10>", "record": "<alt>+<f9>", "screenshot": "<alt>+<f12>",
                "replay": "<alt>+<shift>+<f10>", "hotbar": "<alt>+x", "mic_mute": ""},
}

DEFAULTS = {
    "video": {"out_w": 1920, "out_h": 1080, "fps": 60, "scale": "bicubic"},
    "audio": {"rate": 48000, "speakers": "stereo", "monitor_device": "default"},
    "output": {
        "mode": "simple", "encoder": "auto", "codec": "h264",
        "stream_bitrate": 6000, "audio_bitrate": 160, "rec_quality": "high", "rec_format": "mkv",
        "rec_path": "", "rec_name": "%CCYY-%MM-%DD %hh-%mm-%ss", "rate_control": "CBR", "keyint": 2,
        "preset": "quality", "tracks": 1, "replay_seconds": 30, "replay_on_start": False,
        # the recording's own choices; empty / 0 / -1 means "same as the stream" (profiles from before the split)
        "rec_encoder": "", "rec_audio_bitrate": 0, "rec_rate_control": "VBR", "rec_keyint": -1, "rec_preset": "",
    },
    "stream": {"service": "Custom", "server": "", "key_enc": "", "site": ""},
    "hotkeys": {"stream": "", "record": "", "replay_toggle": "", "replay_save": "", "vcam": "",
                "studio_transition": "", "mute_mic": ""},
    "ui": {"theme": "dark", "studio_mode": False, "stats_visible": True, "snap": True, "preview_on": True,
           "confirm_exit": True, "geometry": "", "layout": ""},
    "clips": copy.deepcopy(CLIP_DEFAULTS),
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


# ------------------------------------------------------------------- stream key encryption (Windows DPAPI)
class _Blob(C.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", C.POINTER(C.c_ubyte))]


def _blob(b: bytes) -> tuple[_Blob, object]:
    buf = (C.c_ubyte * len(b)).from_buffer_copy(b)
    return _Blob(len(b), C.cast(buf, C.POINTER(C.c_ubyte))), buf


def protect(text: str) -> str:
    """Encrypt for the current Windows user; the key never sits in a file as plain text."""
    if not text:
        return ""
    inb, keep = _blob(text.encode("utf-8"))
    ent, keep2 = _blob(b"ElkkApp-stream-key")
    out = _Blob()
    if not C.windll.crypt32.CryptProtectData(C.byref(inb), "Elkk App stream key", C.byref(ent), None, None, 0, C.byref(out)):
        raise OSError("DPAPI encrypt failed")
    try:
        return base64.b64encode(C.string_at(out.pbData, out.cbData)).decode()
    finally:
        C.windll.kernel32.LocalFree(out.pbData)


def unprotect(token: str) -> str:
    if not token:
        return ""
    try:
        inb, keep = _blob(base64.b64decode(token))
        ent, keep2 = _blob(b"ElkkApp-stream-key")
        out = _Blob()
        if not C.windll.crypt32.CryptUnprotectData(C.byref(inb), None, C.byref(ent), None, None, 0, C.byref(out)):
            return ""
        try:
            return C.string_at(out.pbData, out.cbData).decode("utf-8")
        finally:
            C.windll.kernel32.LocalFree(out.pbData)
    except Exception:  # noqa: BLE001
        return ""


def safe_name(s: str, default: str = "Untitled") -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(s)).strip().rstrip(".")
    return s[:80] or default


def free_name(name: str, taken: list[str]) -> str:
    """`name` made safe for a file; a number is added if it is already in use (Windows ignores case)."""
    base = safe_name(name)
    used = {t.lower() for t in taken}
    out, n = base, 2
    while out.lower() in used:
        out, n = f"{base[:76]} {n}", n + 1
    return out


# ------------------------------------------------------------------- store
class Store:
    """config.json (which profile/collection is active) + profiles/<name>/profile.json."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or data_dir()
        self.cfg_path = self.root / "config.json"
        self.cfg = {"profile": "Default", "collection": "Default"}
        self.fresh = not self.cfg_path.exists()      # never run on this PC: show the setup window
        try:
            self.cfg.update(json.loads(self.cfg_path.read_text("utf-8")))
        except (OSError, ValueError):
            pass
        self.profile: dict = {}
        self.load_profile(self.cfg["profile"])

    # ---- profiles
    def profiles(self) -> list[str]:
        d = self.root / "profiles"
        names = sorted(p.name for p in d.iterdir() if p.is_dir()) if d.exists() else []
        return names or ["Default"]

    def profile_path(self, name: str) -> Path:
        return self.root / "profiles" / safe_name(name) / "profile.json"

    def load_profile(self, name: str) -> None:
        try:
            raw = json.loads(self.profile_path(name).read_text("utf-8"))
        except (OSError, ValueError):
            raw = {}
        self.profile = _merge(DEFAULTS, raw)
        self.cfg["profile"] = name
        self.save_cfg()

    def save(self) -> None:
        p = self.profile_path(self.cfg["profile"])
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.profile, indent=1), "utf-8")
        tmp.replace(p)

    def save_cfg(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.cfg_path.write_text(json.dumps(self.cfg, indent=1), "utf-8")

    def new_profile(self, name: str, copy_from: str | None = None) -> str:
        name = safe_name(name)
        if copy_from:
            self.profile = copy.deepcopy(self.profile)
        else:
            self.profile = copy.deepcopy(DEFAULTS)
        self.cfg["profile"] = name
        self.save()
        self.save_cfg()
        return name

    def delete_profile(self, name: str) -> None:
        import shutil
        shutil.rmtree(self.profile_path(name).parent, ignore_errors=True)

    # ---- collections
    def collections(self) -> list[str]:
        d = self.root / "collections"
        names = sorted(p.stem for p in d.glob("*.json")) if d.exists() else []
        return names or ["Default"]

    def collection_path(self, name: str) -> Path:
        return self.root / "collections" / (safe_name(name) + ".json")

    # ---- section helpers
    def __getitem__(self, k: str) -> dict:
        return self.profile[k]

    @property
    def clips(self) -> dict:
        return self.profile["clips"]

    def stream_key(self) -> str:
        return unprotect(self.profile["stream"].get("key_enc", ""))

    def set_stream_key(self, key: str) -> None:
        self.profile["stream"]["key_enc"] = protect(key)
