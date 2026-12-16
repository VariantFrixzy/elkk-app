"""Assemble the trimmed libobs runtime Elkk App ships with, from an official OBS Studio install.

    python tools/make_runtime.py [OBS_INSTALL_DIR] [--dev]

Result: ./runtime/{bin,plugins,data}. OBS Studio is GPL-2.0-or-later; its source is at
https://github.com/obsproject/obs-studio (tag 33.0.3). Qt DLLs, the OBS frontend, the browser
plugin (CEF, ~400 MB), websocket/scripting and all .pdb files are left out on purpose.
--dev also copies the helper exes next to the real python.exe (undo: --undev): libobs looks them up
next to the host executable, and in a packaged app that is Elkk.exe.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGINS = ["win-capture", "win-wasapi", "win-dshow", "obs-ffmpeg", "obs-nvenc", "obs-x264", "obs-outputs",
           "rtmp-services", "obs-filters", "obs-transitions", "text-freetype2", "image-source", "obs-text",
           "obs-qsv11", "obs-webrtc"]
BIN_SKIP = ("Qt6", "obs64", "obs-frontend-api", "obs-scripting", "lua51", "libobs-opengl")
HELPERS = ("obs-ffmpeg-mux.exe", "obs-nvenc-test.exe", "obs-amf-test.exe", "obs-qsv-test.exe")


def main() -> None:
    if "--undev" in sys.argv:
        for h in HELPERS:
            (Path(sys.base_prefix) / h).unlink(missing_ok=True)
        return
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src = Path(args[0] if args else r"C:\Program Files\obs-studio")
    out = ROOT / "runtime"
    if out.exists():
        shutil.rmtree(out)
    (out / "bin").mkdir(parents=True)
    for f in (src / "bin" / "64bit").iterdir():
        if f.is_file() and f.suffix.lower() in (".dll", ".exe") and not f.name.startswith(BIN_SKIP):
            shutil.copy2(f, out / "bin" / f.name)
    for name in PLUGINS:
        d = src / "core" / name
        if not d.exists():
            print("missing plugin", name)
            continue
        dest = out / "plugins" / name
        shutil.copytree(d, dest, ignore=shutil.ignore_patterns("*.pdb"))
        # keep only the English strings (the app UI is English); saves ~10 MB
        for loc in dest.rglob("locale"):
            for f in loc.glob("*.ini"):
                if f.name not in ("en-US.ini",):
                    f.unlink()
    shutil.copytree(src / "data" / "libobs", out / "data" / "libobs")
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(f"runtime ready: {size / 1e6:.0f} MB in {out}")
    if "--dev" in sys.argv:
        for h in HELPERS:
            shutil.copy2(out / "bin" / h, Path(sys.base_prefix) / h)
        print("helpers copied next to", Path(sys.base_prefix) / "python.exe", "(delete them again with --undev)")


if __name__ == "__main__":
    main()
