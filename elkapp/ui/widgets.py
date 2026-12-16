"""Building blocks of the interface: line icons, the logo, cards, switches, setting rows."""
from __future__ import annotations

import re

from PySide6.QtCore import QByteArray, QEasingCurve, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
                               QSlider, QVBoxLayout, QWidget)

from .smooth import Anim
from .looks import look

# 24x24 line icons
ICONS = {
    "studio": '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    "clips": '<rect x="3" y="6" width="12" height="12" rx="2.5"/><path d="M15 10.5l6-3.5v10l-6-3.5"/>',
    "clipsetup": '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
    "updates": '<path d="M20 11a8 8 0 10-2.3 6.2M20 5v6h-6"/>',
    "customize": '<path d="M12 3a9 9 0 100 18c1.5 0 2-1 1.5-2s0-2.5 1.5-2.5h2.5c2 0 3.5-1.5 3.5-4C21 6.8 17 3 12 3z"/><path d="M7.5 11h.01M10 7.5h.01M14.5 7.5h.01"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/>',
    "more": '<path d="M5 12h.01M12 12h.01M19 12h.01"/>',
    "record": '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.5" fill="currentColor"/>',
    "stop": '<rect x="6.5" y="6.5" width="11" height="11" rx="2" fill="currentColor"/>',
    "stream": '<circle cx="12" cy="12" r="2"/><path d="M8 8a6 6 0 000 8M16 8a6 6 0 010 8M5 5a10 10 0 000 14M19 5a10 10 0 010 14"/>',
    "replay": '<path d="M4 12a8 8 0 102.5-5.8L4 8.5M4 4v4.5h4.5M12 8v4.5l3 2"/>',
    "save": '<path d="M12 4v11M7.5 11l4.5 4.5L16.5 11M5 20h14"/>',
    "camera": '<path d="M4 8h3l2-2.5h6L17 8h3a1 1 0 011 1v9a1 1 0 01-1 1H4a1 1 0 01-1-1V9a1 1 0 011-1z"/><circle cx="12" cy="13" r="3.5"/>',
    "vcam": '<circle cx="12" cy="10" r="6.5"/><circle cx="12" cy="10" r="2"/><path d="M7 20h10M12 16.5V20"/>',
    "split": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M12 5v14"/>',
    "eye": '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
    "eyeoff": '<path d="M4 4l16 16M9.5 6a9 9 0 012.5-.5c6 0 9.500 6.5 9.5 6.5a17 17 0 01-2.8 3.6M6.5 7.5C4 9.300 2.5 12 2.5 12s3.500 6.500 9.500 6.500a9 9 0 004-.9"/>',
    "lock": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 018 0v3"/>',
    "volume": '<path d="M4 9.500v5h3.500L13 19V5L7.500 9.500zM16.500 9a4 4 0 010 6M19 6.500a8 8 0 010 11"/>',
    "mute": '<path d="M4 9.500v5h3.500L13 19V5L7.500 9.500zM16.500 9.500l5 5M21.500 9.500l-5 5"/>',
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.500 11a6.500 6.500 0 0013 0M12 17.500V21M9 21h6"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "up": '<path d="M6 14.500l6-6 6 6"/>',
    "down": '<path d="M6 9.500l6 6 6-6"/>',
    "folder": '<path d="M3 7a2 2 0 012-2h4l2 2.500h8a2 2 0 012 2V17a2 2 0 01-2 2H5a2 2 0 01-2-2z"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.500-3.500"/>',
    "panel": '<rect x="3" y="4" width="18" height="16" rx="2.500"/><path d="M9 4v16"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
    "game": '<rect x="2" y="7" width="20" height="11" rx="5.500"/><path d="M7.500 10.500v4M5.500 12.500h4M16 11.500h.01M18 13.500h.01"/>',
    "clock": '<circle cx="12" cy="12" r="8.500"/><path d="M12 7v5l3.500 2"/>',
}

