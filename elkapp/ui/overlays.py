"""In-game overlays: the clip pop-up (never takes focus, hidden from capture) and the full-screen hotbar."""
from __future__ import annotations

import ctypes as C
import logging
import os

from PySide6.QtCore import QEasingCurve, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QToolButton,
                               QVBoxLayout, QWidget)

from .. import winutil
from .smooth import Anim
from .looks import look
from .settingsui import SettingsDialog
from .widgets import button, icon

log = logging.getLogger("elkk")
RED = "#f07a7a"
W, H, MARGIN, HOLD_MS = 340, 70, 22, 3000


def play_sound(error: bool = False) -> None:
    if look["performance_mode"]:
        return
    try:
        import winsound
        winsound.PlaySound("SystemHand" if error else "SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)
    except Exception:  # noqa: BLE001
        pass


def _no_focus(w: QWidget, click_through: bool) -> None:
    u = C.windll.user32
    hwnd = int(w.winId())
    GWL_EXSTYLE = -20
    style = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
    want = style | 0x80 | 0x08000000 | 0x8 | (0x80000 | 0x20 if click_through else 0)
    u.SetWindowLongW(hwnd, GWL_EXSTYLE, want)
    try:
        u.SetWindowDisplayAffinity(hwnd, 0x11)       # WDA_EXCLUDEFROMCAPTURE: never ends up in a clip
    except Exception:  # noqa: BLE001
        pass


def _topmost(w: QWidget) -> None:
    u = C.WinDLL("user32")
    u.SetWindowPos.argtypes = [C.c_void_p, C.c_void_p] + [C.c_int] * 4 + [C.c_uint]      # -1 must be pointer sized
    u.SetWindowPos(int(w.winId()), C.c_void_p(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)


class ClipToast(QWidget):
    def __init__(self, pos=lambda: "top-left", enabled=lambda: True) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_AlwaysStackOnTop)
        self.resize(W, H)
        self.pos_fn, self.enabled = pos, enabled
        self.kind, self.title, self.sub, self.error = "clip", "", "", False
        self.anim = Anim(self)
        self.anim.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))
        self.anim.done.connect(self._gone)
        self.slide = Anim(self)
        self.slide.valueChanged.connect(self.move)
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self._out)
        self._styled = False

    def warm(self) -> None:
        """Create the window now (invisible) so showing it later in a game never has to make one."""
        self.setWindowOpacity(0.0)
        self.move(-4000, -4000)
        self.show()
        _no_focus(self, True)
        self._styled = True

    def show_msg(self, kind: str, title: str, sub: str = "", error: bool = False) -> bool:
        """False = can't be seen (exclusive fullscreen) or off: a sound was played, caller should use another notice."""
        if not self.enabled():
            return False
        if winutil.exclusive_fullscreen():
            play_sound(error)
            return False
        self.kind, self.title, self.sub, self.error = kind, title, sub, error
        scr = QGuiApplication.primaryScreen().geometry()
        p = self.pos_fn() or "top-left"
        left, top = "left" in p, "top" in p
        bx = scr.x() + (MARGIN if left else scr.width() - W - MARGIN)
        by = scr.y() + (MARGIN if top else scr.height() - H - MARGIN - 48)
        d = 18 if left else -18
        if not self._styled:
            self.warm()
        self.hide_timer.stop()
        self.slide.halt()
        self.anim.halt()
        fx, ms = look["fx_toast"], look.anim(130)
        dy = {"rise": 18, "drop": -18, "bounce": -40}.get(fx, 0)
        if fx not in ("", "left", "right"):
            d = 0
        d = {"left": 60, "right": -60}.get(fx, d)
        self.move(bx - d, by + dy)
        self.setWindowOpacity(0.0)
        self.update()
        self.show()
        user32 = C.windll.user32
        user32.SetWindowPos(int(self.winId()), -1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)     # topmost, no activate
        if not ms or fx == "none":
            self.move(bx, by)
            self.setWindowOpacity(0.96)
            self.hide_timer.start(HOLD_MS)
            return True
        self.anim.setDuration(ms)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(0.96)
        self.anim.play()
        self.slide.setDuration(ms * (3 if fx == "bounce" else 2 if fx == "pop" else 1))
        self.slide.setEasingCurve({"bounce": QEasingCurve.OutBounce, "pop": QEasingCurve.OutBack}.get(fx, QEasingCurve.OutCubic))
        self.slide.setStartValue(QPoint(bx - d, by + dy))
        self.slide.setEndValue(QPoint(bx, by))
        self.slide.play()
        self.hide_timer.start(HOLD_MS)
        return True

    def _out(self) -> None:
        self.anim.halt()
        self.anim.setDuration(200)
        self.anim.setStartValue(self.windowOpacity())
        self.anim.setEndValue(0.0)
        self.anim.play()

    def _gone(self) -> None:
        if self.windowOpacity() < 0.05:
            self.move(-4000, -4000)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = look.colors()
        BG, LINE, TEXT, MUTED, fam = c["panel"], c["line2"], c["text"], c["muted"], look.font_family()
        acc = QColor(RED if self.error else c["accent"])
        path = QPainterPath()
        path.addRoundedRect(1, 1, W - 2, H - 2, 14, 14)
        p.fillPath(path, QColor(LINE))
        inner = QPainterPath()
        inner.addRoundedRect(2, 2, W - 4, H - 4, 13, 13)
        p.fillPath(inner, QColor(BG))
        p.fillRect(2, 16, 3, H - 32, acc)
        bgc = QColor(BG)
        tint = QColor(int(bgc.red() + (acc.red() - bgc.red()) * .22), int(bgc.green() + (acc.green() - bgc.green()) * .22),
                      int(bgc.blue() + (acc.blue() - bgc.blue()) * .22))
        p.setPen(Qt.NoPen)
        p.setBrush(tint)
        p.drawEllipse(18, 15, 40, 40)
        self._icon(p, 38, 35, acc)
        tf, sf = QFont(fam, 11, QFont.DemiBold), QFont(fam, 9)
        room = W - 72 - 16
        p.setPen(QColor(TEXT))
        p.setFont(tf)
        p.drawText(QRect(72, 8 if self.sub else 18, room - 30, 26), Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(tf).elidedText(self.title, Qt.ElideRight, room - 30))
        if self.sub:
            p.setPen(QColor(MUTED))
            p.setFont(sf)
            p.drawText(QRect(72, 34, room, 22), Qt.AlignVCenter | Qt.AlignLeft, QFontMetrics(sf).elidedText(self.sub, Qt.ElideRight, room))
        p.setPen(QColor(MUTED))
        p.setFont(QFont(fam, 7, QFont.Bold))
        p.drawText(QRect(W - 130, 6, 116, 14), Qt.AlignRight | Qt.AlignVCenter, "ELKK STUDIO")

    def _icon(self, p: QPainter, x: int, y: int, col: QColor) -> None:
        k = self.kind
        pen = QPen(col, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        if k == "record":
            p.setBrush(QColor(RED))
            p.setPen(Qt.NoPen)
            p.drawEllipse(x - 7, y - 7, 14, 14)
        elif k == "replay":
            p.setBrush(col)
            p.setPen(Qt.NoPen)
            path = QPainterPath()
            path.moveTo(x - 5, y - 8)
            path.lineTo(x - 5, y + 8)
            path.lineTo(x + 8, y)
            p.fillPath(path, col)
        elif k == "off":
            p.setBrush(col)
            p.setPen(Qt.NoPen)
            p.drawRect(x - 6, y - 7, 4, 14)
            p.drawRect(x + 2, y - 7, 4, 14)
        elif k == "error":
            p.setPen(pen)
            p.drawLine(x - 6, y - 6, x + 6, y + 6)
            p.drawLine(x - 6, y + 6, x + 6, y - 6)
        else:
            p.setPen(pen)
            p.drawPolyline([QPoint(x - 8, y + 1), QPoint(x - 2, y + 7), QPoint(x + 9, y - 6)])


# key, title, icon. Every tile but Screenshot opens a panel under the row.
TILES = (("replay", "Instant Replay", "replay"), ("record", "Record", "record"), ("live", "Go Live", "stream"),
         ("shot", "Screenshot", "camera"), ("mic", "Microphone", "mic"), ("gallery", "Gallery", "clips"),
         ("settings", "Settings", "settings"))


class Hotbar(QWidget):
    """ShadowPlay-style overlay on the main monitor only: a row of tiles with a panel under it.

    It only fades (never slides), so no part of it can show up on another monitor. The gallery, mic and clip
    settings are the main window's own widgets, borrowed while shown, so the two can never disagree.
    """

    def __init__(self, win) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.win, self.c, self.act = win, win.clips, win.do_action
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.anim = Anim(self)
        self.anim.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))
        self.anim.done.connect(self._faded)
        self._closing = False
        self.current = ""
        self._give_back = None
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)
        self._build()

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        v = QVBoxLayout(self)
        v.setContentsMargins(40, 28, 40, 28)
        v.setSpacing(18)
        head = QHBoxLayout()
        self.title = QLabel()
        head.addWidget(self.title)
        head.addStretch()
        self.foot = QLabel()
        self.foot.setObjectName("dim")
        head.addWidget(self.foot)
        head.addWidget(button("Close", kind="ghost", on=self.close_bar))
        v.addLayout(head)
        line = QHBoxLayout()
        line.setSpacing(12)
        line.addStretch()
        self.tiles: dict[str, QToolButton] = {}
        for key, _text, _ico in TILES:
            b = QToolButton()
            b.setObjectName("tile")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setFixedSize(138, 118)
            b.clicked.connect(lambda _=False, k=key: self._tile(k))
            line.addWidget(b)
            self.tiles[key] = b
        line.addStretch()
        v.addLayout(line)
        self.panel = QFrame()
        self.panel.setObjectName("panel")
        self.pv = QVBoxLayout(self.panel)
        self.pv.setContentsMargins(14, 14, 14, 14)
        self.actions = QHBoxLayout()
        self.pv.addLayout(self.actions)
        self.holder = QVBoxLayout()
        self.pv.addLayout(self.holder, 1)
        mid = QHBoxLayout()
        mid.addStretch()
        mid.addWidget(self.panel)
        mid.addStretch()
        v.addLayout(mid, 1)
        self.below = QWidget()                  # takes the space when the open panel is a short one
        v.addWidget(self.below, 1)
        self.panel.hide()

    def _style(self) -> None:
        c = look.colors()
        self.setStyleSheet(
            f"QToolButton#tile{{background:{c['panel']};border:1px solid {c['line']};border-radius:14px;color:{c['text']};padding:12px 4px;}}"
            f"QToolButton#tile:hover{{background:{c['panel2']};border-color:{c['accent']};}}"
            f"QToolButton#tile:checked{{background:{c['panel2']};border:2px solid {c['accent']};}}"
            f"QFrame#panel{{background:{c['side']};border:1px solid {c['line']};border-radius:16px;}}")
        self.title.setText(f"<span style='color:{c['accent']};font-size:20pt;font-weight:700'>ELKK</span> "
                           "<span style='color:#ffffff;font-size:20pt;font-weight:700'>STUDIO</span>")

    def refresh(self) -> None:
        c, st = look.colors(), self.c.status()
        live = self.win.core.streaming
        muted = bool(self.c.s.get("mic_muted")) or not self.c.s.get("mic")
        states = {"replay": "On" if st["replay"] else "Off", "record": "Recording" if st["recording"] else "Off",
                  "live": "LIVE" if live else "Off"}        # mic: just its name, the lit icon says it is on
        on = {"replay": st["replay"], "record": st["recording"], "live": live, "mic": not muted}
        for key, text, ico in TILES:
            b = self.tiles[key]
            b.setText(f"{text}\n{states.get(key, '')}")
            b.setIcon(icon(ico, RED if key in ("record", "live") and on[key] else c["accent"] if on.get(key) else c["text"], 36))
            b.setIconSize(QSize(36, 36))
            b.setChecked(key == self.current)
        hk = self.c.s["hotkeys"]
        self.foot.setText(f"{winutil.pretty(hk.get('hotbar', ''))} or Esc to close")
        if self.current == "replay":
            self._replay.setText("Turn off" if st["replay"] else "Turn on")
            self._save.setText(f"Save last {self.c.effective()['length']} s   [{winutil.pretty(hk['save'])}]")
            self._save.setEnabled(bool(st["replay"]))
        elif self.current == "record":
            self._rec.setText(("Stop recording" if st["recording"] else "Start recording") + f"   [{winutil.pretty(hk['record'])}]")
        elif self.current == "live":
            self._live.setText("End stream" if live else "Go live")
        elif self.current == "mic":
            self._mute.setText("Unmute mic" if self.c.s.get("mic_muted") else "Mute mic")

    # ------------------------------------------------------------------ panels
    def _tile(self, key: str) -> None:
        if key == "shot":
            self.close_bar(now=True)
            QTimer.singleShot(120, lambda: self.act("screenshot"))
            return
        self.open_panel("" if key == self.current else key)

    def open_panel(self, key: str) -> None:
        self._return()
        while self.actions.count():
            w = self.actions.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        self.current = key
        if key:
            self.actions.addStretch()
            {"replay": self._replay_panel, "record": self._record_panel, "live": self._live_panel,
             "mic": self._mic_panel, "gallery": self._gallery_panel, "settings": self._settings_panel}[key]()
            self.actions.addStretch()
        self._size_panel({"gallery": 1040, "settings": 1100}.get(key, 660), tall=key in ("mic", "gallery", "settings"))
        self.panel.setVisible(bool(key))
        self.refresh()

    def _add(self, text: str, on, kind: str = "") -> QPushButton:
        b = button(text, kind=kind, on=on)
        b.setMinimumHeight(40)
        self.actions.addWidget(b)
        return b

    def _do(self, a: str) -> None:
        self.act(a)
        QTimer.singleShot(250, self.refresh)

    def _replay_panel(self) -> None:
        from .clipsui import LENGTHS
        self._replay = self._add("", lambda: self._do("replay"), "primary")
        self._save = self._add("", lambda: self._do("save"))
        box = QComboBox()
        for n in LENGTHS:
            box.addItem(f"{n} s" if n < 60 else f"{n // 60} min", n)
        box.setCurrentIndex(max(0, box.findData(int(self.c.s["length"]))))
        box.currentIndexChanged.connect(lambda i: (self.c.update({"length": box.itemData(i)}), self.refresh()))
        self.actions.addWidget(box)

    def _record_panel(self) -> None:
        self._rec = self._add("", lambda: self._do("record"), "primary")
        self._add("Open clips folder", lambda: os.startfile(str(self.c.folder())))

    def _live_panel(self) -> None:
        self._live = self._add("", lambda: self._do("stream"), "primary")
        self._add("Stream settings", lambda: self.show_app_settings(1))

    def show_app_settings(self, row: int) -> None:
        """The Settings window, inside the panel: a separate window ended up under the overlay and blocked it."""
        self._return()
        d = SettingsDialog(self.win.core, self.panel)
        d.setWindowFlags(Qt.Widget)
        d.nav.setCurrentRow(row)
        d.applied.connect(lambda *changed: d.show_applied(self.win._settings_applied(*changed)))

        def closed(_result: int) -> None:          # OK or Cancel: back to what the tile showed before
            self.open_panel(self.current)
        d.finished.connect(closed)

        def back() -> None:
            d.finished.disconnect(closed)
            d.done(0)                               # also cancels a sign-in that is still waiting
            d.deleteLater()
        self._size_panel(1000, tall=True)
        self._borrow(d, back)

    def _size_panel(self, width: int, tall: bool) -> None:
        self.panel.setFixedWidth(min(QGuiApplication.primaryScreen().geometry().width() - 80, width))
        self.below.setVisible(not tall)
        self.layout().setStretch(2, 1 if tall else 0)

    def _borrow(self, widget, give_back) -> None:
        self.holder.addWidget(widget)
        widget.show()
        self._give_back = give_back

    def _return(self) -> None:
        if self._give_back:
            give_back, self._give_back = self._give_back, None
            give_back()

    def _mic_panel(self) -> None:
        self._mute = self._add("", lambda: self._do("mic_mute"), "primary")
        self._add("All audio devices", lambda: self.show_app_settings(3))
        card, col = self.win.clips_panel.sound_card, self.win.clips_panel.sound_column
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(card)
        card.show()

        def back() -> None:
            col.insertWidget(0, scroll.takeWidget())
            card.show()
            scroll.deleteLater()
        self._borrow(scroll, back)

    def _gallery_panel(self) -> None:
        panel = self.win.clips_panel
        panel.refresh_library()

        def back() -> None:
            panel._block_order = []             # relayout() then puts every block back in the user's order
            panel.relayout()
        self._borrow(panel.block_widgets["library"], back)

    def _settings_panel(self) -> None:
        self._add("Stream, video and audio settings", lambda: self.show_app_settings(0), "primary")
        self._add("Open Elkk Studio", self._open_app)
        stack, page = self.win.stack, self.win.clips_panel.setup_page
        at = stack.indexOf(page)
        stack.removeWidget(page)

        def back() -> None:
            stack.insertWidget(at, page)
            if self.win.page == "clipsetup":
                stack.setCurrentWidget(page)
        self._borrow(page, back)

    def _open_app(self) -> None:
        self.close_bar(now=True)
        self.win.show_clips()

    # ------------------------------------------------------------------ open / close
    @property
    def is_open(self) -> bool:
        return self.isVisible() and not self._closing

    def toggle(self) -> None:
        self.close_bar() if self.is_open else self.open_bar()

    def open_bar(self) -> None:
        scr = QGuiApplication.primaryScreen()
        self._closing = False
        self.anim.halt()
        self._style()
        self.open_panel("")
        self.winId()
        self.windowHandle().setScreen(scr)
        self.setGeometry(scr.geometry())
        ms = look.anim(130)
        self.setWindowOpacity(0.0 if ms else 1.0)
        self.show()
        C.windll.user32.SetWindowDisplayAffinity(int(self.winId()), 0x11)     # never ends up in a clip
        self.raise_()
        self.activateWindow()
        self.timer.start()
        QApplication.instance().installEventFilter(self)
        if ms:
            self._fade(0.0, 1.0, ms)

    def _fade(self, a: float, b: float, ms: int) -> None:
        self.anim.setDuration(ms)
        self.anim.setStartValue(a)
        self.anim.setEndValue(b)
        self.anim.play()

    def close_bar(self, now: bool = False) -> None:
        if not self.isVisible():
            return
        self.anim.halt()
        self.timer.stop()
        QApplication.instance().removeEventFilter(self)
        self._closing = True
        ms = 0 if now else look.anim(110)
        if ms:
            self._fade(self.windowOpacity(), 0.0, ms)
        else:
            self._faded()

    def _faded(self) -> None:
        if self._closing:
            self._closing = False
            self.hide()
            self.open_panel("")                 # hands borrowed widgets back to the main window

    def eventFilter(self, obj, e) -> bool:
        """While open: any message box, picker or other window of ours goes above the overlay, never under it."""
        if e.type() == e.Type.Show and obj is not self and obj.isWidgetType() and obj.isWindow():
            QTimer.singleShot(0, obj, lambda: _topmost(obj))
        return False

    def paintEvent(self, _e) -> None:
        QPainter(self).fillRect(self.rect(), QColor(0, 0, 0, 185))

    def mousePressEvent(self, e) -> None:
        if self.childAt(e.position().toPoint()) in (None, self.below):
            self.close_bar()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key_Escape:
            self.close_bar()
        else:
            super().keyPressEvent(e)

    def event(self, e) -> bool:
        if e.type() == e.Type.WindowDeactivate and self.isVisible():
            QTimer.singleShot(150, self._left)
        return super().event(e)

    def _left(self) -> None:
        """Close when the user goes elsewhere, but not for our own dialogs and menus."""
        pid = C.c_ulong()
        C.windll.user32.GetWindowThreadProcessId(C.windll.user32.GetForegroundWindow(), C.byref(pid))
        ours = pid.value == os.getpid()         # includes Windows' own folder picker, which Qt does not list
        if self.isVisible() and (not ours or QApplication.activeWindow() is self.win):
            self.close_bar()
