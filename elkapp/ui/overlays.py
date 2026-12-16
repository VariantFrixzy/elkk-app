"""In-game overlays: the clip pop-up (never takes focus, hidden from capture) and the left-side hotbar."""
from __future__ import annotations

import ctypes as C
import logging
import os

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import winutil
from ..clips import Clips
from .theme import ACCENT

log = logging.getLogger("elkk")
BG, LINE, TEXT, MUTED, RED = "#111715", "#26312d", "#eef2ef", "#93a19b", "#f07a7a"
W, H, MARGIN, HOLD_MS = 340, 70, 22, 3000


def play_sound(error: bool = False) -> None:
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
        self.anim = QPropertyAnimation(self, b"windowOpacity")
        self.slide = QPropertyAnimation(self, b"pos")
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
        self.slide.stop()
        self.anim.stop()
        self.move(bx - d, by)
        self.setWindowOpacity(0.0)
        self.update()
        self.show()
        user32 = C.windll.user32
        user32.SetWindowPos(int(self.winId()), -1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)     # topmost, no activate
        self.anim.setDuration(130)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(0.96)
        self.anim.start()
        self.slide.setDuration(130)
        self.slide.setEasingCurve(QEasingCurve.OutCubic)
        self.slide.setStartValue(QPoint(bx - d, by))
        self.slide.setEndValue(QPoint(bx, by))
        self.slide.start()
        self.hide_timer.start(HOLD_MS)
        return True

    def _out(self) -> None:
        self.anim.stop()
        self.anim.setDuration(200)
        self.anim.setStartValue(self.windowOpacity())
        self.anim.setEndValue(0.0)
        self.anim.start()
        self.anim.finished.connect(self._gone)

    def _gone(self) -> None:
        try:
            self.anim.finished.disconnect(self._gone)
        except (TypeError, RuntimeError):
            pass
        if self.windowOpacity() < 0.05:
            self.move(-4000, -4000)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        acc = QColor(RED if self.error else ACCENT)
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
        tf, sf = QFont("Segoe UI Semibold", 12), QFont("Segoe UI", 9)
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
        p.setFont(QFont("Segoe UI", 7, QFont.Bold))
        p.drawText(QRect(W - 100, 6, 86, 14), Qt.AlignRight | Qt.AlignVCenter, "ELKK APP")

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


