"""Generic properties editor: builds a form from any libobs source/filter's property list (like OBS does)."""
from __future__ import annotations

import ctypes as C

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFontDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPlainTextEdit,
                               QPushButton, QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget)

from .. import obs as O
from ..engine import Engine

BOOL, INT, FLOAT, TEXT, PATH, LIST, COLOR, BUTTON, FONT, ELIST, FRAMERATE, GROUP, COLORA = range(1, 14)
LIST_FMT_INT, LIST_FMT_FLOAT, LIST_FMT_STRING, LIST_FMT_BOOL = 1, 2, 3, 4
PATH_FILE, PATH_SAVE, PATH_DIR = 0, 1, 2
TEXT_PASSWORD, TEXT_MULTI, TEXT_INFO = 1, 2, 3


def _sig_extra(L) -> None:
    """Property accessors that aren't in the main signature table yet."""
    for name, res, args in (("obs_property_int_type", C.c_int, [O.P]), ("obs_property_float_type", C.c_int, [O.P]),
                            ("obs_property_group_content", O.P, [O.P]), ("obs_data_get_default_string", C.c_char_p, [O.P, C.c_char_p]),
                            ("obs_data_has_user_value", C.c_bool, [O.P, C.c_char_p]),
                            ("obs_data_array_erase", None, [O.P, C.c_size_t]),
                            ("obs_property_float_suffix", C.c_char_p, [O.P]), ("obs_property_int_suffix", C.c_char_p, [O.P]),
                            ("obs_property_button_type", C.c_int, [O.P]), ("obs_property_button_url", C.c_char_p, [O.P])):
        if name not in L._sigs:
            L._sigs[name] = (name, res, args)


def prop_iter(L, props):
    p = L.obs_properties_first(props) if props else None
    while p:
        yield p
        nxt = C.c_void_p(p)
        if not L.obs_property_next(C.byref(nxt)):
            break
        p = nxt.value


