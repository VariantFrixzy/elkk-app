"""Opens every dialog / panel with real libobs objects and fails on any Python exception. Usage: python tools/dialogtest.py <outdir>"""
import ctypes as C
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from elkapp.clips import Clips, ffmpeg_path  # noqa: E402
from elkapp.core import Core  # noqa: E402
from elkapp.settings import Store  # noqa: E402
from elkapp.ui import dialogs, theme  # noqa: E402
from elkapp.ui.editor import EditorWindow  # noqa: E402
from elkapp.ui.mainwindow import MainWindow  # noqa: E402
from elkapp.ui.props import PropertiesDialog  # noqa: E402
from elkapp.ui.settingsui import SettingsDialog  # noqa: E402

errors: list[str] = []
passed = 0


def hook(t, v, tb):
    errors.append("".join(traceback.format_exception(t, v, tb)))
    print("EXC", "".join(traceback.format_exception(t, v, tb)), flush=True)


sys.excepthook = hook


def modal(dlg, ms=400, what="dialog"):
    global passed
    n = len(errors)
    QTimer.singleShot(ms, dlg.reject)
    dlg.show()
    QApplication.processEvents()
    dlg.exec()
    if len(errors) == n:
        passed += 1
        print("PASS", what, flush=True)
    else:
        print("FAIL", what, flush=True)


def steps(win, core, clips):
    E = core.engine
    yield 1500
    modal(SettingsDialog(core, win), what="SettingsDialog")
    for tid, label, ok in dialogs.available_source_types(E):
        if not ok or tid in ("scene",):
            continue
        modal(dialogs.AddSourceDialog(E, tid, win), 200, f"AddSourceDialog {tid}")
    # properties for every source type that can be created without hardware
    for tid, label, ok in dialogs.available_source_types(E):
        if not ok or tid in ("scene", "group"):
            continue
        s = E.create_source(tid, E.unique_name("T " + tid), {})
        if s:
            modal(PropertiesDialog(E, s, f"Properties {tid}", win), 400, f"PropertiesDialog {tid}")
            E.lib.obs_source_remove(s)
            E.release(s)
        yield 50
    src = E.get_source("Display Capture")
    modal(dialogs.FiltersDialog(E, src, win), 400, "FiltersDialog")
    E.release(src)
    win.tree.setCurrentItem(win.tree.topLevelItem(0))
    win.tree.topLevelItem(0).setSelected(True)
    yield 300
    items = list(win.items.values())
    modal(dialogs.TransformDialog(E, items[0], win), 400, "TransformDialog")
    for fn in (win.t_reset, win.t_fit, win.t_stretch, win.t_center, lambda: win.t_rot(90), lambda: win.t_flip(True), lambda: win.t_flip(False)):
        n = len(errors)
        fn()
        global passed
        passed += len(errors) == n
    modal(dialogs.AdvancedAudioDialog(E, win), 400, "AdvancedAudioDialog")
    win.hotbar.open_bar()
    yield 600
    win.hotbar.close_bar()
    win.toast.show_msg("clip", "Clip saved", "test.mp4", False)
    yield 800
    win.clips_panel.refresh_library()
    win.about = win.about  # noqa: B018
    if ffmpeg_path():
        lib = clips.library()
        if lib:
            modal(EditorWindow(clips, lib[0]["name"], win), 800, "EditorWindow")
    else:
        print("SKIP EditorWindow (no ffmpeg on this PC yet)")
    win.add_scene.__call__ if False else None
    n = len(errors)
    win._fill_profiles()
    win._fill_collections()
    win._slow()
    win._tick()
    if len(errors) == n:
        passed += 1
        print("PASS menus/timers")
    win.quit()
    yield 300


def main():
    app = QApplication(sys.argv)
    theme.apply(app)
    app.setQuitOnLastWindowClosed(False)
    core = Core(Store(out / "data"))
    core.start()
    core.engine.fast_exit = True      # leave the way the app does (main.py)
    clips = Clips(core)
    win = MainWindow(core, clips)
    win.show()
    gen = steps(win, core, clips)

    def nxt():
        try:
            QTimer.singleShot(next(gen), nxt)
        except StopIteration:
            pass
        except Exception:  # noqa: BLE001
            hook(*sys.exc_info())
            win._quitting = True
            win.close()
    QTimer.singleShot(300, nxt)
    rc = app.exec()
    print(f"\n{passed} passed, {len(errors)} exceptions, rc={rc}")
    return 1 if errors or rc else 0


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    k = C.windll.kernel32            # same as main.py: ExitProcess runs DLL teardown, which can crash
    k.GetCurrentProcess.restype = C.c_void_p
    k.TerminateProcess.argtypes = [C.c_void_p, C.c_uint]
    k.TerminateProcess(k.GetCurrentProcess(), rc)
