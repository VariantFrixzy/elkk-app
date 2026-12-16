"""Exports a clip in every format and renders one editor timeline with FFmpeg. Usage: python tools/exporttest.py <clips folder with at least one clip>"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elkapp.clips import Clips, ffmpeg_path  # noqa: E402
from elkapp.core import Core  # noqa: E402
from elkapp.editor import Editor  # noqa: E402
from elkapp.settings import Store  # noqa: E402

folder = Path(sys.argv[1]).resolve()
core = Core(Store(Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else folder.parent / "exp_data"))
core.start()
clips = Clips(core)
clips.update({"folder": str(folder)})
bad = 0
lib = clips.library()
assert lib, "no clips in folder"
name = next(c["name"] for c in lib if c["name"].endswith(".mp4") and "trimmed" not in c["name"] and "TikTok" not in c["name"])
print("ffmpeg:", ffmpeg_path())
for fmt in ("mp4", "tiktok", "webm", "gif", "mp3"):
    ok, msg = clips.export(name, fmt, 1.0, 4.0)
    print(("PASS" if ok else "FAIL"), "export", fmt, msg)
    bad += not ok
ed = Editor(clips)
spec = {"segments": [{"name": name, "in": 1, "out": 5, "speed": 1.5}], "aspect": "9:16", "res": 720, "fps": 30,
        "titles": [{"text": "Elkk test", "start": 0, "end": 2}], "format": "mp4"}
ok, msg = ed.render(spec)
print("editor render started:", ok, msg)
t0 = time.time()
while ed.job["state"] == "running" and time.time() - t0 < 120:
    time.sleep(0.5)
print(("PASS" if ed.job["state"] == "done" else "FAIL"), "editor render", ed.job)
bad += ed.job["state"] != "done"
core.engine.fast_exit = True
core.shutdown()
sys.exit(1 if bad else 0)
