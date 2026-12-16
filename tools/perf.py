"""Measures Elkk App's own CPU and memory in three states. Usage: python tools/perf.py <outdir>
  A) window open, preview running, instant replay (NVENC) running
  B) same, window minimised (preview display paused)
  C) window hidden to tray
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from elkapp.clips import Clips  # noqa: E402
from elkapp.core import Core  # noqa: E402
from elkapp.settings import Store  # noqa: E402
from elkapp.ui import theme  # noqa: E402
from elkapp.ui.mainwindow import CpuMeter, MainWindow, rss_mb  # noqa: E402

res = {}


def sample(label, secs=15):
    m = CpuMeter()
    t0 = time.time()
    yield 0
    while time.time() - t0 < secs:
        yield 500
    res[label] = (m.percent(), rss_mb())
    print(f"{label}: CPU {res[label][0]:.2f}% of all cores, working set {res[label][1]:.0f} MB", flush=True)


def steps(win, core, clips):
    yield 2500
    clips.update({"folder": str(out / "clips"), "length": 30})
    win.do_action("replay")
    yield 4000
    print("replay on:", clips.replay_on, "| encoder:", clips.pick_encoder("h264"), flush=True)
    yield from sample("A window+preview+replay")
    win.showMinimized()
    yield 3000
    yield from sample("B minimised+replay")
    win.hide()
    yield 2000
    yield from sample("C tray+replay")
    st = core.stats()
    print(f"render fps {st['fps']:.1f}, frame ms {st['frame_ms']:.2f}, lagged {st['lagged']}/{st['frames']}", flush=True)
    win._quitting = True
    win.close()
    yield 100


def main():
    app = QApplication(sys.argv)
    theme.apply(app)
    app.setQuitOnLastWindowClosed(False)
    core = Core(Store(out / "data"))
    core.start()
    clips = Clips(core)
    win = MainWindow(core, clips)
    win.show()
    gen = steps(win, core, clips)

    def nxt():
        try:
            QTimer.singleShot(next(gen), nxt)
        except StopIteration:
            pass
    QTimer.singleShot(300, nxt)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
