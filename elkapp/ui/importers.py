"""Bring settings over from ELKK Tweaks, OBS Studio and Streamlabs.

Only reads the other app's files. Scenes arrive as a new scene collection and settings as a new profile,
so nothing you had is overwritten. Stream keys stay on this PC and are stored encrypted."""
from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path

from PySide6.QtGui import QColor

from .looks import DEFAULTS, look

MB = 1024 * 1024
FONT_EXT = (".ttf", ".otf")
PICTURE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".mp4", ".webm", ".mov", ".mkv")
KINDS = {"bg": (PICTURE_EXT, 300 * MB), "font": (FONT_EXT, 20 * MB)}
NOT_COPIED = ("bg_file", "own_font", "nav_order", "nav_pinned", "studio_order", "clips_order")


def appdata() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")


def tweaks_dir() -> Path:
    return appdata() / "ELKK"


def obs_dir() -> Path:
    return appdata() / "obs-studio"


def streamlabs_dir() -> Path:
    return appdata() / "slobs-client"


def _json(path: Path, limit: int = 20 * MB) -> dict:
    try:
        if path.stat().st_size > limit:
            return {}
        data = json.loads(path.read_text("utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _num(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# =================================================================== ELKK Tweaks: looks
def _apply_look(settings: dict, files: dict, open_file) -> str:
    """settings = Tweaks' saved keys; files = {kind: file name}; open_file(name) -> (size, reader) or None."""
    raw = {k: v for k, v in settings.items() if k in DEFAULTS and k not in NOT_COPIED}
    if "accent" in raw and not QColor(str(raw["accent"])).isValid():
        del raw["accent"]
    colors = {part: settings.get(k) for part, k in
              (("small", "logo_elkk_color"), ("big", "logo_tweaks_color"), ("e", "anim_logo_color"))}
    colors = {p: c for p, c in colors.items() if isinstance(c, str) and QColor(c).isValid()}
    if colors:
        raw["logo"] = colors
    skipped, copied = [], 0
    for kind, name in files.items():
        if kind not in KINDS:
            continue
        exts, limit = KINDS[kind]
        name = os.path.basename(str(name))
        ext = os.path.splitext(name)[1].lower()
        found = open_file(name)
        if not found or ext not in exts or found[0] > limit:
            skipped.append(kind)
            continue
        new = f"{kind}-{int(time.time())}{ext}"
        with found[1]() as src, open(look.files / new, "wb") as out:
            shutil.copyfileobj(src, out)
        copied += 1
        if kind == "bg":
            raw["bg_file"] = new
        elif kind == "font":
            raw["own_font"] = new
    look.merge(raw)
    look.save()
    look.changed.emit("")
    note = f"Brought over your colors, layout and motion, plus {copied} file(s)."
    return note + (f" Left out (too big or a kind this app can't use): {', '.join(skipped)}." if skipped else "")


def _meta_files(settings: dict) -> dict:
    """Tweaks' custom_bg entry -> {kind: file name}."""
    metas = {}
    if isinstance(settings.get("custom_bg"), dict):
        metas["bg"] = settings["custom_bg"]
    return {k: m.get("file") for k, m in metas.items() if isinstance(m, dict) and m.get("file")}


def from_tweaks(root: Path | None = None) -> str:
    """The ELKK Tweaks installed on this PC."""
    root = root or tweaks_dir()
    settings = _json(root / "ui.json")
    if not settings:
        raise ValueError("ELKK Tweaks has no saved appearance on this PC.")

    def open_file(name):
        p = root / "custom" / name
        return (p.stat().st_size, lambda: open(p, "rb")) if p.is_file() else None

    return _apply_look(settings, _meta_files(settings), open_file)
