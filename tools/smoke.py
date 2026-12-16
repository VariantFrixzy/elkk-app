"""Headless smoke test of the libobs layer: capture a display, record 10 s, save a replay clip,
build (without starting) a stream output. Run:  python tools/smoke.py [outdir]"""
import json
import os
import queue
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from elkapp import outputs as OUT  # noqa: E402
from elkapp.engine import Engine, VideoCfg  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="elkk-smoke-"))
out.mkdir(parents=True, exist_ok=True)
eng = Engine()
eng.start(VideoCfg(1920, 1080, 1920, 1080, 60))
ev: queue.Queue = queue.Queue()
print("modules:", {k: v for k, v in eng.modules.items()})
print("encoders:", [e for e in eng.types("encoder")])

scene = eng.create_scene("Scene")
ssrc = eng.scene_source(scene)
cap = eng.create_source("monitor_capture", "Display", {"monitor_id": eng.property_choices("monitor_capture", "monitor_id")[0][1], "method": 2, "capture_cursor": True})
item = eng.add_item(scene, cap)
desk = eng.create_source("wasapi_output_capture", "Desktop Audio", {"device_id": "default"})
eng.lib.obs_set_output_source(1, desk)
eng.switch_to(ssrc, animate=False)
time.sleep(2)
print("canvas fps", eng.stats()["fps"], "source size", eng.lib.obs_source_get_width(cap), eng.lib.obs_source_get_height(cap))

enc = OUT.pick_encoder(eng, "h264")
print("chosen encoder:", enc)
rec = OUT.Recorder(eng, ev, "Smoke rec")
rec.build(out / "test.mp4", enc, OUT.video_encoder_settings(enc, 12000, rc="CBR"), tracks=1, fmt="mp4")
assert rec.start(), "record start failed: " + rec.last_error
rb = OUT.ReplayBuffer(eng, ev, "Smoke replay")
rb.build(out, 10, enc, OUT.video_encoder_settings(enc, 12000), tracks=1, ext="mp4")
assert rb.start(), "replay start failed: " + rb.last_error
t0 = time.time()
while time.time() - t0 < 12:
    time.sleep(0.5)
print("replay save:", rb.save())
time.sleep(3)
print("replay files:", sorted(p.name for p in out.glob("Replay*.mp4")))
rec.stop()
time.sleep(3)
rb.stop()
time.sleep(1)
print("rec stats", rec.stats(), "fps", eng.stats())
st = OUT.Streamer(eng, ev, "Smoke stream")
st.build("Custom", "rtmp://127.0.0.1/live", "TESTKEY", enc, OUT.video_encoder_settings(enc, 6000, rc="CBR"))
print("stream output built:", bool(st.out))
while not ev.empty():
    print("event", ev.get())
for o in (rec, rb, st):
    o.destroy()
eng.lib.obs_set_output_source(1, None)
eng.lib.obs_sceneitem_release(item) if False else None
eng.release(desk); eng.release(cap); eng.lib.obs_scene_release(scene)
eng.shutdown()
for f in sorted(out.iterdir()):
    print("file", f.name, f.stat().st_size)
    if f.suffix == ".mp4":
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_name,width,height,r_frame_rate",
                            "-of", "json", str(f)], capture_output=True, text=True)
        print(r.stdout.replace("\n", " "))
