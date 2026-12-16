"""Animations that step at the screen's own refresh rate. Qt steps its own about 60 times a second, which looks
choppy on a 144 or 240 Hz monitor. The timer of an animation only runs while it is playing."""
from __future__ import annotations

from PySide6.QtCore import QElapsedTimer, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QGuiApplication


def frame_ms() -> int:
    """Milliseconds per frame of the fastest monitor (240 Hz at most)."""
    hz = max((s.refreshRate() for s in QGuiApplication.screens()), default=60.0)
    return max(4, int(1000 / min(max(hz, 60.0), 240.0)))


class Anim(QVariantAnimation):
    """A QVariantAnimation driven by play() instead of start(): same values, easing and valueChanged."""
    done = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._delay = 0
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._step)

    def play(self, delay: int = 0) -> None:
        self._delay = delay
        self.setCurrentTime(0)
        self._clock.start()
        self._timer.start(frame_ms())

    def halt(self) -> None:
        self._timer.stop()

    def playing(self) -> bool:
        return self._timer.isActive()

    def _step(self) -> None:
        t = self._clock.elapsed() - self._delay
        if t < 0:
            return
        end = self.duration()
        if t >= end:
            self._timer.stop()
        self.setCurrentTime(min(t, end))
        if t >= end:
            self.done.emit()
