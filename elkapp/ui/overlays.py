"""In-game overlays: the clip pop-up (never takes focus, hidden from capture) and the left-side hotbar."""
from __future__ import annotations

import ctypes as C
import logging
import os

from PySide6.QtCore import QEasingCurve, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import winutil
from ..clips import Clips
from .smooth import Anim
from .looks import look
from .widgets import set_icon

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


TILE_ICONS = {"replay": "replay", "save": "save", "length": "clock", "record": "record", "screenshot": "camera", "game": "volume",
              "mic": "mic", "folder": "folder", "app": "settings"}


class Hotbar(QWidget):
    """NVIDIA-overlay-style panel that slides in from the left. Esc / shortcut / click outside closes it."""
    WIDTH = 340

    def __init__(self, clips: Clips, act, open_app) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.c, self.act, self.open_app = clips, act, open_app
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setObjectName("bar")
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(18, 22, 18, 12)
        self.anim = Anim(self)
        self.anim.valueChanged.connect(self.move)
        self.anim.done.connect(self._slid)
        self.anim.setDuration(160)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self._closing = False
        self.edge = QFrame(self)
        self._tiles: dict[str, QPushButton] = {}
        self._build()

    def _style(self) -> None:
        c = look.colors()
        self.setStyleSheet(f"QWidget#bar{{background:{c['side']};}} "
                           f"QPushButton{{background:{c['panel']};border:1px solid {c['line']};border-radius:10px;text-align:left;padding:10px 14px;}}"
                           f"QPushButton:hover{{background:{c['panel2']};border-color:{c['accent']};}} QLabel#dim{{color:{c['muted']};}}")
        self.edge.setStyleSheet(f"background:{c['accent']};")
        self.title.setText(f"<span style='color:{c['accent']};font-size:18pt;font-weight:700'>ELKK</span> "
                           "<span style='font-size:18pt;font-weight:700'>CLIPS</span>")
        for key, b in self._tiles.items():
            set_icon(b, TILE_ICONS[key])

    def _tile(self, key, text, cmd) -> QPushButton:
        b = QPushButton(text)
        b.setMinimumHeight(46)
        b.clicked.connect(cmd)
        self.v.addWidget(b)
        self._tiles[key] = b
        return b

    def _section(self, text: str) -> None:
        l = QLabel(text)
        l.setObjectName("sec")
        self.v.addWidget(l)

    def _build(self) -> None:
        head = QHBoxLayout()
        self.title = QLabel()
        head.addWidget(self.title)
        head.addStretch()
        x = QPushButton("✕")
        x.setFixedSize(34, 30)
        x.clicked.connect(self.close_bar)
        head.addWidget(x)
        self.v.addLayout(head)
        self.status = QLabel("")
        self.status.setObjectName("dim")
        self.v.addWidget(self.status)
        self._section("INSTANT REPLAY")
        self._tile("replay", "  Instant Replay", lambda: self._do("replay"))
        self._tile("save", "  Save last clip", lambda: self._do("save"))
        self._tile("length", "  Replay length", self._cycle_length)
        self._section("RECORD")
        self._tile("record", "  Start recording", lambda: self._do("record"))
        self._tile("screenshot", "  Screenshot", lambda: self._do("screenshot"))
        self._section("AUDIO")
        self._tile("game", "  Game & PC sound", lambda: self._flip("game_audio"))
        self._tile("mic", "  Microphone", lambda: self._do("mic_mute"))
        self._section("MORE")
        self._tile("folder", "  Open clips folder", lambda: os.startfile(str(self.c.folder())))
        self._tile("app", "  Clips settings", self._open_app)
        self.v.addStretch()
        self.foot = QLabel("")
        self.foot.setAlignment(Qt.AlignCenter)
        self.foot.setObjectName("dim")
        self.v.addWidget(self.foot)

    def refresh(self) -> None:
        self._style()
        s, hk = self.c.s, self.c.s["hotkeys"]
        st = self.c.status()
        eff = self.c.effective()
        self.status.setText(("● Instant replay on" if st["replay"] else "○ Instant replay off") + ("  ·  ● recording" if st["recording"] else ""))
        self._tiles["replay"].setText(f"  Instant Replay  —  {'on' if st['replay'] else 'off'}   [{winutil.pretty(hk['replay'])}]")
        self._tiles["save"].setText(f"  Save last {eff['length']} seconds   [{winutil.pretty(hk['save'])}]")
        self._tiles["length"].setText(f"  Replay length  —  {eff['length']} s")
        self._tiles["record"].setText(("  Stop recording" if st["recording"] else "  Start recording") + f"   [{winutil.pretty(hk['record'])}]")
        self._tiles["screenshot"].setText(f"  Screenshot   [{winutil.pretty(hk['screenshot'])}]")
        self._tiles["game"].setText(f"  Game & PC sound  —  {'on' if s.get('game_audio') else 'off'}")
        self._tiles["mic"].setText(f"  Microphone  —  {'muted' if s.get('mic_muted') or not s.get('mic') else 'on'}")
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
        self.anim.halt()
        self._closing = False
        self.anim.setStartValue(QPoint(scr.x() - self.WIDTH, scr.y()))
        self.anim.setEndValue(QPoint(scr.x(), scr.y()))
        self.anim.play()

    def close_bar(self) -> None:
        if not self.isVisible():
            return
        scr = QGuiApplication.primaryScreen().geometry()
        self.anim.halt()
        self._closing = True
        self.anim.setStartValue(self.pos())
        self.anim.setEndValue(QPoint(scr.x() - self.WIDTH, scr.y()))
        self.anim.play()

    def _slid(self) -> None:
        if self._closing:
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