class PropsForm(QWidget):
    """Edits `data` (an obs_data_t of a live source/filter) according to `props_fn()` (returns obs_properties_t)."""
    changed = Signal()

    def __init__(self, engine: Engine, src, parent=None) -> None:
        super().__init__(parent)
        self.E, self.src = engine, src
        _sig_extra(engine.lib)
        self.props = None
        self.data = engine.lib.obs_source_get_settings(src)
        self._building = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        lay.addWidget(self.scroll)
        self.rebuild()

    def closeEvent(self, e) -> None:
        self.dispose()
        super().closeEvent(e)

    def dispose(self) -> None:
        L = self.E.lib
        if self.props:
            L.obs_properties_destroy(self.props)
            self.props = None
        if self.data:
            L.obs_data_release(self.data)
            self.data = None

    # -------------------------------------------------------------- build
    def rebuild(self) -> None:
        L = self.E.lib
        if self.props:
            L.obs_properties_destroy(self.props)
        self.props = L.obs_source_get_properties(self.src)
        if self.props:
            L.obs_properties_apply_settings(self.props, self.data)
        host = QWidget()
        form = QFormLayout(host)
        form.setLabelAlignment(Qt.AlignRight)
        self._building = True
        pos = self.scroll.verticalScrollBar().value()
        self._fill(form, self.props)
        self._building = False
        self.scroll.setWidget(host)
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(pos))

    def _fill(self, form: QFormLayout, props) -> None:
        L = self.E.lib
        for p in prop_iter(L, props):
            if not L.obs_property_visible(p):
                continue
            name, desc, t = O.s_(L.obs_property_name(p)), O.s_(L.obs_property_description(p)), L.obs_property_get_type(p)
            w = self._widget(p, name, t, form)
            if w is None:
                continue
            w.setEnabled(bool(L.obs_property_enabled(p)))
            tip = O.s_(L.obs_property_long_description(p))
            if tip:
                w.setToolTip(tip)
            if t in (BOOL, BUTTON):
                form.addRow(w)
            else:
                form.addRow(desc + ":", w)

    def _modified(self, p) -> None:
        if self._building:
            return
        L = self.E.lib
        L.obs_source_update(self.src, self.data)
        if L.obs_property_modified(p, self.data):
            L.obs_source_update(self.src, self.data)
            QTimer.singleShot(0, self.rebuild)
        self.changed.emit()

    def _widget(self, p, name: str, t: int, form: QFormLayout):
        L, d = self.E.lib, self.data
        bn = O.b(name)
        if t == BOOL:
            w = QCheckBox(O.s_(L.obs_property_description(p)))
            w.setChecked(bool(L.obs_data_get_bool(d, bn)))
            w.toggled.connect(lambda v, p=p, bn=bn: (L.obs_data_set_bool(d, bn, v), self._modified(p)))
            return w
        if t == INT:
            lo, hi, st = L.obs_property_int_min(p), L.obs_property_int_max(p), L.obs_property_int_step(p) or 1
            val = int(L.obs_data_get_int(d, bn))
            if L.obs_property_int_type(p) == 1:        # slider
                row = QWidget()
                h = QHBoxLayout(row)
                h.setContentsMargins(0, 0, 0, 0)
                sl, sp = QSlider(Qt.Horizontal), QSpinBox()
                for x in (sl, sp):
                    x.setRange(lo, hi)
                    x.setSingleStep(st)
                    x.setValue(val)
                sl.valueChanged.connect(sp.setValue)
                sp.valueChanged.connect(sl.setValue)
                sp.valueChanged.connect(lambda v, p=p, bn=bn: (L.obs_data_set_int(d, bn, v), self._modified(p)))
                h.addWidget(sl, 1)
                h.addWidget(sp)
                return row
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setSingleStep(st)
            sp.setValue(val)
            sfx = O.s_(L.obs_property_int_suffix(p))
            if sfx:
                sp.setSuffix(" " + sfx)
            sp.valueChanged.connect(lambda v, p=p, bn=bn: (L.obs_data_set_int(d, bn, v), self._modified(p)))
            return sp
        if t == FLOAT:
            lo, hi, st = L.obs_property_float_min(p), L.obs_property_float_max(p), L.obs_property_float_step(p) or 0.1
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setSingleStep(st)
            sp.setDecimals(3 if st < 0.01 else 2)
            sp.setValue(L.obs_data_get_double(d, bn))
            sfx = O.s_(L.obs_property_float_suffix(p))
            if sfx:
                sp.setSuffix(" " + sfx)
            if L.obs_property_float_type(p) == 1:      # slider
                row = QWidget()
                h = QHBoxLayout(row)
                h.setContentsMargins(0, 0, 0, 0)
                sl = QSlider(Qt.Horizontal)
                sl.setRange(int(lo / st), int(hi / st))
                sl.setValue(int(sp.value() / st))
                sl.valueChanged.connect(lambda v: sp.setValue(v * st))
                sp.valueChanged.connect(lambda v: sl.setValue(int(round(v / st))))
                h.addWidget(sl, 1)
                h.addWidget(sp)
                sp.valueChanged.connect(lambda v, p=p, bn=bn: (L.obs_data_set_double(d, bn, v), self._modified(p)))
                return row
            sp.valueChanged.connect(lambda v, p=p, bn=bn: (L.obs_data_set_double(d, bn, v), self._modified(p)))
            return sp
        if t == TEXT:
            tt = L.obs_property_text_type(p)
            cur = O.s_(L.obs_data_get_string(d, bn))
            if tt == TEXT_INFO:
                lab = QLabel(cur)
                lab.setWordWrap(True)
                return lab
            if tt == TEXT_MULTI:
                w = QPlainTextEdit(cur)
                w.setMinimumHeight(90)
                w.textChanged.connect(lambda p=p, bn=bn, w=w: (L.obs_data_set_string(d, bn, O.b(w.toPlainText())), self._modified(p)))
                return w
            w = QLineEdit(cur)
            if tt == TEXT_PASSWORD:
                w.setEchoMode(QLineEdit.Password)
            w.textEdited.connect(lambda v, p=p, bn=bn: (L.obs_data_set_string(d, bn, O.b(v)), self._modified(p)))
            return w
        if t == PATH:
            pt, flt, dflt = L.obs_property_path_type(p), O.s_(L.obs_property_path_filter(p)), O.s_(L.obs_property_path_default_path(p))
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            ed = QLineEdit(O.s_(L.obs_data_get_string(d, bn)))
            btn = QPushButton("Browse")

            def pick(_=None, p=p, bn=bn):
                qf = flt.replace(";;", ";;") if flt else "All files (*.*)"
                if pt == PATH_DIR:
                    v = QFileDialog.getExistingDirectory(self, "Choose a folder", ed.text() or dflt)
                elif pt == PATH_SAVE:
                    v, _f = QFileDialog.getSaveFileName(self, "Save as", ed.text() or dflt, qf)
                else:
                    v, _f = QFileDialog.getOpenFileName(self, "Choose a file", ed.text() or dflt, qf)
                if v:
                    ed.setText(v)
                    L.obs_data_set_string(d, bn, O.b(v))
                    self._modified(p)
            btn.clicked.connect(pick)
            ed.editingFinished.connect(lambda p=p, bn=bn: (L.obs_data_set_string(d, bn, O.b(ed.text())), self._modified(p)))
            h.addWidget(ed, 1)
            h.addWidget(btn)
            return row
        if t == LIST:
            fmt = L.obs_property_list_format(p)
            combo = QComboBox()
            lt = L.obs_property_list_type(p)
            combo.setEditable(lt == 1)
            cur = (O.s_(L.obs_data_get_string(d, bn)) if fmt == LIST_FMT_STRING else
                   L.obs_data_get_double(d, bn) if fmt == LIST_FMT_FLOAT else
                   bool(L.obs_data_get_bool(d, bn)) if fmt == LIST_FMT_BOOL else int(L.obs_data_get_int(d, bn)))
            sel = -1
            for i in range(L.obs_property_list_item_count(p)):
                v = (O.s_(L.obs_property_list_item_string(p, i)) if fmt == LIST_FMT_STRING else
                     L.obs_property_list_item_float(p, i) if fmt == LIST_FMT_FLOAT else
                     L.obs_property_list_item_int(p, i))
                combo.addItem(O.s_(L.obs_property_list_item_name(p, i)), v)
                if L.obs_property_list_item_disabled(p, i):
                    combo.model().item(i).setEnabled(False)
                if v == cur:
                    sel = i
            if sel >= 0:
                combo.setCurrentIndex(sel)
            elif lt == 1:
                combo.setEditText(str(cur))
            else:
                combo.setCurrentIndex(-1)

            def chosen(i, p=p, bn=bn, fmt=fmt, combo=combo):
                if i < 0:
                    return
                v = combo.itemData(i)
                {LIST_FMT_STRING: lambda: L.obs_data_set_string(d, bn, O.b(v)),
                 LIST_FMT_FLOAT: lambda: L.obs_data_set_double(d, bn, v),
                 LIST_FMT_BOOL: lambda: L.obs_data_set_bool(d, bn, bool(v))}.get(fmt, lambda: L.obs_data_set_int(d, bn, int(v)))()
                self._modified(p)
            combo.currentIndexChanged.connect(chosen)
            if lt == 1:
                combo.lineEdit().editingFinished.connect(lambda p=p, bn=bn, combo=combo: (
                    L.obs_data_set_string(d, bn, O.b(combo.currentText())), self._modified(p)))
            return combo
        if t in (COLOR, COLORA):
            v = int(L.obs_data_get_int(d, bn)) & 0xFFFFFFFF
            btn = QPushButton()

            def paint(v):
                c = QColor(v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF, (v >> 24) & 0xFF if t == COLORA else 255)
                btn.setText(c.name(QColor.HexArgb if t == COLORA else QColor.HexRgb))
                btn.setStyleSheet(f"background:{c.name()}; color:{'#000' if c.lightness() > 128 else '#fff'};")

            def pick(_=None, p=p, bn=bn):
                cur = int(L.obs_data_get_int(d, bn)) & 0xFFFFFFFF
                c0 = QColor(cur & 0xFF, (cur >> 8) & 0xFF, (cur >> 16) & 0xFF, (cur >> 24) & 0xFF if t == COLORA else 255)
                c = QColorDialog.getColor(c0, self, "Pick a color", QColorDialog.ShowAlphaChannel if t == COLORA else QColorDialog.ColorDialogOption(0))
                if c.isValid():
                    nv = c.red() | (c.green() << 8) | (c.blue() << 16) | ((c.alpha() if t == COLORA else 255) << 24)
                    L.obs_data_set_int(d, bn, nv)
                    paint(nv)
                    self._modified(p)
            paint(v)
            btn.clicked.connect(pick)
            return btn
        if t == BUTTON:
            btn = QPushButton(O.s_(L.obs_property_description(p)))

            def click(_=None, p=p):
                L.obs_source_update(self.src, self.data)
                if L.obs_property_button_clicked(p, self.src):
                    QTimer.singleShot(0, self.rebuild)
            btn.clicked.connect(click)
            return btn
        if t == FONT:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            fo = L.obs_data_get_obj(d, bn)
            face = O.s_(L.obs_data_get_string(fo, b"face")) if fo else "Arial"
            size = int(L.obs_data_get_int(fo, b"size")) if fo else 36
            if fo:
                L.obs_data_release(fo)
            lab = QLabel(f"{face}, {size}")
            btn = QPushButton("Select font")

            def pick(_=None, p=p, bn=bn):
                ok, f = QFontDialog.getFont(QFont(face, max(6, size // 3)), self)
                if ok:
                    o = L.obs_data_create()
                    L.obs_data_set_string(o, b"face", O.b(f.family()))
                    L.obs_data_set_int(o, b"size", max(8, int(f.pointSize() * 3)))
                    L.obs_data_set_int(o, b"flags", (1 if f.bold() else 0) | (2 if f.italic() else 0) | (4 if f.underline() else 0))
                    L.obs_data_set_string(o, b"style", b"Bold" if f.bold() else b"Regular")
                    L.obs_data_set_obj(d, bn, o)
                    L.obs_data_release(o)
                    lab.setText(f"{f.family()}, {f.pointSize() * 3}")
                    self._modified(p)
            btn.clicked.connect(pick)
            h.addWidget(lab, 1)
            h.addWidget(btn)
            return row
        if t == ELIST:
            return self._elist(p, bn)
        if t == GROUP:
            box = QGroupBox(O.s_(L.obs_property_description(p)))
            box.setCheckable(False)
            f2 = QFormLayout(box)
            sub = L.obs_property_group_content(p)
            self._fill(f2, sub)
            return box
        return None

    def _elist(self, p, bn) -> QWidget:
        L, d = self.E.lib, self.data
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        lst = QListWidget()
        arr = L.obs_data_get_array(d, bn)
        if arr:
            for i in range(L.obs_data_array_count(arr)):
                it = L.obs_data_array_item(arr, i)
                lst.addItem(O.s_(L.obs_data_get_string(it, b"value")))
                L.obs_data_release(it)
            L.obs_data_array_release(arr)
        row = QHBoxLayout()
        add, rem = QPushButton("Add files..."), QPushButton("Remove")
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch()
        v.addWidget(lst)
        v.addLayout(row)

        def commit():
            a = L.obs_data_array_create()
            for i in range(lst.count()):
                o = L.obs_data_create()
                L.obs_data_set_string(o, b"value", O.b(lst.item(i).text()))
                L.obs_data_set_bool(o, b"selected", False)
                L.obs_data_set_bool(o, b"hidden", False)
                L.obs_data_array_push_back(a, o)
                L.obs_data_release(o)
            L.obs_data_set_array(d, bn, a)
            L.obs_data_array_release(a)
            self._modified(p)

        def adding():
            fs, _f = QFileDialog.getOpenFileNames(self, "Add images", "", "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tga);;All files (*.*)")
            for f in fs:
                lst.addItem(f)
            if fs:
                commit()

        def removing():
            for it in lst.selectedItems():
                lst.takeItem(lst.row(it))
            commit()
        add.clicked.connect(adding)
        rem.clicked.connect(removing)
        return w


class PropertiesDialog(QDialog):
    """Properties of a source or filter; edits are live. Cancel restores the settings from when it opened."""

    def __init__(self, engine: Engine, src, title: str = "Properties", parent=None) -> None:
        super().__init__(parent)
        self.E, self.src = engine, src
        self.setWindowTitle(title)
        self.resize(560, 640)
        self.before = engine.settings_of(src)
        lay = QVBoxLayout(self)
        self.form = PropsForm(engine, src, self)
        lay.addWidget(self.form, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.RestoreDefaults)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.RestoreDefaults).clicked.connect(self._defaults)
        lay.addWidget(bb)

    def _defaults(self) -> None:
        L = self.E.lib
        L.obs_data_clear(self.form.data)
        L.obs_source_update(self.src, self.form.data)
        self.form.rebuild()

    def reject(self) -> None:
        self.E.update_source(self.src, self.before)
        self.form.dispose()
        super().reject()

    def accept(self) -> None:
        self.form.dispose()
        super().accept()
