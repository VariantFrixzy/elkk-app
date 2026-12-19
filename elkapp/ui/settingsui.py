"""Settings dialog: General, Stream, Output (Recording and Streaming), Video & audio."""
from __future__ import annotations

import json
import threading
import webbrowser
from pathlib import Path

from PySide6.QtCore import QTimer, Signal, Qt
from PySide6.QtWidgets import (QApplication, QCheckBox,QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QPushButton, QSpinBox, QStackedWidget, QTabWidget, QVBoxLayout, QWidget)

from .. import connect
from .. import outputs as OUT
from ..core import SCALE, SPEAKERS, Core
from .clipsui import HotkeyEdit
from .widgets import Bitrate

RESOLUTIONS = ["3840x2160", "2560x1440", "1920x1080", "1600x900", "1280x720", "854x480"]
HK_LABELS = {"stream": "Start / stop streaming", "record": "Start / stop recording", "replay_toggle": "Start / stop replay buffer",
             "replay_save": "Save replay buffer", "vcam": "Start / stop virtual camera", "studio_transition": "Studio Mode: transition",
             "mute_mic": "Mute / unmute Mic/Aux"}


TIKTOK = "TikTok"
TIKTOK_URL = "https://livecenter.tiktok.com/producer"
KICK = "Kick"                                  # not in OBS's list: server and key are pasted, like Custom
YOUTUBE = "YouTube"                            # shown name of OBS's "YouTube - RTMPS"
TOP_SERVICES = ("Twitch", YOUTUBE, KICK, TIKTOK, "Facebook Live")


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
    applied = Signal(bool, bool, bool)      # output, video, audio settings changed
    tw_code = Signal(object)                # Twitch sign-in: the code to approve, then the result (from its thread)
    tw_done = Signal(object)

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
        self.apply_btn = bb.button(QDialogButtonBox.Apply)
        self.status = QLabel()
        self.status.setWordWrap(True)
        foot = QHBoxLayout()
        foot.addWidget(self.status, 1)
        foot.addWidget(bb)
        right.addLayout(foot)
        self._calm = QTimer(self)
        self._calm.setSingleShot(True)
        self._calm.timeout.connect(self._applied_over)
        root.addLayout(right, 1)
        made = {name: fn() for name, fn in (("App", self._general), ("Stream", self._stream), ("Output", self._output),
                                            ("Audio", self._audio), ("Video", self._video), ("Hotkeys", self._hotkeys),
                                            ("Advanced", self._advanced), ("Shared", self._shared))}
        for group, names in (("General", ("App", "Hotkeys", "Advanced")), ("Stream", ("Stream",)),
                             ("Output", ("Output",)), ("Video && audio", ("Video", "Audio")), ("Elkk's App Settings", ("Shared",))):
            self.nav.addItem(group.replace("&&", "&"))
            if len(names) == 1:
                self.stack.addWidget(made[names[0]])
                continue
            tabs = QTabWidget()
            for name in names:
                tabs.addTab(made[name], name)
            self.stack.addWidget(tabs)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

    # ---------------------------------------------------------------- pages
    def _shared(self) -> QWidget:
        """Elkk's App Settings: one look shared with Elkk Launcher and ELKK Tweaks."""
        from .. import shared
        from . import looks
        w = QWidget()
        lay = QVBoxLayout(w)
        intro = QLabel("Elkk Launcher, ELKK Tweaks and Elkk Studio can share one look: theme, accent color, background picture or video, dimming, blur and animations. "
                       "It is kept in a folder on this PC and never uploaded.")
        intro.setWordWrap(True)
        info = QLabel()
        info.setWordWrap(True)
        use, send = QPushButton("Use it here"), QPushButton("Send my look")
        auto = QCheckBox("Keep in sync when Elkk Studio opens")
        auto.setChecked(bool(looks.look["shared_auto"]))

        def refresh() -> None:
            sl = shared.read()
            info.setText(f"Shared look: saved by {sl['by']} on {sl['time']} (theme {sl['theme']}, accent {sl['accent']}{', with a background' if sl['bg'] else ''})." if sl
                         else "Shared look: nothing saved yet.")
            use.setEnabled(bool(sl))

        def do_send() -> None:
            looks.send_shared()
            refresh()
            self.status.setText("Look saved for the other Elkk apps.")

        def do_use() -> None:
            self.status.setText("Shared look applied." if looks.use_shared() else "No shared look yet.")

        send.clicked.connect(do_send)
        use.clicked.connect(do_use)
        auto.toggled.connect(lambda on: looks.look.set("shared_auto", bool(on)))
        for x in (intro, info, use, send, auto):
            lay.addWidget(x)
        lay.addStretch(1)
        refresh()
        return w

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
        self.g_update = QCheckBox("Check for new versions automatically (installs one when the app starts)")
        self.g_update.setChecked(bool(ui.get("check_updates", True)))
        for x in (self.g_confirm, self.g_snap, self.g_tray, self.g_start, self.g_replay, self.g_update):
            f.addRow(x)
        lab = QLabel("Elkk Studio sends no telemetry and makes no network connections except the ones you start "
                     "(streaming, the services list refresh, the optional export-tools download) and, if the box above is on, "
                     "a check on GitHub for a new version at start and once a day. A new one found at start is installed.")
        lab.setWordWrap(True)
        f.addRow(lab)
        return w

    def _stream(self) -> QWidget:
        w, f = QWidget(), QFormLayout()
        w.setLayout(f)
        s = self.st["stream"]
        self.s_service = QComboBox()
        self.s_service.addItem("Custom...")
        self.s_service.addItems(TOP_SERVICES)
        saved = s["service"] if s["service"] not in ("Custom", "") else s.get("site") or "Custom..."
        if saved.startswith(YOUTUBE):
            saved = YOUTUBE
        if saved != "Custom..." and self.s_service.findText(saved) < 0:
            self.s_service.addItem(saved)      # picked before, or imported from OBS: keep it
        if saved == "Custom..." and "tiktok" in s.get("server", "").lower():
            saved = TIKTOK
        self.s_service.setCurrentText(saved)
        self.s_server = QLineEdit(s.get("server", ""))
        self.s_service.activated.connect(self._service_picked)
        self.s_server.setPlaceholderText("rtmp://..., rtmps://..., srt://host:port or 'auto' for a service")
        self.s_key = QLineEdit(self.st.stream_key())
        self.s_key.setEchoMode(QLineEdit.Password)
        show = QPushButton("Show")
        show.setCheckable(True)
        show.toggled.connect(lambda on: self.s_key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        row = QHBoxLayout()
        row.addWidget(self.s_key, 1)
        row.addWidget(show)
        self.tw_btn = QPushButton("Connect Twitch")
        self.tw_btn.clicked.connect(self._connect_twitch)
        self.yt_btn = QPushButton("Connect YouTube")
        self.yt_btn.clicked.connect(self._connect_youtube)
        self._google = connect.google_client()
        self.tw_state = QLabel("Sign in and the stream key is filled in for you.")
        self.tw_state.setWordWrap(True)
        self._tw_cancel: threading.Event | None = None
        self.tw_code.connect(self._twitch_code)
        self.tw_done.connect(self._twitch_done)
        tw = QHBoxLayout()
        tw.addWidget(self.tw_btn)
        tw.addWidget(self.yt_btn)
        self.yt_btn.setVisible(bool(self._google))
        tw.addWidget(self.tw_state, 1)
        f.addRow("Auto connect", tw)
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
                      "Kick: paste the server URL and key from your Kick dashboard. Other sites: choose Custom. SRT works too (srt://...).")
        note.setWordWrap(True)
        note.setStyleSheet("color:#8a9690;")
        f.addRow(note)
        return w

    def _service_picked(self) -> None:
        """The server belongs to the service: never send one service's key to another's server."""
        name = self.s_service.currentText()
        if name == "Twitch":
            self.s_server.setText("auto")
        elif name == YOUTUBE:
            self.s_server.setText(OUT.SERVERS[OUT.YOUTUBE])
        elif name in OUT.SERVERS:
            self.s_server.setText(OUT.SERVERS[name])
        elif name in (KICK, TIKTOK):
            self.s_server.clear()

    def _connect_twitch(self) -> None:
        self._connect(self.tw_btn, "Twitch", connect.twitch_start, connect.twitch_finish)

    def _connect_youtube(self) -> None:
        client = self._google
        self._connect(self.yt_btn, "YouTube", lambda: connect.youtube_start(client),
                      lambda start, cancel: connect.youtube_finish(start, client, cancel))

    def _connect(self, btn: QPushButton, service: str, begin, finish) -> None:
        if self._tw_cancel:                     # the button reads "Cancel" while we wait
            self._twitch_done(None)
            return
        cancel = self._tw_cancel = threading.Event()
        btn.setText("Cancel")
        (self.yt_btn if btn is self.tw_btn else self.tw_btn).setEnabled(False)
        self.tw_state.setText(f"Contacting {service}...")

        def work() -> None:
            try:
                start = begin()
                self.tw_code.emit(start)
                got = finish(start, cancel)     # also closes YouTube's answer page if cancelled meanwhile
                if got is not None:
                    got = (service, *got)
            except (OSError, ValueError, KeyError) as e:
                got = e
            if not cancel.is_set():
                self.tw_done.emit(got)
        threading.Thread(target=work, daemon=True).start()

    def _twitch_code(self, start: dict) -> None:
        if not self._tw_cancel:
            return
        code = start.get("user_code")
        self.tw_state.setText("Approve Elkk Studio in your browser." + (f" Code: {code}" if code else ""))
        webbrowser.open(start["verification_uri"])

    def _twitch_done(self, got) -> None:
        if self._tw_cancel:
            self._tw_cancel.set()
            self._tw_cancel = None
        self.tw_btn.setText("Connect Twitch")
        self.yt_btn.setText("Connect YouTube")
        self.tw_btn.setEnabled(True)
        self.yt_btn.setEnabled(True)
        if got is None:
            self.tw_state.setText("Cancelled.")
        elif isinstance(got, Exception):
            self.tw_state.setText(f"Could not connect: {got}")
        else:
            service, name, key, *server = got     # YouTube also says where to send; Twitch picks by itself
            self.s_service.setCurrentText("Twitch" if service == "Twitch" else YOUTUBE)
            self.s_server.setText(server[0] if server else "auto")
            self.s_key.setText(key)
            self.apply()
            self.tw_state.setText(f"Connected as {name}. Ready to go live.")

    def done(self, result: int) -> None:
        if self._tw_cancel:
            self._tw_cancel.set()
        super().done(result)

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
        o = self.st["output"]
        page = QWidget()
        box = QVBoxLayout(page)
        self.o_mode = QComboBox()
        self.o_mode.addItems(["Simple", "Advanced"])
        self.o_mode.setCurrentIndex(0 if o["mode"] == "simple" else 1)
        top = QFormLayout()
        top.addRow("Output mode", self.o_mode)
        box.addLayout(top)
        tabs = QTabWidget()
        tabs.addTab(self._recording(o), "Recording")
        tabs.addTab(self._streaming(o), "Streaming")
        box.addWidget(tabs, 1)
        self.o_adv_note = QLabel("Choose Advanced to set rate control, keyframes, preset and audio tracks.")
        self.o_adv_note.setStyleSheet("color:#8a9690;")
        box.addWidget(self.o_adv_note)
        self.o_mode.currentIndexChanged.connect(self._mode)
        self._mode()
        return page

    def _recording(self, o: dict) -> QWidget:
        w, f = QWidget(), QFormLayout()
        w.setLayout(f)
        self.r_enc = self._encoders(o.get("rec_encoder") or o["encoder"])
        self.o_q = QComboBox()
        for k, n in (("small", "Small files (6 Mbps)"), ("medium", "Medium (12 Mbps)"),
                     ("high", "High (20 Mbps)"), ("ultra", "Very high (40 Mbps)")):
            self.o_q.addItem(n, k)
        self.o_q.setCurrentIndex(max(0, self.o_q.findData(o["rec_quality"])))
        self.r_ab = self._audio_kbps(o.get("rec_audio_bitrate") or o["audio_bitrate"])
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
        self.o_name = QLineEdit(o["rec_name"])
        self.o_replay = QSpinBox()
        self.o_replay.setRange(5, 1200)
        self.o_replay.setSuffix(" s")
        self.o_replay.setValue(int(o["replay_seconds"]))
        own_key = o.get("rec_keyint", -1)
        self.r_rc = self._rate(o.get("rec_rate_control") or "VBR")
        self.r_key = self._keyint(own_key if own_key >= 0 else o["keyint"])
        self.r_preset = self._presets(o.get("rec_preset") or o["preset"])
        self.o_tracks = QSpinBox()
        self.o_tracks.setRange(1, 6)
        self.o_tracks.setValue(int(o["tracks"]))
        for label, wd in (("Encoder", self.r_enc), ("Quality", self.o_q), ("Audio bitrate", self.r_ab),
                          ("Folder", row), ("Format", self.o_fmt), ("File name", self.o_name),
                          ("Replay buffer length", self.o_replay)):
            f.addRow(label, wd)
        self.r_adv = [("Rate control", self.r_rc), ("Keyframe interval", self.r_key), ("Encoder preset", self.r_preset),
                      ("Audio tracks", self.o_tracks)]
        for label, wd in self.r_adv:
            f.addRow(label, wd)
        return w

    def _streaming(self, o: dict) -> QWidget:
        w, f = QWidget(), QFormLayout()
        w.setLayout(f)
        self.o_vb = Bitrate(int(o["stream_bitrate"]), [2500, 3500, 4500, 6000, 8000, 10000, 12000, 16000, 20000],
                            "Kbps", 500, 100000)
        self.o_ab = self._audio_kbps(o["audio_bitrate"])
        self.o_enc = self._encoders(o["encoder"])
        self.o_rc = self._rate(o["rate_control"])
        self.o_key = self._keyint(o["keyint"])
        self.o_preset = self._presets(o["preset"])
        for label, wd in (("Video bitrate", self.o_vb), ("Audio bitrate", self.o_ab), ("Encoder", self.o_enc)):
            f.addRow(label, wd)
        self.s_adv = [("Rate control", self.o_rc), ("Keyframe interval", self.o_key), ("Encoder preset", self.o_preset)]
        for label, wd in self.s_adv:
            f.addRow(label, wd)
        return w

    def _encoders(self, chosen: str) -> QComboBox:
        c = QComboBox()
        c.addItem("Automatic (hardware first)", "auto")
        for codec in ("h264", "hevc", "av1"):
            for e in OUT.available_encoders(self.core.engine, codec):
                c.addItem(OUT.ENC_LABEL.get(e, e), e)
        c.addItem("Processor (CPU)", "cpu")
        c.setCurrentIndex(max(0, c.findData(chosen)))
        return c

    def _audio_kbps(self, chosen) -> QComboBox:
        c = QComboBox()
        for b in (96, 128, 160, 192, 256, 320):
            c.addItem(f"{b} Kbps", b)
        c.setCurrentIndex(max(0, c.findData(int(chosen))))
        return c

    def _rate(self, chosen: str) -> QComboBox:
        c = QComboBox()
        c.addItems(["CBR", "VBR"])
        c.setCurrentText(chosen)
        return c

    def _keyint(self, value: int) -> QSpinBox:
        s = QSpinBox()
        s.setRange(0, 10)
        s.setSpecialValueText("Auto")
        s.setSuffix(" s")
        s.setValue(int(value))
        return s

    def _presets(self, chosen: str) -> QComboBox:
        c = QComboBox()
        for k, n in (("speed", "Performance (fastest)"), ("balanced", "Balanced"), ("quality", "Quality")):
            c.addItem(n, k)
        c.setCurrentIndex(max(0, c.findData(chosen)))
        return c

    def _mode(self) -> None:
        adv = self.o_mode.currentIndex() == 1
        for rows in (self.r_adv, self.s_adv):
            form = rows[0][1].parentWidget().layout()
            for _label, wd in rows:
                form.setRowVisible(wd, adv)
        self.o_adv_note.setVisible(not adv)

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
        f.addRow("Sample rate", self.a_rate)
        f.addRow("Channels", self.a_spk)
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
        f.addRow(QLabel("While you stream or record, video changes wait until you stop."))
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
        for value, text in (("high", "High"), ("normal", "Normal"), ("low", "Below normal (game first)")):
            self.x_prio.addItem(text, value)
        ui = self.st["ui"]
        self.x_prio.setCurrentIndex(self.x_prio.findData(ui.get("priority") or ("low" if ui.get("low_priority") else "normal")))
        f.addRow("Process priority", self.x_prio)
        note = QLabel("High can take CPU time away from your game.")
        note.setStyleSheet("color:#8a9690;")
        f.addRow(note)
        return w

    def _dir(self, edit: QLineEdit) -> None:
        d = QFileDialog.getExistingDirectory(self, "Choose a folder", edit.text())
        if d:
            edit.setText(d)

    # ---------------------------------------------------------------- apply
    def apply(self) -> None:
        st = self.st
        ui = st["ui"]
        before = (dict(st["output"]), dict(st["video"]), dict(st["audio"]))
        ui.update(confirm_exit=self.g_confirm.isChecked(), snap=self.g_snap.isChecked(), tray=self.g_tray.isChecked(),
                  autostart=self.g_start.isChecked(), priority=self.x_prio.currentData(),
                  check_updates=self.g_update.isChecked())
        st.clips["replay"] = self.g_replay.isChecked()
        svc = self.s_service.currentText()
        st["stream"].update(site=KICK if svc == KICK else "", service="Custom" if svc.startswith("Custom") or svc in (TIKTOK, KICK)
                            else OUT.YOUTUBE if svc == YOUTUBE else svc, server=self.s_server.text().strip())
        st.set_stream_key(self.s_key.text().strip())
        o = st["output"]
        o.update(mode="simple" if self.o_mode.currentIndex() == 0 else "advanced", stream_bitrate=self.o_vb.value(),
                 audio_bitrate=self.o_ab.currentData(), encoder=self.o_enc.currentData(), rec_path=self.o_path.text(),
                 rec_format=self.o_fmt.currentData(), rec_quality=self.o_q.currentData(), rec_name=self.o_name.text() or "%CCYY-%MM-%DD %hh-%mm-%ss",
                 replay_seconds=self.o_replay.value(), rate_control=self.o_rc.currentText(), keyint=self.o_key.value(),
                 preset=self.o_preset.currentData(), tracks=self.o_tracks.value(),
                 rec_encoder=self.r_enc.currentData(), rec_audio_bitrate=self.r_ab.currentData(),
                 rec_rate_control=self.r_rc.currentText(), rec_keyint=self.r_key.value(),
                 rec_preset=self.r_preset.currentData())
        a = st["audio"]
        a.update(rate=int(self.a_rate.currentText()), speakers=self.a_spk.currentText())
        for k, e in self.hk.items():
            st["hotkeys"][k] = e.value
        try:
            w, h = (int(x) for x in self.v_out.currentText().lower().split("x"))
        except ValueError:
            w, h = st["video"]["out_w"], st["video"]["out_h"]
        st["video"].update(out_w=w, out_h=h, fps=int(self.v_fps.currentText()), scale=self.v_scale.currentText())
        st.save()
        self.applied.emit(before[0] != st["output"], before[1] != st["video"], before[2] != st["audio"])

    def show_applied(self, message: str) -> None:
        """Say so right in the window: the toast behind a dialog is easy to miss."""
        self.status.setText("\u2713  " + message)
        self.status.setStyleSheet("font-weight:600;color:palette(link);")
        self.apply_btn.setText("\u2713 Applied")
        self._calm.start(4000)

    def _applied_over(self) -> None:
        self.status.clear()
        self.apply_btn.setText("Apply")

    def _ok(self) -> None:
        self.apply()
        self.accept()
