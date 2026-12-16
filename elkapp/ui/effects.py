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
        name = v["bg_file"]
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


# ------------------------------------------------------------------- mouse
def _cursor_pixmap(kind: str, size: int, accent: str) -> QPixmap:
    if kind == "own" and look["cursor_file"]:
        img = QImage(str(look.files / look["cursor_file"]))
        if not img.isNull():
            return QPixmap.fromImage(img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 32, size / 32)
    col, black = QColor(accent), QColor("#000000")
    if kind == "ring":
        for width, c in ((5, black), (3, col)):
            p.setPen(QPen(c, width))
            p.drawEllipse(QPointF(16, 16), 11, 11)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(16, 16), 2, 2)
    elif kind == "cross":
        for width, c in ((5, black), (3, col)):
            p.setPen(QPen(c, width))
            for a, b in (((16, 3), (16, 13)), ((16, 19), (16, 29)), ((3, 16), (13, 16)), ((19, 16), (29, 16))):
                p.drawLine(QPointF(*a), QPointF(*b))
    elif kind == "star":
        path = QPainterPath(QPointF(16, 2))
        for x, y in ((20, 11.5), (30, 12.3), (22.4, 18.9), (24.8, 28.9), (16, 23.4), (7.2, 28.9), (9.6, 18.9), (2, 12.3), (12, 11.5)):
            path.lineTo(x, y)
        path.closeSubpath()
        p.setPen(QPen(black, 1.5))
        p.setBrush(col)
        p.drawPath(path)
    else:
        p.setPen(QPen(black, 2))
        p.setBrush(col)
        p.drawEllipse(QPointF(16, 16), 7, 7)
    p.end()
    return pm


