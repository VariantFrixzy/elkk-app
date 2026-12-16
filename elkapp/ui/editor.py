"""Clip editor: trim/cut, speed, color, titles, fades, aspect, render. Plays the source with Qt Multimedia."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMessageBox, QProgressBar, QPushButton, QSlider, QSpinBox, QTabWidget,
                               QVBoxLayout, QWidget)

from .looks import look
from ..clips import Clips, ffmpeg_path
from ..editor import Editor

LOOKS = {"None": {}, "Vivid": {"contrast": 1.15, "saturation": 1.35}, "Warm": {"temp": 5200, "saturation": 1.1},
         "Cool": {"temp": 8200}, "Cinematic": {"contrast": 1.2, "saturation": .85, "vignette": .5},
         "Black & white": {"saturation": 0, "contrast": 1.1}, "Faded": {"contrast": .85, "brightness": .04, "saturation": .8}}


def tc(sec: float) -> str:
    sec = max(0.0, sec)
    return f"{int(sec // 60)}:{sec % 60:05.2f}"


class Timeline(QWidget):
    """Source-time axis. Bright = kept segments, dark = removed. Click = move playhead / select a segment."""

    def __init__(self, ed: "EditorWindow") -> None:
        super().__init__()
        self.ed = ed
        self.setMinimumHeight(70)
        self.setMouseTracking(True)

    def _x(self, t: float) -> float:
        return 6 + (self.width() - 12) * t / max(self.ed.duration, 0.01)

    def _t(self, x: float) -> float:
        return max(0.0, min(self.ed.duration, (x - 6) / max(1, self.width() - 12) * self.ed.duration))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(look.colors()["panel2"]))
        if self.ed.wave:
            from PySide6.QtGui import QPixmap
            pm = QPixmap(self.ed.wave)
            if not pm.isNull():
                p.setOpacity(0.5)
                p.drawPixmap(QRectF(6, 24, self.width() - 12, self.height() - 30).toRect(), pm)
                p.setOpacity(1.0)
        for i, s in enumerate(self.ed.segs):
            r = QRectF(self._x(s["in"]), 6, self._x(s["out"]) - self._x(s["in"]), self.height() - 12)
            col = QColor("#3f7a45" if i != self.ed.sel else "#7fc98a")
            col.setAlpha(150)
            p.fillRect(r, col)
            p.setPen(QPen(QColor(look.colors()["accent"]), 1))
            p.drawRect(r)
            if s.get("speed", 1) != 1 or s.get("mute"):
                p.setPen(QColor("#fff"))
                p.drawText(r.adjusted(4, 2, 0, 0), Qt.AlignTop | Qt.AlignLeft, f"{s.get('speed', 1)}x" + (" 🔇" if s.get("mute") else ""))
        x = self._x(self.ed.pos)
        p.setPen(QPen(QColor("#ff5555"), 2))
        p.drawLine(QPoint(int(x), 0), QPoint(int(x), self.height()))

    def mousePressEvent(self, e) -> None:
        t = self._t(e.position().x())
        self.ed.seek(t)
        self.ed.sel = next((i for i, s in enumerate(self.ed.segs) if s["in"] <= t <= s["out"]), -1)
        self.ed.sync_seg()
        self.update()

    def mouseMoveEvent(self, e) -> None:
        if e.buttons() & Qt.LeftButton:
            self.ed.seek(self._t(e.position().x()))


class EditorWindow(QDialog):
    def __init__(self, clips: Clips, name: str, parent=None) -> None:
        super().__init__(parent)
        self.c, self.name = clips, name
        self.ed = Editor(clips)
        self.path = clips.path_of(name)
        info = self.ed.probe(self.path) if ffmpeg_path() else {"duration": 0, "w": 1920, "h": 1080, "fps": 60, "audio": True}
        self.info = info
        self.duration = info["duration"] or 1.0
        self.pos = 0.0
        self.sel = 0
        self.segs = [{"in": 0.0, "out": self.duration, "speed": 1.0, "mute": False}]
        self.titles: list[dict] = []
        self.color: dict = {}
        self.wave = self.ed.waveform(self.path) if ffmpeg_path() and info["audio"] and self.duration < 1200 else ""
        self.setWindowTitle(f"Edit - {name}")
        self.resize(1180, 740)

        root = QHBoxLayout(self)
        left = QVBoxLayout()
        self.video = QVideoWidget()
        self.video.setMinimumSize(560, 315)
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.player.setSource(QUrl.fromLocalFile(str(self.path)))
        self.player.positionChanged.connect(self._pos)
        left.addWidget(self.video, 1)
        bar = QHBoxLayout()
        self.play = QPushButton("▶")
        self.play.setFixedWidth(44)
        self.play.clicked.connect(self._toggle)
        self.tcl = QLabel("0:00.00 / " + tc(self.duration))
        bar.addWidget(self.play)
        bar.addWidget(self.tcl)
        bar.addStretch()
        for text, fn in (("✂ Cut here (S)", self.split), ("Remove part (Del)", self.remove), ("Reset", self.reset)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            bar.addWidget(b)
        left.addLayout(bar)
        self.tl = Timeline(self)
        left.addWidget(self.tl)
        root.addLayout(left, 3)

        tabs = QTabWidget()
        tabs.addTab(self._clip_tab(), "Clip")
        tabs.addTab(self._frame_tab(), "Frame")
        tabs.addTab(self._color_tab(), "Color")
        tabs.addTab(self._titles_tab(), "Titles")
        tabs.addTab(self._deliver_tab(), "Deliver")
        tabs.setMinimumWidth(340)
        root.addWidget(tabs, 1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._job)
        self.timer.start(300)
        self.sync_seg()

    # ---------------------------------------------------------------- playback
    def _toggle(self) -> None:
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
            self.play.setText("▶")
        else:
            self.player.play()
            self.play.setText("⏸")

    def seek(self, t: float) -> None:
        self.pos = t
        self.player.setPosition(int(t * 1000))
        self.tl.update()

    def _pos(self, ms: int) -> None:
        self.pos = ms / 1000
        # skip removed parts while playing
        if self.player.playbackState() == QMediaPlayer.PlayingState and self.segs:
            if not any(s["in"] - 0.02 <= self.pos <= s["out"] for s in self.segs):
                nxt = next((s for s in self.segs if s["in"] > self.pos), None)
                if nxt:
                    self.player.setPosition(int(nxt["in"] * 1000))
                else:
                    self.player.pause()
                    self.play.setText("▶")
        self.tcl.setText(f"{tc(self.pos)} / {tc(self.duration)}")
        self.tl.update()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key_S:
            self.split()
        elif e.key() == Qt.Key_Delete:
            self.remove()
        elif e.key() == Qt.Key_Space:
            self._toggle()
        elif e.key() == Qt.Key_Left:
            self.seek(max(0, self.pos - 1 / max(1, self.info["fps"])))
        elif e.key() == Qt.Key_Right:
            self.seek(min(self.duration, self.pos + 1 / max(1, self.info["fps"])))
        else:
            super().keyPressEvent(e)

    # ---------------------------------------------------------------- editing
    def split(self) -> None:
        for i, s in enumerate(self.segs):
            if s["in"] + 0.05 < self.pos < s["out"] - 0.05:
                a, b = dict(s, out=self.pos), dict(s, **{"in": self.pos})
                self.segs[i:i + 1] = [a, b]
                self.sel = i + 1
                break
        self.sync_seg()
        self.tl.update()

    def remove(self) -> None:
        if 0 <= self.sel < len(self.segs) and len(self.segs) > 1:
            del self.segs[self.sel]
            self.sel = min(self.sel, len(self.segs) - 1)
        self.sync_seg()
        self.tl.update()

    def reset(self) -> None:
        self.segs = [{"in": 0.0, "out": self.duration, "speed": 1.0, "mute": False}]
        self.sel = 0
        self.sync_seg()
        self.tl.update()

    # ---------------------------------------------------------------- tabs
    def _clip_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.seg_lab = QLabel()
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.25, 4)
        self.speed.setSingleStep(0.25)
        self.speed.setSuffix("x")
        self.speed.valueChanged.connect(lambda v: self._seg(speed=v))
        self.mute = QCheckBox("Mute this part")
        self.mute.toggled.connect(lambda v: self._seg(mute=v))
        self.vol = QDoubleSpinBox()
        self.vol.setRange(0, 2)
        self.vol.setSingleStep(0.1)
        self.vol.setValue(1)
        self.vol.valueChanged.connect(lambda v: self._seg(volume=v))
        self.fi, self.fo = QDoubleSpinBox(), QDoubleSpinBox()
        for s in (self.fi, self.fo):
            s.setRange(0, 5)
            s.setSingleStep(0.25)
            s.setSuffix(" s")
        self.fade_in_all, self.fade_out_all = QDoubleSpinBox(), QDoubleSpinBox()
        for s in (self.fade_in_all, self.fade_out_all):
            s.setRange(0, 5)
            s.setSingleStep(0.25)
            s.setSuffix(" s")
        f.addRow(self.seg_lab)
        f.addRow("Speed", self.speed)
        f.addRow(self.mute)
        f.addRow("Volume", self.vol)
        f.addRow("Fade in whole video", self.fade_in_all)
        f.addRow("Fade out whole video", self.fade_out_all)
        return w

    def sync_seg(self) -> None:
        ok = 0 <= self.sel < len(self.segs)
        s = self.segs[self.sel] if ok else {}
        self.seg_lab.setText(f"Selected part: {tc(s['in'])} → {tc(s['out'])}" if ok else "Click a part on the timeline")
        for wdg, v in ((self.speed, s.get("speed", 1.0)), (self.vol, s.get("volume", 1.0))):
            wdg.blockSignals(True)
            wdg.setValue(v)
            wdg.blockSignals(False)
        self.mute.blockSignals(True)
        self.mute.setChecked(bool(s.get("mute")))
        self.mute.blockSignals(False)

    def _seg(self, **kw) -> None:
        if 0 <= self.sel < len(self.segs):
            self.segs[self.sel].update(kw)
            self.tl.update()

    def _frame_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.aspect = QComboBox()
        for k, n in (("source", "Same as source"), ("16:9", "16:9 widescreen"), ("9:16", "9:16 TikTok / Reels / Shorts"),
                     ("1:1", "1:1 square"), ("4:5", "4:5 Instagram")):
            self.aspect.addItem(n, k)
        self.cx, self.cy = QSlider(Qt.Horizontal), QSlider(Qt.Horizontal)
        for s in (self.cx, self.cy):
            s.setRange(0, 100)
            s.setValue(50)
        f.addRow("Frame", self.aspect)
        f.addRow("Crop position X", self.cx)
        f.addRow("Crop position Y", self.cy)
        return w

    def _color_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        looks = QComboBox()
        looks.addItems(list(LOOKS))
        f.addRow("Look", looks)
        self.csl: dict[str, tuple[QSlider, float, float, float]] = {}
        for key, lo, hi, d in (("brightness", -.5, .5, 0), ("contrast", .5, 2, 1), ("saturation", 0, 3, 1), ("gamma", .5, 2, 1),
                               ("temp", 2000, 12000, 6500), ("vignette", 0, 1, 0)):
            s = QSlider(Qt.Horizontal)
            s.setRange(0, 1000)
            s.setValue(int((d - lo) / (hi - lo) * 1000))
            self.csl[key] = (s, lo, hi, d)
            f.addRow(key.title(), s)

        def look(i):
            vals = LOOKS[looks.currentText()]
            for k, (sl, lo, hi, d) in self.csl.items():
                sl.setValue(int((vals.get(k, d) - lo) / (hi - lo) * 1000))
        looks.currentIndexChanged.connect(look)
        return w

    def _color_values(self) -> dict:
        return {k: lo + sl.value() / 1000 * (hi - lo) for k, (sl, lo, hi, d) in self.csl.items()}

    def _titles_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.tlist = QListWidget()
        v.addWidget(self.tlist)
        row = QHBoxLayout()
        add = QPushButton("Add title at playhead")
        add.clicked.connect(self._add_title)
        rem = QPushButton("Remove")
        rem.clicked.connect(self._rem_title)
        row.addWidget(add)
        row.addWidget(rem)
        v.addLayout(row)
        f = QFormLayout()
        self.t_text = QLineEdit()
        self.t_size = QSpinBox()
        self.t_size.setRange(20, 240)
        self.t_size.setValue(72)
        self.t_color = QPushButton("#ffffff")
        self.t_box = QCheckBox("Background box")
        self.t_pos = QComboBox()
        for n, x, y in (("Bottom", .5, .88), ("Center", .5, .5), ("Top", .5, .08), ("Left", .04, .88), ("Right", .96, .88)):
            self.t_pos.addItem(n, (x, y))
        self.t_start, self.t_end = QDoubleSpinBox(), QDoubleSpinBox()
        for s in (self.t_start, self.t_end):
            s.setRange(0, 3600)
            s.setSuffix(" s")
        self.t_end.setValue(5)
        for lab, wd in (("Text", self.t_text), ("Size", self.t_size), ("Color", self.t_color), ("", self.t_box),
                        ("Position", self.t_pos), ("Shows from", self.t_start), ("until", self.t_end)):
            f.addRow(lab, wd)
        v.addLayout(f)
        self.t_color.clicked.connect(self._pick_color)
        for sig in (self.t_text.textEdited, self.t_size.valueChanged, self.t_box.toggled, self.t_pos.currentIndexChanged,
                    self.t_start.valueChanged, self.t_end.valueChanged):
            sig.connect(lambda *_: self._upd_title())
        self.tlist.currentRowChanged.connect(self._show_title)
        return w

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(QColor(self.t_color.text()), self)
        if c.isValid():
            self.t_color.setText(c.name())
            self.t_color.setStyleSheet(f"background:{c.name()};color:{'#000' if c.lightness() > 128 else '#fff'};")
            self._upd_title()

    def _add_title(self) -> None:
        self.titles.append({"text": "Your title", "start": self.pos, "end": self.pos + 4, "x": .5, "y": .88, "size": 72, "color": "#ffffff", "box": False})
        self.tlist.addItem("Your title")
        self.tlist.setCurrentRow(len(self.titles) - 1)

    def _rem_title(self) -> None:
        r = self.tlist.currentRow()
        if r >= 0:
            del self.titles[r]
            self.tlist.takeItem(r)

    def _show_title(self, r: int) -> None:
        if r < 0 or r >= len(self.titles):
            return
        t = self.titles[r]
        for wd in (self.t_text, self.t_size, self.t_box, self.t_pos, self.t_start, self.t_end):
            wd.blockSignals(True)
        self.t_text.setText(t["text"])
        self.t_size.setValue(int(t["size"]))
        self.t_box.setChecked(bool(t["box"]))
        self.t_start.setValue(t["start"])
        self.t_end.setValue(t["end"])
        self.t_color.setText(t["color"])
        for wd in (self.t_text, self.t_size, self.t_box, self.t_pos, self.t_start, self.t_end):
            wd.blockSignals(False)

    def _upd_title(self) -> None:
        r = self.tlist.currentRow()
        if r < 0:
            return
        x, y = self.t_pos.currentData()
        self.titles[r].update(text=self.t_text.text(), size=self.t_size.value(), box=self.t_box.isChecked(), x=x, y=y,
                              start=self.t_start.value(), end=self.t_end.value(), color=self.t_color.text())
        self.tlist.item(r).setText(self.t_text.text() or "(empty)")

    def _deliver_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.out_name = QLineEdit(self.path.stem + " (edit)")
        self.fmt = QComboBox()
        fm = self.c.export_formats()
        for k, n in (("mp4", "MP4 (H.264)"), ("mov", "MOV (H.264)"), ("webm", "WebM (VP9)"), ("gif", "GIF")):
            if k != "webm" or fm.get("webm", True):
                self.fmt.addItem(n, k)
        self.res = QComboBox()
        for k, n in ((720, "720p"), (1080, "1080p"), (1440, "1440p"), (2160, "4K")):
            self.res.addItem(n, k)
        self.res.setCurrentIndex(1)
        self.fps = QComboBox()
        for k in (30, 60, 120):
            self.fps.addItem(f"{k} fps", k)
        self.fps.setCurrentIndex(1)
        self.qual = QComboBox()
        for k, n in (("low", "Small file"), ("medium", "Balanced"), ("high", "Best")):
            self.qual.addItem(n, k)
        self.qual.setCurrentIndex(1)
        self.job_lab = QLabel("")
        self.job_lab.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        go = QPushButton("Render to Clips folder")
        go.setObjectName("primary")
        go.clicked.connect(self._render)
        cancel = QPushButton("Cancel render")
        cancel.clicked.connect(self.ed.cancel)
        for lab, wd in (("File name", self.out_name), ("Format", self.fmt), ("Resolution", self.res), ("Frame rate", self.fps),
                        ("Quality", self.qual)):
            f.addRow(lab, wd)
        f.addRow(go)
        f.addRow(self.bar)
        f.addRow(self.job_lab)
        f.addRow(cancel)
        return w

    def _spec(self) -> dict:
        return {"name": self.out_name.text(), "format": self.fmt.currentData(), "res": self.res.currentData(),
                "fps": self.fps.currentData(), "quality": self.qual.currentData(), "aspect": self.aspect.currentData(),
                "crop_x": self.cx.value() / 100, "crop_y": self.cy.value() / 100, "color": self._color_values(),
                "fade_in": self.fade_in_all.value(), "fade_out": self.fade_out_all.value(), "titles": self.titles,
                "segments": [{**s, "name": self.name} for s in self.segs]}

    def _render(self) -> None:
        if not ffmpeg_path():
            QMessageBox.information(self, "Export tools", "Install the export tools first (Clips > Controls).")
            return
        ok, msg = self.ed.render(self._spec())
        self.job_lab.setText(msg)

    def _job(self) -> None:
        j = self.ed.job
        self.bar.setVisible(j["state"] == "running")
        self.bar.setValue(int(j.get("pct", 0)))
        if j["state"] in ("done", "error"):
            self.job_lab.setText(j["msg"])

    def done(self, r) -> None:
        self.ed.cancel()
        self.player.stop()
        self.player.setSource(QUrl())
        super().done(r)
