"""Settings dialog: General, Stream, Output (simple/advanced), Audio, Video, Hotkeys, Advanced."""
from __future__ import annotations

import json
import webbrowser
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QCheckBox,QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QPushButton, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from .. import outputs as OUT
from ..core import SCALE, SPEAKERS, Core
from .clipsui import HotkeyEdit

RESOLUTIONS = ["3840x2160", "2560x1440", "1920x1080", "1600x900", "1280x720", "854x480"]
HK_LABELS = {"stream": "Start / stop streaming", "record": "Start / stop recording", "replay_toggle": "Start / stop replay buffer",
             "replay_save": "Save replay buffer", "vcam": "Start / stop virtual camera", "studio_transition": "Studio Mode: transition",
             "mute_mic": "Mute / unmute Mic/Aux"}


TIKTOK = "TikTok"
TIKTOK_URL = "https://livecenter.tiktok.com/producer"


def sort_paste(text: str) -> tuple[str, str]:
    """Clipboard text -> ("server" | "key" | "", value)."""
    t = (text or "").strip()
    if not t or any(c.isspace() for c in t):
        return "", ""
    low = t.lower()
    if low.startswith(("rtmp://", "rtmps://", "srt://")):
        return "server", t
    if low.startswith(("http://", "https://")) or len(t) < 8:
        return "", ""
    return "key", t


def services(core: Core) -> list[str]:
    p = core.engine.rt / "plugins" / "rtmp-services" / "data" / "services.json"
    try:
        return [s["name"] for s in json.loads(p.read_text("utf-8"))["services"]]
    except (OSError, ValueError, KeyError):
        return ["Twitch", "YouTube - RTMPS"]


