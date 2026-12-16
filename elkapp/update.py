"""Updating from inside the app: ask GitHub for the newest release, download its installer, check it and run it.
Nothing is sent but the request itself. With automatic checks on, a new version found as the app loads is
installed once without asking; otherwise the user is asked."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

REPO = "https://github.com/VariantFrixzy/elkk-app"
PAGE = REPO + "/releases/latest"
API = "https://api.github.com/repos/VariantFrixzy/elkk-app/releases/latest"
ASSET = "Elkk-Studio-Setup.exe"
MAX_BYTES = 400 * 1024 * 1024


def parse_version(text: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(text).strip().lstrip("vV").split("."))
    except ValueError:
        return ()


def newer(release: dict, current: str) -> dict | None:
    """What to download if this release is newer than `current` and its installer can be checked, else None."""
    version = parse_version(release.get("tag_name", ""))
    if release.get("draft") or release.get("prerelease") or not version or version <= parse_version(current):
        return None
    for a in release.get("assets", []):
        url, digest = str(a.get("browser_download_url", "")), str(a.get("digest") or "")
        if a.get("name") == ASSET and url.startswith(REPO + "/releases/download/") and digest.startswith("sha256:"):
            return {"version": ".".join(map(str, version)), "url": url, "sha256": digest[7:].lower(), "size": int(a.get("size", 0))}
    return None


def _open(url: str, timeout: float = 20):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Elkk-Studio"}), timeout=timeout)


def check(current: str) -> dict | None:
    """Raises OSError or ValueError if GitHub cannot be reached or answers with something else."""
    with _open(API) as r:
        return newer(json.load(r), current)


def download(info: dict, progress=None, folder: Path | None = None) -> Path:
    """The installer, only if it matches the checksum GitHub lists for it."""
    path = (folder or Path(tempfile.mkdtemp(prefix="elkk-update-"))) / ASSET
    done, sha = 0, hashlib.sha256()
    try:
        with _open(info["url"]) as r, open(path, "wb") as f:
            total = info.get("size") or int(r.headers.get("Content-Length") or 0)
            while chunk := r.read(256 * 1024):
                done += len(chunk)
                if done > MAX_BYTES:
                    raise ValueError("The download is far too big.")
                sha.update(chunk)
                f.write(chunk)
                if progress and total:
                    progress(min(100, done * 100 // total))
        if sha.hexdigest() != info["sha256"]:
            raise ValueError("The download is damaged or was changed (checksum mismatch).")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def installed() -> bool:
    """Installed with the installer (not the portable zip, not run from source): only then can it replace itself."""
    return bool(getattr(sys, "frozen", False)) and (Path(sys.executable).parent / "unins000.exe").exists()


def run_installer(path: Path) -> None:
    """Start it and return; the caller then quits the app so its files can be replaced."""
    subprocess.Popen([str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/RELAUNCH=1",
                      f"/LOG={path.with_suffix('.log')}"], close_fds=True)     # says why, if an update does not apply
