"""Add-source, transform, filters and advanced-audio dialogs."""
from __future__ import annotations

import ctypes as C

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSpinBox, QSplitter,
                               QTableWidget, QVBoxLayout, QWidget)

from .. import obs as O
from ..engine import Engine
from .props import PropertiesDialog, PropsForm

# user-facing source types, in OBS's order (id, label); unavailable ones are hidden
SOURCE_TYPES = [
    ("monitor_capture", "Display Capture"), ("window_capture", "Window Capture"), ("game_capture", "Game Capture"),
    ("dshow_input", "Video Capture Device"), ("wasapi_input_capture", "Audio Input Capture"),
    ("wasapi_output_capture", "Audio Output Capture"), ("wasapi_process_output_capture", "Application Audio Capture"),
    ("image_source", "Image"), ("slideshow_v2", "Image Slide Show"), ("ffmpeg_source", "Media Source"),
    ("text_gdiplus_v3", "Text (GDI+)"), ("text_ft2_source_v2", "Text (FreeType 2)"), ("color_source_v3", "Color Source"),
    ("browser_source", "Browser"), ("scene", "Scene"), ("group", "Group"),
]
AUDIO_ONLY = {"wasapi_input_capture", "wasapi_output_capture", "wasapi_process_output_capture"}


def type_label(eng: Engine, type_id: str) -> str:
    for i, label in SOURCE_TYPES:
        if i == type_id:
            return label
    return eng.display_name(type_id)


def available_source_types(eng: Engine) -> list[tuple[str, str, bool]]:
    have = set(eng.types("input"))
    out = []
    for tid, label in SOURCE_TYPES:
        if tid in ("scene", "group"):
            out.append((tid, label, True))
        else:
            out.append((tid, label, tid in have))
    return out


class AddSourceDialog(QDialog):
    """Create a new source of a type, or add an existing one."""

    def __init__(self, eng: Engine, type_id: str, parent=None) -> None:
        super().__init__(parent)
        self.E, self.type_id = eng, type_id
        self.existing_ptr = None
        self.setWindowTitle("Add " + type_label(eng, type_id))
        lay = QVBoxLayout(self)
        self.existing = QListWidget()
        self.existing.setMaximumHeight(110)
        srcs = eng.all_sources() if type_id != "scene" else eng.scenes()
        self._srcs = [s for s in srcs if eng.id_of(s) == type_id or (type_id == "scene" and eng.id_of(s) == "scene")]
        for s in srcs:
            if s not in self._srcs:
                eng.release(s)
        for s in self._srcs:
            self.existing.addItem(eng.name_of(s))
        self.name = QLineEdit(eng.unique_name(type_label(eng, type_id)))
        self.name.selectAll()
        form = QFormLayout()
        if type_id == "scene" or self._srcs:
            lay.addWidget(QLabel("Add existing" if type_id != "scene" else "Choose a scene to nest"))
            lay.addWidget(self.existing)
        if type_id != "scene":
            lay.addWidget(QLabel("Or create new"))
            form.addRow("Name:", self.name)
            lay.addLayout(form)
        self.visible = QCheckBox("Make source visible")
        self.visible.setChecked(True)
        lay.addWidget(self.visible)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.chosen_existing = None

    def _ok(self) -> None:
        if self.existing.currentRow() >= 0 and (self.type_id == "scene" or not self.name.text().strip()
                                                or self.existing.hasFocus() or self.existing.currentItem().isSelected()):
            self.chosen_existing = self.E.name_of(self._srcs[self.existing.currentRow()])
        elif self.type_id == "scene":
            return
        self.accept()

    def done(self, r) -> None:
        self.E.release_all(self._srcs)
        self._srcs = []
        super().done(r)