# The ELKK "E", in a 108.9 x 110.7 box
E_PATH = (
    "M40.48 106.72Q28.0 106.72 19.9 103.24000000000001Q11.799999999999999 99.76 7.8999999999999995 94.12Q3.99999999"
    "99999996 88.48 3.9999999999999996 82.12Q3.9999999999999996 74.92 7.72 69.04Q11.44 63.160000000000004 17.5 58.8"
    "4Q23.56 54.52 30.879999999999995 52.0Q38.199999999999996 49.480000000000004 45.28 49.120000000000005Q39.04 46."
    "84 35.14 42.82000000000001Q31.24 38.800000000000004 31.24 34.0Q31.24 29.08 34.3 24.58Q37.36 20.08 42.519999999"
    "999996 16.300000000000004Q47.68 12.52000000000001 54.22 9.760000000000005Q60.76 7.0 67.84 5.5Q74.92 4.0 81.52 "
    "4.0Q92.2 4.0 98.56 7.600000000000001Q104.92 11.200000000000003 104.92 16.840000000000003Q104.92 22.0 99.34 27."
    "04Q93.75999999999999 32.08 83.92 34.24000000000001Q82.0 34.60000000000001 81.39999999999999 34.60000000000001Q"
    "80.08 34.60000000000001 80.08 33.519999999999996Q80.08 33.16 80.5 32.98Q80.92 32.8 82.36 32.32000000000001Q89."
    "44 29.92 93.63999999999999 25.54Q97.83999999999999 21.159999999999997 97.83999999999999 16.24000000000001Q97.8"
    "3999999999999 12.040000000000006 93.82 9.460000000000008Q89.8 6.88000000000001 81.75999999999999 6.88000000000"
    "001Q74.56 6.88000000000001 67.24 8.920000000000009Q59.919999999999995 10.960000000000008 53.8 14.6800000000000"
    "07Q47.68 18.400000000000006 43.959999999999994 23.200000000000003Q40.239999999999995 28.0 40.239999999999995 3"
    "3.64Q40.239999999999995 37.720000000000006 42.64 40.24000000000001Q45.04 42.760000000000005 48.76 44.260000000"
    "000005Q52.48 45.760000000000005 56.5 46.660000000000004Q60.519999999999996 47.56 63.879999999999995 48.64Q65.0"
    "8 49.0 65.44 49.6Q65.8 50.2 65.8 50.800000000000004Q65.8 52.36 64.06 53.44Q62.32 54.52 59.199999999999996 54.5"
    "2Q57.279999999999994 54.52 54.94 54.46000000000001Q52.599999999999994 54.400000000000006 49.96 54.400000000000"
    "006Q46.239999999999995 54.400000000000006 42.099999999999994 54.760000000000005Q37.96 55.120000000000005 33.04"
    " 56.68Q26.799999999999997 58.6 22.18 62.68000000000001Q17.56 66.76 15.04 71.68Q12.52 76.6 12.52 81.4Q12.52 87."
    "64 15.399999999999999 92.68Q18.279999999999998 97.72 24.519999999999996 100.66Q30.759999999999998 103.6 40.96 "
    "103.6Q50.32 103.6 59.08 101.19999999999999Q67.84 98.8 75.28 95.02Q82.72 91.24 88.0 87.16Q92.32 83.68 95.02 80."
    "08000000000001Q97.72 76.48 97.72 73.84Q97.72 70.48 93.03999999999999 69.76Q91.83999999999999 69.64 91.83999999"
    "999999 69.04Q91.83999999999999 68.08 93.52 68.08Q97.0 68.08 99.69999999999999 70.42Q102.39999999999999 72.76 1"
    "02.39999999999999 76.24000000000001Q102.39999999999999 83.08 92.67999999999999 90.64Q86.8 95.32 78.34 98.91999"
    "999999999Q69.88 102.52 60.099999999999994 104.62Q50.32 106.72 40.48 106.72Z")

_cache: dict[tuple, QPixmap] = {}


def pixmap(name: str, color: str, size: int) -> QPixmap:
    key = (name, color, size)
    if key not in _cache:
        body = ICONS[name].replace("currentColor", color)
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
               f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
        pm = QPixmap(size * 2, size * 2)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        QSvgRenderer(QByteArray(svg.encode())).render(p)
        p.end()
        pm.setDevicePixelRatio(2)
        _cache[key] = pm
    return _cache[key]


def icon(name: str, color: str | None = None, size: int = 18) -> QIcon:
    return QIcon(pixmap(name, color or look.colors()["text"], size))


def set_icon(button: QAbstractButton, name: str) -> None:
    """Give a button a line icon that follows the theme (see refresh_icons)."""
    button.setProperty("ico", name)
    paint_icon(button)


def paint_icon(b: QAbstractButton) -> None:
    name = b.property("ico")
    if not name:
        return
    c = look.colors()
    size = look.s(17)
    color = {"primary": c["ink"], "danger": "#ffffff"}.get(b.objectName(), c["text"])
    if b.objectName() == "nav":
        color = c["accent"] if b.isChecked() else c["muted"]
    elif b.objectName() == "ghost" or b.isCheckable():
        color = c["accent"] if b.isChecked() else c["muted"]
    b.setIcon(icon(name, color, size))
    b.setIconSize(QSize(size, size))


def refresh_icons(root: QWidget) -> None:
    for b in root.findChildren(QAbstractButton):
        paint_icon(b)


