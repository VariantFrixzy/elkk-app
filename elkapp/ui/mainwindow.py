"""Main window: preview, scenes, sources, mixer, transitions, controls, stats, clips, menus, tray, hotkeys."""
from __future__ import annotations

import ctypes as C
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QPlainTextEdit, QCompleter, QApplication,QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QProgressDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton,
                               QSpinBox, QStackedWidget, QSystemTrayIcon, QTextBrowser, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from .. import __version__, changelog
from .. import obs as O
from .. import update, winutil
from ..clips import Clips, describe
from ..core import Core
from ..settings import free_name
from . import dialogs, looks, theme
from .history import History
from .appearance import Customize
from .clipsui import ClipsPanel
from .editor import EditorWindow
from .effects import Background, DialogFx, cards_in, page_in
from .looks import NAV_PAGES, NOT_HIDEABLE, STUDIO_BLOCKS, look
from .mixer import Mixer
from .overlays import ClipToast, Hotbar
from .preview import Preview
from .props import PropertiesDialog
from .settingsui import SettingsDialog
from .setupui import SetupDialog
from .autoui import AutoDialog
from .sounds import sounds
from .uisounds import UiSounds
from .widgets import Card, Switch, button, icon, label, logo, paint_icon, refresh_icons, restyle, set_icon

log = logging.getLogger("elkk")
SOURCE_URL = "https://github.com/VariantFrixzy/elkk-app"
OBS_URL = "https://obsproject.com"
TWEAKS_STORE_URL = "https://apps.microsoft.com/detail/XP9JP766MQJ8G7?mode=direct"
TWEAKS_DOWNLOAD_URL = "https://elkktweaks.com/download"
APP_NAME = "Elkk Studio"


def app_icon() -> QIcon:
    pm = QPixmap(256, 256)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#131817"))
    p.drawRoundedRect(4, 4, 248, 248, 56, 56)
    mark = logo(64, big="", e="#ffffff")       # taskbar, tray and shortcut: always a white E, whatever the theme
    w, h = mark.width(), mark.height()
    k = 204 / max(w, h)
    mark.setDevicePixelRatio(1)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.drawPixmap(int((256 - w * k) / 2), int((256 - h * k) / 2), int(w * k), int(h * k), mark)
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


class NavButton(QPushButton):
    """Sidebar entry. Hold and drag it to another entry to move it."""

    def __init__(self, key: str, text: str, win: "MainWindow") -> None:
        super().__init__(text)
        self.key, self.win, self._press, self._dragged = key, win, None, False
        self.setObjectName("nav")
        self.setCheckable(key != "settings")
        self.setCursor(Qt.PointingHandCursor)
        set_icon(self, key)

    def mousePressEvent(self, e) -> None:
        self._press, self._dragged = e.position().toPoint(), False
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._press and (e.position().toPoint() - self._press).manhattanLength() > 12:
            self._dragged = True
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if self._dragged:
            self.setDown(False)
            other = self.parentWidget().childAt(self.mapToParent(e.position().toPoint()))
            if isinstance(other, NavButton) and other is not self:
                QTimer.singleShot(0, lambda a=self.key, b=other.key: self.win.drop_nav(a, b))
            return
        super().mouseReleaseEvent(e)