class TransformDialog(QDialog):
    def __init__(self, eng: Engine, item, parent=None) -> None:
        super().__init__(parent)
        self.E, self.it = eng, item
        self.setWindowTitle("Edit transform")
        t = eng.item_xform(item)
        src = eng.item_source(item)
        self.sw, self.sh = eng.lib.obs_source_get_width(src), eng.lib.obs_source_get_height(src)
        self.before = t
        form = QFormLayout(self)

        def dsp(v, lo=-100000, hi=100000, dec=2):
            s = QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setValue(v)
            s.valueChanged.connect(self._apply)
            return s
        self.x, self.y = dsp(t["x"]), dsp(t["y"])
        self.rot = dsp(t["rot"], -360, 360)
        w, h = eng.item_size(item)
        self.w, self.h = dsp(w, 0), dsp(h, 0)
        self.btype = QComboBox()
        self.btype.addItems(["No bounds", "Stretch to bounds", "Scale to inner bounds", "Scale to outer bounds",
                             "Scale to width of bounds", "Scale to height of bounds", "Maximum size only"])
        self.btype.setCurrentIndex(t["btype"])
        self.btype.currentIndexChanged.connect(self._apply)
        self.bw, self.bh = dsp(t["bw"], 0), dsp(t["bh"], 0)
        self.crop = [QSpinBox() for _ in range(4)]
        for s, v in zip(self.crop, t["crop"]):
            s.setRange(0, 100000)
            s.setValue(v)
            s.valueChanged.connect(self._apply)
        for lab, wdg in (("Position X", self.x), ("Position Y", self.y), ("Rotation", self.rot), ("Width", self.w),
                         ("Height", self.h), ("Bounding box", self.btype), ("Bounds width", self.bw), ("Bounds height", self.bh),
                         ("Crop left", self.crop[0]), ("Crop top", self.crop[1]), ("Crop right", self.crop[2]),
                         ("Crop bottom", self.crop[3])):
            form.addRow(lab + ":", wdg)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.Reset)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.Reset).clicked.connect(self._reset)
        form.addRow(bb)
        self._muted = False

    def _apply(self, *_) -> None:
        if self._muted:
            return
        cl, ct, cr, cb = [s.value() for s in self.crop]
        sw, sh = max(1, self.sw - cl - cr), max(1, self.sh - ct - cb)
        k = dict(x=self.x.value(), y=self.y.value(), rot=self.rot.value(), btype=self.btype.currentIndex(),
                 bw=self.bw.value(), bh=self.bh.value(), crop=(cl, ct, cr, cb))
        if k["btype"] == 0:
            k["sx"], k["sy"] = (self.w.value() / sw if self.w.value() else 1), (self.h.value() / sh if self.h.value() else 1)
        self.E.set_item_xform(self.it, **k)

    def _reset(self) -> None:
        self.E.set_item_xform(self.it, x=0, y=0, rot=0, sx=1, sy=1, btype=0, crop=(0, 0, 0, 0))
        self.reject()

    def reject(self) -> None:
        b = self.before
        self.E.set_item_xform(self.it, x=b["x"], y=b["y"], rot=b["rot"], sx=b["sx"], sy=b["sy"], btype=b["btype"],
                              bw=b["bw"], bh=b["bh"], crop=b["crop"])
        super().reject()


def filter_choices(eng: Engine, src) -> list[tuple[str, str]]:
    """(type id, label) of filters that fit this source (audio filters for audio, effect filters for video)."""
    is_audio, is_video = eng.has_audio(src), eng.has_video(src)
    out = []
    for fid in eng.types("filter"):
        fl = eng.flags(fid)
        if (is_audio and fl & O.OBS_SOURCE_AUDIO and not fl & O.OBS_SOURCE_VIDEO) or (is_video and fl & O.OBS_SOURCE_VIDEO):
            out.append((fid, eng.display_name(fid)))
    out.sort(key=lambda x: x[1].lower())
    return out


