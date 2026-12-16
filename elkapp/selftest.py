"""`Elkk.exe --selftest <folder>`: check of the engine and the (hidden) window in the packaged app.
Writes <folder>\\selftest.json and <folder>\\ui.png."""
from __future__ import annotations

import json
import time
from pathlib import Path


def _window(core, out: Path) -> dict:
    """Builds the main window without showing it: finds missing Qt modules or data files in a packaged build."""
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    from .clips import Clips
    from .ui import theme
    from .ui.mainwindow import MainWindow

    app = QApplication.instance() or QApplication([])
    theme.apply(app, out / "data")
    clips = Clips(core)
    clips.update({"folder": str(out / "clips")})
    win = MainWindow(core, clips)
    win.resize(1360, 860)
    drawn = win.grab().save(str(out / "ui.png"))
    win.tray.hide()
    return {"font": "Poppins" in QFontDatabase.families(), "drawn": bool(drawn)}


def run(out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    res: dict = {"ok": False, "checks": {}}

    def done(code: int) -> int:
        res["ok"] = code == 0
        (out / "selftest.json").write_text(json.dumps(res, indent=2), "utf-8")
        return code

    try:
        from . import winutil
        from .core import Core
        from .settings import Store
        core = Core(Store(out / "data"))
        core.store["output"]["rec_path"] = str(out / "rec")
        core.start()
        E = core.engine
        res["checks"]["sdr_white_nits"] = E.lib.obs_get_video_sdr_white_level()
        res["checks"]["encoders"] = [e for e in ("obs_nvenc_h264_tex", "obs_x264", "obs_qsv11_v2") if e in E.types("encoder")]
        time.sleep(1.5)
        cap = E.get_source("Display Capture")
        res["checks"]["monitor_size"] = [E.lib.obs_source_get_width(cap), E.lib.obs_source_get_height(cap)] if cap else [0, 0]
        E.release(cap)
        ok, msg = core.start_record()
        res["checks"]["record_started"] = [ok, msg]
        t0 = time.time()
        while time.time() - t0 < 6:
            core.drain()
            time.sleep(0.1)
        core.stop_record()
        time.sleep(2)
        core.drain()
        files = [p for p in (out / "rec").glob("*.*") if p.is_file()]
        res["checks"]["recording_bytes"] = files[0].stat().st_size if files else 0
        ok, msg = core.start_replay_basic()
        res["checks"]["replay_started"] = [ok, msg]
        time.sleep(7)
        saved = core.replay.save() if core.replay_on else False
        time.sleep(3)
        core.stop_replay()
        time.sleep(1.5)
        clips = [p for p in (out / "rec").glob("Replay*.*")]
        res["checks"]["replay_saved"] = [bool(saved), clips[0].stat().st_size if clips else 0]
        res["checks"]["ui"] = _window(core, out)
        core.engine.fast_exit = True        # the process ends right after this (see main.py)
        core.shutdown()
        c = res["checks"]
        good = (c["sdr_white_nits"] > 0 and c["encoders"] and c["record_started"][0] and c["recording_bytes"] > 50_000 and c["replay_started"][0]
                and c["replay_saved"][1] > 50_000 and c["ui"]["font"] and c["ui"]["drawn"])
        return done(0 if good else 2)
    except Exception as e:  # noqa: BLE001
        import traceback
        res["error"] = traceback.format_exc()
        return done(1)