class Hotbar(QWidget):
    """NVIDIA-overlay-style panel that slides in from the left. Esc / shortcut / click outside closes it."""
    WIDTH = 340

    def __init__(self, clips: Clips, act, open_app) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.c, self.act, self.open_app = clips, act, open_app
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setStyleSheet("QWidget#bar{background:#0f1412;} QLabel{color:#e8ede9;} "
                           "QPushButton{background:#1c2522;border:1px solid #2a3632;border-radius:8px;text-align:left;padding:10px 14px;color:#e8ede9;}"
                           "QPushButton:hover{background:#25312d;}")
        self.setObjectName("bar")
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(18, 22, 18, 12)
        self.anim = QPropertyAnimation(self, b"pos")
        self.anim.setDuration(160)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.edge = QFrame(self)
        self.edge.setStyleSheet(f"background:{ACCENT};")
        self._tiles: dict[str, QPushButton] = {}
        self._build()

    def _tile(self, key, text, cmd) -> QPushButton:
        b = QPushButton(text)
        b.setMinimumHeight(46)
        b.clicked.connect(cmd)
        self.v.addWidget(b)
        self._tiles[key] = b
        return b

    def _section(self, text: str) -> None:
        l = QLabel(text)
        l.setStyleSheet("color:#8d9a95;font-weight:700;font-size:8pt;margin-top:10px;")
        self.v.addWidget(l)

    def _build(self) -> None:
        head = QHBoxLayout()
        t = QLabel(f"<span style='color:{ACCENT};font-size:18pt;font-weight:800'>ELKK</span> <span style='font-size:18pt;font-weight:800'>CLIPS</span>")
        head.addWidget(t)
        head.addStretch()
        x = QPushButton("✕")
        x.setFixedSize(34, 30)
        x.clicked.connect(self.close_bar)
        head.addWidget(x)
        self.v.addLayout(head)
        self.status = QLabel("")
        self.status.setStyleSheet("color:#8d9a95;")
        self.v.addWidget(self.status)
        self._section("INSTANT REPLAY")
        self._tile("replay", "⟲  Instant Replay", lambda: self._do("replay"))
        self._tile("save", "⬇  Save last clip", lambda: self._do("save"))
        self._tile("length", "⏱  Replay length", self._cycle_length)
        self._section("RECORD")
        self._tile("record", "●  Start recording", lambda: self._do("record"))
        self._tile("screenshot", "▣  Screenshot", lambda: self._do("screenshot"))
        self._section("AUDIO")
        self._tile("game", "♪  Game & PC sound", lambda: self._flip("game_audio"))
        self._tile("mic", "◉  Microphone", lambda: self._do("mic_mute"))
        self._section("MORE")
        self._tile("folder", "❐  Open clips folder", lambda: os.startfile(str(self.c.folder())))
        self._tile("app", "⚙  Clips settings", self._open_app)
        self.v.addStretch()
        self.foot = QLabel("")
        self.foot.setAlignment(Qt.AlignCenter)
        self.foot.setStyleSheet("color:#8d9a95;")
        self.v.addWidget(self.foot)

    def refresh(self) -> None:
        s, hk = self.c.s, self.c.s["hotkeys"]
        st = self.c.status()
        eff = self.c.effective()
        self.status.setText(("● Instant replay on" if st["replay"] else "○ Instant replay off") + ("  ·  ● recording" if st["recording"] else ""))
        self._tiles["replay"].setText(f"⟲  Instant Replay  —  {'on' if st['replay'] else 'off'}   [{winutil.pretty(hk['replay'])}]")
        self._tiles["save"].setText(f"⬇  Save last {eff['length']} seconds   [{winutil.pretty(hk['save'])}]")
        self._tiles["length"].setText(f"⏱  Replay length  —  {eff['length']} s")
        self._tiles["record"].setText(("■  Stop recording" if st["recording"] else "●  Start recording") + f"   [{winutil.pretty(hk['record'])}]")
        self._tiles["screenshot"].setText(f"▣  Screenshot   [{winutil.pretty(hk['screenshot'])}]")
        self._tiles["game"].setText(f"♪  Game & PC sound  —  {'on' if s.get('game_audio') else 'off'}")
        self._tiles["mic"].setText(f"◉  Microphone  —  {'muted' if s.get('mic_muted') or not s.get('mic') else 'on'}")
        self.foot.setText(f"{winutil.pretty(hk.get('hotbar', ''))} or Esc to close")

    def _do(self, a: str) -> None:
        self.act(a)
        QTimer.singleShot(250, self.refresh)

    def _flip(self, key: str) -> None:
        self.c.update({key: not self.c.s.get(key)})
        self.refresh()

    def _cycle_length(self) -> None:
        from .clipsui import LENGTHS
        cur = int(self.c.s["length"])
        nxt = next((n for n in LENGTHS if n > cur), LENGTHS[0])
        self.c.update({"length": nxt})
        self.refresh()

    def _open_app(self) -> None:
        self.close_bar()
        self.open_app()

    @property
    def is_open(self) -> bool:
        return self.isVisible()

    def toggle(self) -> None:
        self.close_bar() if self.isVisible() else self.open_bar()

    def open_bar(self) -> None:
        scr = QGuiApplication.primaryScreen().geometry()
        self.refresh()
        self.setGeometry(scr.x() - self.WIDTH, scr.y(), self.WIDTH, scr.height())
        self.edge.setGeometry(self.WIDTH - 3, 0, 3, scr.height())
        self.show()
        self.raise_()
        self.activateWindow()
        self.anim.stop()
        self.anim.setStartValue(QPoint(scr.x() - self.WIDTH, scr.y()))
        self.anim.setEndValue(QPoint(scr.x(), scr.y()))
        self.anim.start()

    def close_bar(self) -> None:
        if not self.isVisible():
            return
        scr = QGuiApplication.primaryScreen().geometry()
        self.anim.stop()
        self.anim.setStartValue(self.pos())
        self.anim.setEndValue(QPoint(scr.x() - self.WIDTH, scr.y()))
        self.anim.start()
        self.anim.finished.connect(self._hide_once)

    def _hide_once(self) -> None:
        try:
            self.anim.finished.disconnect(self._hide_once)
        except (TypeError, RuntimeError):
            pass
        self.hide()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key_Escape:
            self.close_bar()
        else:
            super().keyPressEvent(e)

    def event(self, e) -> bool:
        if e.type() == e.Type.WindowDeactivate and self.isVisible():
            QTimer.singleShot(150, lambda: None if self.isActiveWindow() else self.close_bar())
        return super().event(e)
