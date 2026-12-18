"""Elkk Studio entry point."""
from __future__ import annotations

import ctypes as C
import faulthandler
import logging
import logging.handlers
import os
import sys
from pathlib import Path


def _log_setup() -> Path:
    from .engine import data_dir
    d = data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    path = d / "elkk.log"
    h = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[h])
    try:
        faulthandler.enable(open(d / "crash.log", "a"))
    except Exception:  # noqa: BLE001
        pass
    return path


def _single_instance():
    k = C.windll.kernel32
    h = k.CreateMutexW(None, False, "Local\\ElkkAppSingleInstance")
    if k.GetLastError() == 183:      # ERROR_ALREADY_EXISTS
        return None
    return h


def _end_process(rc: int) -> None:
    """State is saved and all outputs are stopped. ExitProcess would run DLL detach code while libobs capture threads
    are still alive (rare access violation), so end the process directly."""
    k = C.windll.kernel32
    k.GetCurrentProcess.restype = C.c_void_p
    k.TerminateProcess.argtypes = [C.c_void_p, C.c_uint]
    k.TerminateProcess(k.GetCurrentProcess(), rc & 0xFFFFFFFF)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    _log_setup()
    log = logging.getLogger("elkk")
    if "--selftest" in argv:
        from . import selftest
        i = argv.index("--selftest")
        rc = selftest.run(Path(argv[i + 1] if len(argv) > i + 1 else "selftest-out").resolve())
        logging.shutdown()
        _end_process(rc)
        return rc
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    app.setApplicationName("Elkk Studio")
    app.setOrganizationName("Elkk")
    from .ui import theme
    from .ui.mainwindow import MainWindow, app_icon
    theme.apply(app)
    app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(False)

    mutex = _single_instance()
    if mutex is None:
        QMessageBox.information(None, "Elkk Studio", "Elkk Studio is already running. Look for it in the system tray.")
        return 0

    from .clips import Clips
    from .core import Core
    from . import winutil
    core = Core()
    try:
        core.start()
    except Exception as e:  # noqa: BLE001
        log.exception("start failed")
        QMessageBox.critical(None, "Elkk Studio", f"The video engine failed to start:\n\n{e}")
        return 1
    core.engine.fast_exit = True
    clips = Clips(core)
    win = MainWindow(core, clips)
    ui = core.store["ui"]
    winutil.chosen_priority = ui.get("priority") or ("low" if ui.get("low_priority") else "normal")
    winutil.set_priority(False)
    win.start_link()
    if "--minimized" not in argv:
        if "--autoquit" not in argv:
            from .ui import intro
            intro.play(win)         # shows the window with the opening animation
            QTimer.singleShot(1900, win, win.greet)
        else:
            win.show()
    else:
        win.hide()
    if "--autoquit" in argv:        # test hook: exit cleanly after N seconds
        i = argv.index("--autoquit")
        QTimer.singleShot(int(float(argv[i + 1]) * 1000), win.quit)
    if getattr(sys, "frozen", False):      # packaged app: look for a new version shortly after start, then daily
        def look_for_update() -> None:
            if core.store["ui"].get("check_updates", True):
                win.check_updates()
        QTimer.singleShot(8000, win, look_for_update)
        daily = QTimer(win)
        daily.timeout.connect(look_for_update)
        daily.start(24 * 3600 * 1000)
    if clips.s.get("replay"):
        QTimer.singleShot(1500, lambda: win.do_action("replay") if not clips.replay_on else None)
    rc = app.exec()
    log.info("exit %s", rc)
    logging.shutdown()
    _end_process(rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
