"""Clips dock: instant replay controls, settings, hotkeys, library with export + trim editor."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QProgressBar, QPushButton, QSlider, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from .. import winutil
from ..clips import CODECS, CONTAINERS, POPUP_POS, QUALITY, RESOLUTIONS, Clips, ffmpeg_path

LENGTHS = [15, 30, 60, 120, 180, 300]
VKNAME = {v: k for k, v in winutil.VK.items()}
ACTION_LABELS = {"save": "Save the last clip", "record": "Start / stop recording", "screenshot": "Screenshot",
                 "replay": "Instant replay on / off", "hotbar": "Open the hotbar", "mic_mute": "Mute the microphone"}


class HotkeyEdit(QLineEdit):
    """Click, then press the combination. Stored like '<alt>+<shift>+<f10>'."""
    changed = Signal(str)

    def __init__(self, value: str = "") -> None:
        super().__init__()
        self.value = value
        self.setReadOnly(True)
        self.setPlaceholderText("Click, then press keys")
        self.setText(winutil.pretty(value))

    def keyPressEvent(self, e) -> None:
        vk = e.nativeVirtualKey()
        if e.key() in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta, Qt.Key_AltGr):
            return
        if e.key() == Qt.Key_Escape and not e.modifiers():
            self.value = ""
        else:
            parts = []
            m = e.modifiers()
            for flag, name in ((Qt.ControlModifier, "ctrl"), (Qt.AltModifier, "alt"), (Qt.ShiftModifier, "shift"), (Qt.MetaModifier, "cmd")):
                if m & flag:
                    parts.append(f"<{name}>")
            if vk in VKNAME:
                parts.append(f"<{VKNAME[vk]}>")
            elif 96 <= vk <= 111:
                parts.append(f"<{vk}>")
            elif 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
                parts.append(chr(vk).lower())
            else:
                return
            self.value = "+".join(parts)
        self.setText(winutil.pretty(self.value))
        self.changed.emit(self.value)


class ClipsPanel(QWidget):
    action = Signal(str)            # save / record / screenshot / replay / mic_mute / hotbar
    edit_clip = Signal(str)         # opens the trim editor
    hotkeys_changed = Signal()

    def __init__(self, clips: Clips) -> None:
        super().__init__()
        self.c = clips
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        tabs = QTabWidget()
        lay.addWidget(tabs)
        tabs.addTab(self._controls(), "Controls")
        tabs.addTab(self._library(), "Library")
        tabs.addTab(self._settings(), "Settings")
        self._loading = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_status)
        self.timer.start(500)
        self.refresh_status()

    # ------------------------------------------------------------------ controls tab
    def _controls(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setStyleSheet("font-size:11pt;font-weight:600;")
        v.addWidget(self.state)
        self.err = QLabel()
        self.err.setWordWrap(True)
        self.err.setStyleSheet("color:#f07a7a;")
        v.addWidget(self.err)
        hk = self.c.s["hotkeys"]
        self.btn_replay = QPushButton()
        self.btn_replay.setObjectName("primary")
        self.btn_replay.clicked.connect(lambda: self.action.emit("replay"))
        self.btn_save = QPushButton()
        self.btn_save.clicked.connect(lambda: self.action.emit("save"))
        self.btn_rec = QPushButton()
        self.btn_rec.clicked.connect(lambda: self.action.emit("record"))
        self.btn_shot = QPushButton()
        self.btn_shot.clicked.connect(lambda: self.action.emit("screenshot"))
        self.btn_mic = QPushButton()
        self.btn_mic.clicked.connect(lambda: self.action.emit("mic_mute"))
        for b in (self.btn_replay, self.btn_save, self.btn_rec, self.btn_shot, self.btn_mic):
            b.setMinimumHeight(32)
            v.addWidget(b)
        row = QHBoxLayout()
        row.addWidget(QLabel("Replay length"))
        self.length = QComboBox()
        for n in LENGTHS:
            self.length.addItem(f"{n} s" if n < 60 else f"{n // 60} min", n)
        self.length.currentIndexChanged.connect(lambda i: self._set(length=self.length.itemData(i)))
        row.addWidget(self.length, 1)
        v.addLayout(row)
        v.addWidget(QPushButton("Open clips folder", clicked=lambda: os.startfile(str(self.c.folder()))))
        v.addWidget(QPushButton("Open the hotbar", clicked=lambda: self.action.emit("hotbar")))
        self.tools = QPushButton("Install export tools (trim, GIF, TikTok, thumbnails)")
        self.tools.clicked.connect(self._install_tools)
        self.dlbar = QProgressBar()
        self.dlbar.setVisible(False)
        v.addWidget(self.tools)
        v.addWidget(self.dlbar)
        v.addStretch()
        return w

    def refresh_status(self) -> None:
        if hasattr(self, "screens"):      # the monitor can also be changed in Display Capture's Properties
            self.screens.blockSignals(True)
            self.screens.setCurrentIndex(max(0, self.screens.findData(self.c.current_monitor())))
            self.screens.blockSignals(False)
        st = self.c.status()
        hk = self.c.s["hotkeys"]
        on = st["replay"]
        eff = self.c.effective()
        self.state.setText(("● Instant replay is ON" if on and not st["restarting"] else "◌ Instant replay is restarting"
                            if st["restarting"] else "○ Instant replay is off")
                           + (f"  ·  ● REC {st['rec_seconds'] // 60}:{st['rec_seconds'] % 60:02d}" if st["recording"] else ""))
        self.state.setStyleSheet(f"font-size:11pt;font-weight:600;color:{'#9fd18b' if on else '#8a9690'};")
        self.err.setText(st["replay_error"])
        self.btn_replay.setText(("Turn instant replay off" if on else "Turn instant replay on") + f"   [{winutil.pretty(hk['replay'])}]")
        self.btn_save.setText(f"Save last {eff['length']} seconds   [{winutil.pretty(hk['save'])}]")
        self.btn_rec.setText(("Stop recording" if st["recording"] else "Start recording") + f"   [{winutil.pretty(hk['record'])}]")
        self.btn_shot.setText(f"Screenshot   [{winutil.pretty(hk['screenshot'])}]")
        self.btn_mic.setText(("Unmute microphone" if self.c.s.get("mic_muted") else "Mute microphone")
                             + (f"   [{winutil.pretty(hk['mic_mute'])}]" if hk.get("mic_mute") else ""))
        self.btn_save.setEnabled(on)
        dl = st["download"]
        self.tools.setVisible(not st["installed"] and dl.get("phase") != "downloading")
        self.dlbar.setVisible(dl.get("phase") == "downloading")
        self.dlbar.setValue(int(dl.get("pct", 0)))
        i = self.length.findData(int(self.c.s["length"]))
        if i >= 0 and self.length.currentIndex() != i:
            self.length.blockSignals(True)
            self.length.setCurrentIndex(i)
            self.length.blockSignals(False)

    def _install_tools(self) -> None:
        self.c.install_tools(lambda ok, msg: QTimer.singleShot(0, self.refresh_library))

    # ------------------------------------------------------------------ library tab
    def _library(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search clips")
        self.search.textChanged.connect(lambda _: self.refresh_library())
        top.addWidget(self.search, 1)
        top.addWidget(QPushButton("Refresh", clicked=self.refresh_library))
        v.addLayout(top)
        self.lib = QListWidget()
        self.lib.setViewMode(QListWidget.IconMode)
        self.lib.setIconSize(QSize(180, 101))
        self.lib.setResizeMode(QListWidget.Adjust)
        self.lib.setMovement(QListWidget.Static)
        self.lib.setWordWrap(True)
        self.lib.setGridSize(QSize(196, 150))
        self.lib.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.lib.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lib.customContextMenuRequested.connect(self._lib_menu)
        self.lib.itemDoubleClicked.connect(lambda it: os.startfile(it.data(Qt.UserRole)))
        v.addWidget(self.lib, 1)
        self.refresh_library()
        return w

    def refresh_library(self) -> None:
        self.lib.clear()
        for it in self.c.library(200, self.search.text()):
            li = QListWidgetItem(it["name"].rsplit(".", 1)[0])
            if it["thumb"]:
                li.setIcon(QIcon(QPixmap(it["thumb"])))
            else:
                li.setIcon(self.style().standardIcon(self.style().StandardPixmap.SP_MediaPlay))
            li.setData(Qt.UserRole, it["path"])
            li.setData(Qt.UserRole + 1, it["name"])
            li.setData(Qt.UserRole + 2, it["kind"])
            li.setToolTip(f"{it['name']}\n{it['size'] / 1e6:.1f} MB")
            self.lib.addItem(li)

    def _lib_menu(self, pos) -> None:
        it = self.lib.itemAt(pos)
        if not it:
            return
        name, kind = it.data(Qt.UserRole + 1), it.data(Qt.UserRole + 2)
        m = QMenu(self)
        m.addAction("Play").triggered.connect(lambda: os.startfile(it.data(Qt.UserRole)))
        if kind == "video":
            m.addAction("Trim / edit...").triggered.connect(lambda: self.edit_clip.emit(name))
            ex = m.addMenu("Export")
            for label, fmt in (("MP4", "mp4"), ("MKV", "mkv"), ("MOV", "mov"), ("TikTok (9:16 MP4)", "tiktok"), ("WebM", "webm"),
                               ("GIF (first 15 s)", "gif"), ("MP3 (audio only)", "mp3")):
                ex.addAction(label).triggered.connect(lambda _=False, f=fmt: self._export(name, f))
        m.addSeparator()
        m.addAction("Rename...").triggered.connect(lambda: self._rename(name))
        m.addAction("Show in folder").triggered.connect(lambda: subprocess.Popen(["explorer", "/select,", it.data(Qt.UserRole).replace("/", "\\")]))
        m.addAction("Delete").triggered.connect(lambda: self._delete())
        m.exec(self.lib.mapToGlobal(pos))

    def _rename(self, name: str) -> None:
        new, ok = QInputDialog.getText(self, "Rename clip", "New name:", text=name.rsplit(".", 1)[0])
        if ok and new.strip():
            ok2, msg = self.c.rename(name, new)
            if not ok2:
                QMessageBox.warning(self, "Rename", msg)
            self.refresh_library()

    def _delete(self) -> None:
        items = self.lib.selectedItems()
        if items and QMessageBox.question(self, "Delete", f"Delete {len(items)} item(s)? This cannot be undone.") == QMessageBox.Yes:
            for it in items:
                self.c.delete(it.data(Qt.UserRole + 1))
            self.refresh_library()

    def _export(self, name: str, fmt: str) -> None:
        if not ffmpeg_path():
            QMessageBox.information(self, "Export tools", "Install the export tools first (Controls tab). It's a one-time 58 MB download.")
            return
        import threading
        self.c.notify(f"Exporting {fmt.upper()}...", "ok")

        def go():
            ok, msg = self.c.export(name, fmt)
            self.c.notify(msg, "ok" if ok else "error")
            QTimer.singleShot(0, self.refresh_library)
        threading.Thread(target=go, daemon=True).start()

    # ------------------------------------------------------------------ settings tab
    def _settings(self) -> QWidget:
        host = QWidget()
        v = QVBoxLayout(host)
        s = self.c.s

        def combo(items, key, conv=lambda x: x):
            c = QComboBox()
            for label, val in items:
                c.addItem(label, val)
            c.setCurrentIndex(max(0, c.findData(s[key])))
            c.currentIndexChanged.connect(lambda i, c=c, key=key: self._set(**{key: conv(c.itemData(i))}))
            return c

        def check(text, key):
            c = QCheckBox(text)
            c.setChecked(bool(s[key]))
            c.toggled.connect(lambda on, key=key: self._set(**{key: on}))
            return c

        def slider(key, lo, hi, scale=100):
            sl = QSlider(Qt.Horizontal)
            sl.setRange(int(lo * scale), int(hi * scale))
            sl.setValue(int(s[key] * scale))
            sl.valueChanged.connect(lambda x, key=key: self._set(**{key: x / scale}))
            return sl

        g = QGroupBox("Video")
        f = QFormLayout(g)
        f.addRow("Resolution", combo([("720p", "720"), ("1080p", "1080"), ("1440p", "1440"), ("Source", "source")], "res"))
        f.addRow("Frame rate", combo([("30", 30), ("60", 60), ("120", 120)], "fps", int))
        f.addRow("Quality", combo([("Low", "low"), ("Medium", "medium"), ("High (constant bitrate)", "high")], "quality"))
        f.addRow("Codec", combo([(CODECS[k], k) for k in CODECS], "codec"))
        f.addRow("File type", combo([(CONTAINERS[k], k) for k in CONTAINERS], "container"))
        f.addRow("Encoder", combo([("Automatic (graphics card first)", "auto"), ("Processor (CPU)", "cpu")], "encoder"))
        br = QSpinBox()
        br.setRange(0, 150)
        br.setSpecialValueText("Automatic")
        br.setSuffix(" Mbit/s")
        br.setValue(int(s["bitrate"]))
        br.valueChanged.connect(lambda x: self._set(bitrate=x))
        f.addRow("Bitrate", br)
        screens = QComboBox()
        for sc in self.c.screens():
            screens.addItem(sc["name"], sc["id"])
        screens.setCurrentIndex(max(0, screens.findData(self.c.current_monitor())))
        screens.currentIndexChanged.connect(lambda i: self._set(monitor=screens.itemData(i)))
        self.screens = screens
        f.addRow("Screen", screens)
        f.addRow("Capture method", combo([("Automatic", "auto"), ("Windows Graphics Capture", "wgc"), ("Desktop Duplication (DXGI)", "dda")], "capture"))
        f.addRow(check("Show the mouse cursor", "cursor"))
        f.addRow(check("Choose quality automatically for this PC", "auto_quality"))
        f.addRow(check("Game-first mode (lightest encoder settings, lower priority)", "perf_mode"))
        v.addWidget(g)

        g = QGroupBox("Sound")
        f = QFormLayout(g)
        f.addRow(check("Record game / PC sound", "game_audio"))
        f.addRow("Game volume", slider("game_volume", 0, 2))
        mic = QComboBox()
        mic.addItem("No microphone", "")
        for n in self.c.mics():
            mic.addItem(n, n)
        mic.setCurrentIndex(max(0, mic.findData(s.get("mic", ""))))
        mic.currentIndexChanged.connect(lambda i: self._set(mic=mic.itemData(i)))
        f.addRow("Microphone", mic)
        f.addRow("Mic volume", slider("mic_volume", 0, 2))
        f.addRow(check("Noise gate (cut quiet noise)", "mic_gate"))
        gate = QDoubleSpinBox()
        gate.setRange(-70, -10)
        gate.setSuffix(" dB")
        gate.setValue(float(s["mic_gate_db"]))
        gate.valueChanged.connect(lambda x: self._set(mic_gate_db=x))
        f.addRow("Gate threshold", gate)
        f.addRow(check("Reduce mic background noise (RNNoise)", "mic_denoise"))
        f.addRow(check("Save game and mic on separate tracks too", "tracks"))
        sync = QSpinBox()
        sync.setRange(-1000, 1000)
        sync.setSingleStep(10)
        sync.setSuffix(" ms")
        sync.setValue(int(s["sync_ms"]))
        sync.valueChanged.connect(lambda x: self._set(sync_ms=x))
        f.addRow("Sound delay (sync)", sync)
        note = QLabel("Excluding single apps from game sound isn't possible with libobs. Use an Application Audio Capture source instead.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#8a9690;")
        f.addRow(note)
        v.addWidget(g)

        g = QGroupBox("Pop-up and folder")
        f = QFormLayout(g)
        f.addRow(check("Show a pop-up when a clip is saved", "popup"))
        f.addRow("Pop-up position", combo([(p.replace("-", " ").title(), p) for p in POPUP_POS], "popup_pos"))
        fr = QHBoxLayout()
        self.folder = QLineEdit(str(self.c.folder()))
        self.folder.setReadOnly(True)
        fr.addWidget(self.folder, 1)
        fr.addWidget(QPushButton("Change", clicked=self._pick_folder))
        f.addRow("Clips folder", fr)
        v.addWidget(g)

        g = QGroupBox("Shortcuts (work in games)")
        f = QFormLayout(g)
        self.hk_edits: dict[str, HotkeyEdit] = {}
        for k, label in ACTION_LABELS.items():
            e = HotkeyEdit(s["hotkeys"].get(k, ""))
            e.changed.connect(lambda val, k=k: self._set_hk(k, val))
            self.hk_edits[k] = e
            f.addRow(label, e)
        v.addWidget(g)

        g = QGroupBox("Automatic replay for games")
        f = QFormLayout(g)
        f.addRow(check("Turn instant replay on while a listed game is open", "auto_replay"))
        self.games = QListWidget()
        self.games.setMaximumHeight(90)
        for e in s["auto_games"]:
            self.games.addItem(e)
        row = QHBoxLayout()
        self.game_in = QComboBox()
        self.game_in.setEditable(True)
        self.game_in.lineEdit().setPlaceholderText("game.exe")
        row.addWidget(self.game_in, 1)
        row.addWidget(QPushButton("Add", clicked=self._add_game))
        row.addWidget(QPushButton("Remove", clicked=self._rem_game))
        f.addRow(self.games)
        f.addRow(row)
        self.game_in.showPopup = self._fill_games
        v.addWidget(g)
        v.addStretch()
        from PySide6.QtWidgets import QScrollArea
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QScrollArea.NoFrame)
        sa.setWidget(host)
        return sa

    def _fill_games(self) -> None:
        from PySide6.QtWidgets import QComboBox as _C
        names = sorted(n for n in winutil.running_exes() if n.endswith(".exe") and n not in ("svchost.exe", "system"))
        self.game_in.clear()
        self.game_in.addItems(names)
        _C.showPopup(self.game_in)

    def _add_game(self) -> None:
        t = self.game_in.currentText().strip()
        if t:
            cur = list(self.c.s["auto_games"]) + [t]
            self._set(auto_games=cur)
            self.games.clear()
            self.games.addItems(self.c.s["auto_games"])

    def _rem_game(self) -> None:
        it = self.games.currentItem()
        if it:
            self._set(auto_games=[g for g in self.c.s["auto_games"] if g != it.text()])
            self.games.clear()
            self.games.addItems(self.c.s["auto_games"])

    def _pick_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Clips folder", str(self.c.folder()))
        if d:
            self._set(folder=d)
            self.folder.setText(d)
            self.refresh_library()

    def _set(self, **kw) -> None:
        if self._loading:
            return
        ok, msg = self.c.update(kw)
        if msg:
            self.c.notify(msg, "ok")

    def _set_hk(self, key: str, val: str) -> None:
        self.c.s["hotkeys"][key] = val
        self.c.store.save()
        self.hotkeys_changed.emit()
