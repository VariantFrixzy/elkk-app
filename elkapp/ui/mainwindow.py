"""Main window: preview, scenes, sources, mixer, transitions, controls, stats, clips, menus, tray, hotkeys."""
from __future__ import annotations

import ctypes as C
import logging
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDockWidget, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
                               QLabel, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton, QSplitter,
                               QSpinBox, QStatusBar, QSystemTrayIcon, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from .. import __version__
from .. import obs as O
from .. import winutil
from ..clips import Clips, describe
from ..core import Core
from . import dialogs
from .clipsui import ClipsPanel
from .editor import EditorWindow
from .mixer import Mixer
from .overlays import ClipToast, Hotbar
from .preview import Preview
from .props import PropertiesDialog
from .settingsui import SettingsDialog
from .theme import ACCENT

log = logging.getLogger("elkk")
SOURCE_URL = "https://github.com/VariantFrixzy/elkk-app"
OBS_URL = "https://obsproject.com"
APP_NAME = "Elkk App"


def app_icon() -> QIcon:
    pm = QPixmap(256, 256)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#101715"))
    p.setPen(QColor(ACCENT))
    p.drawRoundedRect(8, 8, 240, 240, 52, 52)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(ACCENT))
    p.drawEllipse(60, 60, 136, 136)
    p.setBrush(QColor("#101715"))
    p.drawEllipse(96, 96, 64, 64)
    p.setBrush(QColor("#f07a7a"))
    p.drawEllipse(116, 116, 24, 24)
    p.end()
    return QIcon(pm)


def _ft(f) -> int:
    return (f.dwHighDateTime << 32) | f.dwLowDateTime


class CpuMeter:
    def __init__(self) -> None:
        k = C.windll.kernel32
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [C.POINTER(wintypes.FILETIME)] * 4
        self.last = (time.monotonic(), self._cpu())

    @staticmethod
    def _cpu() -> int:
        k = C.windll.kernel32
        c, e, kr, u = (wintypes.FILETIME() for _ in range(4))
        k.GetProcessTimes(k.GetCurrentProcess(), C.byref(c), C.byref(e), C.byref(kr), C.byref(u))
        return _ft(kr) + _ft(u)

    def percent(self) -> float:
        now, cpu = time.monotonic(), self._cpu()
        dt, dc = now - self.last[0], cpu - self.last[1]
        self.last = (now, cpu)
        return max(0.0, dc / 1e7 / max(dt, 0.001) / (os.cpu_count() or 1) * 100)


def rss_mb() -> float:
    class PMC(C.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("pf", wintypes.DWORD), ("peak", C.c_size_t), ("ws", C.c_size_t)] + [(f"x{i}", C.c_size_t) for i in range(6)]
    pmc = PMC()
    pmc.cb = C.sizeof(PMC)
    k = C.windll.kernel32
    k.GetCurrentProcess.restype = wintypes.HANDLE
    fn = C.windll.psapi.GetProcessMemoryInfo
    fn.argtypes = [wintypes.HANDLE, C.c_void_p, wintypes.DWORD]
    fn(k.GetCurrentProcess(), C.byref(pmc), pmc.cb)
    return pmc.ws / 1e6