class SettingsDialog(QDialog):
    def __init__(self, core: Core, parent=None) -> None:
        super().__init__(parent)
        self.core, self.st = core, core.store
        self.setWindowTitle("Settings")
        self.resize(780, 560)
        root = QHBoxLayout(self)
        self.nav = QListWidget()
        self.nav.setFixedWidth(150)
        self.stack = QStackedWidget()
        root.addWidget(self.nav)
        right = QVBoxLayout()
        right.addWidget(self.stack, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.Apply)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.Apply).clicked.connect(self.apply)
        right.addWidget(bb)
        root.addLayout(right, 1)
        for name, fn in (("General", self._general), ("Stream", self._stream), ("Output", self._output), ("Audio", self._audio),
                         ("Video", self._video), ("Hotkeys", self._hotkeys), ("Advanced", self._advanced)):
            self.nav.addItem(name)
            self.stack.addWidget(fn())
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)
        self.restart_needed = False

    # ---------------------------------------------------------------- pages
    def _general(self) -> QWidget:
        w, f = QWidget(), QFormLayout()
        w.setLayout(f)
        ui = self.st["ui"]
        self.g_confirm = QCheckBox("Ask before exiting while streaming or recording")
        self.g_confirm.setChecked(bool(ui.get("confirm_exit", True)))
        self.g_snap = QCheckBox("Snap sources to edges and other sources")
        self.g_snap.setChecked(bool(ui.get("snap", True)))
        self.g_tray = QCheckBox("Close to the system tray (keeps instant replay running)")
        self.g_tray.setChecked(bool(ui.get("tray", True)))
        self.g_start = QCheckBox("Start with Windows (minimized to the tray)")
        self.g_start.setChecked(bool(ui.get("autostart", False)))
        self.g_replay = QCheckBox("Turn instant replay on when Elkk Studio starts")
        self.g_replay.setChecked(bool(self.st.clips.get("replay")))
        self.g_update = QCheckBox("Check for new versions automatically")
        self.g_update.setChecked(bool(ui.get("check_updates", True)))
        for x in (self.g_confirm, self.g_snap, self.g_tray, self.g_start, self.g_replay, self.g_update):
            f.addRow(x)
        lab = QLabel("Elkk Studio sends no telemetry and makes no network connections except the ones you start "
                     "(streaming, the services list refresh, the optional export-tools download) and, if the box above is on, "
                     "a once-a-day check on GitHub for a new version.")
        lab.setWordWrap(True)
        f.addRow(lab)
        return w

    def _stream(self) -> QWidget:
        w, f = QWidget(), QFormLayout()
        w.setLayout(f)
        s = self.st["stream"]
        self.s_service = QComboBox()
        self.s_service.addItem("Custom...")
        self.s_service.addItem(TIKTOK)
        self.s_service.addItems([n for n in services(self.core) if n != TIKTOK])
        saved = s["service"] if s["service"] not in ("Custom", "") else "Custom..."
        if saved == "Custom..." and "tiktok" in s.get("server", "").lower():
            saved = TIKTOK
        self.s_service.setCurrentText(saved)
        self.s_server = QLineEdit(s.get("server", ""))
        self.s_server.setPlaceholderText("rtmp://..., rtmps://..., srt://host:port or 'auto' for a service")
        self.s_key = QLineEdit(self.st.stream_key())
        self.s_key.setEchoMode(QLineEdit.Password)
        show = QPushButton("Show")
        show.setCheckable(True)
        show.toggled.connect(lambda on: self.s_key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        row = QHBoxLayout()
        row.addWidget(self.s_key, 1)
        row.addWidget(show)
        f.addRow("Service", self.s_service)
        f.addRow("Server", self.s_server)
        f.addRow("Stream key", row)
        # TikTok has no public API for stream keys: the user copies both values from TikTok, we paste them into place.
        tt = QWidget()
        tl = QVBoxLayout(tt)
        tl.setContentsMargins(0, 0, 0, 0)
        help_ = QLabel("1. Open TikTok LIVE Producer, sign in and click Go LIVE.\n"
                       "2. Copy the Server URL, then click Paste. Copy the Stream Key, then click Paste again.\n"
                       "TikTok only shows these to accounts allowed to stream from a PC. The key usually changes every LIVE.")
        help_.setWordWrap(True)
        tl.addWidget(help_)
        br = QHBoxLayout()
        open_ = QPushButton("Open TikTok LIVE Producer")
        open_.clicked.connect(lambda: webbrowser.open(TIKTOK_URL))
        paste = QPushButton("Paste from clipboard")
        self.s_pasted = QLabel()
        paste.clicked.connect(self._paste_tiktok)
        br.addWidget(open_)
        br.addWidget(paste)
        br.addWidget(self.s_pasted, 1)
        tl.addLayout(br)
        f.addRow(tt)
        tt.setVisible(self.s_service.currentText() == TIKTOK)
        self.s_service.currentTextChanged.connect(lambda t: tt.setVisible(t == TIKTOK))
        note = QLabel("Your stream key is encrypted with Windows (DPAPI) for your account and never leaves this PC except to your streaming service. "
                      "Kick and other sites:choose Custom and paste the server URL and key they show you. SRT works too (srt://...).")
        note.setWordWrap(True)
        note.setStyleSheet("color:#8a9690;")
        f.addRow(note)
        return w

    def _paste_tiktok(self) -> None:
        kind, value = sort_paste(QApplication.clipboard().text())
        if kind == "server":
            self.s_server.setText(value)
            self.s_pasted.setText("Server URL pasted.")
        elif kind == "key":
            self.s_key.setText(value)
            self.s_pasted.setText("Stream key pasted.")
        else:
            self.s_pasted.setText("Copy the Server URL or Stream Key first.")

    def _output(self) -> QWidget:
        w, f = QWidget(), QFormLayout()
        w.setLayout(f)
        o = self.st["output"]
        self.o_mode = QComboBox()
        self.o_mode.addItems(["Simple", "Advanced"])
        self.o_mode.setCurrentIndex(0 if o["mode"] == "simple" else 1)
        self.o_vb = QSpinBox()
        self.o_vb.setRange(500, 100000)
        self.o_vb.setSuffix(" Kbps")
        self.o_vb.setValue(int(o["stream_bitrate"]))
        self.o_ab = QComboBox()
        for b in (96, 128, 160, 192, 256, 320):
            self.o_ab.addItem(str(b), b)
        self.o_ab.setCurrentIndex(max(0, self.o_ab.findData(int(o["audio_bitrate"]))))
        self.o_enc = QComboBox()
        self.o_enc.addItem("Automatic (hardware first)", "auto")
        for codec in ("h264", "hevc", "av1"):
            for e in OUT.available_encoders(self.core.engine, codec):
                self.o_enc.addItem(OUT.ENC_LABEL.get(e, e), e)
        self.o_enc.addItem("Software (x264)", "cpu")
        self.o_enc.setCurrentIndex(max(0, self.o_enc.findData(o["encoder"])))
        self.o_path = QLineEdit(o.get("rec_path") or str(Path.home() / "Videos"))
        pick = QPushButton("Browse")
        pick.clicked.connect(lambda: self._dir(self.o_path))
        row = QHBoxLayout()
        row.addWidget(self.o_path, 1)
        row.addWidget(pick)
        self.o_fmt = QComboBox()
        for k in ("mkv", "mp4", "mov"):
            self.o_fmt.addItem(k.upper(), k)
        self.o_fmt.setCurrentIndex(max(0, self.o_fmt.findData(o["rec_format"])))
        self.o_q = QComboBox()
        for k, n in (("small", "High quality, medium file size"), ("medium", "Indistinguishable quality, large file size"),
                     ("high", "Same as stream-grade+ (20 Mbps)"), ("ultra", "Very high (40 Mbps)")):
            self.o_q.addItem(n, k)
        self.o_q.setCurrentIndex(max(0, self.o_q.findData(o["rec_quality"])))
        self.o_name = QLineEdit(o["rec_name"])
        self.o_replay = QSpinBox()
        self.o_replay.setRange(5, 1200)
        self.o_replay.setSuffix(" s")
        self.o_replay.setValue(int(o["replay_seconds"]))
        self.o_rc = QComboBox()
        self.o_rc.addItems(["CBR", "VBR"])
        self.o_rc.setCurrentText(o["rate_control"])
        self.o_key = QSpinBox()
        self.o_key.setRange(0, 10)
        self.o_key.setSpecialValueText("Auto")
        self.o_key.setSuffix(" s")
        self.o_key.setValue(int(o["keyint"]))
        self.o_preset = QComboBox()
        for k, n in (("speed", "Performance (fastest)"), ("balanced", "Balanced"), ("quality", "Quality")):
            self.o_preset.addItem(n, k)
        self.o_preset.setCurrentIndex(max(0, self.o_preset.findData(o["preset"])))
        self.o_tracks = QSpinBox()
        self.o_tracks.setRange(1, 6)
        self.o_tracks.setValue(int(o["tracks"]))
        f.addRow("Output mode", self.o_mode)
        f.addRow("Video bitrate (stream)", self.o_vb)
        f.addRow("Audio bitrate", self.o_ab)
        f.addRow("Encoder", self.o_enc)
        f.addRow("Recording path", row)
        f.addRow("Recording format", self.o_fmt)
        f.addRow("Recording quality", self.o_q)
        f.addRow("File name", self.o_name)
        f.addRow("Replay buffer length", self.o_replay)
        self.adv_rows = [("Rate control", self.o_rc), ("Keyframe interval", self.o_key), ("Encoder preset", self.o_preset),
                         ("Audio tracks (recording)", self.o_tracks)]
        for lab, wd in self.adv_rows:
            f.addRow(lab, wd)
        self.o_adv_note = QLabel("Advanced options apply in Advanced mode.")
        self.o_adv_note.setStyleSheet("color:#8a9690;")
        f.addRow(self.o_adv_note)
        self.o_mode.currentIndexChanged.connect(self._mode)
        self._mode()
        return w

    def _mode(self) -> None:
        adv = self.o_mode.currentIndex() == 1
        for _lab, wd in self.adv_rows:
            wd.setEnabled(adv)

    def _audio(self) -> QWidget:
        w, f = QWidget(), QFormLayout()
        w.setLayout(f)
        a = self.st["audio"]
        self.a_rate = QComboBox()
        self.a_rate.addItems(["44100", "48000"])
        self.a_rate.setCurrentText(str(a["rate"]))
        self.a_spk = QComboBox()
        self.a_spk.addItems(list(SPEAKERS))
        self.a_spk.setCurrentText(a["speakers"])
        self.a_mon = QComboBox()
        self.a_mon.addItem("Default", "default")
        f.addRow("Sample rate", self.a_rate)
        f.addRow("Channels", self.a_spk)
        f.addRow("Monitoring device", self.a_mon)
        f.addRow(QLabel("Desktop and mic devices are chosen in Audio Mixer > Properties and in the Clips tab."))
        return w

    def _video(self) -> QWidget:
        w, f = QWidget(), QFormLayout()
        w.setLayout(f)
        v = self.st["video"]
        eng = self.core.engine
        self.v_base = QLabel(f"{eng.video.base_w}x{eng.video.base_h} (your main display)")
        self.v_out = QComboBox()
        self.v_out.setEditable(True)
        self.v_out.addItems(RESOLUTIONS)
        self.v_out.setCurrentText(f"{v['out_w']}x{v['out_h']}")
        self.v_fps = QComboBox()
        for x in ("24", "30", "48", "60", "120", "144"):
            self.v_fps.addItem(x)
        self.v_fps.setCurrentText(str(v["fps"]))
        self.v_scale = QComboBox()
        self.v_scale.addItems(list(SCALE))
        self.v_scale.setCurrentText(v["scale"])
        f.addRow("Base (canvas) resolution", self.v_base)
        f.addRow("Output (scaled) resolution", self.v_out)
        f.addRow("Frame rate", self.v_fps)
        f.addRow("Downscale filter", self.v_scale)
        f.addRow(QLabel("Video changes apply when nothing is streaming or recording."))
        return w

    def _hotkeys(self) -> QWidget:
        w, f = QWidget(), QFormLayout()
        w.setLayout(f)
        self.hk: dict[str, HotkeyEdit] = {}
        for k, label in HK_LABELS.items():
            e = HotkeyEdit(self.st["hotkeys"].get(k, ""))
            self.hk[k] = e
            f.addRow(label, e)
        f.addRow(QLabel("Press Esc inside a box to clear it. Clip shortcuts (Alt+F10 ...) are in the Clips dock > Settings."))
        return w

    def _advanced(self) -> QWidget:
        w, f = QWidget(), QFormLayout()
        w.setLayout(f)
        self.x_prio = QComboBox()
        self.x_prio.addItems(["Normal", "Below normal (game first)"])
        self.x_prio.setCurrentIndex(1 if self.st["ui"].get("low_priority") else 0)
        self.x_prev = QCheckBox("Pause the preview while the window is minimized (saves GPU)")
        self.x_prev.setChecked(True)
        self.x_prev.setEnabled(False)
        f.addRow("Process priority", self.x_prio)
        f.addRow(self.x_prev)
        return w

    def _dir(self, edit: QLineEdit) -> None:
        d = QFileDialog.getExistingDirectory(self, "Choose a folder", edit.text())
        if d:
            edit.setText(d)

    # ---------------------------------------------------------------- apply
    def apply(self) -> None:
        st, core = self.st, self.core
        ui = st["ui"]
        ui.update(confirm_exit=self.g_confirm.isChecked(), snap=self.g_snap.isChecked(), tray=self.g_tray.isChecked(),
                  autostart=self.g_start.isChecked(), low_priority=self.x_prio.currentIndex() == 1,
                  check_updates=self.g_update.isChecked())
        st.clips["replay"] = self.g_replay.isChecked()
        svc = self.s_service.currentText()
        st["stream"].update(service="Custom" if svc.startswith("Custom") or svc == TIKTOK else svc,server=self.s_server.text().strip())
        st.set_stream_key(self.s_key.text().strip())
        o = st["output"]
        o.update(mode="simple" if self.o_mode.currentIndex() == 0 else "advanced", stream_bitrate=self.o_vb.value(),
                 audio_bitrate=self.o_ab.currentData(), encoder=self.o_enc.currentData(), rec_path=self.o_path.text(),
                 rec_format=self.o_fmt.currentData(), rec_quality=self.o_q.currentData(), rec_name=self.o_name.text() or "%CCYY-%MM-%DD %hh-%mm-%ss",
                 replay_seconds=self.o_replay.value(), rate_control=self.o_rc.currentText(), keyint=self.o_key.value(),
                 preset=self.o_preset.currentData(), tracks=self.o_tracks.value())
        if self.o_enc.currentData() in ("h264", "hevc", "av1"):
            o["codec"] = self.o_enc.currentData()
        a = st["audio"]
        a.update(rate=int(self.a_rate.currentText()), speakers=self.a_spk.currentText())
        for k, e in self.hk.items():
            st["hotkeys"][k] = e.value
        try:
            w, h = (int(x) for x in self.v_out.currentText().lower().split("x"))
        except ValueError:
            w, h = st["video"]["out_w"], st["video"]["out_h"]
        v = st["video"]
        changed = (w, h, int(self.v_fps.currentText()), self.v_scale.currentText()) != (v["out_w"], v["out_h"], int(v["fps"]), v["scale"])
        if changed:
            if core.streaming or core.recording or core.replay_on:
                self.restart_needed = True
            else:
                v.update(out_w=w, out_h=h, fps=int(self.v_fps.currentText()), scale=self.v_scale.currentText())
                from dataclasses import replace
                core.engine.apply_video(replace(core.engine.video, out_w=w, out_h=h, fps=v["fps"], scale=SCALE[v["scale"]]))
        st.save()

    def _ok(self) -> None:
        self.apply()
        self.accept()