class MainWindow(QMainWindow):
    hotkey = Signal(str)
    _checked = Signal(object, bool)     # answer of the update check (from its thread), asked for by the user?
    _fetched = Signal(object)           # downloaded installer path, or the error
    _percent = Signal(int)

    def __init__(self, core: Core, clips: Clips) -> None:
        super().__init__()
        self.core, self.clips, self.E = core, clips, core.engine
        if look.path != core.store.root / "appearance.json":
            theme.apply(QApplication.instance(), core.store.root)
        if look["shared_auto"]:
            try:
                looks.use_shared()           # keep in sync: take the look the other Elkk apps saved
            except Exception:  # noqa: BLE001
                log.exception("shared look")
        self.setWindowTitle(f"{APP_NAME} {__version__} beta")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(1060, 680)
        self.resize(1360, 860)
        self.items: dict[int, int] = {}          # item id -> pointer (addref'd)
        self._quitting = False
        self._cpu = CpuMeter()
        self._last_bytes = (0, time.monotonic())
        self._was_busy = False
        self.video_pending = False      # video settings waiting for outputs to stop
        self.kbps = 0.0
        self.page = "studio"
        self.nav_buttons: dict[str, NavButton] = {}
        core.notify = self.notify
        clips.notify = self.notify
        clips.on_clip = self._clip_ready

        self.toast = ClipToast(pos=lambda: clips.s.get("popup_pos"), enabled=lambda: bool(clips.s.get("popup", True)))
        self.hotbar = Hotbar(self)
        self.hk = winutil.Hotkeys(lambda name: self.hotkey.emit(name))
        self.hotkey.connect(self._on_hotkey, Qt.QueuedConnection)

        self.root = Background()
        self.setCentralWidget(self.root)
        self.shell = QHBoxLayout(self.root)
        self.shell.setContentsMargins(0, 0, 0, 0)
        self.shell.setSpacing(0)
        self.side = self._sidebar()
        self.stack = QStackedWidget()
        self.shell.addWidget(self.side)
        self.shell.addWidget(self.stack, 1)

        self.studio_page = self._studio_page()
        self.clips_panel = ClipsPanel(self.clips)
        self.clips_panel.action.connect(self.do_action)
        self.clips_panel.edit_clip.connect(self.edit_clip)
        self.customize = Customize(self)
        self.pages = {"studio": self.studio_page, "clips": self.clips_panel, "clipsetup": self.clips_panel.setup_page,
                      "customize": self.customize, "updates": self._updates_page()}
        for w in self.pages.values():
            self.stack.addWidget(w)

        self._stats_window()
        self._menus()
        self._tray()

        self.dialog_fx = DialogFx(self._style_window)
        self.ui_sounds = UiSounds()
        app = QApplication.instance()
        app.installEventFilter(self)
        self._look_timer = QTimer(self)
        self._look_timer.setSingleShot(True)
        self._look_timer.timeout.connect(self.apply_look)
        look.changed.connect(self._look_changed)
        self._skin = look.skin_now()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(100)
        self.slow = QTimer(self)
        self.slow.timeout.connect(self._slow)
        self.slow.start(1000)
        self.watch = QTimer(self)
        self.watch.timeout.connect(self._watch_theme)
        self.watch.start(15000)
        self.apply_hotkeys()
        self.clips_panel.hotkeys_changed.connect(self.apply_hotkeys)
        self.refresh_all()
        if core.store["ui"].get("studio_mode"):
            self.studio_act.setChecked(True)
        g = core.store["ui"].get("geometry")
        if g:
            self.restoreGeometry(bytes.fromhex(g))
        self.go("studio", animate=False)
        self.apply_look()
        self.toast.warm()

    # ================================================================ sidebar
    def _sidebar(self) -> QFrame:
        side = QFrame()
        side.setObjectName("side")
        v = QVBoxLayout(side)
        v.setContentsMargins(10, 16, 10, 12)
        v.setSpacing(6)
        self.brand = QPushButton()
        self.brand.setObjectName("ghost")
        self.brand.setCursor(Qt.PointingHandCursor)
        self.brand.setToolTip("Logo colors")
        self.brand.clicked.connect(lambda: (self.go("customize"), self.customize.open_tab("themes")))
        v.addWidget(self.brand, 0, Qt.AlignHCenter)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search  (Ctrl K)")
        self.search.returnPressed.connect(lambda: self._search_go(self.search.text()))
        options = list(dict.fromkeys(o for name, _ in self._search_entries() for o in name.split("|")))
        found = QCompleter(options, self.search)          # the list that drops down while typing
        found.setFilterMode(Qt.MatchContains)
        found.setCaseSensitivity(Qt.CaseInsensitive)
        found.setMaxVisibleItems(10)
        found.popup().setObjectName("suggest")
        self.search.setCompleter(found)
        found.activated.connect(lambda t: QTimer.singleShot(0, self, lambda: self._search_go(t)))   # after the box fills
        v.addWidget(self.search)
        self.nav_host = QWidget()
        self.nav_box = QVBoxLayout(self.nav_host)
        self.nav_box.setContentsMargins(0, 0, 0, 0)
        self.nav_box.setSpacing(2)
        v.addWidget(self.nav_host)
        v.addStretch()

        self.status_card = Card()
        self.status_card.setCursor(Qt.PointingHandCursor)
        self.status_card.setToolTip("Performance details")
        self.status_card.mousePressEvent = lambda _e: self.show_stats()
        self.lab_live, self.lab_rec, self.lab_cpu, self.lab_fps, self.lab_drop, self.lab_kbps, self.lab_disk = (QLabel() for _ in range(7))
        for w in (self.lab_live, self.lab_rec):
            self.status_card.body.addWidget(w)
        for pair in ((self.lab_cpu, self.lab_fps), (self.lab_drop, self.lab_kbps), (self.lab_disk,)):
            h = QHBoxLayout()
            for w in pair:
                w.setObjectName("dim")
                h.addWidget(w)
            h.addStretch()
            self.status_card.body.addLayout(h)
        v.addWidget(self.status_card)
        self._update: dict | None = None
        self.update_btn = button("Update", "save", "primary", self._offer_update)
        self.update_btn.hide()
        v.addWidget(self.update_btn)
        self._first_check = True
        self._checked.connect(self._update_checked)
        self.tweaks_btn = button("Get ELKK Tweaks", "save", "nav", self.get_tweaks, "Get ELKK Tweaks")
        v.addWidget(self.tweaks_btn)
        self.more_btn = button("More", "more", "nav")
        v.addWidget(self.more_btn)
        k = QAction(self, shortcut=QKeySequence("Ctrl+K"))
        k.triggered.connect(self.search.setFocus)
        self.addAction(k)
        return side

    def nav_keys(self) -> list[str]:
        """Sidebar entries in the order they are shown (pinned first)."""
        known = [k for k, _, _ in NAV_PAGES]
        order = [k for k in look["nav_order"] if k in known]
        order += [k for k in known if k not in order]
        pins = [k for k in order if k in look["nav_pinned"]]
        sec = {k: s for k, _, s in NAV_PAGES}
        rest = [k for k in order if k not in pins]
        return pins + sorted(rest, key=lambda k: (sec[k] != "Main", rest.index(k)))

    def move_nav(self, key: str, d: int) -> None:
        keys = self.nav_keys()
        i, j = keys.index(key), keys.index(key) + d
        if 0 <= j < len(keys):
            keys[i], keys[j] = keys[j], keys[i]
            look.set("nav_order", keys)

    def drop_nav(self, key: str, onto: str) -> None:
        keys = self.nav_keys()
        j = keys.index(onto)
        keys.remove(key)
        keys.insert(j, key)
        look.set("nav_order", keys)

    def _build_nav(self) -> None:
        while self.nav_box.count():
            w = self.nav_box.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        self.nav_buttons = {}
        names = {k: (n, s) for k, n, s in NAV_PAGES}
        slim = bool(look["slim_side"])
        last = None
        for key in self.nav_keys():
            if key in look["nav_hidden"] and key not in NOT_HIDEABLE:
                continue
            name, sec = names[key]
            sec = "Pinned" if key in look["nav_pinned"] else sec
            if sec != last and not slim:
                self.nav_box.addWidget(label(sec.upper(), "sec"))
                last = sec
            b = NavButton(key, "" if slim else "  " + name, self)
            b.setToolTip(name if slim else "")
            b.clicked.connect(lambda _=False, k=key: self.open_settings() if k == "settings" else self.go(k))
            b.setChecked(key == self.page)
            paint_icon(b)
            self.nav_box.addWidget(b)
            self.nav_buttons[key] = b

    def go(self, key: str, animate: bool = True) -> None:
        self.page = key
        page = self.pages[key]
        self.stack.setCurrentWidget(page)
        for k, b in self.nav_buttons.items():
            b.setChecked(k == key)
            paint_icon(b)
        self._set_preview_on(key == "studio" and self.prev_act.isChecked())
        if animate and key != "studio":
            page_in(page)
            cards_in([c for c in page.findChildren(Card) if c.isVisible()])
        if animate:
            sounds.play("nav")

    def _search_go(self, text: str) -> None:
        q = text.strip().lower()
        if not q:
            return
        for name, fn in self._search_entries():
            if q in name.lower():
                self.search.clear()
                fn()
                return

    def _search_entries(self) -> list:
        out = [(n, self.open_settings if k == "settings" else (lambda k=k: self.go(k))) for k, n, _ in NAV_PAGES]
        for tab, words in (("themes", "Color themes|Accent color|Dark|Light|Logo colors"),
                           ("schedule", "Day Night theme|Theme while playing"),
                           ("lookfeel", "Font|Corner roundness|Card opacity|App size|Compact|High contrast|Panel style"),
                           ("background", "Background picture|Background video|Blur|Darken"),
                           ("sidebar", "Sidebar pages|Slim sidebar|Sidebar width|Pin|Status card|Search"),
                           ("pages", "Studio page order|Clips page order"),
                           ("motion", "Animations|Animation speed|Visual effects|Performance mode|Pop-up windows"),
                           ("sound", "Interface sounds|Volume"),
                           ("keysounds", "Shortcut sounds"),
                           ("music", "Music|Sound library"),
                           ("share", "Share|Export|Import from a friend")):
            out.append((words, lambda t=tab: (self.go("customize"), self.customize.open_tab(t))))
        out += [("Record|Recording", lambda: self.go("studio")), ("Stream|Go live|TikTok|Twitch|YouTube", self.open_settings),
                ("Instant replay|Clips|Screenshot", lambda: self.go("clips")), ("Hotkeys|Shortcuts|Resolution|Microphone", lambda: self.go("clipsetup")),
                ("Performance stats|CPU|FPS", self.show_stats)]
        return out

    # ================================================================ studio page
    def _studio_page(self) -> QWidget:
        E = self.E
        page = QWidget()
        outer = QVBoxLayout(page)
        m = look.s(20)
        outer.setContentsMargins(m, look.s(16), m, look.s(16))
        outer.setSpacing(look.s(12))
        head = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(label("Studio", "h1"))
        col.addWidget(label("Set up your scene, then record or go live.", "muted"))
        head.addLayout(col, 1)
        self.state_tag = label("READY", "tag")
        head.addWidget(self.state_tag, 0, Qt.AlignVCenter)
        outer.addLayout(head)
        self.blocks = QVBoxLayout()
        self.blocks.setSpacing(look.s(12))
        outer.addLayout(self.blocks, 1)

        # ---- preview (+ program preview in studio mode)
        self.edit_prev = Preview(E, "edit")
        self.prog_prev = Preview(E, "program")
        self.prog_prev.setVisible(False)
        self.edit_prev.snap = bool(self.core.store["ui"].get("snap", True))
        self.edit_prev.selection_changed.connect(self._prev_selected)
        self.edit_prev.context_requested.connect(self._item_menu)
        self.trans_btn = button("Send live", kind="primary", on=self.take_preview)
        self.trans_btn.setVisible(False)
        pv = Card()
        pv.body.setContentsMargins(8, 8, 8, 8)
        h = QHBoxLayout()
        h.addWidget(self.edit_prev, 1)
        h.addWidget(self.trans_btn)
        h.addWidget(self.prog_prev, 1)
        pv.body.addLayout(h, 1)
        pv.setMinimumHeight(200)

        # ---- main buttons
        acts = QWidget()
        h = QHBoxLayout(acts)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(look.s(8))
        self.btn_rec = button("Start recording", "record", "primary", self.toggle_record)
        self.btn_stream = button("Go live", "stream", on=self.toggle_stream)
        self.btn_rb = button("Replay buffer", "replay", on=self.toggle_replay_basic)
        self.btn_rbs = button("Save replay", "save", on=self.save_replay_basic)
        self.btn_vcam = button("Virtual camera", "vcam", "ghost", self.toggle_vcam)
        self.btn_studio = button("Side by side", "split", "ghost", tip="Edit one scene while another stays live")
        self.btn_studio.setCheckable(True)
        self.btn_studio.toggled.connect(lambda on: self.studio_act.setChecked(on))
        for b in (self.btn_rec, self.btn_stream, self.btn_rb, self.btn_rbs):
            h.addWidget(b)
        h.addStretch()
        h.addWidget(self.btn_vcam)
        h.addWidget(self.btn_studio)

        # ---- scenes / sources / audio
        panels = QWidget()
        h = QHBoxLayout(panels)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(look.s(12))

        scenes = Card("Scenes")
        for ico, tip, fn in (("plus", "Add scene", self.add_scene), ("minus", "Remove scene", self.remove_scene),
                             ("up", "Move up", lambda: self._move_scene(-1)), ("down", "Move down", lambda: self._move_scene(1))):
            scenes.head.addWidget(self._tool(ico, tip, fn))
        self.scene_list = QListWidget()
        self.scene_list.itemClicked.connect(lambda it: self.set_scene(it.text()))
        self.scene_list.itemDoubleClicked.connect(lambda it: self._rename_scene())
        self.scene_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.scene_list.customContextMenuRequested.connect(self._scene_menu)
        scenes.body.addWidget(self.scene_list, 1)
        tr = QHBoxLayout()
        self.trans_combo = QComboBox()
        for tid in E.types("transition"):
            self.trans_combo.addItem(E.display_name(tid), tid)
        self.trans_combo.setCurrentIndex(max(0, self.trans_combo.findData(E.transition_id)))
        self.trans_combo.currentIndexChanged.connect(self._trans_changed)
        self.trans_combo.setToolTip("Transition between scenes")
        self.trans_ms = QSpinBox()
        self.trans_ms.setRange(0, 20000)
        self.trans_ms.setSuffix(" ms")
        self.trans_ms.setValue(E.transition_ms)
        self.trans_ms.valueChanged.connect(lambda v: setattr(E, "transition_ms", v))
        tr.addWidget(self.trans_combo, 1)
        tr.addWidget(self.trans_ms)
        tr.addWidget(self._tool("settings", "Transition settings", self._trans_props))
        scenes.body.addLayout(tr)

        sources = Card("Sources")
        self.add_btn = self._tool("plus", "Add source", None)
        sources.head.addWidget(self.add_btn)
        for ico, tip, fn in (("minus", "Remove", self.remove_items), ("settings", "Properties", self.open_properties),
                             ("up", "Move up", lambda: self.order(O.ORDER_UP)), ("down", "Move down", lambda: self.order(O.ORDER_DOWN))):
            sources.head.addWidget(self._tool(ico, tip, fn))
        self.add_btn.setMenu(self._add_menu())
        self.add_btn.setPopupMode(QToolButton.InstantPopup)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(3)
        self.tree.setRootIsDecorated(False)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.setColumnWidth(1, 30)
        self.tree.setColumnWidth(2, 30)
        self.tree.setSelectionMode(QTreeWidget.ExtendedSelection)
        self.tree.itemSelectionChanged.connect(self._tree_selected)
        self.tree.itemClicked.connect(self._tree_clicked)
        self.tree.itemDoubleClicked.connect(lambda it, c: self.open_properties() if c == 0 else None)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(lambda p: self._item_menu(self.tree.viewport().mapToGlobal(p)))
        sources.body.addWidget(self.tree, 1)

        audio = Card("Audio")
        audio.head.addWidget(self._tool("more", "Advanced audio", lambda: dialogs.AdvancedAudioDialog(E, self).exec()))
        self.mixer = Mixer(E)
        self.mixer.filters.connect(self._filters_for_name)
        self.mixer.properties.connect(self._props_for_name)
        self.mixer.advanced.connect(lambda: dialogs.AdvancedAudioDialog(E, self).exec())
        audio.body.addWidget(self.mixer, 1)
        for c, stretch in ((scenes, 10), (sources, 11), (audio, 12)):
            h.addWidget(c, stretch)

        self.block_widgets = {"preview": pv, "actions": acts, "panels": panels}
        self._order_blocks()
        return page

    def _order_blocks(self) -> None:
        known = [k for k, _ in STUDIO_BLOCKS]
        order = [k for k in look["studio_order"] if k in known] + [k for k in known if k not in look["studio_order"]]
        for w in self.block_widgets.values():
            self.blocks.removeWidget(w)
        for k in order:
            self.blocks.addWidget(self.block_widgets[k], 1 if k == "preview" else 0)
        self.block_widgets["panels"].setFixedHeight(look.s(236 if look["compact"] else 260))

    def _tool(self, ico: str, tip: str, fn) -> QToolButton:
        b = QToolButton()
        b.setToolTip(tip)
        b.setCursor(Qt.PointingHandCursor)
        set_icon(b, ico)
        if fn:
            b.clicked.connect(lambda _=False: fn())
        return b

    # ================================================================ performance window
    def _stats_window(self) -> None:
        self.stats = QDialog(self)
        self.stats.setWindowTitle("Performance")
        v = QVBoxLayout(self.stats)
        v.setContentsMargins(18, 18, 18, 18)
        self.stats_lab = QLabel()
        self.stats_lab.setTextFormat(Qt.RichText)
        v.addWidget(self.stats_lab)

    def show_stats(self) -> None:
        self.stats.show()
        self.stats.raise_()
        self._slow()

    # ================================================================ menu ("More") and shortcuts
    def _menus(self) -> None:
        menu = QMenu(self)
        m = menu.addMenu("Files")
        m.addAction("Show recordings", lambda: os.startfile(str(self.core.rec_dir())))
        m.addAction("Show clips", lambda: os.startfile(str(self.clips.folder())))
        m.addAction("Open the data folder", lambda: os.startfile(str(self.core.store.root)))
        m.addAction("Open the log file", self._open_log)

        self.history = History(self.E)
        self.edit_prev.edited.connect(self.checkpoint)
        self.history_timer = QTimer(self)           # catches every other change: eye, lock, order, menus
        self.history_timer.timeout.connect(self.checkpoint)
        self.history_timer.start(400)
        e = menu.addMenu("Edit")
        for text, fn, keys in (("Undo", self.undo, ("Ctrl+Z",)), ("Redo", self.redo, ("Ctrl+Y", "Ctrl+Shift+Z")),
                               (None, None, ()), ("Copy", self.copy_items, ("Ctrl+C",)),
                               ("Paste (same source)", self.paste_items, ("Ctrl+V",)),
                               ("Paste a duplicate", lambda: self.paste_items(True), ("Ctrl+Shift+V",)),
                               ("Select all", self.select_all, ("Ctrl+A",)),
                               ("Deselect", lambda: self.edit_prev.select([]), ("Esc",)),
                               (None, None, ()), ("Move up", lambda: self.order(O.ORDER_UP), ("Ctrl+Up",)),
                               ("Move down", lambda: self.order(O.ORDER_DOWN), ("Ctrl+Down",)),
                               ("Move to top", lambda: self.order(O.ORDER_TOP), ("Ctrl+Home",)),
                               ("Move to bottom", lambda: self.order(O.ORDER_BOTTOM), ("Ctrl+End",)),
                               (None, None, ()), ("Edit transform...", self.t_edit, ("Ctrl+E",)),
                               ("Reset transform", self.t_reset, ("Ctrl+R",)), ("Fit to screen", self.t_fit, ("Ctrl+F",)),
                               ("Stretch to screen", self.t_stretch, ("Ctrl+S",)),
                               ("Center to screen", self.t_center, ("Ctrl+D",))):
            if text is None:
                e.addSeparator()
                continue
            a = e.addAction(text)
            a.triggered.connect(lambda _=False, fn=fn: fn())
            a.setShortcuts([QKeySequence(k) for k in keys])
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)     # only on the Studio page
            self.studio_page.addAction(a)

        m = menu.addMenu("Source")
        rename = m.addAction("Rename source", self.rename_selected, QKeySequence("F2"))
        m.addAction("Source properties", self.open_properties)
        m.addAction("Filters", self.open_filters)
        remove = m.addAction("Remove source", self.remove_selected, QKeySequence("Delete"))
        m.addSeparator()
        self.tmenu = m.addMenu("Transform")
        self._transform_menu(self.tmenu)
        m.addAction("Advanced audio", lambda: dialogs.AdvancedAudioDialog(self.E, self).exec())
        for a in (rename, remove):          # only while the studio page has the keyboard
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            self.studio_page.addAction(a)

        m = menu.addMenu("View")
        self.studio_act = QAction("Side by side (studio mode)", self, checkable=True)
        self.studio_act.toggled.connect(self.set_studio)
        m.addAction(self.studio_act)
        self.safe_act = QAction("Safe areas", self, checkable=True)
        self.safe_act.toggled.connect(lambda on: setattr(self.edit_prev, "safe_areas", on))
        m.addAction(self.safe_act)
        self.snap_act = QAction("Snap to edges", self, checkable=True, checked=self.edit_prev.snap)
        self.snap_act.toggled.connect(lambda on: (setattr(self.edit_prev, "snap", on), self.core.store["ui"].__setitem__("snap", on)))
        m.addAction(self.snap_act)
        self.prev_act = QAction("Preview enabled", self, checkable=True, checked=True)
        self.prev_act.toggled.connect(self._preview_enabled)
        m.addAction(self.prev_act)
        m.addAction("Performance details", self.show_stats)
        top = m.addAction("Always on top")
        top.setCheckable(True)
        top.toggled.connect(self._on_top)

        self.menu_profile = menu.addMenu("Profiles")
        self.menu_profile.aboutToShow.connect(self._fill_profiles)
        self.menu_coll = menu.addMenu("Scene collections")
        self.menu_coll.aboutToShow.connect(self._fill_collections)

        m = menu.addMenu("Tools")
        m.addAction("Auto settings (best for this PC and internet)...", self.open_auto)
        m.addAction("Install virtual camera (asks for admin once)", lambda: self._vcam_register(True))
        m.addAction("Remove virtual camera", lambda: self._vcam_register(False))
        m.addAction("Install export tools (clip trimming, GIF, thumbnails)", lambda: self.clips.install_tools())

        m = menu.addMenu("Help")
        m.addAction("Tutorial: how Elkk Studio works", self.show_tutorial)
        m.addAction("Keyboard shortcuts", self.show_shortcuts)
        m.addAction("Changelog", self.show_changelog)
        m.addAction("Source code", lambda: webbrowser.open(SOURCE_URL))
        m.addAction("OBS Studio (the engine)", lambda: webbrowser.open(OBS_URL))
        m.addAction("Check for updates", lambda: self.check_updates(manual=True))
        m.addAction(f"About {APP_NAME}", self.about)
        menu.addSeparator()
        for text, fn, key in (("Settings", self.open_settings, "Ctrl+,"), ("Exit", self.quit, "Ctrl+Q")):
            self.addAction(menu.addAction(text, fn, QKeySequence(key)))
        self.more_btn.clicked.connect(lambda: menu.exec(self.more_btn.mapToGlobal(self.more_btn.rect().topRight())))

    def get_tweaks(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Get ELKK Tweaks")
        box.setText("<b>ELKK Tweaks</b><br>Our Windows tweaking app. Pick how you want to get it.")
        store = box.addButton("Microsoft Store", QMessageBox.ActionRole)
        direct = box.addButton("Download for Windows", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        url = {store: TWEAKS_STORE_URL, direct: TWEAKS_DOWNLOAD_URL}.get(box.clickedButton())
        if url:
            webbrowser.open(url)

    # ---------------- undo / redo, copy / paste
    def checkpoint(self) -> None:
        """Remember what the scene looks like now; a change since last time becomes one undo step."""
        if QApplication.activeModalWidget() or self.edit_prev._drag:
            return
        self.history.checkpoint(self.edit_name(), self.core.store.cfg.get("collection"))

    def undo(self, redo: bool = False) -> None:
        self.checkpoint()
        scene = self.history.step(redo)
        if scene is None:
            return
        self.edit_prev.select([], emit=False)
        if scene != self.edit_name():
            self.core.set_scene(scene, animate=False)
            self.refresh_scenes()
        self.refresh_sources()

    def redo(self) -> None:
        self.undo(True)

    def copy_items(self) -> None:
        if self.selected_items():
            self.history.copy(self.selected_items())

    def paste_items(self, duplicate: bool = False) -> None:
        self.checkpoint()
        made = self.history.paste(self.edit_name(), duplicate)
        if made:
            self.edit_prev.select(made, emit=False)
            self.E.release_items(made)
            self.refresh_sources()
            self.checkpoint()

    def select_all(self) -> None:
        src = self._scene_ptr()
        if not src:
            return
        items = self.E.items(self.E.scene_of(src))
        self.edit_prev.select(items)
        self.E.release_items(items)
        self.E.release(src)

    def rename_selected(self) -> None:
        if self.scene_list.hasFocus():
            self._rename_scene()
        else:
            self.rename_item()

    def remove_selected(self) -> None:
        if self.scene_list.hasFocus():
            self.remove_scene()
        else:
            self.remove_items()

    def show_tutorial(self) -> None:
        steps = (
            ("The Studio page", "This is the main page. The big <b>preview</b> shows exactly what viewers or your recording will see. Under it are the <b>Record</b>, <b>Stream</b> and <b>Replay</b> buttons. On the side you find three boxes: <b>Scenes</b>, <b>Sources</b> and the <b>audio mixer</b>."),
            ("Scenes", "A scene is one layout, for example <i>Gameplay</i> or <i>Just chatting</i>. Make as many as you like with the <b>+</b> in the Scenes box, and click one to switch to it. Switching scenes while live changes what viewers see right away."),
            ("Sources", "Sources are the things inside a scene. Press <b>+</b> in Sources and choose: <b>Game capture</b> (best for games), <b>Display capture</b> (your whole screen), <b>Window capture</b> (one app), <b>Webcam</b>, <b>Image</b>, <b>Text</b>, <b>Microphone</b> or <b>Desktop audio</b>. Drag a source in the preview to move it, drag a corner to resize it, hold Alt and drag a handle to crop."),
            ("The audio mixer", "Every sound source has a bar and a slider. Speak or play a game: the bar should move. Drag the slider to change the volume. Press the speaker to mute. If your voice is quiet or too loud here, fix it here before you record. <b>Advanced audio</b> (in the menu) has more controls."),
            ("Record", "Press <b>Record</b> to start and press it again to stop. The red timer shows the length. Recordings are saved in your Videos folder. Change the folder, the quality and the file format in <b>Settings</b>."),
            ("Stream", "Open <b>Settings</b> and connect your stream service, or paste a stream key. Then press <b>Stream</b> on the Studio page. The button shows <b>LIVE</b> while you are on air. Press it again to stop. TikTok LIVE has its own short steps on the Settings page."),
            ("Instant replay and clips", "Open <b>Clips</b>. Turn on the <b>instant replay</b>. Elkk Studio now keeps the last seconds of your game in memory. When something great happens, press your clip hotkey and those seconds are saved as a clip. Clips are named after the game and the time."),
            ("Your clips library", "The Clips page lists every clip. Click one to play it. You can <b>trim</b> it, export a <b>GIF</b>, make a <b>thumbnail</b> and open the folder. If trimming or GIF export asks for tools, use <b>Tools, Install export tools</b> once."),
            ("Clip setup", "<b>Clip setup</b> chooses the replay length, the video quality, the hotkey and the folder clips are saved in. A longer replay uses more memory."),
            ("Auto settings", "<b>Tools, Auto settings</b> tests your PC and your internet and picks the best quality for you. Use it when your game stutters while you record or stream."),
            ("Customize", "<b>Customize</b> changes colors, the logo and the skin, and lets you hide pages and blocks you do not use."),
            ("Updates, help and problems", "<b>Updates</b> shows the newest version. <b>Help, Keyboard shortcuts</b> lists editing shortcuts. If something goes wrong, <b>Open the log file</b> (in the menu) shows what happened."),
        )
        slides = [("Welcome to Elkk Studio", "This short tutorial goes through every part of the app, one slide at a time. Use Next and Back.")]
        slides += list(steps)
        slides.append(("You are ready", "That is everything. Open this tutorial again any time from <b>Help, Tutorial</b>."))
        pics = {"Welcome to Elkk Studio": "studio-main", "The Studio page": "studio-main", "Scenes": "studio-main", "Sources": "studio-main",
                "The audio mixer": "studio-main", "Record": "studio-main", "Stream": "studio-settings",
                "Instant replay and clips": "studio-clips", "Your clips library": "studio-clips", "Clip setup": "studio-clipsetup",
                "Customize": "studio-customize"}
        base = Path(sys.executable).parent / "tutorial" if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2] / "assets" / "tutorial"
        dlg = QDialog(self)
        dlg.setWindowTitle("Tutorial: how Elkk Studio works")
        dlg.resize(680, 700)
        lay = QVBoxLayout(dlg)
        dlg.setStyleSheet("QDialog{background:rgba(8,9,11,238);border:1px solid rgba(255,255,255,45);border-radius:22px} QTextBrowser{background:transparent;color:#e8ece9} QLabel{color:#e8ece9}")
        dlg.setWindowOpacity(0.97)
        count, title, body, pic = QLabel(), QLabel(), QTextBrowser(), QLabel()
        pic.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size:20px;font-weight:600")
        body.setFrameShape(QFrame.NoFrame)
        body.setMinimumHeight(190)
        for w in (count, title, pic, body):
            lay.addWidget(w)
        row = QHBoxLayout()
        back, nxt, skip = QPushButton("Back"), QPushButton("Next"), QPushButton("Skip")
        row.addWidget(back)
        row.addStretch(1)
        row.addWidget(skip)
        row.addWidget(nxt)
        lay.addLayout(row)
        pos = [0]

        def draw() -> None:
            t, d = slides[pos[0]]
            count.setText(f"Step {pos[0] + 1} of {len(slides)}")
            title.setText(t)
            body.setHtml(f"<p style='font-size:15px;line-height:150%'>{d}</p>")
            img = QPixmap(str(base / f"{pics.get(t, '')}.png"))
            pic.setVisible(not img.isNull())
            if not img.isNull():
                pic.setPixmap(img.scaledToWidth(500, Qt.SmoothTransformation))
            back.setEnabled(pos[0] > 0)
            nxt.setText("Done" if pos[0] == len(slides) - 1 else "Next")
            skip.setVisible(pos[0] < len(slides) - 1)

        def step(delta: int) -> None:
            if delta > 0 and pos[0] == len(slides) - 1:
                dlg.accept()
                return
            pos[0] = max(0, min(len(slides) - 1, pos[0] + delta))
            draw()

        skip.clicked.connect(dlg.accept)
        back.clicked.connect(lambda: step(-1))
        nxt.clicked.connect(lambda: step(1))
        draw()
        dlg.exec()

    def show_shortcuts(self) -> None:
        rows = (("Undo / redo", "Ctrl+Z / Ctrl+Y"), ("Copy / paste", "Ctrl+C / Ctrl+V"), ("Paste a duplicate", "Ctrl+Shift+V"),
                ("Remove / rename", "Delete / F2"), ("Select all / none", "Ctrl+A / Esc"), ("Nudge (10 px)", "Arrows (Shift+Arrows)"),
                ("Move up / down", "Ctrl+Up / Ctrl+Down"), ("Move to top / bottom", "Ctrl+Home / Ctrl+End"),
                ("Edit / reset transform", "Ctrl+E / Ctrl+R"), ("Fit / stretch / center", "Ctrl+F / Ctrl+S / Ctrl+D"),
                ("Crop", "Alt+drag a handle"), ("Stretch freely", "Shift+drag a corner"), ("Search", "Ctrl+K"),
                ("Settings / exit", "Ctrl+, / Ctrl+Q"))
        QMessageBox.information(self, "Keyboard shortcuts", "<table cellpadding=4>" + "".join(
            f"<tr><td>{a}</td><td><b>{b}</b></td></tr>" for a, b in rows) + "</table>")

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
        for tid, text, ok in dialogs.available_source_types(self.E):
            if tid == "browser_source" and not ok:
                a = m.addAction("Browser (not bundled: needs the 400 MB CEF runtime)")
                a.setEnabled(False)
                continue
            if ok:
                m.addAction(text, lambda tid=tid: self.add_source(tid))
        return m

    # ================================================================ tray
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
        self.go("clips")

    def notify(self, msg: str, kind: str = "ok") -> None:
        """Thread-safe: bounce to the UI thread."""
        QTimer.singleShot(0, self, lambda: self._notify(msg, kind))

    def _notify(self, msg: str, kind: str) -> None:
        log.info("[%s] %s", kind, msg)
        if not self.toast.show_msg("error" if kind == "error" else "clip", "Elkk Studio", msg, kind == "error"):
            self.tray.showMessage(APP_NAME, msg, QSystemTrayIcon.Warning if kind == "error" else QSystemTrayIcon.Information, 4000)
        sounds.play("error" if kind == "error" else "notify")

    # ================================================================ updates
    def _updates_page(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.addWidget(label("Updates", "h1"))
        card = Card(f"Elkk Studio {__version__} beta")
        self.update_state = label("Not checked yet.", "muted", wrap=True)
        card.body.addWidget(self.update_state)
        row = QHBoxLayout()
        row.addWidget(button("Check for updates", "updates", "", lambda: self.check_updates(manual=True)))
        self.update_now = button("Update", "save", "primary", self._offer_update)
        self.update_now.hide()
        row.addWidget(self.update_now)
        row.addWidget(button("What's new", "", "", lambda: webbrowser.open(update.PAGE)))
        row.addStretch()
        card.body.addLayout(row)
        auto = QHBoxLayout()
        self.update_auto = Switch(bool(self.core.store["ui"].get("check_updates", True)), self._set_auto_update)
        auto.addWidget(self.update_auto)
        auto.addWidget(label("Check for new versions automatically (installs one when the app starts)"))
        auto.addStretch()
        card.body.addLayout(auto)
        outer.addWidget(card)
        log_card = Card("Changelog")
        text = QPlainTextEdit(changelog.as_text(changelog.CHANGES))
        text.setReadOnly(True)
        log_card.body.addWidget(text)
        outer.addWidget(log_card, 1)
        return page

    # ================================================================ first launch and after an update
    def greet(self) -> None:
        """Setup on the very first launch, otherwise what changed since the last version that was seen."""
        store = self.core.store
        seen, fresh = store.cfg.get("seen_version", ""), store.fresh
        if seen == __version__:
            return
        store.cfg["seen_version"] = __version__
        store.save_cfg()
        if fresh:
            SetupDialog(self).exec()
            return
        news = changelog.since(seen, __version__)
        if news:
            QMessageBox.information(self, "What changed", changelog.as_text(news))

    def show_changelog(self) -> None:
        d = QDialog(self)
        d.setWindowTitle("Changelog")
        d.resize(560, 520)
        lay = QVBoxLayout(d)
        box = QPlainTextEdit(changelog.as_text(changelog.CHANGES))
        box.setReadOnly(True)
        lay.addWidget(box)
        ok = QPushButton("Close")
        ok.clicked.connect(d.accept)
        lay.addWidget(ok)
        d.exec()

    def setup_applied(self) -> None:
        """Show on the Clip setup page what the setup window chose."""
        panel, s = self.clips_panel, self.clips.s
        panel.hk_edits["save"].value = s["hotkeys"]["save"]
        panel.hk_edits["save"].setText(winutil.pretty(s["hotkeys"]["save"]))
        panel.mic_box.blockSignals(True)
        panel.mic_box.setCurrentIndex(max(0, panel.mic_box.findData(s.get("mic", ""))))
        panel.mic_box.blockSignals(False)
        self.apply_hotkeys()
        panel.refresh_status()

    def _set_auto_update(self, on: bool) -> None:
        self.core.store["ui"]["check_updates"] = bool(on)
        self.core.store.save()

    def check_updates(self, manual: bool = False) -> None:
        self.update_state.setText("Checking...")

        def work() -> None:
            try:
                found = update.check(__version__)
            except (OSError, ValueError) as e:
                found = e
            self._checked.emit(found, manual)
        threading.Thread(target=work, daemon=True).start()

    def _force_update(self, found: dict) -> bool:
        """Install a new version as the app loads, without asking. Once per version, so a failed install cannot loop."""
        first, self._first_check = self._first_check, False
        ui = self.core.store["ui"]
        if not first or ui.get("forced_update") == found["version"] or not update.installed():
            return False
        ui["forced_update"] = found["version"]
        self.core.store.save()
        self.notify(f"Updating to {APP_NAME} {found['version']}...")
        self._install_update(found, ["instant replay"])     # a stream or recording is still asked about
        return True

    def _update_checked(self, found, manual: bool) -> None:
        if isinstance(found, Exception):
            self.update_state.setText("Could not check for updates. Is the internet connected?")
        elif found:
            self.update_state.setText(f"Version {found['version']} is ready.")
            self.update_now.setText(f"  Update to {found['version']}")
            self.update_now.show()
        else:
            self.update_state.setText("You have the newest version.")
            self.update_now.hide()
        if isinstance(found, Exception):
            log.info("update check failed: %s", found)
            if manual:
                QMessageBox.warning(self, "Updates", "Could not check for updates. Is the internet connected?")
        elif found:
            new = not self._update or self._update["version"] != found["version"]
            self._update = found
            self._label_update()
            if manual:
                self._offer_update()
            elif not self._force_update(found) and new:
                self.notify(f"{APP_NAME} {found['version']} is ready. Click Update to get it.")
        else:
            self._first_check = False
            if manual:
                QMessageBox.information(self, "Updates", f"You have the newest version ({__version__}).")

    def _label_update(self) -> None:
        if not self._update:
            return
        slim = bool(look["slim_side"])
        self.update_btn.setText("" if slim else f"  Update to {self._update['version']}")
        self.update_btn.setToolTip(f"Update to {self._update['version']}")
        self.update_btn.show()

    def _running(self) -> list[str]:
        """What an update has to stop first."""
        c = self.core
        return [name for name, on in (("the stream", c.streaming), ("the recording", c.recording or self.clips.recording),
                                      ("instant replay", c.replay_on)) if on]

    def _stop_outputs(self) -> bool:
        """Stop everything and wait for the files to be finished. False = something would not stop."""
        c = self.core
        c.stop_stream()
        c.stop_record()
        if self.clips.recording:
            self.clips.stop_record()
        if c.replay_on:
            self.clips.stop_replay()        # the saved on/off setting stays, so it starts again after the update
        end = time.monotonic() + 10
        while self._running() and time.monotonic() < end:
            time.sleep(0.05)
        return not self._running()

    def _offer_update(self) -> None:
        info = self._update
        if not info:
            return
        title = f"Update to {info['version']}"
        if not update.installed():          # portable zip or source: it cannot replace itself
            if QMessageBox.question(self, title, "This copy was not installed with the installer. Open the download page?") == QMessageBox.Yes:
                webbrowser.open(update.PAGE)
            return
        warned = self._running()
        stops = f"\n\nThis stops {' and '.join(warned)}. Replay footage you have not saved is lost." if warned else ""
        if QMessageBox.question(self, title, f"Download and install {APP_NAME} {info['version']} ({info['size'] / 1e6:.0f} MB)? "
                                f"The app closes and opens again.{stops}") != QMessageBox.Yes:
            return
        self._install_update(info, warned)

    def _install_update(self, info: dict, warned: list[str]) -> None:
        """Download, stop what is running and hand over to the installer. `warned` = what may be stopped unasked."""
        title = f"Update to {info['version']}"
        cancel = threading.Event()
        box = QProgressDialog("Downloading the update...", "Cancel", 0, 100, self)
        box.setWindowTitle(title)
        box.setWindowModality(Qt.WindowModal)
        box.setAutoReset(False)
        box.setAutoClose(False)
        box.canceled.connect(cancel.set)
        self._percent.connect(box.setValue)

        def progress(p: int) -> None:
            if cancel.is_set():
                raise ValueError("cancelled")
            self._percent.emit(p)

        def work() -> None:
            try:
                got = update.download(info, progress)
            except (OSError, ValueError) as e:
                got = e
            self._fetched.emit(got)

        def finish(got) -> None:
            self._fetched.disconnect(finish)
            self._percent.disconnect(box.setValue)
            stopped = cancel.is_set()       # read first: closing the box also emits `canceled`
            box.close()
            box.deleteLater()
            if stopped:
                return
            if isinstance(got, Exception):
                QMessageBox.warning(self, title, f"The update did not download: {got}")
                return
            started = [n for n in self._running() if n not in warned]      # turned on while downloading
            if started and QMessageBox.question(self, title, f"Stop {' and '.join(started)} and install now?") != QMessageBox.Yes:
                return
            if not self._stop_outputs():
                QMessageBox.warning(self, title, f"Could not stop {' and '.join(self._running())}. Stop it, then update again.")
                return
            update.run_installer(got)
            self.quit()

        self._fetched.connect(finish)
        box.show()
        threading.Thread(target=work, daemon=True).start()

    # ================================================================ look
    def _look_changed(self, key: str) -> None:
        if key.startswith(("fx_", "sound", "hotkey_sounds", "day_", "night_")) and key not in ("day_skin", "night_skin"):
            return
        if key in ("music_file", "bg_music", "music_volume"):
            sounds.music(self.isVisible())
            return
        if key == "performance_mode":
            sounds.music(self.isVisible())
        self._look_timer.start(60)      # sliders send many changes: apply once

    def apply_look(self) -> None:
        app = QApplication.instance()
        app.removeEventFilter(self)     # restyling sends tens of thousands of events that are nothing to us
        try:
            looks.apply(app)
        finally:
            app.installEventFilter(self)
        self._skin = look.skin_now()
        c = look.colors()
        slim = bool(look["slim_side"])
        self.side.setFixedWidth(look.s(64 if slim else int(look["ui_side"])))
        self.shell.removeWidget(self.side)
        self.shell.insertWidget(1 if look["side_right"] else 0, self.side)
        pm = logo(look.s(30 if slim else 40), big="" if slim else "STUDIO")
        self.brand.setIcon(QIcon(pm))
        self.brand.setIconSize(pm.size() / pm.devicePixelRatio())
        self.search.setVisible(bool(look["show_search"]) and not slim)
        self.status_card.setVisible(bool(look["show_status"]) and not slim)
        self.more_btn.setText("" if slim else "  More")
        self.tweaks_btn.setText("" if slim else "  Get ELKK Tweaks")
        self._label_update()
        self._build_nav()
        for card in self.findChildren(Card):
            card.relayout()
        for page in (self.clips_panel, self.clips_panel.setup_page):
            page.relayout()
        self.block_widgets["preview"].body.setContentsMargins(8, 8, 8, 8)
        self._order_blocks()
        refresh_icons(self)
        self.refresh_tree_icons()
        self.root.load()
        icon = app_icon()
        self.setWindowIcon(icon)
        self.tray.setIcon(icon)
        for w in [self] + [w for w in app.topLevelWidgets() if isinstance(w, QDialog)]:
            self._style_window(w)
        bg = QColor(c["panel"])
        for p in (self.edit_prev, self.prog_prev):
            p.set_background(bg.red(), bg.green(), bg.blue())
        sounds.music(self.isVisible())

    def _style_window(self, w) -> None:
        c = look.colors()
        winutil.style_titlebar(int(w.winId()), c["base"] == "dark", c["side"] if w is self else c["bg"], c["text"])

    def _watch_theme(self) -> None:
        if look["game_skin"]:
            games = {g.lower() for g in self.clips.s.get("auto_games", [])}
            look.playing = bool(games & {n.lower() for n in winutil.running_exes()})
        else:
            look.playing = False
        if look.skin_now() != self._skin:
            self.apply_look()

    def set_perf_mode(self, on: bool) -> None:
        self.clips.update({"perf_mode": on})
        self.clips_panel.perf.setCheckedQuiet(on)

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Show:         # sees every event in the app: keep the common path short
            self.dialog_fx.eventFilter(obj, e)
        self.ui_sounds.event(obj, e)
        return False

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
            self._row_icons(row, it)
            kind = E.id_of(src)
            row.setToolTip(0, dialogs.type_label(E, kind))
            if L.obs_sceneitem_is_group(it):
                row.setForeground(0, QColor(look.colors()["accent"]))
                self._fill_tree(row, E.group_items(it), False)

    def _row_icons(self, row, item) -> None:
        L, c = self.E.lib, look.colors()
        vis, locked = L.obs_sceneitem_visible(item), L.obs_sceneitem_locked(item)
        row.setIcon(1, icon("eye" if vis else "eyeoff", c["muted"] if vis else c["dim"], 16))
        row.setIcon(2, icon("lock", c["accent"] if locked else c["line2"], 16))

    def refresh_tree_icons(self) -> None:
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            r = stack.pop()
            it = self.items.get(r.data(0, Qt.UserRole))
            if it:
                self._row_icons(r, it)
            stack += [r.child(i) for i in range(r.childCount())]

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
            self._row_icons(row, it)
        elif col == 2:
            L.obs_sceneitem_set_locked(it, not L.obs_sceneitem_locked(it))
            self._row_icons(row, it)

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
            self.history.clear()
            self.edit_prev.set_scene(None)
            self.core.remove_scene(name)
            if self.core.studio:
                self.core.preview_scene_name = self.core.scene_name
            self.refresh_all()

    def _rename_scene(self) -> None:
        self.history.clear()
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
        self.checkpoint()
        for it in sel:
            self.history.remember(self.E.item_source(it))     # so Ctrl+Z can bring it back
            self.E.lib.obs_sceneitem_remove(it)
        self.edit_prev.select([], emit=False)
        self.refresh_sources()
        self.checkpoint()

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
        over = self.hotbar if self.hotbar.isVisible() else self      # asked from the hotbar: show it on top of that
        if c.streaming:
            if QMessageBox.question(over, "Stop streaming", "Stop streaming?") == QMessageBox.Yes:
                c.stop_stream()
            return
        ok, msg = c.start_stream()
        if not ok:
            QMessageBox.warning(over, "Streaming", msg)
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
        for btn, on, kind, ico, a, b in (
                (self.btn_stream, c.streaming, "", "stream", "End stream", "Go live"),
                (self.btn_rec, c.recording, "primary", "record", "Stop recording", "Start recording"),
                (self.btn_rb, c.replay_on and not self.clips._wanted, "", "replay", "Stop replay buffer", "Replay buffer"),
                (self.btn_vcam, c.vcam_on, "ghost", "vcam", "Stop virtual camera", "Virtual camera")):
            name, text = "danger" if on else kind, a if on else b
            if btn.objectName() == name and btn.text() == text:
                continue
            btn.setText(text)
            btn.setObjectName(name)
            btn.setProperty("ico", "stop" if on else ico)
            restyle(btn)
            paint_icon(btn)
        self.btn_rbs.setEnabled(c.replay_on)

    # ================================================================ clips actions
    def do_action(self, action: str) -> None:
        c = self.clips
        if action == "hotbar":
            self.hotbar.toggle()
            return
        if action == "stream":
            self.toggle_stream()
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
        self.hotbar.close_bar(now=True)
        if not self.clips.s or not __import__("elkapp.clips", fromlist=["ffmpeg_path"]).ffmpeg_path():
            QMessageBox.information(self, "Editor", "Install the export tools first (Clips page). It's a one-time 58 MB download.")
            return
        EditorWindow(self.clips, name, self).exec()
        self.clips_panel.refresh_library()

    # ================================================================ hotkeys
    def apply_hotkeys(self) -> None:
        b = {f"clip:{k}": v for k, v in self.clips.s["hotkeys"].items() if v}
        b.update({f"app:{k}": v for k, v in self.core.store["hotkeys"].items() if v})
        failed = self.hk.set(b)
        taken = sorted(winutil.pretty(b[f]) for f in failed)
        ui = self.core.store["ui"]
        if taken != ui.get("hotkeys_warned", []):       # say it once, not at every start and every Apply
            ui["hotkeys_warned"] = taken
            self.core.store.save()
            if taken:
                self.notify(f"Another program already uses {', '.join(taken)}. Pick different keys in Clip setup.", "error")

    def _on_hotkey(self, name: str) -> None:
        kind, _, act = name.partition(":")
        if kind == "clip":
            self.do_action(act)
            sounds.shortcut(act)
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
        shown = not (self.windowState() & Qt.WindowMinimized) and self.isVisible()
        self._set_preview_on(shown and self.page == "studio" and self.prev_act.isChecked())
        self.root.set_active(shown)
        look.busy = bool(c.recording or c.streaming or c.replay_on)
        if look.busy and not self._was_busy and look["sounds"] and not look["performance_mode"]:
            sounds.play("apply", force=True)        # the one sound "silent while recording" lets through
        self._was_busy = look.busy
        if self.video_pending and self.core.apply_video_settings():
            self.video_pending = False
            self.notify("Video settings applied.")
        sounds.music(shown)
        self.timer.setInterval(100 if shown else 500)           # hidden: check engine events less often
        self.slow.setInterval(1000 if shown else 3000)      # in the tray nobody sees the status bar: tick less, draw nothing
        if not shown:
            return
        st = c.stats()
        now = time.monotonic()
        total = (st.get("stream") or st.get("record") or {}).get("bytes", 0)
        db, dt = total - self._last_bytes[0], now - self._last_bytes[1]
        self._last_bytes = (total, now)
        self.kbps = max(0.0, db * 8 / 1000 / max(dt, 0.001)) if total else 0.0
        cpu = self._cpu.percent()
        col = look.colors()
        live = f"LIVE  {self._hms(now_t=time.time() - c.stream_started)}" if c.streaming else ""
        rec = f"REC  {self._hms(now_t=time.time() - c.rec_started)}" if c.recording else ""
        replay = f"Instant replay  ·  {self.clips.effective()['length']}s" if c.replay_on else ""
        self.lab_live.setText(live)
        self.lab_live.setVisible(bool(live))
        self.lab_live.setStyleSheet("color:#f07a7a;font-weight:700;")
        self.lab_rec.setText(rec or replay or ("" if live else "Ready"))
        self.lab_rec.setVisible(bool(self.lab_rec.text()))
        self.lab_rec.setStyleSheet(f"font-weight:700;color:{'#f07a7a' if rec else col['accent'] if replay else col['text']};")
        tag = "LIVE" if live else "RECORDING" if rec else "REPLAY ON" if replay else "READY"
        if self.state_tag.text() != tag:
            self.state_tag.setText(tag)
            self.state_tag.setProperty("on", tag != "READY")
            restyle(self.state_tag)
        self.lab_cpu.setText(f"CPU {cpu:.1f}%")
        self.lab_fps.setText(f"{st['fps']:.0f} FPS")
        drop = (st.get("stream") or {}).get("dropped", 0)
        self.lab_drop.setText(f"Dropped {drop}" if c.streaming else "")
        self.lab_kbps.setText(f"{self.kbps:,.0f} kb/s" if total else "")
        self.lab_disk.setText(f"{st['free_gb']:.0f} GB free")
        if self.stats.isVisible():
            tl = st.get("stream") or {}
            rows = (("CPU usage", f"{cpu:.1f}%"), ("Memory", f"{rss_mb():.0f} MB"), ("Disk space", f"{st['free_gb']:.1f} GB"),
                    ("FPS", f"{st['fps']:.2f}"), ("Time to render a frame", f"{st['frame_ms']:.2f} ms"),
                    ("Missed frames (render lag)", f"{st['lagged']} / {st['frames']}"),
                    ("Dropped frames (network)", f"{tl.get('dropped', 0)} / {tl.get('total', 0)}"), ("Bitrate", f"{self.kbps:,.0f} kb/s"))
            self.stats_lab.setText("<table cellspacing=7>" + "".join(
                f"<tr><td>{a}</td><td align=right><b>&nbsp;&nbsp;{b}</b></td></tr>" for a, b in rows) + "</table>")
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
        self._profile_changed()

    def open_auto(self) -> None:
        AutoDialog(self).exec()

    # ---- Elkk Launcher link: follow the profile Hub points at (see link.py)
    def start_link(self) -> None:
        self._link_timer = QTimer(self)
        self._link_timer.timeout.connect(self._check_link)
        self._link_timer.start(2500)
        QTimer.singleShot(1500, self._check_link)

    def _check_link(self) -> None:
        from .. import link
        name, rev = link.pending("studio")
        if name is None:
            return
        st, c = self.core.store, self.core
        if name and name != st.cfg["profile"]:
            if name not in st.profiles():
                self.notify(f"Elkk Launcher wants the Studio profile '{name}', but it does not exist. Make it in Profiles > New.")
            elif c.streaming or c.recording or c.replay_on:
                return                      # busy: try again in a moment, the live session is not interrupted
            else:
                self._switch_profile(name)
        link.ack("studio", rev)
    def _profile_changed(self) -> None:
        self._settings_applied(True, True, True)        # video, shortcuts, priority and outputs, right away
        self.clips_panel.refresh_status()
        self.notify(f"Using the profile '{self.core.store.cfg['profile']}'.")

    def _new_profile(self, copy: bool) -> None:
        name, ok = QInputDialog.getText(self, "Profile", "Profile name:")
        if ok and name.strip():
            self.core.store.save()
            self.core.store.new_profile(free_name(name, self.core.store.profiles()), copy_from="x" if copy else None)
            self._profile_changed()

    def _remove_profile(self) -> None:
        st = self.core.store
        if len(st.profiles()) <= 1:
            return
        if QMessageBox.question(self, "Remove profile", f"Remove '{st.cfg['profile']}'?") == QMessageBox.Yes:
            cur = st.cfg["profile"]
            other = next(n for n in st.profiles() if n != cur)
            st.load_profile(other)
            st.delete_profile(cur)
            self._profile_changed()

    def _export_profile(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Export profile", f"{self.core.store.cfg['profile']}.json", "JSON (*.json)")
        if p:
            self.core.store.save()
            shutil.copy2(self.core.store.profile_path(self.core.store.cfg["profile"]), p)

    def _import_profile(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Import profile", "", "JSON (*.json)")
        if p:
            self.core.store.save()
            name = free_name(Path(p).stem, self.core.store.profiles())
            dst = self.core.store.profile_path(name)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
            self.core.store.load_profile(name)
            self._profile_changed()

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
        name = free_name(name, self.core.store.collections())
        if dup:
            shutil.copy2(self.core.collection_path(), self.core.store.collection_path(name))
        self._switch_collection_force(name)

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
            self.core.save_collection()
            name = free_name(Path(p).stem, self.core.store.collections())
            dst = self.core.store.collection_path(name)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
            self._switch_collection_force(name)

    # ================================================================ misc
    def open_settings(self, _checked: bool = False, *, row: int = 0) -> None:
        d = SettingsDialog(self.core, self)
        d.nav.setCurrentRow(row)
        d.applied.connect(lambda *changed: d.show_applied(self._settings_applied(*changed)))
        d.exec()

    def _settings_applied(self, output: bool, video: bool, audio: bool) -> str:
        """Apply and OK both land here, so everything takes effect straight away."""
        c, ui = self.core, self.core.store["ui"]
        self.edit_prev.snap = bool(ui.get("snap", True))
        self.update_auto.setChecked(bool(ui.get("check_updates", True)))
        self.apply_hotkeys()
        winutil.set_autostart(bool(ui.get("autostart", False)))
        winutil.chosen_priority = ui.get("priority", "normal")
        winutil.set_priority(bool(c.replay_on and self.clips.effective().get("perf_mode")))

        # A running replay buffer keeps its old settings (and blocks video changes), so it is restarted.
        replay = ""
        if c.replay_on and not (c.streaming or c.recording or c.vcam_on):
            if video:
                replay = "clips" if self.clips._wanted else "basic"
            elif output and not self.clips._wanted:
                replay = "basic"
        if replay == "clips":
            self.clips.stop_replay()
        elif replay:
            c.replay.destroy()
            c.replay = None
        fps = int(c.store["video"]["fps"])
        if video and fps in (30, 60, 120):          # one canvas, one frame rate: Clips follows
            self.clips.s["fps"] = fps
            self.clips.store.save()
        self.video_pending = not c.apply_video_settings()
        if replay == "clips":
            self.clips.start_replay()
        elif replay:
            c.start_replay_basic()

        self.clips_panel.refresh_status()
        notes = []
        if self.video_pending:
            notes.append("Video changes start when you stop streaming, recording and the virtual camera.")
        if output and (c.streaming or c.recording):
            notes.append("Output changes are used from the next start.")
        if audio:
            notes.append("Sample rate and channels change after you restart Elkk Studio.")
        msg = " ".join(["Settings applied."] + notes)
        self.notify(msg)
        return msg

    def _open_log(self) -> None:
        p = self.core.store.root / "logs" / "elkk.log"
        if p.exists():
            os.startfile(str(p))

    def about(self) -> None:
        QMessageBox.about(self, f"About {APP_NAME}", (
            f"<h3>{APP_NAME} {__version__} (beta)</h3>"
            "<p>Streaming and recording with a built-in instant-replay clipper.</p>"
            "<p>Built on <b>libobs from OBS Studio</b> (GPL-2.0-or-later): "
            f"<a href='{OBS_URL}'>obsproject.com</a>. OBS Studio is a project of the OBS Project contributors; "
            "Elkk Studio is an independent front-end and is not affiliated with or endorsed by the OBS Project.</p>"
            f"<p>Elkk Studio is free software under the GPL-2.0-or-later. <a href='{SOURCE_URL}'>Source code</a> "
            "(the OBS Studio source for the bundled libobs, tag 33.0.3, is at "
            "<a href='https://github.com/obsproject/obs-studio'>github.com/obsproject/obs-studio</a>).</p>"
            "<p>The UI uses Qt for Python (PySide6, LGPL) and the Poppins font (SIL Open Font License). "
            "The clip export tools optionally download FFmpeg (LGPL build).</p>"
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
        app = QApplication.instance()
        app.removeEventFilter(self)
        app.removeEventFilter(self.dialog_fx)
        self.watch.stop()
        self._look_timer.stop()
        look.changed.disconnect(self._look_changed)
        self.stats.close()
        sounds.music(False)
        log.info("close: self.timer.stop()")
        self.timer.stop()
        self.slow.stop()
        log.info("close: self.hk.stop()")
        self.hk.stop()
        log.info("close: self.hotbar.close()")
        self.hotbar.close_bar(now=True)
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