def button(text: str = "", ico: str = "", kind: str = "", on=None, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    if ico:
        set_icon(b, ico)
    if on:
        b.clicked.connect(lambda _=False: on())
    if tip:
        b.setToolTip(tip)
    return b


def label(text: str = "", kind: str = "", wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if kind:
        lab.setObjectName(kind)
    lab.setWordWrap(wrap)
    return lab


def restyle(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)


REC_RED = "#ff4d4d"         # the record dot stays red in every theme


def logo(height: int, small: str = "elkk", big: str = "STUDIO", e: str = "") -> QPixmap:
    """The E with a record dot next to it and a two-line word mark, coloured as chosen in Customize."""
    from PySide6.QtGui import QFont, QFontMetrics
    scale = 3
    h = height * scale
    ew = int(h * 108.9 / 110.7)
    fb = QFont("Poppins")
    fb.setPixelSize(int(h * .50))
    fb.setWeight(QFont.Bold)
    fb.setItalic(True)
    fs = QFont("Poppins")
    fs.setPixelSize(int(h * .26))
    fs.setWeight(QFont.DemiBold)
    tw = max(QFontMetrics(fb).horizontalAdvance(big), QFontMetrics(fs).horizontalAdvance(small) + int(h * .80)) if big else 0
    dot, gap = int(h * .24), int(h * .09)       # the record dot sits at the top right of the E
    mw = ew + gap + dot
    pm = QPixmap(mw + (tw + int(h * .20) if big else 0), h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    col = e or look.logo_color("e")
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 108.9 110.7"><path fill="{col}" stroke="{col}" '
           f'stroke-width="2.6" stroke-linejoin="round" d="{E_PATH}"/></svg>')
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, ew, h))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(REC_RED))
    p.drawEllipse(QRectF(mw - dot, h * .03, dot, dot))
    if big:
        x = mw + int(h * .12)
        p.setFont(fs)
        p.setPen(QColor(look.logo_color("small")))
        p.drawText(x, int(h * .38), small)
        p.setFont(fb)
        p.setPen(QColor(look.logo_color("big")))
        p.drawText(x, int(h * .86), big)
        beta = QFont("Poppins")                 # the BETA tag, on the small line above the big word
        beta.setPixelSize(max(1, int(h * .17)))
        beta.setWeight(QFont.Bold)
        bx = x + QFontMetrics(fs).horizontalAdvance(small) + int(h * .14)
        box = QRectF(bx, h * .12, QFontMetrics(beta).horizontalAdvance("BETA") + h * .14, h * .26)
        p.setPen(QPen(QColor(look.logo_color("big")), max(1.0, h * .02)))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
        p.setFont(beta)
        p.drawText(box, Qt.AlignCenter, "BETA")
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


class Switch(QCheckBox):
    """An on/off pill. A QCheckBox underneath, so isChecked / toggled work as usual."""

    def __init__(self, on: bool = False, toggled=None) -> None:
        super().__init__()
        self.setChecked(bool(on))
        self._pos = 1.0 if on else 0.0
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._anim = Anim(self)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._step)
        self.toggled.connect(self._slide)
        if toggled:
            self.toggled.connect(toggled)

    def sizeHint(self) -> QSize:
        return QSize(look.s(42), look.s(24))

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def _step(self, v) -> None:
        self._pos = float(v)
        self.update()

    def _slide(self, on: bool) -> None:
        self._anim.halt()
        ms = look.anim(180)
        if not ms or not self.isVisible():
            self._step(1.0 if on else 0.0)
            return
        self._anim.setDuration(ms)
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.play()

    def setCheckedQuiet(self, on: bool) -> None:
        if self.isChecked() == bool(on):
            return
        self.blockSignals(True)
        self.setChecked(bool(on))
        self.blockSignals(False)
        self._pos = 1.0 if on else 0.0
        self.update()

    def paintEvent(self, _e) -> None:
        c = look.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        on = self.isChecked()
        if not self.isEnabled():
            p.setOpacity(.45)
        p.setPen(QColor(c["accent"] if on else c["line2"]))
        p.setBrush(QColor(c["accent"] if on else c["panel3"]))
        p.drawRoundedRect(QRectF(.5, .5, w - 1, h - 1), h / 2, h / 2)
        d = h - 8
        x = 4 + (w - d - 8) * self._pos
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["ink"] if on else c["muted"]))
        p.drawEllipse(QRectF(x, 4, d, d))


