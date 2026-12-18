"""Auto settings window: checks this PC and the connection, shows what it found, and applies the best settings to the current profile."""
from __future__ import annotations

import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QHBoxLayout, QVBoxLayout

from .. import autoset
from .looks import look
from .widgets import button, label, row


class AutoDialog(QDialog):
    done = Signal(object)

    def __init__(self, win) -> None:
        super().__init__(win)
        self.win, self.core = win, win.core
        self.setWindowTitle("Auto settings")
        self.setMinimumWidth(look.s(620))
        self.result: dict | None = None
        v = QVBoxLayout(self)
        v.addWidget(label("Best settings for this PC", "h1"))
        v.addWidget(label("I check your computer and your internet connection, then pick the video settings and the stream server that fit. "
                          "The speed test sends and receives some test data with speed.cloudflare.com, and the Twitch server list comes from ingest.twitch.tv. "
                          "Nothing else leaves your PC.", "muted", wrap=True))
        self.goal = QComboBox()
        for k, n in (("balanced", "Balanced"), ("quality", "Best picture"), ("smooth", "Smoothest (lower picture, fewer drops)")):
            self.goal.addItem(n, k)
        v.addWidget(row("Goal", "", self.goal))
        self.status = label("Press Check to start. It takes about 15 seconds.", "muted", wrap=True)
        v.addWidget(self.status)
        self.report = label("", "", wrap=True)
        self.report.setTextFormat(Qt.RichText)
        v.addWidget(self.report)
        self.server_box = QCheckBox("Also pick the fastest Twitch server")
        self.server_box.setChecked(True)
        self.server_box.hide()
        v.addWidget(self.server_box)
        foot = QHBoxLayout()
        foot.addStretch()
        self.go = button("Check my PC", kind="primary", on=self.start)
        self.apply_btn = button("Apply to this profile", kind="primary", on=self.apply)
        self.apply_btn.hide()
        foot.addWidget(button("Close", kind="ghost", on=self.reject))
        foot.addWidget(self.go)
        foot.addWidget(self.apply_btn)
        v.addLayout(foot)
        self.done.connect(self._show)
        self.goal.currentIndexChanged.connect(self._regoal)

    def _service(self) -> str:
        return str(self.core.store["stream"].get("service") or "Custom")

    def start(self) -> None:
        self.go.setEnabled(False)
        self.apply_btn.hide()
        self.status.setText("Checking your PC and your connection…")
        self.report.setText("")
        service = self._service()

        def work() -> None:
            out: dict = {"error": ""}
            try:
                out["hw"] = autoset.probe_hardware()
                out["conn"] = autoset.connection_kind()
                out["net"] = autoset.speed_test()
                out["server"] = autoset.best_twitch_ingest() if "twitch" in service.lower() else None
            except Exception as e:  # noqa: BLE001
                out["error"] = str(e) or e.__class__.__name__
            self.done.emit(out)
        threading.Thread(target=work, daemon=True, name="elkk-autoset").start()

    def _net(self) -> dict:
        r = self.result or {}
        return {**(r.get("net") or {}), "kind": (r.get("conn") or {}).get("kind", "unknown"), "wifi": (r.get("conn") or {}).get("wifi") or {}}

    def _regoal(self) -> None:
        if self.result and not self.result.get("error"):
            self._show(self.result)

    def _show(self, out: dict) -> None:
        self.go.setEnabled(True)
        self.go.setText("Check again")
        self.result = out
        if out.get("error"):
            self.status.setText("The check stopped: " + out["error"])
            return
        hw, conn, net = out["hw"], out["conn"], out["net"]
        self.rec = autoset.recommend(hw, self._net(), self._service(), self.goal.currentData())
        r, kinds = self.rec, {"wifi": "Wi-Fi", "ethernet": "Network cable", "unknown": "Unknown"}
        fmt = lambda x, u: f"{x:g} {u}" if x is not None else "not measured"  # noqa: E731
        rows = [("Processor", f"{hw['cpu']} ({hw['threads']} threads)"), ("Memory", f"{hw['ram_gb']:g} GB"), ("Graphics", ", ".join(hw["gpus"]) or "none found"),
                ("Connection", kinds.get(conn["kind"], "Unknown") + (f", link {conn['link']}" if conn.get("link") else "")),
                ("Upload", fmt(net.get("up"), "Mbit/s")), ("Download", fmt(net.get("down"), "Mbit/s")), ("Latency", fmt(net.get("ping"), "ms"))]
        if out.get("server"):
            s = out["server"]
            rows.append(("Fastest Twitch server", f"{s['name']} ({s['ms']} ms)"))
        v, o, c = r["video"], r["output"], r["clips"]
        rows += [("Stream picture", f"{v['out_w']}x{v['out_h']} at {v['fps']} fps"), ("Stream bitrate", f"{o['stream_bitrate']} kbit/s, audio {o['audio_bitrate']} kbit/s"),
                 ("Clips", f"{c['res']}p at {c['fps']} fps, {c['quality']} quality")]
        html = "<table cellspacing=4>" + "".join(f"<tr><td><b>{a}</b>&nbsp;&nbsp;</td><td>{b}</td></tr>" for a, b in rows) + "</table><br>" + "<br>".join(r["notes"])
        self.report.setText(html)
        self.status.setText("Here is what I found and what I recommend:")
        self.server_box.setVisible(bool(out.get("server")))
        self.apply_btn.setText(f"Apply to profile '{self.core.store.cfg['profile']}'")
        self.apply_btn.show()
        self.adjustSize()

    def apply(self) -> None:
        if not self.result or self.result.get("error"):
            return
        if self.win._busy():
            return
        st = self.core.store
        server = self.result.get("server") if self.server_box.isChecked() else None
        changed = autoset.apply(st.profile, self.rec, server)
        st.save()
        self.win._settings_applied(True, True, True)
        self.win.notify("Auto settings applied." if changed else "Your settings already match.")
        self.accept()