class MainWindow(QMainWindow):
    hotkey = Signal(str)

    def __init__(self, core: Core, clips: Clips) -> None:
        super().__init__()
        self.core, self.clips, self.E = core, clips, core.engine
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.setWindowIcon(app_icon())
        self.resize(1360, 820)
        self.items: dict[int, int] = {}          # item id -> pointer (addref'd)
        self._quitting = False
        self._cpu = CpuMeter()
        self._last_bytes = (0, time.monotonic())
        self.kbps = 0.0
        core.notify = self.notify
        clips.notify = self.notify
        clips.on_clip = self._clip_ready

        self.toast = ClipToast(pos=lambda: clips.s.get("popup_pos"), enabled=lambda: bool(clips.s.get("popup", True)))
        self.hotbar = Hotbar(clips, self.do_action, self.show_clips)
        self.hk = winutil.Hotkeys(lambda name: self.hotkey.emit(name))
        self.hotkey.connect(self._on_hotkey, Qt.QueuedConnection)

        # ---- central: editing preview (+ program preview in Studio Mode)
        self.edit_prev = Preview(self.E, "edit")
        self.prog_prev = Preview(self.E, "program")
        self.prog_prev.setVisible(False)
        self.edit_prev.snap = bool(core.store["ui"].get("snap", True))
        self.edit_prev.selection_changed.connect(self._prev_selected)
        self.edit_prev.item_changed.connect(lambda: None)
        self.edit_prev.context_requested.connect(self._item_menu)
        self.trans_btn = QPushButton("Transition\n▶")
        self.trans_btn.setFixedWidth(88)
        self.trans_btn.setObjectName("primary")
        self.trans_btn.clicked.connect(self.take_preview)
        self.trans_btn.setVisible(False)
        cw = QWidget()
        h = QHBoxLayout(cw)
        h.setContentsMargins(4, 4, 4, 4)
        h.addWidget(self.edit_prev, 1)
        h.addWidget(self.trans_btn)
        h.addWidget(self.prog_prev, 1)
        self.setCentralWidget(cw)

        self._docks()
        self._menus()
        self._status()
        self._tray()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(100)
        self.slow = QTimer(self)
        self.slow.timeout.connect(self._slow)
        self.slow.start(1000)
        self.apply_hotkeys()
        self.clips_panel.hotkeys_changed.connect(self.apply_hotkeys)
        self.refresh_all()
        if core.store["ui"].get("studio_mode"):
            self.studio_act.setChecked(True)
        g = core.store["ui"].get("geometry")
        if g:
            self.restoreGeometry(bytes.fromhex(g))
        lay = core.store["ui"].get("layout")
        if lay:
            self.restoreState(bytes.fromhex(lay))
        self.toast.warm()

    # ================================================================ docks
    def _dock(self, title: str, widget: QWidget, area=Qt.BottomDockWidgetArea, name: str | None = None) -> QDockWidget:
        d = QDockWidget(title, self)
        d.setObjectName(name or title)
        d.setWidget(widget)
        d.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable | QDockWidget.DockWidgetClosable)
        self.addDockWidget(area, d)
        return d

    def _docks(self) -> None:
        E = self.E
        # scenes
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        self.scene_list = QListWidget()
        self.scene_list.itemClicked.connect(lambda it: self.set_scene(it.text()))
        self.scene_list.itemDoubleClicked.connect(lambda it: self._rename_scene())
        self.scene_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.scene_list.customContextMenuRequested.connect(self._scene_menu)
        v.addWidget(self.scene_list)
        v.addLayout(self._tool_row([("+", self.add_scene), ("−", self.remove_scene), ("▲", lambda: self._move_scene(-1)),
                                    ("▼", lambda: self._move_scene(1))]))
        self.dock_scenes = self._dock("Scenes", w, Qt.BottomDockWidgetArea)

        # sources
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(3)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.setColumnWidth(1, 28)
        self.tree.setColumnWidth(2, 28)
        self.tree.setSelectionMode(QTreeWidget.ExtendedSelection)
        self.tree.itemSelectionChanged.connect(self._tree_selected)
        self.tree.itemClicked.connect(self._tree_clicked)
        self.tree.itemDoubleClicked.connect(lambda it, c: self.open_properties() if c == 0 else None)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(lambda p: self._item_menu(self.tree.viewport().mapToGlobal(p)))
        v.addWidget(self.tree)
        row = self._tool_row([("+", None), ("−", self.remove_items), ("⚙", self.open_properties), ("▲", lambda: self.order(O.ORDER_UP)),
                              ("▼", lambda: self.order(O.ORDER_DOWN))])
        self.add_btn = row.itemAt(0).widget()
        self.add_btn.setMenu(self._add_menu())
        self.add_btn.setPopupMode(QToolButton.InstantPopup)
        v.addLayout(row)
        self.dock_sources = self._dock("Sources", w, Qt.BottomDockWidgetArea)

        # mixer
        self.mixer = Mixer(E)
        self.mixer.filters.connect(self._filters_for_name)
        self.mixer.properties.connect(self._props_for_name)
        self.mixer.advanced.connect(lambda: dialogs.AdvancedAudioDialog(E, self).exec())
        self.dock_mixer = self._dock("Audio Mixer", self.mixer, Qt.BottomDockWidgetArea)

        # transitions
        w = QWidget()
        f = QFormLayout(w)
        self.trans_combo = QComboBox()
        for tid in E.types("transition"):
            self.trans_combo.addItem(E.display_name(tid), tid)
        self.trans_combo.setCurrentIndex(max(0, self.trans_combo.findData(E.transition_id)))
        self.trans_combo.currentIndexChanged.connect(self._trans_changed)
        self.trans_ms = QSpinBox()
        self.trans_ms.setRange(0, 20000)
        self.trans_ms.setSuffix(" ms")
        self.trans_ms.setValue(E.transition_ms)
        self.trans_ms.valueChanged.connect(lambda v: setattr(E, "transition_ms", v))
        gear = QPushButton("Properties")
        gear.clicked.connect(self._trans_props)
        f.addRow("Transition", self.trans_combo)
        f.addRow("Duration", self.trans_ms)
        f.addRow(gear)
        self.dock_trans = self._dock("Scene Transitions", w, Qt.BottomDockWidgetArea)

        # controls
        w = QWidget()
        v = QVBoxLayout(w)
        self.btn_stream = QPushButton("Start Streaming")
        self.btn_stream.clicked.connect(self.toggle_stream)
        self.btn_rec = QPushButton("Start Recording")
        self.btn_rec.clicked.connect(self.toggle_record)
        self.btn_rb = QPushButton("Start Replay Buffer")
        self.btn_rb.clicked.connect(self.toggle_replay_basic)
        self.btn_rbs = QPushButton("Save Replay")
        self.btn_rbs.clicked.connect(self.save_replay_basic)
        self.btn_vcam = QPushButton("Start Virtual Camera")
        self.btn_vcam.clicked.connect(self.toggle_vcam)
        self.btn_studio = QPushButton("Studio Mode")
        self.btn_studio.setCheckable(True)
        self.btn_studio.toggled.connect(lambda on: self.studio_act.setChecked(on))
        self.btn_set = QPushButton("Settings")
        self.btn_set.clicked.connect(self.open_settings)
        self.btn_exit = QPushButton("Exit")
        self.btn_exit.clicked.connect(self.quit)
        for b in (self.btn_stream, self.btn_rec, self.btn_rb, self.btn_rbs, self.btn_vcam, self.btn_studio, self.btn_set, self.btn_exit):
            v.addWidget(b)
        v.addStretch()
        self.dock_controls = self._dock("Controls", w, Qt.BottomDockWidgetArea)

        # stats
        self.stats_lab = QLabel()
        self.stats_lab.setTextFormat(Qt.RichText)
        self.stats_lab.setContentsMargins(8, 6, 8, 6)
        self.stats_lab.setAlignment(Qt.AlignTop)
        self.dock_stats = self._dock("Stats", self.stats_lab, Qt.RightDockWidgetArea)

        # clips
        self.clips_panel = ClipsPanel(self.clips)
        self.clips_panel.action.connect(self.do_action)
        self.clips_panel.edit_clip.connect(self.edit_clip)
        self.dock_clips = self._dock("Clips", self.clips_panel, Qt.RightDockWidgetArea)
        self.dock_clips.setMinimumWidth(360)

        self.splitDockWidget(self.dock_scenes, self.dock_sources, Qt.Horizontal)
        self.splitDockWidget(self.dock_sources, self.dock_mixer, Qt.Horizontal)
        self.splitDockWidget(self.dock_mixer, self.dock_trans, Qt.Horizontal)
        self.splitDockWidget(self.dock_trans, self.dock_controls, Qt.Horizontal)
        self.resizeDocks([self.dock_scenes, self.dock_sources, self.dock_mixer, self.dock_trans, self.dock_controls],
                         [220, 300, 380, 230, 200], Qt.Horizontal)
        self.resizeDocks([self.dock_scenes], [230], Qt.Vertical)
        self.tabifyDockWidget(self.dock_clips, self.dock_stats)
        self.dock_clips.raise_()

    def _tool_row(self, items) -> QHBoxLayout:
        row = QHBoxLayout()
        for text, fn in items:
            b = QToolButton()
            b.setText(text)
            if fn:
                b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch()
        return row

    # ================================================================ menus
    def _menus(self) -> None:
        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addAction("Show Recordings", lambda: os.startfile(str(self.core.rec_dir())))
        m.addAction("Show Clips", lambda: os.startfile(str(self.clips.folder())))
        m.addSeparator()
        m.addAction("Settings", self.open_settings, QKeySequence("Ctrl+,"))
        m.addAction("Exit", self.quit, QKeySequence("Ctrl+Q"))

        m = mb.addMenu("&Edit")
        m.addAction("Rename source", self.rename_item, QKeySequence("F2"))
        m.addAction("Source properties", self.open_properties)
        m.addAction("Filters", self.open_filters)
        m.addAction("Remove source", self.remove_items, QKeySequence("Delete"))
        m.addSeparator()
        self.tmenu = m.addMenu("Transform")
        self._transform_menu(self.tmenu)
        m.addAction("Advanced Audio Properties", lambda: dialogs.AdvancedAudioDialog(self.E, self).exec())

        m = mb.addMenu("&View")
        self.studio_act = QAction("Studio Mode", self, checkable=True)
        self.studio_act.toggled.connect(self.set_studio)
        m.addAction(self.studio_act)
        self.safe_act = QAction("Safe Areas", self, checkable=True)
        self.safe_act.toggled.connect(lambda on: setattr(self.edit_prev, "safe_areas", on))
        m.addAction(self.safe_act)
        self.snap_act = QAction("Snap to edges", self, checkable=True, checked=self.edit_prev.snap)
        self.snap_act.toggled.connect(lambda on: (setattr(self.edit_prev, "snap", on), self.core.store["ui"].__setitem__("snap", on)))
        m.addAction(self.snap_act)
        self.prev_act = QAction("Preview enabled", self, checkable=True, checked=True)
        self.prev_act.toggled.connect(self._preview_enabled)
        m.addAction(self.prev_act)
        m.addSeparator()
        dm = m.addMenu("Docks")
        for d in (self.dock_scenes, self.dock_sources, self.dock_mixer, self.dock_trans, self.dock_controls, self.dock_stats, self.dock_clips):
            dm.addAction(d.toggleViewAction())
        m.addAction("Always on top", self._on_top).setCheckable(True)

        self.menu_profile = mb.addMenu("&Profile")
        self.menu_profile.aboutToShow.connect(self._fill_profiles)
        self.menu_coll = mb.addMenu("Scene &Collection")
        self.menu_coll.aboutToShow.connect(self._fill_collections)

        m = mb.addMenu("&Tools")
        m.addAction("Install virtual camera (asks for admin once)", lambda: self._vcam_register(True))
        m.addAction("Remove virtual camera", lambda: self._vcam_register(False))
        m.addAction("Open the data folder", lambda: os.startfile(str(self.core.store.root)))
        m.addAction("Open the log file", self._open_log)
        m.addSeparator()
        m.addAction("Install export tools (clip trimming, GIF, thumbnails)", lambda: self.clips.install_tools())

        m = mb.addMenu("&Help")
        m.addAction("Source code", lambda: webbrowser.open(SOURCE_URL))
        m.addAction("OBS Studio (the engine)", lambda: webbrowser.open(OBS_URL))
        m.addAction(f"About {APP_NAME}", self.about)

    def _transform_menu(self, m: QMenu) -> None:
        for text, fn in (("Reset transform", self.t_reset), ("Edit transform...", self.t_edit), (None, None),
                         ("Rotate 90° clockwise", lambda: self.t_rot(90)), ("Rotate 90° counter-clockwise", lambda: self.t_rot(-90)),
                         ("Rotate 180°", lambda: self.t_rot(180)), ("Flip horizontal", lambda: self.t_flip(True)),
                         ("Flip vertical", lambda: self.t_flip(False)), (None, None),
                         ("Fit to screen", self.t_fit), ("Stretch to screen", self.t_stretch), ("Center to screen", self.t_center),
                         ("Center vertically", lambda: self.t_center("v")), ("Center horizontally", lambda: self.t_center("h"))):
            if text is None:
                m.addSeparator()
            else:
                m.addAction(text, fn)

    def _add_menu(self) -> QMenu:
        m = QMenu(self)
        for tid, label, ok in dialogs.available_source_types(self.E):
            if tid == "browser_source" and not ok:
                a = m.addAction("Browser (not bundled: needs the 400 MB CEF runtime)")
                a.setEnabled(False)
                continue
            if ok:
                m.addAction(label, lambda tid=tid: self.add_source(tid))
        return m

    # ================================================================ status bar / tray
    def _status(self) -> None:
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.lab_live, self.lab_rec, self.lab_cpu, self.lab_fps, self.lab_drop, self.lab_kbps, self.lab_disk = (QLabel() for _ in range(7))
        for w in (self.lab_live, self.lab_rec, self.lab_cpu, self.lab_fps, self.lab_drop, self.lab_kbps, self.lab_disk):
            sb.addPermanentWidget(w)

    def _tray(self) -> None:
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(APP_NAME)
        m = QMenu()
        m.addAction("Open", self.show_main)
        m.addAction("Save clip", lambda: self.do_action("save"))
        m.addAction("Instant replay on / off", lambda: self.do_action("replay"))
        m.addAction("Start / stop recording", lambda: self.do_action("record"))
        m.addSeparator()
        m.addAction("Exit", self.quit)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(lambda r: self.show_main() if r == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    def show_main(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def show_clips(self) -> None:
        self.show_main()
        self.dock_clips.show()
        self.dock_clips.raise_()

    def notify(self, msg: str, kind: str = "ok") -> None:
        """Thread-safe: bounce to the UI thread."""
        QTimer.singleShot(0, lambda: self._notify(msg, kind))

    def _notify(self, msg: str, kind: str) -> None:
        log.info("[%s] %s", kind, msg)
        if not self.toast.show_msg("error" if kind == "error" else "clip", "Elkk App", msg, kind == "error"):
            self.tray.showMessage(APP_NAME, msg, QSystemTrayIcon.Warning if kind == "error" else QSystemTrayIcon.Information, 4000)
        self.statusBar().showMessage(msg, 6000)

    # ================================================================ refresh helpers
    def refresh_all(self) -> None:
        self.refresh_scenes()
        self.refresh_sources()

    def edit_name(self) -> str:
        return self.core.preview_scene_name if self.core.studio else self.core.scene_name

    def refresh_scenes(self) -> None:
        names = self.core.ordered_scenes()
        self.scene_list.blockSignals(True)
        self.scene_list.clear()
        for n in names:
            it = QListWidgetItem(n)
            self.scene_list.addItem(it)
            if n == self.edit_name():
                self.scene_list.setCurrentItem(it)
        self.scene_list.blockSignals(False)

    def _scene_ptr(self):
        s = self.E.get_source(self.edit_name())
        return s

    def refresh_sources(self) -> None:
        E, L = self.E, self.E.lib
        sel_ids = set(self.edit_prev.selected_ids())
        self.edit_prev.set_scene(None)
        for p in self.items.values():
            L.obs_sceneitem_release(p)
        self.items.clear()
        self.tree.blockSignals(True)
        self.tree.clear()
        src = self._scene_ptr()
        if src:
            self.edit_prev.set_scene(src, draw=self.core.studio)
            scene = E.scene_of(src)
            self._fill_tree(self.tree.invisibleRootItem(), E.items(scene), True)
            E.release(src)       # the preview holds its own showing count; scene object lives on
        self.tree.blockSignals(False)
        self.tree.expandAll()
        self._select_ids(sel_ids)
        self._refresh_mixer()

    def _fill_tree(self, parent, items, top: bool) -> None:
        E, L = self.E, self.E.lib
        for it in reversed(items):
            iid = L.obs_sceneitem_get_id(it)
            self.items[iid] = it
            src = E.item_source(it)
            row = QTreeWidgetItem(parent)
            row.setText(0, E.name_of(src) if E.name_of(src) else "?")
            row.setData(0, Qt.UserRole, iid)
            row.setFlags(row.flags() | Qt.ItemIsEditable)
            row.setText(1, "👁" if L.obs_sceneitem_visible(it) else "·")
            row.setText(2, "🔒" if L.obs_sceneitem_locked(it) else "")
            kind = E.id_of(src)
            row.setToolTip(0, dialogs.type_label(E, kind))
            if L.obs_sceneitem_is_group(it):
                row.setForeground(0, QColor(ACCENT))
                self._fill_tree(row, E.group_items(it), False)

    def _refresh_mixer(self) -> None:
        E = self.E
        srcs = []
        src = self._scene_ptr()
        if src:
            sc = E.scene_of(src)
            for it in E.items(sc):
                s = E.item_source(it)
                srcs.append(E.lib.obs_source_get_ref(s))
                E.lib.obs_sceneitem_release(it)
            E.release(src)
        self.mixer.refresh(srcs)
        E.release_all(srcs)

    # ================================================================ selection sync
    def _select_ids(self, ids: set[int]) -> None:
        ptrs = [self.items[i] for i in ids if i in self.items]
        self.edit_prev.select(ptrs, emit=False)
        self.tree.blockSignals(True)
        self.tree.clearSelection()
        it = QTreeWidgetItemIterator = None  # noqa: F841
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            r = stack.pop()
            if r.data(0, Qt.UserRole) in ids:
                r.setSelected(True)
            stack += [r.child(i) for i in range(r.childCount())]
        self.tree.blockSignals(False)

    def _tree_selected(self) -> None:
        ids = [r.data(0, Qt.UserRole) for r in self.tree.selectedItems()]
        self.edit_prev.select([self.items[i] for i in ids if i in self.items], emit=False)

    def _prev_selected(self) -> None:
        self._select_ids(set(self.edit_prev.selected_ids()))

    def selected_items(self) -> list[int]:
        return list(self.edit_prev.sel)

    def _tree_clicked(self, row, col) -> None:
        L = self.E.lib
        iid = row.data(0, Qt.UserRole)
        it = self.items.get(iid)
        if not it:
            return
        if col == 1:
            L.obs_sceneitem_set_visible(it, not L.obs_sceneitem_visible(it))
            row.setText(1, "👁" if L.obs_sceneitem_visible(it) else "·")
        elif col == 2:
            L.obs_sceneitem_set_locked(it, not L.obs_sceneitem_locked(it))
            row.setText(2, "🔒" if L.obs_sceneitem_locked(it) else "")

    # ================================================================ scenes
    def set_scene(self, name: str) -> None:
        self.core.set_scene(name)
        self.refresh_all()

    def add_scene(self) -> None:
        name, ok = QInputDialog.getText(self, "Add Scene", "Scene name:", text=self.E.unique_name("Scene"))
        if ok and name.strip():
            n = self.core.add_scene(name.strip())
            self.core.set_scene(n, animate=False if not self.core.studio else True)
            self.refresh_all()

    def remove_scene(self) -> None:
        name = self.edit_name()
        if len(self.core.scene_names()) <= 1:
            QMessageBox.information(self, "Remove scene", "You need at least one scene.")
            return
        if QMessageBox.question(self, "Remove scene", f"Remove the scene '{name}' and its items?") == QMessageBox.Yes:
            self.edit_prev.set_scene(None)
            self.core.remove_scene(name)
            if self.core.studio:
                self.core.preview_scene_name = self.core.scene_name
            self.refresh_all()

    def _rename_scene(self) -> None:
        it = self.scene_list.currentItem()
        if not it:
            return
        new, ok = QInputDialog.getText(self, "Rename scene", "Name:", text=it.text())
        if ok and new.strip() and new != it.text():
            if not self.core.rename_source(it.text(), new.strip()):
                QMessageBox.warning(self, "Rename", "A source with that name already exists.")
            self.refresh_scenes()

    def _move_scene(self, d: int) -> None:
        it = self.scene_list.currentItem()
        if it:
            self.core.move_scene(it.text(), d)
            self.refresh_scenes()

    def _scene_menu(self, pos) -> None:
        m = QMenu(self)
        m.addAction("Rename", self._rename_scene)
        m.addAction("Duplicate", self._dup_scene)
        m.addAction("Remove", self.remove_scene)
        m.exec(self.scene_list.viewport().mapToGlobal(pos))

    def _dup_scene(self) -> None:
        it = self.scene_list.currentItem()
        if it:
            self.core.duplicate_scene(it.text())
            self.refresh_scenes()

    def set_studio(self, on: bool) -> None:
        self.core.set_studio(on)
        self.prog_prev.setVisible(on)
        self.trans_btn.setVisible(on)
        self.btn_studio.blockSignals(True)
        self.btn_studio.setChecked(on)
        self.btn_studio.blockSignals(False)
        self.refresh_all()

    def take_preview(self) -> None:
        self.core.take_preview()
        self.refresh_scenes()

    def _trans_changed(self, _i) -> None:
        self.E.set_transition(self.trans_combo.currentData(), self.trans_ms.value())

    def _trans_props(self) -> None:
        if self.E.transition:
            PropertiesDialog(self.E, self.E.transition, "Transition properties", self).exec()

    # ================================================================ sources / items
    def add_source(self, type_id: str) -> None:
        E, L = self.E, self.E.lib
        src = self._scene_ptr()
        if not src:
            return
        scene = E.scene_of(src)
        try:
            if type_id == "group":
                name, ok = QInputDialog.getText(self, "Add Group", "Group name:", text=E.unique_name("Group"))
                if ok and name.strip():
                    L.obs_scene_add_group(scene, O.b(E.unique_name(name.strip())))
                    self.refresh_sources()
                return
            dlg = dialogs.AddSourceDialog(E, type_id, self)
            if not dlg.exec():
                return
            created = None
            if dlg.chosen_existing:
                s = E.get_source(dlg.chosen_existing)
                if type_id == "scene" and E.name_of(s) == self.edit_name():
                    E.release(s)
                    QMessageBox.warning(self, "Add scene", "A scene can't contain itself.")
                    return
            else:
                settings = {}
                if type_id == "monitor_capture":
                    ch = E.property_choices("monitor_capture", "monitor_id")
                    settings = {"monitor_id": ch[0][1] if ch else "", "method": 2}
                s = E.create_source(type_id, E.unique_name(dlg.name.text().strip() or dialogs.type_label(E, type_id)), settings)
                created = s
            item = E.add_item(scene, s)
            L.obs_sceneitem_set_visible(item, dlg.visible.isChecked())
            if type_id == "monitor_capture":
                E.fit_item(item)
            if created and type_id not in ("scene",):
                pd = PropertiesDialog(E, s, f"Properties for '{E.name_of(s)}'", self)
                if not pd.exec():
                    L.obs_sceneitem_remove(item)
                    L.obs_source_remove(s)
                    E.release(s)
                    self.refresh_sources()
                    return
                self._fit_if_large(item, s)
            E.release(s)
            self.refresh_sources()
            self.refresh_scenes()
        finally:
            E.release(src)

    def _fit_if_large(self, item, src) -> None:
        w, h = self.E.lib.obs_source_get_width(src), self.E.lib.obs_source_get_height(src)
        v = self.E.video
        if w > v.base_w or h > v.base_h:
            self.E.set_item_xform(item, x=0, y=0)
            self.t_fit(item)

    def remove_items(self) -> None:
        sel = self.selected_items()
        if not sel:
            return
        if QMessageBox.question(self, "Remove source", f"Remove {len(sel)} source(s) from this scene?") != QMessageBox.Yes:
            return
        for it in sel:
            self.E.lib.obs_sceneitem_remove(it)
        self.edit_prev.select([], emit=False)
        self.refresh_sources()

    def order(self, mv: int) -> None:
        for it in self.selected_items():
            self.E.lib.obs_sceneitem_set_order(it, mv)
        self.refresh_sources()

    def _one(self):
        s = self.selected_items()
        return s[0] if s else None

    def open_properties(self) -> None:
        it = self._one()
        if it:
            src = self.E.item_source(it)
            if self.E.id_of(src) == "scene" or self.E.lib.obs_sceneitem_is_group(it):
                return
            PropertiesDialog(self.E, src, f"Properties for '{self.E.name_of(src)}'", self).exec()
            self.refresh_sources()

    def open_filters(self) -> None:
        it = self._one()
        if it:
            dialogs.FiltersDialog(self.E, self.E.item_source(it), self).exec()

    def rename_item(self) -> None:
        it = self._one()
        if not it:
            return
        src = self.E.item_source(it)
        old = self.E.name_of(src)
        new, ok = QInputDialog.getText(self, "Rename source", "Name:", text=old)
        if ok and new.strip() and new != old:
            if not self.core.rename_source(old, new.strip()):
                QMessageBox.warning(self, "Rename", "A source with that name already exists.")
            self.refresh_sources()

    def _filters_for_name(self, name: str) -> None:
        s = self.E.get_source(name)
        if s:
            dialogs.FiltersDialog(self.E, s, self).exec()
            self.E.release(s)

    def _props_for_name(self, name: str) -> None:
        s = self.E.get_source(name)
        if s:
            PropertiesDialog(self.E, s, f"Properties for '{name}'", self).exec()
            self.E.release(s)

    def _item_menu(self, pos: QPoint) -> None:
        m = QMenu(self)
        it = self._one()
        if it:
            L = self.E.lib
            m.addAction("Properties", self.open_properties)
            m.addAction("Filters", self.open_filters)
            m.addAction("Rename", self.rename_item)
            m.addSeparator()
            tm = m.addMenu("Transform")
            self._transform_menu(tm)
            om = m.addMenu("Order")
            for t, mv in (("Move up", O.ORDER_UP), ("Move down", O.ORDER_DOWN), ("Move to top", O.ORDER_TOP), ("Move to bottom", O.ORDER_BOTTOM)):
                om.addAction(t, lambda mv=mv: self.order(mv))
            m.addAction("Unlock" if L.obs_sceneitem_locked(it) else "Lock", self._toggle_lock)
            m.addAction("Hide" if L.obs_sceneitem_visible(it) else "Show", self._toggle_visible)
            m.addSeparator()
            if len(self.selected_items()) > 1:
                m.addAction("Group selected items", self.group_selected)
            if L.obs_sceneitem_is_group(it):
                m.addAction("Ungroup", lambda: (L.obs_sceneitem_group_ungroup(it), self.refresh_sources()))
            m.addAction("Remove", self.remove_items)
        else:
            m.addMenu(self._add_menu()).setText("Add")
        m.exec(pos)

    def _toggle_lock(self) -> None:
        for it in self.selected_items():
            self.E.lib.obs_sceneitem_set_locked(it, not self.E.lib.obs_sceneitem_locked(it))
        self.refresh_sources()

    def _toggle_visible(self) -> None:
        for it in self.selected_items():
            self.E.lib.obs_sceneitem_set_visible(it, not self.E.lib.obs_sceneitem_visible(it))
        self.refresh_sources()

    def group_selected(self) -> None:
        E, L = self.E, self.E.lib
        sel = self.selected_items()
        src = self._scene_ptr()
        if not src or len(sel) < 2:
            return
        name, ok = QInputDialog.getText(self, "Group", "Group name:", text=E.unique_name("Group"))
        if ok and name.strip():
            g = L.obs_scene_add_group(E.scene_of(src), O.b(E.unique_name(name.strip())))
            for it in sel:
                L.obs_sceneitem_group_add_item(g, it)
        E.release(src)
        self.refresh_sources()

    # ---- transforms
    def _targets(self, item=None) -> list:
        return [item] if item else self.selected_items()

    def t_reset(self) -> None:
        for it in self._targets():
            self.E.set_item_xform(it, x=0, y=0, rot=0, sx=1, sy=1, btype=O.BOUNDS_NONE, crop=(0, 0, 0, 0))

    def t_edit(self) -> None:
        it = self._one()
        if it:
            dialogs.TransformDialog(self.E, it, self).exec()

    def t_rot(self, deg: float) -> None:
        for it in self._targets():
            c = self.E.item_corners(it)
            cx, cy = (c[0][0] + c[2][0]) / 2, (c[0][1] + c[2][1]) / 2
            t = self.E.item_xform(it)
            import math
            w, h = math.dist(c[0], c[1]), math.dist(c[0], c[3])
            r = math.radians(t["rot"] + deg)
            ex, ey = (math.cos(r), math.sin(r)), (-math.sin(r), math.cos(r))
            self.E.set_item_xform(it, rot=(t["rot"] + deg) % 360, x=cx - ex[0] * w / 2 - ey[0] * h / 2, y=cy - ex[1] * w / 2 - ey[1] * h / 2)

    def t_flip(self, horizontal: bool) -> None:
        import math
        for it in self._targets():
            c = self.E.item_corners(it)
            t = self.E.item_xform(it)
            if horizontal:
                ex = (c[1][0] - c[0][0], c[1][1] - c[0][1])
                self.E.set_item_xform(it, sx=-t["sx"], x=t["x"] + ex[0], y=t["y"] + ex[1])
            else:
                ey = (c[3][0] - c[0][0], c[3][1] - c[0][1])
                self.E.set_item_xform(it, sy=-t["sy"], x=t["x"] + ey[0], y=t["y"] + ey[1])

    def _fit(self, it, keep_aspect: bool) -> None:
        v = self.E.video
        self.E.set_item_xform(it, x=0, y=0, rot=0, bw=v.base_w, bh=v.base_h, btype=O.BOUNDS_SCALE_INNER if keep_aspect else O.BOUNDS_STRETCH)
        self.E.lib.obs_sceneitem_set_bounds_alignment(it, 0)

    def t_fit(self, item=None) -> None:
        for it in self._targets(item):
            self._fit(it, True)

    def t_stretch(self) -> None:
        for it in self._targets():
            self._fit(it, False)

    def t_center(self, axis: str = "both") -> None:
        v = self.E.video
        for it in self._targets():
            c = self.E.item_corners(it)
            cx, cy = (c[0][0] + c[2][0]) / 2, (c[0][1] + c[2][1]) / 2
            t = self.E.item_xform(it)
            dx = v.base_w / 2 - cx if axis in ("both", "h") else 0
            dy = v.base_h / 2 - cy if axis in ("both", "v") else 0
            self.E.set_item_xform(it, x=t["x"] + dx, y=t["y"] + dy)

    # ================================================================ outputs
    def toggle_stream(self) -> None:
        c = self.core
        if c.streaming:
            if QMessageBox.question(self, "Stop streaming", "Stop streaming?") == QMessageBox.Yes:
                c.stop_stream()
            return
        ok, msg = c.start_stream()
        if not ok:
            QMessageBox.warning(self, "Streaming", msg)
        self._buttons()

    def toggle_record(self) -> None:
        c = self.core
        if c.recording:
            c.stop_record()
            return
        ok, msg = c.start_record()
        if not ok:
            QMessageBox.warning(self, "Recording", msg)
        self._buttons()

    def toggle_replay_basic(self) -> None:
        c = self.core
        if c.replay_on:
            c.stop_replay()
        else:
            ok, msg = c.start_replay_basic()
            if not ok:
                QMessageBox.warning(self, "Replay buffer", msg)
        self._buttons()

    def save_replay_basic(self) -> None:
        if self.core.replay_on and self.core.replay.save():
            self.notify("Replay saved.", "ok")

    def toggle_vcam(self) -> None:
        c = self.core
        if c.vcam_on:
            c.stop_vcam()
        else:
            ok, msg = c.start_vcam()
            if not ok:
                QMessageBox.warning(self, "Virtual camera", msg)
        self._buttons()

    def _vcam_register(self, install: bool) -> None:
        dll = self.E.rt / "plugins" / "win-dshow" / "data" / "obs-virtualcam-module64.dll"
        args = f'/n /i:1 "{dll}"' if install else f'/u /n /i:1 "{dll}"'
        rc = C.windll.shell32.ShellExecuteW(None, "runas", "regsvr32.exe", args, None, 1)
        self.notify("Registering the virtual camera..." if rc > 32 else "The virtual camera wasn't changed.", "ok" if rc > 32 else "error")

    def _buttons(self) -> None:
        c = self.core
        for btn, on, a, b in ((self.btn_stream, c.streaming, "Stop Streaming", "Start Streaming"),
                              (self.btn_rec, c.recording, "Stop Recording", "Start Recording"),
                              (self.btn_rb, c.replay_on and not self.clips._wanted, "Stop Replay Buffer", "Start Replay Buffer"),
                              (self.btn_vcam, c.vcam_on, "Stop Virtual Camera", "Start Virtual Camera")):
            btn.setText(a if on else b)
            btn.setObjectName("danger" if on else "")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.btn_rbs.setEnabled(c.replay_on)

    # ================================================================ clips actions
    def do_action(self, action: str) -> None:
        c = self.clips
        if action == "hotbar":
            self.hotbar.toggle()
            return
        if action == "save":
            ok, msg = c.save_replay()
            if not ok:
                self._clip_toast("save", False, msg)
            return
        if action == "record":
            ok, msg = c.toggle_record()
        elif action == "screenshot":
            ok, msg = c.screenshot()
            QTimer.singleShot(400, self.clips_panel.refresh_library)
        elif action == "replay":
            ok, msg = c.toggle_replay()
            c.s["replay"] = c.replay_on
            c.store.save()
            if ok and c.replay_on and not msg.startswith("Instant"):
                msg = "Instant replay on"
        elif action == "mic_mute":
            ok, msg = c.toggle_mute()
            self.mixer.sync()
        else:
            return
        self._clip_toast(action, ok, msg)
        self.clips_panel.refresh_status()

    def _clip_toast(self, action: str, ok: bool, msg: str) -> None:
        d = describe(action, ok, msg, self.clips)
        if not d:
            return
        icon, title, sub, err = d
        if not self.toast.show_msg(icon, title, sub, err):
            self.tray.showMessage(title, sub or title, QSystemTrayIcon.Warning if err else QSystemTrayIcon.Information, 3000)

    def _clip_ready(self, path: Path, kind: str) -> None:
        self._clip_toast("save", True, f"Clip saved: {path.name}")
        self.clips_panel.refresh_library()

    def edit_clip(self, name: str) -> None:
        if not self.clips.s or not __import__("elkapp.clips", fromlist=["ffmpeg_path"]).ffmpeg_path():
            QMessageBox.information(self, "Editor", "Install the export tools first (Clips > Controls). It's a one-time 58 MB download.")
            return
        EditorWindow(self.clips, name, self).exec()
        self.clips_panel.refresh_library()

    # ================================================================ hotkeys
    def apply_hotkeys(self) -> None:
        b = {f"clip:{k}": v for k, v in self.clips.s["hotkeys"].items() if v}
        b.update({f"app:{k}": v for k, v in self.core.store["hotkeys"].items() if v})
        failed = self.hk.set(b)
        if failed:
            self.notify("These shortcuts are used by another program: " + ", ".join(f.split(":")[1] for f in failed), "error")

    def _on_hotkey(self, name: str) -> None:
        kind, _, act = name.partition(":")
        if kind == "clip":
            self.do_action(act)
            return
        c = self.core
        {"stream": self.toggle_stream, "record": self.toggle_record, "replay_toggle": self.toggle_replay_basic,
         "replay_save": self.save_replay_basic, "vcam": self.toggle_vcam, "studio_transition": self.take_preview,
         "mute_mic": lambda: self._mute_aux()}.get(act, lambda: None)()

    def _mute_aux(self) -> None:
        s = self.E.lib.obs_get_output_source(2)
        if s:
            self.E.lib.obs_source_set_muted(s, not self.E.lib.obs_source_muted(s))
            self.E.release(s)
            self.mixer.sync()

    # ================================================================ periodic
    def _tick(self) -> None:
        c = self.core
        for ev in c.drain():
            kind, what, data = ev
            if kind == "stream" and what == "stopped" and data:
                from ..outputs import STOP_TEXT
                self.notify("Stream stopped: " + STOP_TEXT.get(data, f"error {data}") + (" " + (c.stream.last_error if c.stream else "")), "error")
            elif kind == "stream" and what == "reconnect":
                self.notify("Stream connection lost. Reconnecting...", "error")
            elif kind == "record" and what == "stopped":
                self.notify(f"Recording saved: {getattr(c, 'rec_path', Path('')).name}" if not data else "Recording stopped with an error.", "ok" if not data else "error")
            self.clips.handle(ev)
            self._buttons()
        self.clips.tick()
        if self.hotbar.isVisible():
            pass

    def _slow(self) -> None:
        c = self.core
        if self.windowState() & Qt.WindowMinimized or not self.isVisible():
            self._set_preview_on(False)
        else:
            self._set_preview_on(self.prev_act.isChecked())
        st = c.stats()
        now = time.monotonic()
        total = (st.get("stream") or st.get("record") or {}).get("bytes", 0)
        db, dt = total - self._last_bytes[0], now - self._last_bytes[1]
        self._last_bytes = (total, now)
        self.kbps = max(0.0, db * 8 / 1000 / max(dt, 0.001)) if total else 0.0
        cpu = self._cpu.percent()
        live = f"LIVE {self._hms(now_t=time.time() - c.stream_started)}" if c.streaming else ""
        rec = f"REC {self._hms(now_t=time.time() - c.rec_started)}" if c.recording else ""
        self.lab_live.setText(live)
        self.lab_live.setStyleSheet("color:#f07a7a;font-weight:700;" if live else "")
        self.lab_rec.setText(rec or (f"REPLAY {self.clips.effective()['length']}s" if c.replay_on else ""))
        self.lab_rec.setStyleSheet("color:#f07a7a;font-weight:700;" if rec else f"color:{ACCENT};")
        self.lab_cpu.setText(f"CPU {cpu:.1f}%")
        self.lab_fps.setText(f"{st['fps']:.1f} FPS")
        drop = (st.get("stream") or {}).get("dropped", 0)
        self.lab_drop.setText(f"Dropped {drop}" if c.streaming else "")
        self.lab_kbps.setText(f"{self.kbps:,.0f} kb/s" if total else "")
        self.lab_disk.setText(f"Disk {st['free_gb']:.0f} GB free")
        if self.dock_stats.isVisible():
            tl = st.get("stream") or {}
            self.stats_lab.setText(
                "<table cellspacing=4>"
                f"<tr><td>CPU usage</td><td align=right><b>{cpu:.1f}%</b></td></tr>"
                f"<tr><td>Memory</td><td align=right><b>{rss_mb():.0f} MB</b></td></tr>"
                f"<tr><td>Disk space</td><td align=right><b>{st['free_gb']:.1f} GB</b></td></tr>"
                f"<tr><td>FPS</td><td align=right><b>{st['fps']:.2f}</b></td></tr>"
                f"<tr><td>Avg time to render frame</td><td align=right><b>{st['frame_ms']:.2f} ms</b></td></tr>"
                f"<tr><td>Missed frames (render lag)</td><td align=right><b>{st['lagged']} / {st['frames']}</b></td></tr>"
                f"<tr><td>Dropped frames (network)</td><td align=right><b>{tl.get('dropped', 0)} / {tl.get('total', 0)}</b></td></tr>"
                f"<tr><td>Bitrate</td><td align=right><b>{self.kbps:,.0f} kb/s</b></td></tr>"
                "</table>")
        self._buttons()

    @staticmethod
    def _hms(now_t: float) -> str:
        s = int(now_t)
        return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"

    def _set_preview_on(self, on: bool) -> None:
        for p in (self.edit_prev, self.prog_prev):
            p.set_enabled(on)

    def _preview_enabled(self, on: bool) -> None:
        self._set_preview_on(on)

    def _on_top(self, on: bool) -> None:
        self.setWindowFlag(Qt.WindowStaysOnTopHint, on)
        self.show()

    # ================================================================ profiles / collections
    def _fill_profiles(self) -> None:
        m, st = self.menu_profile, self.core.store
        m.clear()
        grp = QActionGroup(m)
        for n in st.profiles():
            a = m.addAction(n)
            a.setCheckable(True)
            a.setChecked(n == st.cfg["profile"])
            grp.addAction(a)
            a.triggered.connect(lambda _=False, n=n: self._switch_profile(n))
        m.addSeparator()
        m.addAction("New...", lambda: self._new_profile(False))
        m.addAction("Duplicate...", lambda: self._new_profile(True))
        m.addAction("Remove...", self._remove_profile)
        m.addAction("Export...", self._export_profile)
        m.addAction("Import...", self._import_profile)

    def _busy(self) -> bool:
        c = self.core
        if c.streaming or c.recording or c.replay_on:
            QMessageBox.information(self, APP_NAME, "Stop streaming, recording and the replay buffer first.")
            return True
        return False

    def _switch_profile(self, n: str) -> None:
        if self._busy():
            return
        self.clips.stop_replay()
        self.core.store.save()
        self.core.store.load_profile(n)
        QMessageBox.information(self, "Profile", f"Switched to '{n}'. Restart {APP_NAME} to apply video settings from this profile.")
        self.clips_panel.refresh_status()
        self.apply_hotkeys()

    def _new_profile(self, copy: bool) -> None:
        name, ok = QInputDialog.getText(self, "Profile", "Profile name:")
        if ok and name.strip():
            self.core.store.new_profile(name.strip(), copy_from="x" if copy else None)

    def _remove_profile(self) -> None:
        st = self.core.store
        if len(st.profiles()) <= 1:
            return
        if QMessageBox.question(self, "Remove profile", f"Remove '{st.cfg['profile']}'?") == QMessageBox.Yes:
            cur = st.cfg["profile"]
            other = next(n for n in st.profiles() if n != cur)
            st.load_profile(other)
            st.delete_profile(cur)

    def _export_profile(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Export profile", f"{self.core.store.cfg['profile']}.json", "JSON (*.json)")
        if p:
            self.core.store.save()
            shutil.copy2(self.core.store.profile_path(self.core.store.cfg["profile"]), p)

    def _import_profile(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Import profile", "", "JSON (*.json)")
        if p:
            name = Path(p).stem
            dst = self.core.store.profile_path(name)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
            self.core.store.load_profile(name)

    def _fill_collections(self) -> None:
        m, st = self.menu_coll, self.core.store
        m.clear()
        grp = QActionGroup(m)
        for n in st.collections():
            a = m.addAction(n)
            a.setCheckable(True)
            a.setChecked(n == st.cfg.get("collection"))
            grp.addAction(a)
            a.triggered.connect(lambda _=False, n=n: self._switch_collection(n))
        m.addSeparator()
        m.addAction("New...", lambda: self._new_collection(False))
        m.addAction("Duplicate...", lambda: self._new_collection(True))
        m.addAction("Remove...", self._remove_collection)
        m.addAction("Export...", self._export_collection)
        m.addAction("Import...", self._import_collection)

    def _switch_collection(self, n: str) -> None:
        if n == self.core.store.cfg.get("collection"):
            return
        self.core.save_collection()
        self.edit_prev.set_scene(None)
        self.mixer.refresh([])
        for p in self.items.values():
            self.E.lib.obs_sceneitem_release(p)
        self.items.clear()
        self.core.load_collection(n)
        self.refresh_all()

    def _new_collection(self, dup: bool) -> None:
        name, ok = QInputDialog.getText(self, "Scene collection", "Name:")
        if not (ok and name.strip()):
            return
        self.core.save_collection()
        if dup:
            shutil.copy2(self.core.collection_path(), self.core.store.collection_path(name.strip()))
        self._switch_collection_force(name.strip())

    def _switch_collection_force(self, n: str) -> None:
        self.edit_prev.set_scene(None)
        self.mixer.refresh([])
        for p in self.items.values():
            self.E.lib.obs_sceneitem_release(p)
        self.items.clear()
        self.core.load_collection(n)
        self.refresh_all()

    def _remove_collection(self) -> None:
        st = self.core.store
        if len(st.collections()) <= 1:
            return
        cur = st.cfg["collection"]
        if QMessageBox.question(self, "Remove collection", f"Remove '{cur}'?") == QMessageBox.Yes:
            other = next(n for n in st.collections() if n != cur)
            self._switch_collection_force(other)
            st.collection_path(cur).unlink(missing_ok=True)

    def _export_collection(self) -> None:
        self.core.save_collection()
        p, _ = QFileDialog.getSaveFileName(self, "Export collection", f"{self.core.store.cfg['collection']}.json", "JSON (*.json)")
        if p:
            shutil.copy2(self.core.collection_path(), p)

    def _import_collection(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Import collection", "", "JSON (*.json)")
        if p:
            name = Path(p).stem
            shutil.copy2(p, self.core.store.collection_path(name))
            self._switch_collection_force(name)

    # ================================================================ misc
    def open_settings(self) -> None:
        d = SettingsDialog(self.core, self)
        d.exec()
        if d.restart_needed:
            QMessageBox.information(self, APP_NAME, "Video changes will apply after you stop streaming/recording and reopen Settings.")
        self.edit_prev.snap = bool(self.core.store["ui"].get("snap", True))
        self.apply_hotkeys()
        self.clips_panel.refresh_status()

    def _open_log(self) -> None:
        p = self.core.store.root / "logs" / "elkk.log"
        if p.exists():
            os.startfile(str(p))

    def about(self) -> None:
        QMessageBox.about(self, f"About {APP_NAME}", (
            f"<h3>{APP_NAME} {__version__}</h3>"
            "<p>OBS-style streaming and recording with a built-in instant-replay clipper.</p>"
            "<p>Built on <b>libobs from OBS Studio</b> (GPL-2.0-or-later): "
            f"<a href='{OBS_URL}'>obsproject.com</a>. OBS Studio is a project of the OBS Project contributors; "
            "Elkk App is an independent front-end and is not affiliated with or endorsed by the OBS Project.</p>"
            f"<p>Elkk App is free software under the GPL-2.0-or-later. <a href='{SOURCE_URL}'>Source code</a> "
            "(the OBS Studio source for the bundled libobs, tag 33.0.3, is at "
            "<a href='https://github.com/obsproject/obs-studio'>github.com/obsproject/obs-studio</a>).</p>"
            "<p>The UI uses Qt for Python (PySide6, LGPL). The clip export tools optionally download FFmpeg (LGPL build).</p>"
            "<p>No telemetry. No accounts.</p>"))

    def quit(self) -> None:
        c = self.core
        if self.core.store["ui"].get("confirm_exit", True) and (c.streaming or c.recording):
            if QMessageBox.question(self, "Exit", "You are streaming or recording. Exit anyway?") != QMessageBox.Yes:
                return
        self._quitting = True
        self.close()

    def closeEvent(self, e) -> None:
        ui = self.core.store["ui"]
        if not self._quitting and ui.get("tray", True) and self.tray.isVisible():
            e.ignore()
            self.hide()
            if not ui.get("tray_told"):
                ui["tray_told"] = True
                self.tray.showMessage(APP_NAME, "Still running in the tray (instant replay keeps working). Right-click the icon to exit.",
                                      QSystemTrayIcon.Information, 4000)
            return
        ui["geometry"] = bytes(self.saveGeometry()).hex()
        ui["layout"] = bytes(self.saveState()).hex()
        log.info("close: self.timer.stop()")
        self.timer.stop()
        self.slow.stop()
        log.info("close: self.hk.stop()")
        self.hk.stop()
        log.info("close: self.hotbar.close()")
        self.hotbar.close()
        log.info("close: self.toast.close()")
        self.toast.close()
        log.info("close: self.edit_prev.destroy_display()")
        self.edit_prev.destroy_display()
        log.info("close: self.prog_prev.destroy_display()")
        self.prog_prev.destroy_display()
        log.info("close: self.edit_prev.set_scene(None)")
        self.edit_prev.set_scene(None)
        log.info("close: self.mixer.refresh([])")
        self.mixer.refresh([])
        for p in self.items.values():
            self.E.lib.obs_sceneitem_release(p)
        self.items.clear()
        log.info("close: self.clips.shutdown()")
        self.clips.shutdown()
        log.info("close: self.core.shutdown()")
        self.core.shutdown()
        log.info("close: self.tray.hide()")
        self.tray.hide()
        e.accept()
        QApplication.quit()
