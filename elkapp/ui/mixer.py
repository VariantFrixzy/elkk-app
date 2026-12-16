"""Audio mixer dock: per-source meter, fader, mute, filters / properties / advanced menu."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QSlider, QToolButton, QVBoxLayout, QWidget)

from .. import obs as O
from ..engine import Engine
from .looks import look
from .widgets import set_icon

DB_MIN, DB_MAX = -60.0, 0.0


class Meter(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(18)
        self.setMinimumWidth(120)
        self.level = [DB_MIN, DB_MIN]
        self.hold = [DB_MIN, DB_MIN]
        self.hold_t = [0.0, 0.0]
        self.muted = False
        self._shown = None

    def set_levels(self, lv) -> None:
        now = time.monotonic()
        for i in range(2):
            v = max(DB_MIN, min(DB_MAX + 6, lv[i] if i < len(lv) else lv[0]))
            self.level[i] = v
            if v >= self.hold[i] or now - self.hold_t[i] > 1.2:
                self.hold[i], self.hold_t[i] = v, now
        state = (*self.level, *self.hold, self.muted)
        if state != self._shown:            # nothing moved (silence): nothing to repaint
            self._shown = state
            self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        w, h = self.width(), self.height()
        col = look.colors()
        p.fillRect(0, 0, w, h, QColor(col["panel2"]))
        grad = QLinearGradient(0, 0, w, 0)
        grad.setColorAt(0.0, QColor(col["accent"]))
        grad.setColorAt(0.7, QColor(col["accent"]))
        grad.setColorAt(0.85, QColor("#e8a838"))
        grad.setColorAt(1.0, QColor("#e05555"))
        for i in range(2):
            y0, bh = 2 + i * 7, 6
            frac = (self.level[i] - DB_MIN) / (DB_MAX - DB_MIN)
            frac = max(0.0, min(1.0, frac))
            p.fillRect(QRectF(2, y0, (w - 4) * frac, bh), QColor(col["dim"]) if self.muted else grad)
            hf = max(0.0, min(1.0, (self.hold[i] - DB_MIN) / (DB_MAX - DB_MIN)))
            p.fillRect(QRectF(2 + (w - 4) * hf - 1, y0, 2, bh), QColor(col["text"]))
        p.setPen(QPen(QColor(look.colors()["line2"])))
        for db in range(-60, 1, 10):
            x = 2 + (w - 4) * (db - DB_MIN) / (DB_MAX - DB_MIN)
            p.drawLine(QPointF(x, h - 3), QPointF(x, h))


class Row(QWidget):
    def __init__(self, mixer: "Mixer", src) -> None:
        super().__init__()
        E, L = mixer.E, mixer.E.lib
        self.mixer, self.src = mixer, L.obs_source_get_ref(src)
        self.name = E.name_of(src)
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 4, 6, 4)
        top = QHBoxLayout()
        self.label = QLabel(self.name)
        self.label.setStyleSheet("font-weight:600;")
        self.db = QLabel("0.0 dB")
        self.db.setObjectName("dim")
        top.addWidget(self.label, 1)
        top.addWidget(self.db)
        v.addLayout(top)
        self.meter = Meter()
        v.addWidget(self.meter)
        row = QHBoxLayout()
        self.mute = QToolButton()
        self.mute.setCheckable(True)
        set_icon(self.mute, "volume")
        self.mute.toggled.connect(self._mute)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(-600, 200)          # tenths of a dB
        self.slider.valueChanged.connect(self._vol)
        gear = QToolButton()
        set_icon(gear, "more")
        gear.setPopupMode(QToolButton.InstantPopup)
        gear.setMenu(self._menu())
        row.addWidget(self.mute)
        row.addWidget(self.slider, 1)
        row.addWidget(gear)
        v.addLayout(row)
        self._sync()
        self._lv = [DB_MIN, DB_MIN]
        self.handle = E.meter(self.src, self._levels)

    def _menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction("Filters").triggered.connect(lambda: self.mixer.filters.emit(self.name))
        m.addAction("Properties").triggered.connect(lambda: self.mixer.properties.emit(self.name))
        m.addAction("Advanced Audio Properties").triggered.connect(self.mixer.advanced.emit)
        mon = m.addMenu("Audio Monitoring")
        for i, n in enumerate(("Monitor Off", "Monitor Only (mute output)", "Monitor and Output")):
            a = mon.addAction(n)
            a.triggered.connect(lambda _=False, i=i: self.mixer.E.lib.obs_source_set_monitoring_type(self.src, i))
        return m

    def _sync(self) -> None:
        L = self.mixer.E.lib
        self.slider.blockSignals(True)
        mul = max(L.obs_source_get_volume(self.src), 1e-6)
        db = max(-60.0, min(20.0, 20 * math.log10(mul)))
        self.slider.setValue(int(db * 10))
        self.db.setText(f"{db:+.1f} dB")
        self.slider.blockSignals(False)
        self.mute.blockSignals(True)
        m = bool(L.obs_source_muted(self.src))
        self.mute.setChecked(m)
        set_icon(self.mute, "mute" if m else "volume")
        self.meter.muted = m
        self.mute.blockSignals(False)

    def _vol(self, v: int) -> None:
        db = v / 10
        self.mixer.E.lib.obs_source_set_volume(self.src, 0.0 if v <= -600 else 10 ** (db / 20))
        self.db.setText("-inf dB" if v <= -600 else f"{db:+.1f} dB")

    def _mute(self, on: bool) -> None:
        self.mixer.E.lib.obs_source_set_muted(self.src, on)
        set_icon(self.mute, "mute" if on else "volume")
        self.meter.muted = on

    def _levels(self, mag, peak) -> None:      # libobs thread
        self._lv = peak

    def dispose(self) -> None:
        try:
            self.mixer.E.drop_meter(self.handle)
        finally:
            self.mixer.E.release(self.src)


class Mixer(QWidget):
    filters = Signal(str)
    properties = Signal(str)
    advanced = Signal()

    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self.E = engine
        self.rows: list[Row] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        lay.addWidget(self.scroll)
        self.host = QWidget()
        self.vl = QVBoxLayout(self.host)
        self.vl.setContentsMargins(0, 0, 0, 0)
        self.vl.addStretch()
        self.scroll.setWidget(self.host)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)     # runs only while the meters are on screen

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.timer.start(33)

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self.timer.stop()

    def refresh(self, scene_sources: list) -> None:
        """Rebuild rows: global audio channels + audio sources used by the shown scene."""
        for r in self.rows:
            r.dispose()
            r.setParent(None)
            r.deleteLater()
        self.rows = []
        E, L = self.E, self.E.lib
        seen: set[str] = set()
        ordered = []
        for ch in range(1, 5):
            s = L.obs_get_output_source(ch)
            if s:
                ordered.append(s)
        ordered += [L.obs_source_get_ref(s) for s in scene_sources]
        for s in ordered:
            nm = E.name_of(s)
            if nm in seen or not E.has_audio(s):
                E.release(s)
                continue
            seen.add(nm)
            r = Row(self, s)
            E.release(s)
            self.rows.append(r)
            self.vl.insertWidget(self.vl.count() - 1, r)

    def _tick(self) -> None:
        if not self.isVisible():
            return
        for r in self.rows:
            r.meter.set_levels(r._lv)

    def sync(self) -> None:
        for r in self.rows:
            r._sync()
