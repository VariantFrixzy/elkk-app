"""Opening animation: a small card with the Elkk logo pops in on the screen, then the app fades in as the card fades out.

It is its own little window (not a cover inside the app), because the video preview is a native window and would be
drawn on top of anything placed over it. Off when animations are off or Performance mode is on, and a click skips it."""
from __future__ import annotations

from PySide6.QtCore import Property, QAbstractAnimation, QEasingCurve, QParallelAnimationGroup, QPropertyAnimation, QSequentialAnimationGroup, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter
from PySide6.QtWidgets import QWidget

from .looks import look
from .widgets import logo

SIZE = 260


class Splash(QWidget):
    def __init__(self) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.resize(SIZE, SIZE)
        self.mark = logo(look.s(40), big="")
        self.k = 0.8
        c = look.colors()
        self.card, self.edge = QColor(c["panel"]), QColor(c["line2"])
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.move(scr.center().x() - SIZE // 2, scr.center().y() - SIZE // 2)
        self.setWindowOpacity(0.0)
        self.on_click = None

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.setPen(self.edge)
        p.setBrush(self.card)
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 30, 30)
        w, h = self.mark.width() * self.k, self.mark.height() * self.k
        p.drawPixmap(int((self.width() - w) / 2), int((self.height() - h) / 2), int(w), int(h), self.mark)

    def get_k(self) -> float:
        return self.k

    def set_k(self, v: float) -> None:
        self.k = float(v)
        self.update()

    scale_prop = Property(float, get_k, set_k)

    def mousePressEvent(self, _e) -> None:
        if self.on_click:
            self.on_click()


def _anim(target, prop: bytes, a, b, ms: int, curve=QEasingCurve.OutCubic) -> QPropertyAnimation:
    x = QPropertyAnimation(target, prop)
    x.setDuration(max(1, ms))
    x.setStartValue(a)
    x.setEndValue(b)
    x.setEasingCurve(curve)
    return x


def play(win: QWidget) -> None:
    """Show `win` with the opening. Without animations it just shows the window."""
    if not look.anim(600):
        win.show()
        return
    splash = Splash()
    splash.show()
    pop = QParallelAnimationGroup()
    pop.addAnimation(_anim(splash, b"windowOpacity", 0.0, 1.0, look.anim(260)))
    pop.addAnimation(_anim(splash, b"scale_prop", 0.8, 1.0, look.anim(620), QEasingCurve.OutBack))
    swap = QParallelAnimationGroup()
    swap.addAnimation(_anim(splash, b"windowOpacity", 1.0, 0.0, look.anim(380), QEasingCurve.InOutCubic))
    swap.addAnimation(_anim(win, b"windowOpacity", 0.0, 1.0, look.anim(380), QEasingCurve.InOutCubic))
    seq = QSequentialAnimationGroup(splash)
    seq.addAnimation(pop)
    seq.addAnimation(_anim(splash, b"scale_prop", 1.0, 1.0, look.anim(180)))      # a short hold
    seq.addAnimation(swap)
    done = []

    def finish() -> None:
        if done:
            return
        done.append(1)
        seq.stop()
        win.setWindowOpacity(1.0)
        if not win.isVisible():
            win.show()
        splash.hide()
        splash.deleteLater()

    def reveal(new, _old) -> None:
        if new == QAbstractAnimation.Running:
            win.setWindowOpacity(0.0)
            win.show()

    swap.stateChanged.connect(reveal)
    seq.finished.connect(finish)
    splash.on_click = finish
    seq.start()
