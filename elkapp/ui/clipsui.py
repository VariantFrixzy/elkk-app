"""Clips pages: instant replay / record / screenshot cards and the library; the second page holds the clip settings."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QInputDialog, QLineEdit,
                               QLabel, QListWidget, QListWidgetItem, QMenu, QMessageBox, QProgressBar, QSpinBox, QVBoxLayout, QWidget)

from .. import winutil
from ..clips import CODECS, CONTAINERS, POPUP_POS, QUALITY, RESOLUTIONS, Clips, ffmpeg_path
from .looks import CLIPS_BLOCKS, look
from .widgets import Bitrate, Card, Page, Switch, button, label, paint_icon, pixmap, restyle, row, slider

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


class ClipsPanel(Page):
    action = Signal(str)            # save / record / screenshot / replay / mic_mute / hotbar
    edit_clip = Signal(str)         # opens the trim editor
    hotkeys_changed = Signal()

    def __init__(self, clips: Clips) -> None:
        super().__init__("Clips", "Instant replay, recording and screenshots. Uses your graphics card, so games stay smooth.")
        self.c = clips
        self._loading = False
        self.head.addWidget(button("Open hotbar", "panel", on=lambda: self.action.emit("hotbar")), 0, Qt.AlignVCenter)
        self.err = label("", "error", wrap=True)
        self.body.addWidget(self.err)
        self.blocks = QVBoxLayout()
        self.body.addLayout(self.blocks, 1)
        self.block_widgets = {"cards": self._cards(), "library": self._library()}
        self._block_order: list[str] = []
        self.setup_page = self._settings()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_status)
        self.timer.start(500)
        self.relayout()
        self.refresh_status()

    def relayout(self) -> None:
        super().relayout()
        if not hasattr(self, "block_widgets"):
            return
        known = [k for k, _ in CLIPS_BLOCKS]
        order = [k for k in look["clips_order"] if k in known] + [k for k in known if k not in look["clips_order"]]
        self.blocks.setSpacing(look.s(13))
        if order != self._block_order:
            self._block_order = order
            for w in self.block_widgets.values():
                self.blocks.removeWidget(w)
            for k in order:
                self.blocks.addWidget(self.block_widgets[k], 1 if k == "library" else 0)

    # ------------------------------------------------------------------ the three cards
    def _cards(self) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(look.s(13))

        self.replay_card = Card("Instant replay")
        self.state = label("OFF", "tag")
        self.replay_sw = Switch(False, lambda _on: self.action.emit("replay"))
        self.replay_card.head.addWidget(self.state)
        self.replay_card.head.addWidget(self.replay_sw)
        self.replay_text = label("", "muted", wrap=True)
        self.replay_card.body.addWidget(self.replay_text, 1)
        self.length = QComboBox()
        for n in LENGTHS:
            self.length.addItem(f"{n} s" if n < 60 else f"{n // 60} min", n)
        self.length.currentIndexChanged.connect(lambda i: self._set(length=self.length.itemData(i)))
        self.btn_save = button("Save clip", "save", "primary", lambda: self.action.emit("save"))
        line = QHBoxLayout()
        line.addWidget(self.btn_save, 1)
        line.addWidget(self.length)
        self.replay_card.body.addLayout(line)

        rec = Card("Record")
        self.rec_text = label("", "muted", wrap=True)
        rec.body.addWidget(self.rec_text, 1)
        self.btn_rec = button("Start recording", "record", on=lambda: self.action.emit("record"))
        self.btn_mic = button("", "mic", "ghost", lambda: self.action.emit("mic_mute"), "Mute or unmute the microphone")
        line = QHBoxLayout()
        line.addWidget(self.btn_rec, 1)
        line.addWidget(self.btn_mic)
        rec.body.addLayout(line)

        shot = Card("Screenshot")
        self.shot_text = label("", "muted", wrap=True)
        shot.body.addWidget(self.shot_text, 1)
        self.btn_shot = button("Take screenshot", "camera", on=lambda: self.action.emit("screenshot"))
        shot.body.addWidget(self.btn_shot)
        for c in (self.replay_card, rec, shot):
            h.addWidget(c, 1)
        return w

    def refresh_status(self) -> None:
        if hasattr(self, "screens"):      # the monitor can also be changed in Display Capture's Properties
            self.screens.blockSignals(True)
            self.screens.setCurrentIndex(max(0, self.screens.findData(self.c.current_monitor())))
            self.screens.blockSignals(False)
        st = self.c.status()
        hk = self.c.s["hotkeys"]
        on = st["replay"]
        n = self.c.effective()["length"]
        tag = "RESTARTING" if st["restarting"] else "RUNNING" if on else "OFF"
        if self.state.text() != tag:
            self.state.setText(tag)
            self.state.setProperty("on", on)
            restyle(self.state)
            self.replay_card.setProperty("on", on)
            restyle(self.replay_card)
        self.replay_sw.setCheckedQuiet(on)
        key = lambda k: winutil.pretty(hk.get(k, "")) or "no shortcut"
        self.replay_text.setText(f"Always keeps the last {n} seconds. Press {key('save')} to save them, "
                                 f"{key('replay')} to turn it on or off.")
        rec = st["recording"]
        secs = st["rec_seconds"]
        self.rec_text.setText(f"Recording  {secs // 60}:{secs % 60:02d}" if rec
                              else f"A full recording, start to stop. Shortcut: {key('record')}")
        self.shot_text.setText(f"Saves a PNG of your screen. Shortcut: {key('screenshot')}")
        self.err.setText(st["replay_error"])
        self.err.setVisible(bool(st["replay_error"]))
        name, text = ("danger", "Stop recording") if rec else ("", "Start recording")
        if self.btn_rec.text() != text:
            self.btn_rec.setText(text)
            self.btn_rec.setObjectName(name)
            self.btn_rec.setProperty("ico", "stop" if rec else "record")
            restyle(self.btn_rec)
            paint_icon(self.btn_rec)
        self.btn_mic.setText("Unmute" if self.c.s.get("mic_muted") else "Mute mic")
        self.btn_save.setText(f"Save last {n}s")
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

    def _delete_old(self) -> None:
        from PySide6.QtWidgets import QMessageBox
        days, ok = QInputDialog.getInt(self, "Delete old clips", "Delete clips and recordings in the clips folder that are older than this many days:", 30, 1, 3650)
        if not ok:
            return
        old = self.c.old_clips(days)
        if not old:
            QMessageBox.information(self, "Delete old clips", "No clips are that old.")
            return
        mb = sum(i["size"] for i in old) / 1048576
        if QMessageBox.question(self, "Delete old clips", f"Delete {len(old)} files ({mb:.0f} MB) older than {days} days? This cannot be undone.") != QMessageBox.Yes:
            return
        n, freed = self.c.delete_old(days)
        self.refresh_library()
        QMessageBox.information(self, "Delete old clips", f"Deleted {n} files, freed {freed / 1048576:.0f} MB.")

    def _install_tools(self) -> None:
        self.c.install_tools(lambda ok, msg: QTimer.singleShot(0, self, self.refresh_library))

    # ------------------------------------------------------------------ library
    def _library(self) -> QWidget:
        card = Card("Your clips")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search clips")
        self.search.setMaximumWidth(look.s(220))
        self.search.textChanged.connect(lambda _: self.refresh_library())
        card.head.addWidget(self.search)
        card.head.addWidget(button("Refresh", kind="ghost", on=self.refresh_library))
        card.head.addWidget(button("Open folder", "folder", on=lambda: os.startfile(str(self.c.folder()))))
        self.lib = QListWidget()
        self.lib.setViewMode(QListWidget.IconMode)
        self.lib.setIconSize(QSize(180, 101))
        self.lib.setResizeMode(QListWidget.Adjust)
        self.lib.setMovement(QListWidget.Static)
        self.lib.setWordWrap(True)
        self.lib.setGridSize(QSize(198, 154))
        self.lib.setMinimumHeight(look.s(320))
        self.lib.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.lib.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.lib.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lib.customContextMenuRequested.connect(self._lib_menu)
        self.lib.itemDoubleClicked.connect(lambda it: os.startfile(it.data(Qt.UserRole)))
        card.body.addWidget(self.lib, 1)
        self.empty = label("No clips yet. Turn on instant replay and press your clip shortcut, or start a recording.", "muted", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setMinimumHeight(look.s(320))
        card.body.addWidget(self.empty, 1)
        self.tools = button("Install export tools (trim, GIF, TikTok, thumbnails)", "plus", on=self._install_tools)
        self.dlbar = QProgressBar()
        self.dlbar.setVisible(False)
        self.tidy = button("Delete old clips…", "close", on=self._delete_old)
        card.body.addWidget(self.tools)
        card.body.addWidget(self.tidy)
        card.body.addWidget(self.dlbar)
        self.refresh_library()
        return card

    def refresh_library(self) -> None:
        self.lib.clear()
        for it in self.c.library(200, self.search.text()):
            li = QListWidgetItem(it["name"].rsplit(".", 1)[0])
            if it["thumb"]:
                li.setIcon(QIcon(QPixmap(it["thumb"])))
            else:
                li.setIcon(QIcon(pixmap("clips", look.colors()["muted"], 64)))
            li.setData(Qt.UserRole, it["path"])
            li.setData(Qt.UserRole + 1, it["name"])
            li.setData(Qt.UserRole + 2, it["kind"])
            li.setToolTip(f"{it['name']}\n{it['size'] / 1e6:.1f} MB")
            self.lib.addItem(li)
        self.lib.setVisible(self.lib.count() > 0)
        self.empty.setVisible(self.lib.count() == 0)

    def _lib_menu(self, pos) -> None:
        it = self.lib.itemAt(pos)
        if not it:
            return
        name, kind = it.data(Qt.UserRole + 1), it.data(Qt.UserRole + 2)
        m = QMenu(self.lib)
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
        new, ok = QInputDialog.getText(self.lib, "Rename clip", "New name:", text=name.rsplit(".", 1)[0])
        if ok and new.strip():
            ok2, msg = self.c.rename(name, new)
            if not ok2:
                QMessageBox.warning(self.lib, "Rename", msg)
            self.refresh_library()

    def _delete(self) -> None:
        items = self.lib.selectedItems()
        if items and QMessageBox.question(self.lib, "Delete", f"Delete {len(items)} item(s)? This cannot be undone.") == QMessageBox.Yes:
            for it in items:
                self.c.delete(it.data(Qt.UserRole + 1))
            self.refresh_library()

    def _export(self, name: str, fmt: str) -> None:
        if not ffmpeg_path():
            QMessageBox.information(self.lib, "Export tools", "Install the export tools first (button under Your clips). It's a one-time 58 MB download.")
            return
        import threading
        self.c.notify(f"Exporting {fmt.upper()}...", "ok")

        def go():
            ok, msg = self.c.export(name, fmt)
            self.c.notify(msg, "ok" if ok else "error")
            QTimer.singleShot(0, self, self.refresh_library)
        threading.Thread(target=go, daemon=True).start()

    # ------------------------------------------------------------------ settings page
    def _settings(self) -> Page:
        page = Page("Clip setup", "How clips and recordings from the Clips page are made.")
        columns = QHBoxLayout()
        columns.setSpacing(look.s(13))
        left, right = QVBoxLayout(), QVBoxLayout()
        for c in (left, right):
            c.setSpacing(look.s(13))
            columns.addLayout(c, 1)
        page.body.addLayout(columns)
        page.body.addStretch()
        s = self.c.s

        def combo(items, key, conv=lambda x: x):
            c = QComboBox()
            for text, val in items:
                c.addItem(text, val)
            c.setCurrentIndex(max(0, c.findData(s[key])))
            c.setFixedWidth(look.s(250))
            c.currentIndexChanged.connect(lambda i, c=c, key=key: self._set(**{key: conv(c.itemData(i))}))
            return c

        def check(card, text, key, sub=""):
            card.body.addWidget(row(text, sub, Switch(bool(s[key]), lambda on, key=key: self._set(**{key: on}))))

        def volume(key):
            return slider(s[key], 0, 2, .05, lambda x, key=key: self._set(**{key: x}), lambda x: f"{round(x * 100)}%", 150)[0]

        v = Card("Video")
        self.vid: dict[str, QComboBox] = {}     # what "Choose quality automatically" decides
        for text, items, key, conv in (
                ("Resolution", [("720p", "720"), ("1080p", "1080"), ("1440p", "1440"), ("Source", "source")], "res", None),
                ("Frame rate", [("30", 30), ("60", 60), ("120", 120)], "fps", int),
                ("Quality", [("Low", "low"), ("Medium", "medium"), ("High (constant bitrate)", "high")], "quality", None),
                ("Codec", [(CODECS[k], k) for k in CODECS], "codec", None),
                ("File type", [(CONTAINERS[k], k) for k in CONTAINERS], "container", None),
                ("Encoder", [("Automatic (graphics card first)", "auto"), ("Processor (CPU)", "cpu")], "encoder", None)):
            box = combo(items, key, conv or (lambda x: x))
            if key in ("res", "fps", "quality", "codec"):
                self.vid[key] = box
            v.body.addWidget(row(text, "", box))
        br = Bitrate(int(s["bitrate"]), [6, 10, 16, 20, 30, 40, 50, 80, 100, 150], "Mbit/s", 1, 150, auto=True)
        br.setFixedWidth(look.s(250))
        br.changed.connect(lambda x: self._set(bitrate=x))
        self.vid["bitrate"] = br
        v.body.addWidget(row("Bitrate", "Pick one or type your own.", br))
        screens = QComboBox()
        for sc in self.c.screens():
            screens.addItem(sc["name"], sc["id"])
        screens.setCurrentIndex(max(0, screens.findData(self.c.current_monitor())))
        screens.setFixedWidth(look.s(250))
        screens.currentIndexChanged.connect(lambda i: self._set(monitor=screens.itemData(i)))
        self.screens = screens
        v.body.addWidget(row("Screen", "Which monitor gets captured.", screens))
        v.body.addWidget(row("Capture method", "", combo([("Automatic", "auto"), ("Windows Graphics Capture", "wgc"),
                                                          ("Desktop Duplication (DXGI)", "dda")], "capture")))
        check(v, "Show the mouse cursor", "cursor")
        auto = row("Choose quality automatically", "Picks what suits this PC.",
                   Switch(bool(s["auto_quality"]), self._set_auto))
        self.auto_note = auto.findChildren(QLabel)[1]
        v.body.addWidget(auto)
        self.perf = Switch(bool(s["perf_mode"]), lambda on: self._set(perf_mode=on))
        v.body.addWidget(row("Game-first mode", "Lightest encoder settings, lower priority.", self.perf))
        left.addWidget(v)
        self._show_auto()

        a = Card("Sound")
        check(a, "Record game / PC sound", "game_audio")
        a.body.addWidget(row("Game volume", "", volume("game_volume")))
        mic = QComboBox()
        mic.addItem("No microphone", "")
        for n in self.c.mics():
            mic.addItem(n, n)
        mic.setCurrentIndex(max(0, mic.findData(s.get("mic", ""))))
        mic.setFixedWidth(look.s(250))
        mic.currentIndexChanged.connect(lambda i: self._set(mic=mic.itemData(i)))
        a.body.addWidget(row("Microphone", "", mic))
        self.mic_box = mic
        a.body.addWidget(row("Mic volume", "", volume("mic_volume")))
        check(a, "Noise gate", "mic_gate", "Cuts quiet noise.")
        gate = QDoubleSpinBox()
        gate.setRange(-70, -10)
        gate.setSuffix(" dB")
        gate.setValue(float(s["mic_gate_db"]))
        gate.valueChanged.connect(lambda x: self._set(mic_gate_db=x))
        a.body.addWidget(row("Gate threshold", "", gate))
        check(a, "Reduce mic background noise", "mic_denoise", "RNNoise")
        check(a, "Separate tracks", "tracks", "Save game and mic on their own tracks too.")
        sync = QSpinBox()
        sync.setRange(-1000, 1000)
        sync.setSingleStep(10)
        sync.setSuffix(" ms")
        sync.setValue(int(s["sync_ms"]))
        sync.valueChanged.connect(lambda x: self._set(sync_ms=x))
        a.body.addWidget(row("Sound delay (sync)", "", sync))
        a.body.addWidget(label("To leave one app out of the sound, add an Application Audio Capture source instead.", "dim", wrap=True))
        right.addWidget(a)
        self.sound_card, self.sound_column = a, right     # the hotbar borrows this card

        f = Card("Pop-up and folder")
        check(f, "Show a pop-up when a clip is saved", "popup")
        f.body.addWidget(row("Pop-up position", "", combo([(p.replace("-", " ").title(), p) for p in POPUP_POS], "popup_pos")))
        fr = QHBoxLayout()
        self.folder_edit = QLineEdit(str(self.c.folder()))
        self.folder_edit.setReadOnly(True)
        fr.addWidget(self.folder_edit, 1)
        fr.addWidget(button("Change", "folder", on=self._pick_folder))
        f.body.addWidget(label("Clips folder"))
        f.body.addLayout(fr)
        left.addWidget(f)

        k = Card("Shortcuts", "Click a box, then press the keys. They work in games.")
        self.hk_edits: dict[str, HotkeyEdit] = {}
        for key, text in ACTION_LABELS.items():
            e = HotkeyEdit(s["hotkeys"].get(key, ""))
            e.changed.connect(lambda val, key=key: self._set_hk(key, val))
            e.setFixedWidth(look.s(250))
            self.hk_edits[key] = e
            k.body.addWidget(row(text, "", e))
        right.addWidget(k)

        g = Card("Automatic replay for games")
        check(g, "Instant replay while a listed game is open", "auto_replay")
        self.games = QListWidget()
        self.games.setMaximumHeight(look.s(100))
        for e in s["auto_games"]:
            self.games.addItem(e)
        line = QHBoxLayout()
        self.game_in = QComboBox()
        self.game_in.setEditable(True)
        self.game_in.lineEdit().setPlaceholderText("game.exe")
        line.addWidget(self.game_in, 1)
        line.addWidget(button("Add", "plus", on=self._add_game))
        line.addWidget(button("Remove", kind="ghost", on=self._rem_game))
        g.body.addWidget(self.games)
        g.body.addLayout(line)
        self.game_in.showPopup = self._fill_games
        right.addWidget(g)
        left.addStretch()
        right.addStretch()
        return page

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
        d = QFileDialog.getExistingDirectory(self.folder_edit, "Clips folder", str(self.c.folder()))
        if d:
            self._set(folder=d)
            self.folder_edit.setText(d)
            self.refresh_library()

    def _set_auto(self, on: bool) -> None:
        self._set(auto_quality=on)
        self._show_auto()

    def _show_auto(self) -> None:
        """Automatic quality: show what it picked and grey out what it decides."""
        auto = bool(self.c.s["auto_quality"])
        shown = self.c.effective() if auto else self.c.s
        for key, box in self.vid.items():
            box.blockSignals(True)
            if key == "bitrate":
                box.setValue(shown[key])
            else:
                box.setCurrentIndex(max(0, box.findData(shown[key])))
            box.blockSignals(False)
            box.setEnabled(not auto)
        self.perf.setCheckedQuiet(bool(shown["perf_mode"]))
        self.perf.setEnabled(not auto)
        self.auto_note.setText(f"Picked for this PC: {shown['res']}p, {shown['fps']} fps, {shown['quality']} quality."
                               if auto else "Picks what suits this PC.")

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
