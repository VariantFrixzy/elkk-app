"""What changed in each version, newest first. Add the new version here before releasing it."""
from __future__ import annotations

from .update import parse_version

CHANGES: list[tuple[str, list[str]]] = [
    ("1.3.8", [
        "Simpler: removed the Customize animation and sound options, the extra color themes, the hide-pages switches, the extra pop-up positions and the automatic instant replay for games.",
    ]),
    ("1.3.7", [
        "New: Help, Changelog shows every version. Uses less CPU while hidden in the tray.",
    ]),
    ("1.3.6", [
        "New on the Clips page: Delete old clips, which removes clips older than the number of days you choose (it asks first).",
    ]),
    ("1.3.5", [
        "The tutorial now has pictures of the real app on its slides.",
    ]),
    ("1.3.4", [
        "New in Settings: Elkk's App Settings. Send this app's look to Elkk Launcher and ELKK Tweaks, or use theirs, with an option to keep in sync at start.",
        "The tutorial is now a dark glass box with a Skip button and more detail.",
    ]),
    ("1.3.3", [
        "New tutorial: Help, Tutorial shows how every part of Elkk Studio works, step by step.",
    ]),
    ("1.3.2", [
        "The installer and the app are now signed, so Windows shows the publisher instead of an unknown-publisher warning.",
    ]),
    ("1.3.1", [
        "A cleaner, flatter look with pill buttons and softer lines.",
        "New opening animation.",
        "Lighter on the CPU while Studio waits in the tray.",
    ]),
    ("1.3.0", [
        "Auto settings (Tools menu): checks your PC and your internet connection, then sets the best stream picture, bitrate and the fastest Twitch server.",
        "Follows your Elkk Launcher profile: switch it in Elkk Launcher and Studio switches to the linked profile.",
    ]),
    ("1.2.7", [
        "First-launch setup: pick your screen, microphone and clip shortcut, and connect Twitch or YouTube.",
        "A changelog on the Updates page, and a short note after each update.",
        "The app icon now has a white E with the record dot.",
    ]),
    ("1.2.6", [
        "Snapping in the preview works like OBS. Hold Ctrl to turn it off.",
        "Search shows suggestions while you type.",
        "The \"shortcut already used\" warning shows once.",
    ]),
    ("1.2.5", [
        "Settings opened from the hotbar show inside it.",
        "A new version found when the app starts installs by itself.",
    ]),
    ("1.2.4", ["Updating stops instant replay, recording or the stream for you, after asking."]),
    ("1.2.3", ["New full-screen hotbar (Alt+X) that stays on your main monitor."]),
    ("1.2.2", ["Fixed \"bad path\" when going live on YouTube.", "Shorter list of streaming services."]),
    ("1.2.1", ["Connect Twitch and YouTube without copying a stream key.", "Sounds on every control."]),
    ("1.2.0", ["Undo and redo with OBS shortcuts, import from OBS and Streamlabs, Updates page, new logo."]),
    ("1.1.0", ["Renamed to Elkk Studio, with updating from inside the app."]),
]


def since(seen: str, current: str) -> list[tuple[str, list[str]]]:
    """Versions to tell the user about: newer than the last one they saw, up to the one running.
    Nothing remembered (updated from before this note existed) = only the one running."""
    now, old = parse_version(current), parse_version(seen)
    if not old:
        return [(v, lines) for v, lines in CHANGES if parse_version(v) == now]
    return [(v, lines) for v, lines in CHANGES if old < parse_version(v) <= now]


def as_text(entries: list[tuple[str, list[str]]]) -> str:
    return "\n\n".join(f"{v}\n" + "\n".join(f"  •  {line}" for line in lines) for v, lines in entries)
