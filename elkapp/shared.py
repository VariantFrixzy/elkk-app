"""Look shared by all Elkk apps (Elkk Launcher, ELKK Tweaks, Elkk Studio), kept in %APPDATA%\\Elkk Shared.

look.json holds the theme, accent color, background dimming/blur/fit, animations on/off and the name of the background file kept next to it.
Every app can send its own look there and use the one found there. Nothing is read or written anywhere else, and it never leaves this PC.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

BG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".mp4", ".webm")
FITS = ("cover", "contain", "stretch")


def folder() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home()) / "Elkk Shared"


def read() -> dict | None:
    """The shared look, checked, or None when there is none."""
    try:
        d = json.loads((folder() / "look.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    out = {"by": str(d.get("by", ""))[:20], "time": str(d.get("time", ""))[:30]}
    out["theme"] = d.get("theme") if d.get("theme") in ("dark", "light") else "dark"
    out["accent"] = d["accent"] if isinstance(d.get("accent"), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", d["accent"]) else "#9fd18b"
    try:
        out["dim"] = max(0.0, min(0.9, float(d.get("dim", 0.5))))
        out["blur"] = max(0.0, min(20.0, float(d.get("blur", 0))))
    except (TypeError, ValueError):
        out["dim"], out["blur"] = 0.5, 0.0
    out["fit"] = d.get("fit") if d.get("fit") in FITS else "cover"
    out["anim"] = bool(d.get("anim", True))
    bg = str(d.get("bg") or "")
    p = folder() / bg
    out["bg"] = bg if bg and re.fullmatch(r"bg\.[a-z0-9]{3,4}", bg) and p.suffix.lower() in BG_EXT and p.is_file() else ""
    return out


def bg_path(look: dict) -> Path | None:
    return folder() / look["bg"] if look and look.get("bg") else None


def write(app: str, look: dict, bg_file: str | Path | None) -> None:
    """Saves this app's look. bg_file is copied next to look.json (nothing is kept when it is empty)."""
    f = folder()
    f.mkdir(parents=True, exist_ok=True)
    for old in f.glob("bg.*"):
        try:
            old.unlink()
        except OSError:
            pass
    name = ""
    if bg_file and Path(bg_file).is_file() and Path(bg_file).suffix.lower() in BG_EXT:
        name = "bg" + Path(bg_file).suffix.lower().replace(".jpeg", ".jpg")
        shutil.copyfile(bg_file, f / name)
    data = {"v": 1, "by": app, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "theme": look.get("theme"), "accent": look.get("accent"),
            "dim": look.get("dim"), "blur": look.get("blur"), "fit": look.get("fit"), "anim": look.get("anim"), "bg": name}
    tmp = f / "look.json.tmp"
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, f / "look.json")