class FiltersDialog(QDialog):
    def __init__(self, eng: Engine, src, parent=None) -> None:
        super().__init__(parent)
        self.E, self.src = eng, src
        self.setWindowTitle(f"Filters for '{eng.name_of(src)}'")
        self.resize(820, 520)
        self.filters: list = []
        sp = QSplitter()
        left = QWidget()
        ll = QVBoxLayout(left)
        self.lst = QListWidget()
        self.lst.setDragDropMode(QAbstractItemView.NoDragDrop)
        row = QHBoxLayout()
        self.add = QPushButton("+")
        self.rem = QPushButton("−")
        self.up = QPushButton("▲")
        self.dn = QPushButton("▼")
        for b in (self.add, self.rem, self.up, self.dn):
            b.setFixedWidth(34)
            row.addWidget(b)
        row.addStretch()
        ll.addWidget(QLabel("Filters (top runs first)" if eng.has_audio(src) else "Effect filters"))
        ll.addWidget(self.lst)
        ll.addLayout(row)
        self.right = QVBoxLayout()
        rw = QWidget()
        rw.setLayout(self.right)
        sp.addWidget(left)
        sp.addWidget(rw)
        sp.setStretchFactor(1, 1)
        lay = QVBoxLayout(self)
        lay.addWidget(sp)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.accept)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        self.form = None
        self.add.clicked.connect(self._add_menu)
        self.rem.clicked.connect(self._remove)
        self.up.clicked.connect(lambda: self._move(-1))
        self.dn.clicked.connect(lambda: self._move(1))
        self.lst.currentRowChanged.connect(self._show)
        self.lst.itemChanged.connect(self._toggled)
        self._reload()

    def _reload(self, select: int = 0) -> None:
        self.E.release_all(self.filters)
        self.filters = self.E.filters(self.src)
        self.lst.blockSignals(True)
        self.lst.clear()
        for f in self.filters:
            it = QListWidgetItem(self.E.name_of(f))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEditable)
            it.setCheckState(Qt.Checked if self.E.lib.obs_source_enabled(f) else Qt.Unchecked)
            self.lst.addItem(it)
        self.lst.blockSignals(False)
        if self.filters:
            self.lst.setCurrentRow(max(0, min(select, len(self.filters) - 1)))
        else:
            self._show(-1)

    def _show(self, row: int) -> None:
        if self.form:
            self.form.dispose()
            self.form.setParent(None)
            self.form.deleteLater()
            self.form = None
        if 0 <= row < len(self.filters):
            self.form = PropsForm(self.E, self.filters[row])
            self.right.addWidget(self.form)

    def _toggled(self, item) -> None:
        r = self.lst.row(item)
        if 0 <= r < len(self.filters):
            self.E.lib.obs_source_set_enabled(self.filters[r], item.checkState() == Qt.Checked)
            new = item.text().strip()
            if new and new != self.E.name_of(self.filters[r]):
                self.E.lib.obs_source_set_name(self.filters[r], O.b(new))

    def _add_menu(self) -> None:
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        for fid, label in filter_choices(self.E, self.src):
            m.addAction(label).setData(fid)
        a = m.exec(self.add.mapToGlobal(self.add.rect().bottomLeft()))
        if a:
            fid = a.data()
            name = self._unique(a.text())
            f = self.E.add_filter(self.src, fid, name)
            self.E.release(f)
            self._reload(len(self.filters))
            self.lst.setCurrentRow(self.lst.count() - 1)

    def _unique(self, base: str) -> str:
        names = {self.E.name_of(f) for f in self.filters}
        n, nm = 1, base
        while nm in names:
            n += 1
            nm = f"{base} {n}"
        return nm

    def _remove(self) -> None:
        r = self.lst.currentRow()
        if 0 <= r < len(self.filters):
            self.E.lib.obs_source_filter_remove(self.src, self.filters[r])
            self._reload(r)

    def _move(self, d: int) -> None:
        r = self.lst.currentRow()
        if not (0 <= r < len(self.filters)):
            return
        # no reorder call is bound: re-add filters in the new order (settings are kept: same objects)
        order = list(self.filters)
        j = r + d
        if not (0 <= j < len(order)):
            return
        order[r], order[j] = order[j], order[r]
        held = [self.E.lib.obs_source_get_ref(f) for f in order]
        for f in order:
            self.E.lib.obs_source_filter_remove(self.src, f)
        for f in held:
            self.E.lib.obs_source_filter_add(self.src, f)
        self.E.release_all(held)
        self._reload(j)

    def done(self, r) -> None:
        if self.form:
            self.form.dispose()
        self.E.release_all(self.filters)
        self.filters = []
        super().done(r)


