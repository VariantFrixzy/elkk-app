"""The Elkk Launcher link. Elkk Launcher keeps one "profile" that points at a Studio profile; when the person switches it there,
Studio follows. The launcher writes %APPDATA%\\ElkHub\\link.json, Studio reads it and writes back which change it has handled
(ack-studio.txt), so a switch made while Studio was closed is applied the next time it opens. Nothing leaves the PC."""
from __future__ import annotations

import json
import os
from pathlib import Path


def _root() -> Path:
    return Path(os.environ.get("APPDATA", str(Path.home()))) / "ElkHub"


def read() -> dict:
    try:
        d = json.loads((_root() / "link.json").read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def acked(app: str) -> int:
    try:
        return int((_root() / f"ack-{app}.txt").read_text("utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def ack(app: str, rev: int) -> None:
    try:
        _root().mkdir(parents=True, exist_ok=True)
        (_root() / f"ack-{app}.txt").write_text(str(int(rev)), "utf-8")
    except OSError:
        pass


def pending(app: str) -> tuple[str | None, int]:
    """(profile name or '', rev) if the launcher changed the link since this app last handled it, else (None, rev)."""
    d = read()
    try:
        rev = int(d.get("rev") or 0)
    except (TypeError, ValueError):
        return None, 0
    if rev <= acked(app):
        return None, rev
    return str(d.get(app) or ""), rev
