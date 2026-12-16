"""End-to-end UI test: real MainWindow, real libobs. Usage: python tools/uitest.py <outdir>

Steps: launch, preview renders, add a colour source, studio mode, instant replay -> save clip,
10 s recording, stream output build, clean shutdown. Prints PASS/FAIL lines and exits 0 only if all pass.
"""
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from elkapp.clips import Clips  # noqa: E402
from elkapp.core import Core  # noqa: E402
from elkapp.settings import Store  # noqa: E402
from elkapp.ui import theme  # noqa: E402
from elkapp.ui.mainwindow import MainWindow  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, info: str = "") -> None:
    results.append((name, bool(ok), info))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{info}]" if info else ""), flush=True)


def shot(win, name: str) -> None:
    win.raise_()
    win.activateWindow()
    QApplication.processEvents()
    g = win.frameGeometry()
    pm = QGuiApplication.primaryScreen().grabWindow(0, g.x(), g.y(), g.width(), g.height())   # desktop grab: includes the D3D preview
    pm.save(str(out / f"{name}.png"))


def steps(win: MainWindow, core: Core, clips: Clips):
    E = core.engine
    yield 3000
    shot(win, "01-launch")
    sc = E.get_source(core.scene_name)
    check("scene exists", bool(sc), core.scene_name)
    E.release(sc)
    check("display capture size", E.lib.obs_source_get_width(E.get_source("Display Capture")) > 0)
    # colour source
    src = E.get_source(core.scene_name)
    scene = E.scene_of(src)
    col = E.create_source("color_source_v3", "Test Colour", {"color": 0xFF3366CC, "width": 640, "height": 240})
    check("colour source created", bool(col))
    item = E.add_item(scene, col)
    E.set_item_xform(item, x=100, y=100)
    E.release(col)
    E.release(src)
    win.refresh_sources()
    check("sources tree populated", win.tree.topLevelItemCount() >= 2, str(win.tree.topLevelItemCount()))
    win.tree.setCurrentItem(win.tree.topLevelItem(0))
    yield 1500
    # mouse drag in the preview moves the selected item
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    prev = win.edit_prev
    sc, ox, oy, _, _ = prev._layout()
    dpr = prev.devicePixelRatioF()
    p0 = QPoint(int((ox + (100 + 320) * sc) / dpr), int((oy + (100 + 120) * sc) / dpr))
    before = E.item_xform(item)["x"]
    QTest.mousePress(prev, Qt.LeftButton, pos=p0)
    for k in range(1, 9):
        QTest.mouseMove(prev, p0 + QPoint(12 * k, 5 * k))
        QApplication.processEvents()
    QTest.mouseRelease(prev, Qt.LeftButton, pos=p0 + QPoint(96, 40))
    after = E.item_xform(item)["x"]
    check("drag moves item in preview", abs(after - before) > 20, f"{before:.0f} -> {after:.0f}")
    shot(win, "02-source-added")
    # studio mode
    win.studio_act.setChecked(True)
    yield 1500
    check("studio mode on", core.studio and win.prog_prev.isVisible())
    shot(win, "03-studio")
    core.add_scene("Second")
    win.refresh_scenes()
    win.set_scene("Second")
    win.take_preview()
    yield 1500
    check("transition took scene", core.scene_name == "Second", core.scene_name)
    win.studio_act.setChecked(False)
    win.set_scene("Scene")
    yield 800
    # instant replay -> clip
    clips.update({"folder": str(out / "clips"), "length": 10})
    win.do_action("replay")
    yield 1500
    check("instant replay started", clips.replay_on)
    yield 12000
    win.do_action("save")
    yield 5000
    lib = clips.library()
    check("clip saved", len(lib) >= 1, str(len(lib)))
    if lib:
        p = clips.path_of(lib[0]["name"])
        check("clip file size", p.exists() and p.stat().st_size > 100_000, f"{p.name} {p.stat().st_size if p.exists() else 0}")
    shot(win, "04-after-clip")
    win.do_action("replay")
    yield 2500
    check("instant replay stopped", not clips.replay_on)
    # recording
    core.store["output"]["rec_path"] = str(out / "rec")
    ok, msg = core.start_record()
    check("recording started", ok, msg)
    yield 10000
    core.stop_record()
    yield 2500
    files = list((out / "rec").glob("*.*"))
    check("10 s recording file", bool(files) and files[0].stat().st_size > 500_000,
          f"{files[0].name} {files[0].stat().st_size}" if files else "none")
    # stream output (built, not connected to anything real)
    core.store["stream"].update({"service": "Custom", "server": "rtmp://127.0.0.1:1/live"})
    core.store.set_stream_key("test-key-not-real")
    ok, msg = core.start_stream()
    check("stream output builds", core.stream is not None, f"{ok} {msg}")
    yield 1500
    core.stop_stream()
    yield 1500
    check("cpu meter reads > 0", float(win.lab_cpu.text().split()[1].rstrip("%")) > 0, win.lab_cpu.text())
    shot(win, "05-final")
    win.quit()
    yield 500


def main() -> int:
    app = QApplication(sys.argv)
    theme.apply(app)
    app.setQuitOnLastWindowClosed(False)
    store = Store(out / "data")
    core = Core(store)
    core.start()
    core.engine.fast_exit = True      # leave the way the app does (main.py)
    clips = Clips(core)
    win = MainWindow(core, clips)
    win.show()
    gen = steps(win, core, clips)

    def nxt() -> None:
        try:
            ms = next(gen)
            QTimer.singleShot(ms, nxt)
        except StopIteration:
            pass
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            check("test script", False, "exception")
            win._quitting = True
            win.close()
    QTimer.singleShot(500, nxt)
    rc = app.exec()
    bad = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(bad)}/{len(results)} passed, exit code {rc}", flush=True)
    return 1 if bad or rc else 0


if __name__ == "__main__":
    sys.exit(main())