class AdvancedAudioDialog(QDialog):
    def __init__(self, eng: Engine, parent=None) -> None:
        super().__init__(parent)
        self.E = eng
        self.setWindowTitle("Advanced audio properties")
        self.resize(900, 380)
        lay = QVBoxLayout(self)
        self.srcs = [s for s in eng.all_sources() if eng.has_audio(s)]
        L = eng.lib
        cols = ["Name", "Volume %", "Mono", "Balance", "Sync offset (ms)", "Monitoring"] + [f"Track {i}" for i in range(1, 7)]
        t = QTableWidget(len(self.srcs), len(cols))
        t.setHorizontalHeaderLabels(cols)
        t.verticalHeader().hide()
        t.setColumnWidth(0, 200)
        for r, s in enumerate(self.srcs):
            t.setItem(r, 0, __import__("PySide6.QtWidgets", fromlist=["QTableWidgetItem"]).QTableWidgetItem(eng.name_of(s)))
            vol = QDoubleSpinBox()
            vol.setRange(0, 400)
            vol.setValue(round(L.obs_source_get_volume(s) * 100, 1))
            vol.valueChanged.connect(lambda v, s=s: L.obs_source_set_volume(s, v / 100))
            t.setCellWidget(r, 1, vol)
            mono = QCheckBox()
            mono.setChecked(bool(L.obs_source_get_flags(s) & 2))
            mono.toggled.connect(lambda v, s=s: L.obs_source_set_flags(s, (L.obs_source_get_flags(s) & ~2) | (2 if v else 0)))
            t.setCellWidget(r, 2, mono)
            bal = QDoubleSpinBox()
            bal.setRange(0, 1)
            bal.setSingleStep(0.05)
            bal.setValue(L.obs_source_get_balance_value(s))
            bal.valueChanged.connect(lambda v, s=s: L.obs_source_set_balance_value(s, v))
            t.setCellWidget(r, 3, bal)
            sync = QSpinBox()
            sync.setRange(-20000, 20000)
            sync.setValue(int(L.obs_source_get_sync_offset(s) // 1_000_000))
            sync.valueChanged.connect(lambda v, s=s: L.obs_source_set_sync_offset(s, v * 1_000_000))
            t.setCellWidget(r, 4, sync)
            mon = QComboBox()
            mon.addItems(["Monitor Off", "Monitor Only (mute output)", "Monitor and Output"])
            mon.setCurrentIndex(L.obs_source_get_monitoring_type(s))
            mon.currentIndexChanged.connect(lambda i, s=s: L.obs_source_set_monitoring_type(s, i))
            t.setCellWidget(r, 5, mon)
            mixers = L.obs_source_get_audio_mixers(s)
            for k in range(6):
                cb = QCheckBox()
                cb.setChecked(bool(mixers & (1 << k)))
                cb.toggled.connect(lambda v, s=s, k=k: L.obs_source_set_audio_mixers(
                    s, (L.obs_source_get_audio_mixers(s) & ~(1 << k)) | ((1 << k) if v else 0)))
                t.setCellWidget(r, 6 + k, cb)
        lay.addWidget(t)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.accept)
        lay.addWidget(bb)

    def done(self, r) -> None:
        self.E.release_all(self.srcs)
        super().done(r)