class Bitrate(QComboBox):
    """A bitrate: pick one from the list or type your own. With `auto`, 0 means Automatic."""
    changed = Signal(int)

    def __init__(self, value: int, choices: list[int], unit: str, lo: int, hi: int, auto: bool = False) -> None:
        super().__init__()
        self.unit, self.lo, self.hi, self.auto = unit, lo, hi, auto
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setCompleter(None)
        for v in ([0] if auto else []) + choices:
            self.addItem(self._text(v), v)
        self.setValue(value)
        self.activated.connect(lambda _i: self._done())
        self.lineEdit().editingFinished.connect(self._done)

    def _text(self, v: int) -> str:
        return "Automatic" if self.auto and not v else f"{v} {self.unit}"

    def value(self) -> int:
        m = re.match(r"\s*(\d+)", self.currentText())
        if not m:
            return 0 if self.auto else self._value
        v = int(m.group(1))
        return 0 if self.auto and not v else max(self.lo, min(self.hi, v))

    def setValue(self, v: int) -> None:
        self._value = int(v)
        self.setCurrentText(self._text(self._value))

    def _done(self) -> None:
        v = self.value()
        new = v != self._value
        self.setValue(v)
        if new:
            self.changed.emit(v)


class Card(QFrame):
    """Rounded panel. `self.body` is its vertical layout, `self.head` the title row (when it has a title)."""

    def __init__(self, title: str = "", sub: str = "") -> None:
        super().__init__()
        self.setObjectName("card")
        self.body = QVBoxLayout(self)
        self.relayout()
        self.head = QHBoxLayout()
        self.head.setSpacing(look.s(6))
        if title:
            self.head.addWidget(label(title, "h2"))
            self.head.addStretch()
            self.body.addLayout(self.head)
        if sub:
            self.body.addWidget(label(sub, "muted", wrap=True))

    def relayout(self) -> None:
        """Padding follows the app size and compact options."""
        m = look.s(11 if look["compact"] else 16)
        self.body.setContentsMargins(m, m, m, m)
        self.body.setSpacing(look.s(5 if look["compact"] else 9))


def row(title: str, sub: str, control) -> QWidget:
    """Label (and explanation) on the left, control on the right."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, look.s(3), 0, look.s(3))
    h.setSpacing(look.s(14))
    text = QVBoxLayout()
    text.setSpacing(0)
    text.addWidget(label(title, "", wrap=True))
    if sub:
        text.addWidget(label(sub, "dim", wrap=True))
    h.addLayout(text, 1)
    if isinstance(control, QWidget):
        h.addWidget(control, 0, Qt.AlignRight | Qt.AlignVCenter)
    else:
        h.addLayout(control)
    return w


def slider(value: float, lo: float, hi: float, step: float, on, fmt=None, width: int = 190):
    """Slider with a read-out. Returns (widget, QSlider)."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    sl = QSlider(Qt.Horizontal)
    sl.setRange(0, round((hi - lo) / step))
    sl.setValue(round((float(value) - lo) / step))
    sl.setFixedWidth(look.s(width))
    out = QLabel()
    out.setMinimumWidth(look.s(44))
    out.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    fmt = fmt or (lambda x: f"{x:g}")

    def change(i: int) -> None:
        x = round(lo + i * step, 4)
        out.setText(fmt(x))
        on(x)
    out.setText(fmt(float(value)))
    sl.valueChanged.connect(change)
    h.addWidget(sl)
    h.addWidget(out)
    return w, sl


class Page(QScrollArea):
    """A scrolling page with a big title and a short line under it."""

    def __init__(self, title: str, sub: str = "") -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        self.setWidget(host)
        self.body = QVBoxLayout(host)
        self.relayout()
        self.head = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(label(title, "h1"))
        if sub:
            col.addWidget(label(sub, "muted", wrap=True))
        self.head.addLayout(col, 1)
        self.body.addLayout(self.head)
        self._goal = 0
        self._glide = Anim(self)
        self._glide.setEasingCurve(QEasingCurve.OutCubic)
        self._glide.valueChanged.connect(lambda v: self.verticalScrollBar().setValue(int(v)))

    def wheelEvent(self, e) -> None:
        """Mouse-wheel notches glide instead of jumping (touchpads already scroll pixel by pixel)."""
        bar, turn, ms = self.verticalScrollBar(), e.angleDelta().y(), look.anim(180)
        if not turn or not e.pixelDelta().isNull() or not bar.maximum() or not ms:
            return super().wheelEvent(e)
        start = self._goal if self._glide.playing() else bar.value()
        self._goal = max(0, min(bar.maximum(), round(start - turn * look.s(110) / 120)))
        self._glide.halt()
        self._glide.setDuration(ms)
        self._glide.setStartValue(bar.value())
        self._glide.setEndValue(self._goal)
        self._glide.play()
        e.accept()

    def relayout(self) -> None:
        m = look.s(14 if look["compact"] else 24)
        self.body.setContentsMargins(m, m, m, m)
        self.body.setSpacing(look.s(9 if look["compact"] else 13))
