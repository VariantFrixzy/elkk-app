"""First launch: the few choices that matter before clipping or streaming. Everything can be changed later."""
from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QVBoxLayout

from .clipsui import HotkeyEdit
from .looks import look
from .widgets import button, label, row


class SetupDialog(QDialog):
    def __init__(self, win) -> None:
        super().__init__(win)
        self.win, self.clips = win, win.clips
        self.setWindowTitle("Set up Elkk Studio")
        self.setMinimumWidth(look.s(560))
        s = self.clips.s
        v = QVBoxLayout(self)
        v.addWidget(label("Welcome to Elkk Studio", "h1"))
        v.addWidget(label("Three quick choices. You can change all of them later.", "muted", wrap=True))

        self.screen = QComboBox()
        for sc in self.clips.screens():
            self.screen.addItem(sc["name"], sc["id"])
        self.screen.setCurrentIndex(max(0, self.screen.findData(self.clips.current_monitor())))
        v.addWidget(row("Screen", "Which monitor gets captured.", self.screen))

        self.mic = QComboBox()
        self.mic.addItem("No microphone", "")
        for name in self.clips.mics():
            self.mic.addItem(name, name)
        self.mic.setCurrentIndex(max(0, self.mic.findData(s.get("mic", ""))))
        v.addWidget(row("Microphone", "", self.mic))

        self.shortcut = HotkeyEdit(s["hotkeys"].get("save", ""))
        v.addWidget(row("Save a clip with", "Click the box, then press the keys.", self.shortcut))
        for box in (self.screen, self.mic, self.shortcut):
            box.setFixedWidth(look.s(260))

        v.addWidget(row("Auto settings", "Checks your PC and internet and picks the best video settings and server.",
                        button("Check...", on=lambda: self.win.open_auto())))
        v.addWidget(row("Streaming", "Optional. Sign in to Twitch or YouTube and the key is filled in.",
                        button("Connect...", on=lambda: self.win.open_settings(row=1))))
        foot = QHBoxLayout()
        foot.addStretch()
        foot.addWidget(button("Skip", kind="ghost", on=self.reject))
        foot.addWidget(button("Done", kind="primary", on=self.accept))
        v.addLayout(foot)

    def accept(self) -> None:
        picked = {"monitor": self.screen.currentData(), "mic": self.mic.currentData()}
        changed = {k: x for k, x in picked.items() if x is not None and x != self.clips.s.get(k)}
        if changed:
            self.clips.update(changed)
        self.clips.s["hotkeys"]["save"] = self.shortcut.value
        self.clips.store.save()
        self.win.setup_applied()
        super().accept()