def apply_cursor(window: QWidget) -> None:
    kind = look["cursor_style"]
    if not kind:
        window.unsetCursor()
        return
    size = max(16, min(64, int(look["cursor_size"])))
    pm = _cursor_pixmap(kind, size, look.colors()["accent"])
    window.setCursor(QCursor(pm, pm.width() // 2, pm.height() // 2))


class ClickFx(QWidget):
    """Sparkles, ripples or confetti where you click. Covers the window, never takes the mouse."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.bits: list[list] = []          # [x, y, vx, vy, age, colour]
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.hide()

    def burst(self, pos: QPoint) -> None:
        kind = look["click_fx"]
        if not kind or look["performance_mode"] or not look["animations"]:
            return
        x, y = pos.x(), pos.y()
        acc = QColor(look.colors()["accent"])
        if kind == "ripple":
            self.bits.append([x, y, 0, 0, 0.0, acc])
        else:
            for i in range(10 if kind == "sparkle" else 16):
                a = random.random() * math.tau
                s = random.uniform(1.5, 4.5)
                col = acc if kind == "sparkle" else QColor.fromHsv(random.randrange(360), 180, 255)
                self.bits.append([x, y, math.cos(a) * s, math.sin(a) * s - (2 if kind == "confetti" else 0), 0.0, col])
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.start(frame_ms())

    def _tick(self) -> None:
        dt = self.timer.interval() / 16         # same speed on screen, more frames on a fast monitor
        gravity = 0.25 if look["click_fx"] == "confetti" else 0.0
        for b in self.bits:
            b[0] += b[2] * dt
            b[1] += b[3] * dt
            b[3] += gravity * dt
            b[4] += 0.035 * dt
        self.bits = [b for b in self.bits if b[4] < 1]
        if not self.bits:
            self.timer.stop()
            self.hide()
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        kind = look["click_fx"]
        for x, y, _vx, _vy, age, col in self.bits:
            c = QColor(col)
            c.setAlphaF(1 - age)
            if kind == "ripple":
                p.setPen(QPen(c, 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(x, y), 6 + 22 * age, 6 + 22 * age)
            else:
                p.setPen(Qt.NoPen)
                p.setBrush(c)
                if kind == "confetti":
                    p.drawRect(QRectF(x - 3, y - 3, 6, 6))
                else:
                    p.drawEllipse(QPointF(x, y), 3, 3)


# ------------------------------------------------------------------- the user's own widgets
class UserWidgets(QObject):
    """Text, pictures (GIFs move), web links and clocks the user places anywhere in the window."""

    def __init__(self, host: QWidget, done) -> None:
        super().__init__(host)
        self.host, self.done = host, done
        self.items: list[tuple[dict, QWidget]] = []
        self.page = "studio"
        self.edit = False
        self.clock = QTimer(self)
        self.clock.timeout.connect(self._clocks)
        self.clock.start(1000)
        self.done_btn = QPushButton("Done moving", host)
        self.done_btn.setObjectName("primary")
        self.done_btn.clicked.connect(lambda: self.set_edit(False))
        self.done_btn.hide()
        self._drag = None
        host.installEventFilter(self)

    def rebuild(self) -> None:
        for _, w in self.items:
            w.setParent(None)
            w.deleteLater()
        self.items = []
        for d in look["widgets"]:
            if not self.edit and d.get("page", "all") not in ("all", self.page):
                continue
            w = self._make(d)
            if w:
                w.setParent(self.host)
                w.installEventFilter(self)
                w.show()
                w.raise_()
                self.items.append((d, w))
        self.done_btn.setVisible(self.edit)
        self.done_btn.raise_()
        self._place()

    def _make(self, d: dict) -> QWidget | None:
        kind, size = d.get("type"), max(40, min(600, int(d.get("size", 180))))
        if kind == "link":
            b = QPushButton(str(d.get("text") or d.get("url", "")))
            b.setObjectName("primary")
            b.setFixedWidth(size)
            url = str(d.get("url", ""))
            if url.startswith(("https://", "http://")):
                b.clicked.connect(lambda: None if self.edit else webbrowser.open(url))
            return b
        lab = QLabel()
        lab.setFixedWidth(size)
        lab.setWordWrap(True)
        if kind == "image":
            path = look.files / os.path.basename(str(d.get("file", "")))
            if not path.is_file():
                return None
            r = QImageReader(str(path))
            sz = r.size()
            h = int(size * sz.height() / max(1, sz.width())) if sz.isValid() else size
            lab.setFixedHeight(h)
            lab.setScaledContents(True)
            if path.suffix.lower() == ".gif":
                m = QMovie(str(path), parent=lab)
                lab.setMovie(m)
                m.start()
            else:
                lab.setPixmap(QPixmap(str(path)))
        elif kind == "clock":
            lab.setProperty("clock", True)
            lab.setStyleSheet(f"font-size:{size // 6}px;font-weight:700;")
            lab.setText(datetime.now().strftime("%H:%M:%S"))
        else:
            lab.setTextFormat(Qt.PlainText)
            lab.setText(str(d.get("text", "")))
        lab.adjustSize()
        return lab

    def _clocks(self) -> None:
        for d, w in self.items:
            if d.get("type") == "clock":
                w.setText(datetime.now().strftime("%H:%M:%S"))

    def _place(self) -> None:
        for d, w in self.items:
            w.adjustSize()
            w.move(int(self.host.width() * float(d.get("x", 60)) / 100), int(self.host.height() * float(d.get("y", 20)) / 100))
        self.done_btn.adjustSize()
        self.done_btn.move((self.host.width() - self.done_btn.width()) // 2, self.host.height() - self.done_btn.height() - 16)

    def set_page(self, page: str) -> None:
        self.page = page
        self.rebuild()

    def set_edit(self, on: bool) -> None:
        self.edit = on
        self.rebuild()
        if not on:
            self.done()

    def eventFilter(self, obj, e) -> bool:
        if obj is self.host:
            if e.type() == QEvent.Resize:
                self._place()
            return False
        if not self.edit:
            return False
        if e.type() == QEvent.MouseButtonPress:
            self._drag = (obj, e.position().toPoint())
            return True
        if e.type() == QEvent.MouseMove and self._drag and self._drag[0] is obj:
            at = obj.pos() + e.position().toPoint() - self._drag[1]
            obj.move(max(0, min(self.host.width() - 20, at.x())), max(0, min(self.host.height() - 20, at.y())))
            return True
        if e.type() == QEvent.MouseButtonRelease and self._drag:
            self._drag = None
            for d, w in self.items:
                if w is obj:
                    new = [dict(x) for x in look["widgets"]]
                    for x in new:
                        if x.get("id") == d.get("id"):
                            x["x"] = round(obj.x() * 100 / max(1, self.host.width()), 2)
                            x["y"] = round(obj.y() * 100 / max(1, self.host.height()), 2)
                            d.update(x)
                    look.set("widgets", new)
            return True
        return False
