"""Splits release files into <20 MiB parts for Cloudflare Pages (25 MiB per-file limit) and writes a manifest the site's
worker (/download/elkk-app) uses to stream them back as one file.

  python tools/split_for_site.py <website\\downloads\\elkk-app> <version>
"""
import hashlib
import json
import shutil
import sys
from pathlib import Path

PART = 20 * 1024 * 1024
root = Path(__file__).resolve().parents[1]
dest = Path(sys.argv[1]).resolve()
ver = sys.argv[2]
dest.mkdir(parents=True, exist_ok=True)

JOBS = {
    "installer": (root / "dist" / "Elkk-Studio-Setup.exe", f"Elkk-Studio-Setup-{ver}.exe"),
    "portable": (root / "dist" / f"Elkk-Studio-{ver}-portable.zip", f"Elkk-Studio-{ver}-portable.zip"),
}
manifests = {}
for key, (src, name) in JOBS.items():
    data = src.read_bytes()
    parts = []
    for i in range(0, len(data), PART):
        pn = f"{name}.part{i // PART + 1}"
        (dest / pn).write_bytes(data[i:i + PART])
        parts.append({"path": f"/downloads/elkk-app/{pn}", "size": min(PART, len(data) - i)})
    manifests[key] = {"version": ver, "name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "parts": parts}
    (dest / f"{key}.json").write_text(json.dumps(manifests[key], indent=1), "utf-8")
    print(key, name, len(data), "bytes in", len(parts), "parts, sha256", manifests[key]["sha256"])
shutil.copy2(root / "dist" / f"Elkk-Studio-{ver}-source.zip", dest / f"Elkk-Studio-{ver}-source.zip")
(dest / "release.json").write_text(json.dumps({"version": ver, "installer": manifests["installer"]["size"],
                                               "portable": manifests["portable"]["size"],
                                               "sha256": manifests["installer"]["sha256"]}, indent=1), "utf-8")
