"""Everything that moves or decorates: custom background, page / window animations, cursor, click effects and the
user's own widgets. None of it can draw over the video preview (libobs owns that part of the window)."""
from __future__ import annotations

import logging
import math
import os
import random
import webbrowser
from datetime import datetime

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QCursor, QImage, QImageReader, QMovie, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QDialog, QGraphicsOpacityEffect, QLabel, QPushButton, QWidget

from .looks import look
from .smooth import Anim, frame_ms

log = logging.getLogger("elkk")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
VIDEO_EXT = (".mp4", ".webm", ".mov", ".mkv")


# ------------------------------------------------------------------- background
class Background(QWidget):
    """Central widget: paints the page colour and, over it, the user's picture, GIF or video."""

    def __init__(self) -> None:
        super().__init__()
        self._key = None
        self._img = QImage()
        self._movie: QMovie | None = None
        self._player = None
        self._sink = None
        self._scaled: tuple | None = None
        self.active = True

    def load(self) -> None:
        v = look.v
        name = "" if v["performance_mode"] else v["bg_file"]
        path = look.files / name if name else None
        key = (name, v["bg_still"], v["bg_time"], v["performance_mode"], v["animations"])
        if key != self._key:
            self._key = key
            self._stop()
            if path and path.exists():
                ext = path.suffix.lower()
                if ext == ".gif":
                    self._movie = QMovie(str(path))
                    self._movie.frameChanged.connect(self._gif_frame)
                    self._movie.start()
                    if v["bg_still"] or v["performance_mode"] or not v["animations"]:
                        self._movie.setPaused(True)
                elif ext in IMAGE_EXT:
                    r = QImageReader(str(path))
                    r.setAutoTransform(True)
                    self._img = r.read()
                elif ext in VIDEO_EXT:
                    self._start_video(path)
        if self._movie:
            self._movie.setSpeed(int(float(v["bg_speed"]) * 100))
        if self._player:
            self._player.setPlaybackRate(float(v["bg_speed"]))
        self._scaled = None
        self.update()

    def _stop(self) -> None:
        self._img = QImage()
        if self._movie:
            self._movie.stop()
            self._movie = None
        if self._player:
            self._player.stop()
            self._player.deleteLater()
            self._player = self._sink = None

    def _start_video(self, path) -> None:
        from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
        self._player = QMediaPlayer(self)
        self._sink = QVideoSink(self)
        self._player.setVideoSink(self._sink)
        self._player.setLoops(QMediaPlayer.Loops.Infinite)
        self._last_frame = 0.0
        self._sink.videoFrameChanged.connect(self._video_frame)
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        if look["bg_still"] or look["performance_mode"] or not look["animations"]:
            self._player.setPosition(int(float(look["bg_time"]) * 1000))
            self._still_pending = True
        else:
            self._still_pending = False
        self._player.play()

    def _video_frame(self, frame) -> None:
        import time
        now = time.monotonic()
        if now - self._last_frame < 1 / 30:
            return
        img = frame.toImage()
        if img.isNull():
            return
        self._last_frame = now
        self._img, self._scaled = img, None
        if self._still_pending and self._player:
            self._still_pending = False
            self._player.pause()
        self.update()

    def _gif_frame(self, _n: int) -> None:
        self._img, self._scaled = self._movie.currentImage(), None
        self.update()

    def set_active(self, on: bool) -> None:
        """Pause motion while the window is hidden or minimised."""
        if on == self.active:
            return
        self.active = on
        still = look["bg_still"] or look["performance_mode"] or not look["animations"]
        if self._movie:
            self._movie.setPaused(not on or still)
        if self._player:
            self._player.play() if on and not still else self._player.pause()

    def _render(self) -> QPixmap:
        v = look.v
        W, H = max(1, self.width()), max(1, self.height())
        iw, ih = self._img.width(), self._img.height()
        zoom = max(0.1, float(v["bg_zoom"]))
        if v["bg_fit"] == "stretch":
            w, h = W * zoom, H * zoom
        else:
            pick = min if v["bg_fit"] == "contain" else max
            k = pick(W / iw, H / ih) * zoom
            w, h = iw * k, ih * k
        x, y = (W - w) * float(v["bg_x"]) / 100, (H - h) * float(v["bg_y"]) / 100
        out = QPixmap(W, H)
        out.fill(QColor(look.colors()["bg"]))
        p = QPainter(out)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        blur = int(v["bg_blur"]) if not v["performance_mode"] else 0
        if blur:      # shrink and grow again: a cheap, soft blur
            k = 1 / (1 + blur)
            small = self._img.scaled(max(1, int(w * k)), max(1, int(h * k)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            p.drawImage(QRectF(x, y, w, h), small)
        else:
            p.drawImage(QRectF(x, y, w, h), self._img)
        dim = QColor(look.colors()["bg"])
        dim.setAlphaF(max(0.0, min(0.95, float(v["bg_dim"]))))
        p.fillRect(out.rect(), dim)
        p.end()
        return out

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        if self._img.isNull():
            p.fillRect(self.rect(), QColor(look.colors()["bg"]))
            return
        if not self._scaled or self._scaled[0] != self.size():
            self._scaled = (self.size(), self._render())
        p.drawPixmap(0, 0, self._scaled[1])


# ------------------------------------------------------------------- animations
def _curve(kind: str) -> QEasingCurve:
    if kind == "bounce":
        return QEasingCurve(QEasingCurve.OutBounce)
    if kind == "pop":
        c = QEasingCurve(QEasingCurve.OutBack)
        c.setOvershoot(2.2)
        return c
    return QEasingCurve(QEasingCurve.OutCubic)


class Snapshot(QWidget):
    """A picture of a freshly shown page animating into place over the real one."""

    def __init__(self, page: QWidget, kind: str, ms: int) -> None:
        super().__init__(page.parentWidget())
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.kind = kind or "rise"
        self.pm = page.grab()
        self.setGeometry(page.geometry())
        self.page = page
        self.t = 0.0
        self.back = QColor(look.colors()["bg"])
        page.setUpdatesEnabled(False)
        self.anim = Anim(self)
        self.anim.setDuration(int(ms * (1.8 if kind in ("bounce", "pop") else 1)))
        self.anim.setEasingCurve(_curve(kind))
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.valueChanged.connect(self._step)
        self.anim.done.connect(self._done)
        self.show()
        self.raise_()
        self.anim.play()

    def _step(self, t) -> None:
        self.t = float(t)
        self.update()

    def _done(self) -> None:
        self.page.setUpdatesEnabled(True)
        self.hide()
        self.deleteLater()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), self.back)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        t, rest = self.t, 1 - self.t
        w, h = self.width(), self.height()
        k = self.kind
        pm = self.pm
        tr = QTransform()
        tr.translate(w / 2, h / 2)
        if k == "rise":
            tr.translate(0, 26 * rest)
        elif k == "drop":
            tr.translate(0, -26 * rest)
        elif k == "left":
            tr.translate(-60 * rest, 0)
        elif k == "right":
            tr.translate(60 * rest, 0)
        elif k in ("zoomin", "pop", "blur"):
            s = 0.92 + 0.08 * t if k != "blur" else 1.02 - 0.02 * t
            tr.scale(s, s)
        elif k == "zoomout":
            tr.scale(1.08 - 0.08 * t, 1.08 - 0.08 * t)
        elif k == "flip":
            tr.scale(1, max(0.02, t))
        elif k == "turn":
            tr.scale(max(0.02, t), 1)
        elif k == "swing":
            tr.rotate(-7 * rest)
        elif k == "spin":
            tr.rotate(180 * rest)
            tr.scale(max(0.05, t), max(0.05, t))
        elif k == "unfold":
            tr.scale(1, 0.3 + 0.7 * t)
        elif k == "skew":
            tr.shear(0.18 * rest, 0)
        elif k == "bounce":
            tr.translate(0, -60 * rest)
        tr.translate(-w / 2, -h / 2)
        if k == "blur" and rest > 0.04:
            f = 1 + 10 * rest
            pm = pm.scaled(max(1, int(pm.width() / f)), max(1, int(pm.height() / f)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        p.setTransform(tr)
        p.setOpacity(min(1.0, 0.15 + t))
        p.drawPixmap(QRect(0, 0, w, h), pm)


def page_in(page: QWidget) -> None:
    kind, ms = look["fx_page"], look.anim(230)
    if ms and kind != "none" and page.isVisible():
        Snapshot(page, kind, ms)


def cards_in(cards: list) -> None:
    """Cards of a page fade in one after another."""
    kind, ms = look["fx_card"], look.anim(260)
    if not ms or kind == "none":
        return
    for i, card in enumerate(cards[:12]):
        eff = QGraphicsOpacityEffect(card)
        eff.setOpacity(0.0)
        card.setGraphicsEffect(eff)
        # The animation belongs to the effect, so both die together if the page is reopened mid-fade.
        a = Anim(eff)
        a.setDuration(ms)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.valueChanged.connect(lambda x, e=eff: e.setOpacity(float(x)))
        a.done.connect(lambda c=card, e=eff: QTimer.singleShot(0, c, lambda: _drop_effect(c, e)))
        a.play(i * 30)


def _drop_effect(card: QWidget, eff) -> None:
    if card.graphicsEffect() is eff:        # not already replaced by a newer fade
        card.setGraphicsEffect(None)


class DialogFx(QObject):
    """Animates dialogs as they open and keeps their title bar on theme."""

    def __init__(self, style_window) -> None:
        super().__init__()
        self.style_window = style_window

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Show and isinstance(obj, QDialog):
            self.style_window(obj)
            QTimer.singleShot(0, lambda d=obj: self._animate(d))
        return False

    def _animate(self, d: QDialog) -> None:
        try:
            kind, ms = look["fx_popup"], look.anim(170)
            if not ms or kind == "none" or not d.isVisible():
                return
            end = d.geometry()
            dx = {"left": -40, "right": 40}.get(kind, 0)
            dy = {"": 14, "rise": 24, "drop": -24, "bounce": -60}.get(kind, 0)
            grow = {"zoomin": -0.06, "pop": -0.08, "zoomout": 0.06}.get(kind, 0)
            gw, gh = int(end.width() * grow / 2), int(end.height() * grow / 2)
            start = end.adjusted(-gw, -gh, gw, gh).translated(dx, dy)
            a = Anim(d)
            a.setDuration(ms * (2 if kind == "bounce" else 1))
            a.setEasingCurve(_curve(kind))
            a.setStartValue(0.0)
            a.setEndValue(1.0)

            def step(t) -> None:
                t = float(t)
                d.setWindowOpacity(min(1.0, t * 1.2))
                if start != end:
                    d.setGeometry(*(int(x + (y - x) * t) for x, y in
                                    zip((start.x(), start.y(), start.width(), start.height()),
                                        (end.x(), end.y(), end.width(), end.height()))))
            d.setWindowOpacity(0.0)
            a.valueChanged.connect(step)
            a.done.connect(a.deleteLater)
            a.play()
        except RuntimeError:        # closed before we got here
            pass
