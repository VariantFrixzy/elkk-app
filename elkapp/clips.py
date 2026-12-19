"""The ELKK Tweaks clipper, ported onto libobs' replay buffer.

Tweaks cut 2-second MPEG-TS pieces with FFmpeg and joined them; here libobs' own replay buffer holds
the last N seconds (encoded on the GPU) and writes the clip when asked. Same settings, same
shortcuts, same pop-ups, same library/export tools.
"""
from __future__ import annotations

import io
import json
import logging
import math
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from . import obs as O
from . import outputs as OUT
from . import winutil
from .core import STD_DESKTOP, STD_DISPLAY, STD_MIC, Core
from .engine import data_dir
from .settings import CLIP_DEFAULTS, safe_name

log = logging.getLogger("elkk")

FFMPEG_ZIP = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-lgpl.zip"
SEG = 2
CONTAINERS = {"mp4": "MP4", "mkv": "MKV", "mov": "MOV"}
CODECS = {"h264": "H.264 (plays everywhere)", "hevc": "H.265 / HEVC (smaller files)", "av1": "AV1 (smallest, newer GPUs)"}
RESOLUTIONS = {"720": (1280, 720), "1080": (1920, 1080), "1440": (2560, 1440), "source": None}
QUALITY = {"low": 0.6, "medium": 1.0, "high": 2.6}     # instant replay keeps its clip in RAM: bitrate is the cost
MIN_FREE, STOP_FREE = 1.0, 0.3
POPUP_POS = ("top-left", "top-right", "bottom-left", "bottom-right")
GATE_DB = (-70.0, -10.0)
GAME_NAMES = {"fortniteclient-win64-shipping.exe": "Fortnite", "valorant-win64-shipping.exe": "Valorant",
              "cs2.exe": "CS2", "r5apex.exe": "Apex", "r5apex_dx12.exe": "Apex", "rocketleague.exe": "Rocket League",
              "marvel-win64-shipping.exe": "Marvel Rivals", "cod.exe": "Call of Duty", "overwatch.exe": "Overwatch",
              "robloxplayerbeta.exe": "Roblox", "javaw.exe": "Minecraft"}
LIB_EXT = (".mp4", ".mkv", ".mov", ".webm", ".gif", ".png", ".mp3")
NOWIN = 0x08000000


# --------------------------------------------------------------------------- pure helpers (tested)
def bitrate(res: str, fps: int, codec: str, quality: str, height: int = 1080, custom_mbps: int = 0) -> int:
    """Target video bitrate in kbit/s (custom_mbps > 0: exactly that)."""
    if custom_mbps:
        return int(max(2, min(150, int(custom_mbps))) * 1000)
    h = RESOLUTIONS[res][1] if RESOLUTIONS.get(res) else height
    base = 12000 if h <= 720 else 24000 if h <= 1080 else 40000 if h <= 1440 else 70000
    base *= 1.0 if fps <= 30 else 1.5 if fps <= 60 else 2.2
    base *= {"h264": 1.0, "hevc": 0.65, "av1": 0.55}[codec]
    return int(base * QUALITY[quality])


def unique_path(p: Path) -> Path:
    """p, or "name (2).ext", "name (3).ext"... if p is taken (two clips saved in the same second)."""
    if not p.exists():
        return p
    for i in range(2, 1000):
        q = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not q.exists():
            return q
    return p.with_name(f"{p.stem} {int(time.time() * 1000)}{p.suffix}")


def kind_of(p: Path) -> str:
    ext = p.suffix.lower()
    return "image" if ext == ".png" else "gif" if ext == ".gif" else "audio" if ext == ".mp3" else "video"


def mux_args(container: str, codec: str) -> list[str]:
    args: list[str] = []
    if container in ("mp4", "mov"):
        args += ["-movflags", "+faststart"]      # ffmpeg adds aac_adtstoasc by itself when the source needs it
        if codec == "hevc":
            args += ["-tag:v", "hvc1"]
    return args


def default_folder() -> str:
    return str(Path.home() / "Videos" / "Elkk Clips")


def clean_exe(e: str) -> str:
    e = os.path.basename(str(e or "").strip().strip('"')).strip()
    return e if re.fullmatch(r"[\w .()+\-]+\.exe", e, re.I) else ""


def scaled_size(res: str, canvas: tuple[int, int]) -> tuple[int, int] | None:
    """Encoder output size for a Clips resolution (never upscales; keeps the screen's shape)."""
    size = RESOLUTIONS.get(res)
    cw, ch = canvas
    if not size or size[1] >= min(cw, ch):
        return None
    h = size[1]
    w = int(round(h * cw / ch / 2) * 2)
    return (w, h)


# --------------------------------------------------------------------------- ffmpeg (optional, for thumbnails/export/trim)
def ffmpeg_path() -> str | None:
    p = data_dir() / "ffmpeg" / "ffmpeg.exe"
    if p.exists():
        return str(p)
    return shutil.which("ffmpeg")


class _HttpFile(io.RawIOBase):
    """Seekable file over HTTP Range requests, so zipfile can pull one member out of a big zip."""

    def __init__(self, url: str) -> None:
        r = urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30)
        self.url, self.size, self.pos = r.geturl(), int(r.headers["Content-Length"]), 0

    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos

    def seek(self, off, whence=0):
        self.pos = {0: off, 1: self.pos + off, 2: self.size + off}[whence]
        return self.pos

    def readinto(self, b):
        if self.pos >= self.size or not len(b):
            return 0
        end = min(self.size, self.pos + len(b)) - 1
        req = urllib.request.Request(self.url, headers={"Range": f"bytes={self.pos}-{end}"})
        d = urllib.request.urlopen(req, timeout=60).read()
        b[:len(d)] = d
        self.pos += len(d)
        return len(d)


def download_ffmpeg(progress=lambda pct: None) -> tuple[bool, str]:
    """Downloads only ffmpeg.exe (+ license) out of the FFmpeg release zip (LGPL build)."""
    ff_dir = data_dir() / "ffmpeg"
    try:
        ff_dir.mkdir(parents=True, exist_ok=True)
        z = zipfile.ZipFile(io.BufferedReader(_HttpFile(FFMPEG_ZIP), buffer_size=1 << 20))
        exe = next(i for i in z.infolist() if i.filename.endswith("bin/ffmpeg.exe"))
        lic = next((i for i in z.infolist() if i.filename.endswith("LICENSE.txt")), None)
        tmp = ff_dir / "ffmpeg.exe.part"
        with z.open(exe) as src, open(tmp, "wb") as dst:
            done = 0
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                dst.write(chunk)
                done += len(chunk)
                progress(round(done * 100 / exe.file_size))
        if lic:
            (ff_dir / "LICENSE.txt").write_bytes(z.read(lic))
        os.replace(tmp, ff_dir / "ffmpeg.exe")
        out = run([str(ff_dir / "ffmpeg.exe"), "-hide_banner", "-version"], 20)
        if "ffmpeg version" not in out.stdout:
            (ff_dir / "ffmpeg.exe").unlink(missing_ok=True)
            return False, "The download was damaged. Try again."
        return True, "Export tools installed."
    except Exception as e:  # noqa: BLE001
        log.exception("ffmpeg download")
        return False, f"Download failed: {e}"


def run(args: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, creationflags=NOWIN,
                          encoding="utf-8", errors="replace")


# --------------------------------------------------------------------------- the clipper
class Clips:
    def __init__(self, core: Core) -> None:
        self.core = core
        self.store = core.store
        core.clips = self
        s = self.store.clips
        for k, v in CLIP_DEFAULTS.items():
            s.setdefault(k, json.loads(json.dumps(v)))
        for k, v in CLIP_DEFAULTS["hotkeys"].items():
            s["hotkeys"].setdefault(k, v)
        self.notify = core.notify
        self.rec_started = 0.0
        self.replay_error = ""
        self.dl = {"phase": "idle", "pct": 0}
        self._save_lock = threading.Lock()
        self._streak, self._last_fail = 0, 0.0
        self._retry_at = 0.0
        self._wanted = False                  # replay should be running (set by start, cleared by stop)
        self._pending_names: list[tuple[float, str]] = []     # (requested at, game name) of saves in flight
        self._disk_stop = False
        self.owned: str | None = None         # auto-replay: the game whose start turned replay on
        self.games_open: set[str] = set()
        self._auto_next = 0.0
        self.on_clip = lambda path, kind: None  # UI hook: a clip/recording/screenshot was written
        self._rec: OUT.Recorder | None = None
        self._rec_path: Path | None = None

    # ---------------- settings
    @property
    def s(self) -> dict:
        return self.store.clips

    def folder(self) -> Path:
        p = Path(self.s.get("folder") or default_folder())
        p.mkdir(parents=True, exist_ok=True)
        (p / ".thumbs").mkdir(exist_ok=True)
        return p

    def pick_encoder(self, codec: str) -> str | None:
        return OUT.pick_encoder(self.core.engine, codec, self.s.get("encoder", "auto"))

    def effective(self) -> dict:
        s = dict(self.s)
        if s.get("auto_quality"):
            enc, cores = self.pick_encoder("h264") or "", os.cpu_count() or 4
            gpu = "nvenc" in enc or "qsv" in enc
            res, fps, q = ("1080", 60, "medium") if gpu else ("1080", 30, "medium") if cores >= 8 else ("720", 30, "low")
            s.update(res=res, fps=fps, quality=q, codec="h264", bitrate=0, perf_mode=not gpu)
        return s

    def update(self, values: dict) -> tuple[bool, str]:
        s = self.s
        restart = audio = False
        if (values or {}).get("auto_quality"):
            s["auto_quality"] = True
            e = self.effective()
            values = {**values, **{k: e[k] for k in ("res", "fps", "quality", "codec", "perf_mode")}}
        display = False
        for k, v in (values or {}).items():
            if k not in CLIP_DEFAULTS or k == "hotkeys":
                continue
            if k == "res" and v not in RESOLUTIONS: continue
            if k == "codec" and v not in CODECS: continue
            if k == "container" and v not in CONTAINERS: continue
            if k == "quality" and v not in QUALITY: continue
            if k == "fps" and int(v) not in (30, 60, 120): continue
            if k == "capture" and v not in ("auto", "wgc", "dda"): continue
            if k == "length": v = max(10, min(300, int(v)))
            if k in ("mic_volume", "game_volume"):
                try:
                    v = max(0.0, min(2.0, float(v)))
                except (TypeError, ValueError):
                    continue
            if k == "mic_gate_db":
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    continue
                if not (GATE_DB[0] <= v <= GATE_DB[1]):
                    continue
                v = round(v, 1)
            if k == "sync_ms": v = max(-1000, min(1000, int(round(float(v) / 10.0) * 10)))
            if k in ("popup", "tracks", "perf_mode", "mic_muted", "auto_replay", "mic_gate", "mic_denoise", "auto_quality",
                     "game_audio", "cursor", "replay"):
                v = bool(v)
            if k in ("auto_games", "audio_exclude"):
                seen, games = set(), []
                for e in v if isinstance(v, list) else []:
                    e = clean_exe(e)
                    if e and e.lower() not in seen and len(games) < 30:
                        seen.add(e.lower())
                        games.append(e)
                v = games
            if k == "popup_pos" and v not in POPUP_POS: continue
            if k == "bitrate": v = max(0, min(150, int(v)))
            if k == "monitor": v = max(0, min(5, int(v)))
            if k in ("monitor", "cursor", "capture"):
                display = True
            if k in ("mic_volume", "mic_gate", "mic_gate_db", "mic_denoise", "audio_exclude", "game_volume", "game_audio",
                     "mic", "mic_muted", "sync_ms", "cursor", "capture", "monitor"):
                audio = audio or s.get(k) != v
            elif k not in ("popup", "folder", "popup_pos", "auto_replay", "auto_games", "replay") and s.get(k) != v:
                restart = True
            s[k] = v
        self.store.save()
        if audio or restart:
            self.apply_sources()
        if display:
            self.apply_display(screen="monitor" in (values or {}))
        if restart and self.replay_on:
            self.stop_replay()
            self.start_replay()
        return True, ""

    # ---------------- libobs sources the Clips tab controls
    def mics(self) -> list[str]:
        names = [n for n, _ in self.core.engine.property_choices("wasapi_input_capture", "device_id")]
        return ["Default microphone"] + [n for n in names if n and n.lower() != "default"]

    def screens(self) -> list[dict]:
        return [{"id": i, "name": f"Screen {i + 1}{' (main)' if m['primary'] else ''}, {m['w']}×{m['h']}"}
                for i, m in enumerate(winutil.monitors())]

    def monitor_ids(self) -> list[str]:
        """libobs monitor ids in the same order as screens(), matched by desktop position."""
        choices = self.core.engine.property_choices("monitor_capture", "monitor_id")
        out = []
        for i, m in enumerate(winutil.monitors()):
            tag = f"@ {m['x']},{m['y']}"
            hit = [v for n, v in choices if n.endswith(tag) or tag + " " in n]
            out.append(hit[0] if hit else choices[min(i, len(choices) - 1)][1] if choices else "")
        return out

    def current_monitor(self) -> int:
        """Screen the Display Capture source is on (it can be changed in its Properties too)."""
        E = self.core.engine
        d = self._src(STD_DISPLAY)
        if d:
            mid = E.settings_of(d).get("monitor_id")
            E.release(d)
            ids = self.monitor_ids()
            if mid in ids:
                return ids.index(mid)
        return int(self.s.get("monitor", 0))

    def apply_display(self, screen: bool = False) -> None:
        """Write the Screen / cursor / capture-method settings to Display Capture. Only on a change in the Clips
        settings: doing it on every replay or recording start would undo the choice made in the source's Properties."""
        E, eff = self.core.engine, self.effective()
        d = self._src(STD_DISPLAY)
        if not d:
            return
        ds = {"capture_cursor": bool(eff.get("cursor", True)),
              "method": {"auto": 2, "wgc": 2, "dda": 1}.get(eff.get("capture", "auto"), 2)}
        ids = self.monitor_ids() if screen else []
        if ids:
            ds["monitor_id"] = ids[max(0, min(int(self.s.get("monitor", 0)), len(ids) - 1))]
        E.update_source(d, ds)
        E.release(d)

    def _src(self, name: str):
        return self.core.engine.get_source(name)

    def apply_sources(self) -> None:
        """Push the Clips settings onto the standard Display / Desktop Audio / Mic sources."""
        E, L, s = self.core.engine, self.core.engine.lib, self.s
        eff = self.effective()
        g = self._src(STD_DESKTOP)
        if g:
            L.obs_source_set_muted(g, not eff.get("game_audio"))
            L.obs_source_set_volume(g, float(eff.get("game_volume", 1.0)) ** 2)   # slider 0..2 is a linear gain
            L.obs_source_set_sync_offset(g, int(eff.get("sync_ms", 0)) * 1_000_000)
            L.obs_source_set_audio_mixers(g, 0b011 if eff.get("tracks") else 0b001)
            E.release(g)
        m = self._src(STD_MIC)
        if m:
            mic = eff.get("mic") or ""
            if mic and mic != "Default microphone":
                for nm, dev in E.property_choices("wasapi_input_capture", "device_id"):
                    if nm == mic:
                        E.update_source(m, {"device_id": dev})
                        break
            elif mic:
                E.update_source(m, {"device_id": "default"})
            L.obs_source_set_muted(m, (not mic) or bool(eff.get("mic_muted")))
            L.obs_source_set_volume(m, float(eff.get("mic_volume", 1.0)) ** 2)
            L.obs_source_set_sync_offset(m, int(eff.get("sync_ms", 0)) * 1_000_000)
            L.obs_source_set_audio_mixers(m, 0b101 if eff.get("tracks") else 0b001)
            self._mic_filters(m, eff)
            E.release(m)

    def _mic_filters(self, mic, eff) -> None:
        E, L = self.core.engine, self.core.engine.lib
        for name, type_id, want, settings in (
                ("Elkk noise suppression", "noise_suppress_filter_v2", bool(eff.get("mic_denoise")), {"method": "rnnoise"}),
                ("Elkk noise gate", "noise_gate_filter", bool(eff.get("mic_gate")),
                 {"open_threshold": float(eff.get("mic_gate_db", -45.0)), "close_threshold": float(eff.get("mic_gate_db", -45.0)) - 4,
                  "attack_time": 5, "hold_time": 20, "release_time": 150})):
            f = L.obs_source_get_filter_by_name(mic, O.b(name))
            if want and not f:
                nf = E.add_filter(mic, type_id, name, settings)
                E.release(nf)
            elif want and f:
                E.update_source(f, settings)
            elif f and not want:
                L.obs_source_filter_remove(mic, f)
            if f:
                E.release(f)

    # ---------------- instant replay
    @property
    def replay_on(self) -> bool:
        return self.core.replay_on

    @property
    def recording(self) -> bool:
        return bool(self._rec and self._rec.active)

    def _video_settings(self, kind_rec: bool = False) -> tuple[str, dict, tuple | None, int]:
        """encoder id, its settings, scaled size, tracks."""
        E, s = self.core.engine, self.effective()
        enc = self.pick_encoder(s["codec"])
        if not enc:
            raise RuntimeError("No video encoder works on this PC. Update your graphics driver.")
        codec = "h264" if "h264" in enc or enc in ("obs_x264", "obs_qsv11_v2") else "hevc" if "hevc" in enc else "av1"
        v = E.video
        size = scaled_size(s["res"], (v.base_w, v.base_h))
        kbps = bitrate(s["res"], int(s["fps"]), codec, s["quality"], v.base_h, int(s.get("bitrate") or 0))
        rc = "CBR" if s["quality"] == "high" else "VBR"
        st = OUT.video_encoder_settings(enc, min(kbps, 150000), rc=rc, keyint=SEG, light=bool(s.get("perf_mode")))
        self._codec = codec
        return enc, st, size, 3 if s.get("tracks") else 1

    def _fps_ok(self) -> bool:
        """libobs has one canvas frame rate: switch it to the Clips FPS (only while no other output is running)."""
        E, s = self.core.engine, self.effective()
        want = int(s["fps"])
        if E.video.fps == want:
            return True
        if self.core.streaming or self.core.recording:
            self.notify(f"The canvas runs at {E.video.fps} FPS while you stream or record, so clips use that too.", "ok")
            return True
        from dataclasses import replace
        rc = E.apply_video(replace(E.video, fps=want))
        self.store["video"]["fps"] = want
        return rc == 0

    def start_replay(self) -> tuple[bool, str]:
        self._wanted = True
        return self._start_replay()

    def _start_replay(self) -> tuple[bool, str]:
        c, s = self.core, self.effective()
        if c.replay_on:
            return True, "Instant replay is already on."
        if winutil.free_gb(self.folder()) < STOP_FREE:
            self.replay_error = "Your clips drive is almost full. Free up space first."
            return False, self.replay_error
        try:
            self.apply_sources()
            self._fps_ok()
            enc, st, size, tracks = self._video_settings()
            if c.replay:
                c.replay.destroy()
            c.replay = OUT.ReplayBuffer(c.engine, c.events, "Elkk clips")
            mb = int(st["bitrate"] * 1.4 * (int(s["length"]) + 6) / 8 / 1000) + 96
            c.replay.build(self.folder(), int(s["length"]) + SEG, enc, st, tracks=tracks,
                           ext=s["container"] if s["container"] in ("mp4", "mkv", "mov") else "mp4", scaled=size, max_mb=max(256, mb))
            if not c.replay.start():
                self.replay_error = c.replay.last_error or "Instant replay failed to start."
                return False, self.replay_error
        except Exception as e:  # noqa: BLE001
            self.replay_error = str(e)
            log.warning("instant replay did not start: %s", e)
            return False, self.replay_error
        winutil.set_priority(bool(s.get("perf_mode")))
        self.replay_error = ""
        return True, (f"Instant replay on. Press {winutil.pretty(self.s['hotkeys']['save'])} to save the last "
                      f"{s['length']} seconds.")

    def stop_replay(self) -> tuple[bool, str]:
        self._wanted = False
        if self.core.replay:
            self.core.replay.stop()
            self.core.replay.destroy()
            self.core.replay = None
        winutil.set_priority(False)
        self.replay_error = ""
        return True, "Instant replay off."

    def toggle_replay(self) -> tuple[bool, str]:
        self.owned = None         # the user took over: auto replay never touches it again
        return self.stop_replay() if self.replay_on else self.start_replay()

    def game_name(self) -> str:
        exe = winutil.foreground_exe()
        if not exe or exe in ("elkk.exe", "python.exe", "pythonw.exe", "explorer.exe", "elkk-app.exe"):
            return "Desktop"
        return GAME_NAMES.get(exe, exe.rsplit(".", 1)[0].replace("-win64-shipping", "").title())

    def _stamp_name(self, game: str) -> str:
        return safe_name(f"{game} {time.strftime('%Y-%m-%d %H-%M-%S')}")

    def save_replay(self) -> tuple[bool, str]:
        c = self.core
        if not c.replay_on:
            return False, f"Instant replay is off. Turn it on, or press {winutil.pretty(self.s['hotkeys']['replay'])}."
        if winutil.free_gb(self.folder()) < STOP_FREE:
            return False, "Your clips drive is almost full. Free up space and try again."
        with self._save_lock:
            self._pending_names.append((time.time(), self.game_name()))
            if not c.replay.save():
                self._pending_names.pop()
                return False, "Couldn't save the clip."
        return True, "Saving the clip..."

    def _finish_clip(self) -> None:
        """A 'saved' signal arrived: give the newest Replay file its Tweaks-style name."""
        ext = self.effective()["container"]
        folder = self.folder()
        req = self._pending_names.pop(0) if self._pending_names else (time.time(), self.game_name())

        def work():
            for _ in range(40):
                files = [f for f in folder.glob("Replay *") if f.suffix.lower() in (".mp4", ".mkv", ".mov")]
                if files:
                    src = max(files, key=lambda f: f.stat().st_mtime)
                    dst = unique_path(folder / f"{self._stamp_name(req[1])}{src.suffix}")
                    try:
                        src.rename(dst)
                    except OSError:
                        time.sleep(0.25)
                        continue
                    self._thumb(dst)
                    self.core.events.put(("clip", "ready", str(dst)))
                    return
                time.sleep(0.25)
            self.core.events.put(("clip", "failed", ""))
        threading.Thread(target=work, daemon=True, name="elkk-clipname").start()

    # ---------------- manual recording (shares nothing with the stream: its own output)
    def toggle_record(self) -> tuple[bool, str]:
        return self.stop_record() if self.recording else self.start_record()

    def start_record(self) -> tuple[bool, str]:
        if self.core.recording:
            return False, "A recording from the main window is running. Stop it first."
        if winutil.free_gb(self.folder()) < MIN_FREE:
            return False, f"Less than {MIN_FREE:g} GB free. Free up space before recording."
        s = self.effective()
        try:
            self.apply_sources()
            self._fps_ok()
            enc, st, size, tracks = self._video_settings()
            st = dict(st)
            st["keyint_sec"] = 2
            self._rec_path = unique_path(self.folder() / f"{self._stamp_name(self.game_name())}.{s['container']}")
            if self._rec:
                self._rec.destroy()
            self._rec = OUT.Recorder(self.core.engine, self.core.events, "Elkk clip recording")
            self._rec.kind = "clip-record"
            self._rec.build(self._rec_path, enc, st, tracks=tracks, fmt=s["container"], scaled=size)
            if not self._rec.start():
                return False, self._rec.last_error or "Recording failed to start."
        except Exception as e:  # noqa: BLE001
            return False, str(e)
        self.rec_started = time.time()
        return True, f"Recording. Press {winutil.pretty(self.s['hotkeys']['record'])} again to stop."

    def stop_record(self) -> tuple[bool, str]:
        if not self._rec:
            return False, "Not recording."
        self._rec.stop()
        p = self._rec_path
        t0 = time.time()
        while self._rec.active and time.time() - t0 < 8:
            time.sleep(0.05)
        self._rec.destroy()
        self._rec = None
        if p and p.exists():
            self._thumb(p)
            return True, f"Recording saved: {p.name}"
        return False, "The recording couldn't be saved."

    # ---------------- screenshots
    def screenshot(self) -> tuple[bool, str]:
        from PySide6.QtGui import QGuiApplication
        out = unique_path(self.folder() / f"{self._stamp_name(self.game_name())}.png")
        screens = QGuiApplication.screens()
        idx = self.current_monitor()
        mons = winutil.monitors()
        scr = screens[0]
        if 0 <= idx < len(mons):
            m = mons[idx]
            scr = next((x for x in screens if x.geometry().x() == m["x"] and x.geometry().y() == m["y"]), screens[0])
        pm = scr.grabWindow(0)
        if pm.isNull() or not pm.save(str(out), "PNG"):
            return False, "Screenshot failed."
        self._thumb(out)
        return True, f"Screenshot saved: {out.name}"

    # ---------------- library
    def _thumb(self, path: Path) -> None:
        thumb = path.parent / ".thumbs" / (path.name + ".jpg")
        if path.suffix.lower() == ".png":
            try:
                from PySide6.QtGui import QImage
                img = QImage(str(path))
                if not img.isNull():
                    img.scaledToWidth(360).save(str(thumb), "JPG", 80)
                return
            except Exception:  # noqa: BLE001
                return
        ff = ffmpeg_path()
        if not ff:
            return
        seek = [] if path.suffix.lower() == ".gif" else ["-ss", "1"]
        try:
            run([ff, "-hide_banner", "-loglevel", "error", "-y", *seek, "-i", str(path), "-frames:v", "1",
                 "-vf", "scale=360:-2", "-q:v", "5", str(thumb)], 30)
        except Exception:  # noqa: BLE001
            pass

    def library(self, limit: int = 60, query: str = "") -> list[dict]:
        folder = self.folder()
        words = query.lower().split()
        items = []
        for p in folder.iterdir():
            if p.suffix.lower() not in LIB_EXT or p.name.startswith("Replay "):
                continue
            if not all(w in p.name.lower() for w in words):
                continue
            st = p.stat()
            t = folder / ".thumbs" / (p.name + ".jpg")
            items.append({"name": p.name, "path": str(p), "size": st.st_size, "mtime": st.st_mtime, "kind": kind_of(p),
                          "thumb": str(t) if t.exists() else ""})
        items.sort(key=lambda x: x["mtime"], reverse=True)
        return items[:limit]

    def old_clips(self, days: int) -> list[dict]:
        """Library files (never the replay buffer) last changed more than `days` days ago."""
        cut = time.time() - max(1, int(days)) * 86400
        return [i for i in self.library(limit=10**6) if i["mtime"] < cut]

    def delete_old(self, days: int) -> tuple[int, int]:
        n = freed = 0
        for i in self.old_clips(days):
            try:
                self.delete(i["name"])
                n += 1
                freed += i["size"]
            except OSError:
                continue
        return n, freed

    def path_of(self, name: str) -> Path:
        p = (self.folder() / Path(name).name).resolve()
        if p.parent != self.folder().resolve() or not p.exists():
            raise FileNotFoundError("That clip doesn't exist anymore.")
        return p

    def rename(self, name: str, new: str) -> tuple[bool, str]:
        p = self.path_of(name)
        dst = p.with_name(safe_name(new) + p.suffix)
        if dst.exists() and not dst.samefile(p):
            return False, "A clip with that name already exists."
        p.rename(dst)
        t = p.parent / ".thumbs" / (p.name + ".jpg")
        if t.exists():
            t.replace(p.parent / ".thumbs" / (dst.name + ".jpg"))
        (p.parent / ".thumbs" / (p.name + ".wave.png")).unlink(missing_ok=True)
        return True, "Renamed."

    def delete(self, name: str) -> tuple[bool, str]:
        p = self.path_of(name)
        p.unlink()
        (p.parent / ".thumbs" / (p.name + ".jpg")).unlink(missing_ok=True)
        (p.parent / ".thumbs" / (p.name + ".wave.png")).unlink(missing_ok=True)
        return True, "Deleted."

    # ---------------- exports (need ffmpeg.exe: downloaded once, like in Tweaks)
    def export_formats(self) -> dict:
        ff = ffmpeg_path()
        if not ff:
            return {"webm": True, "mp3": True}
        try:
            out = run([ff, "-hide_banner", "-encoders"], 15).stdout or ""
        except Exception:  # noqa: BLE001
            out = "libvpx-vp9 libmp3lame"
        return {"webm": "libvpx-vp9" in out, "mp3": "libmp3lame" in out}

    def _h264_encoder_args(self) -> list[str]:
        ff = ffmpeg_path()
        for enc, args in (("h264_nvenc", ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "21", "-b:v", "0"]),
                          ("h264_amf", ["-c:v", "h264_amf", "-quality", "speed"]),
                          ("h264_qsv", ["-c:v", "h264_qsv"])):
            try:
                r = run([ff, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=1280x720:r=30",
                         "-frames:v", "3", "-pix_fmt", "nv12", *args, "-f", "null", "-"], 30)
                if r.returncode == 0:
                    return args
            except Exception:  # noqa: BLE001
                pass
        return ["-c:v", "libopenh264", "-b:v", "12M"]

    def export(self, name: str, fmt: str, start: float | None = None, end: float | None = None) -> tuple[bool, str]:
        """fmt: mp4 | mkv | mov (trim/convert, no quality loss), tiktok (9:16 vertical), webm (VP9 + Opus),
        gif (first 15 s max), mp3 (audio only)."""
        src = self.path_of(name)
        ff = ffmpeg_path()
        if not ff:
            return False, "Install the export tools first (Clips > Install export tools)."
        if fmt in ("webm", "mp3") and not self.export_formats().get(fmt):
            return False, f"This export engine cannot make {fmt.upper()}. Use MP4 instead."
        cut: list[str] = []
        if start:
            cut += ["-ss", f"{float(start):.2f}"]
        if end:
            cut += ["-to", f"{float(end):.2f}"]
        stem = src.stem + (" (trimmed)" if (start or end) else "")
        probe = run([ff, "-hide_banner", "-i", str(src)], 20).stderr or ""
        m = re.search(r"Video: (\w+)", probe)
        codec = m.group(1) if m else "h264"
        if fmt in CONTAINERS:
            out = src.with_name(f"{stem}.{fmt}")
            if out == src:
                out = src.with_name(f"{stem} (copy).{fmt}")
            args = [*cut, "-i", str(src), "-map", "0", "-c", "copy", *mux_args(fmt, codec)]
        elif fmt == "tiktok":
            out = src.with_name(f"{stem} (TikTok).mp4")
            args = [*cut, "-i", str(src), "-vf", "crop=ih*9/16:ih,scale=1080:1920:flags=bicubic,format=yuv420p",
                    *self._h264_encoder_args(), "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
        elif fmt == "webm":
            out = src.with_name(f"{stem}.webm")
            args = [*cut, "-i", str(src), "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "6M",
                    "-row-mt", "1", "-c:a", "libopus", "-b:a", "160k"]
        elif fmt == "gif":
            out = src.with_name(f"{stem}.gif")
            args = [*cut, "-t", "15", "-i", str(src), "-filter_complex",
                    "fps=15,scale=540:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=192[p];[b][p]paletteuse=dither=bayer"]
        elif fmt == "mp3":
            out = src.with_name(f"{stem}.mp3")
            args = [*cut, "-i", str(src), "-vn", "-c:a", "libmp3lame", "-q:a", "2"]
        else:
            return False, "Unknown format."
        r = run([ff, "-hide_banner", "-loglevel", "error", "-y", *args, str(out)], 1800)
        if r.returncode != 0 or not out.exists():
            return False, "Export failed: " + r.stderr.strip()[-200:]
        self._thumb(out)
        return True, f"Saved {out.name}"

    def waveform(self, name: str) -> str:
        """Path of a waveform picture of the clip's sound (made once), '' when export tools are missing."""
        p = self.path_of(name)
        out = p.parent / ".thumbs" / (p.name + ".wave.png")
        ff = ffmpeg_path()
        if out.exists():
            return str(out)
        if not ff:
            return ""
        run([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(p), "-filter_complex",
             "aformat=channel_layouts=mono,showwavespic=s=1200x120:colors=#9fd18b", "-frames:v", "1", str(out)], 60)
        return str(out) if out.exists() else ""

    def install_tools(self, done=lambda ok, msg: None) -> None:
        def go():
            self.dl = {"phase": "downloading", "pct": 0}
            ok, msg = download_ffmpeg(lambda pct: self.dl.update(pct=pct))
            self.dl = {"phase": "done" if ok else "error", "pct": 100 if ok else 0, "msg": msg}
            self.notify(msg, "ok" if ok else "error")
            done(ok, msg)
        if self.dl.get("phase") != "downloading":
            threading.Thread(target=go, daemon=True, name="elkk-ffmpeg").start()

    # ---------------- mic mute
    def toggle_mute(self) -> tuple[bool, str]:
        m = not self.s.get("mic_muted")
        self.s["mic_muted"] = m
        self.store.save()
        self.apply_sources()
        return True, "Microphone muted." if m else "Microphone on."

    # ---------------- periodic work (call every ~100 ms from the UI thread, cheap)
    def handle(self, ev: tuple) -> None:
        kind, what, data = ev
        if kind == "replay" and what == "saved":
            self._finish_clip()
        elif kind == "replay" and what == "stopped" and self._wanted:
            self._recover(int(data))
        elif kind == "clip-record" and what == "stopped" and self._rec and not self._rec.active and self._rec_path:
            pass
        elif kind == "clip" and what == "ready":
            self.on_clip(Path(data), kind_of(Path(data)))

    def _recover(self, code: int) -> None:
        """The replay buffer stopped by itself (display mode change, encoder reset...): bring it back."""
        now = time.time()
        self._streak = self._streak + 1 if now - self._last_fail < 90 else 1
        self._last_fail = now
        if self._streak > 25:
            self._wanted = False
            self.replay_error = "It kept stopping. Choose Processor (CPU) under Advanced, then switch it on again."
            self.notify("Instant replay keeps stopping, so it is off. See the Clips tab.", "error")
            return
        wait = 1.0 if self._streak <= 3 else min(30.0, 5.0 * (self._streak - 3))
        self._retry_at = now + wait
        if code not in (0,) and self._streak <= 1:
            log.info("replay buffer stopped (code %s), restarting", code)

    def tick(self) -> None:
        now = time.time()
        if self._wanted and not self.replay_on and self._retry_at and now >= self._retry_at:
            self._retry_at = 0.0
            if self.core.replay:
                self.core.replay.destroy()
                self.core.replay = None
            ok, msg = self._start_replay()
            log.info("replay restarted: %s", msg)
        if self.recording and winutil.free_gb(self.folder()) < STOP_FREE and not self._disk_stop:
            self._disk_stop = True
            self.notify(self.stop_record()[1] + " (drive almost full)", "error")
        elif not self.recording:
            self._disk_stop = False
        if now >= self._auto_next:
            self._auto_next = now + 2.0
            self._auto_tick()

    def _auto_tick(self) -> None:
        s = self.s
        watch = {str(e).lower() for e in s.get("auto_games") or []} if s.get("auto_replay") else set()
        if not watch and not self.owned:
            return
        now = {n for n in winutil.running_exes() if n in watch} if watch else set()
        before, self.games_open = self.games_open, now
        if self.owned:
            if self.owned not in now:
                if now:
                    self.owned = sorted(now)[0]
                else:
                    game, self.owned = self.owned, None
                    if self.replay_on:
                        self.stop_replay()
                        self.notify(f"{game} closed: instant replay is off.", "ok")
        else:
            started = sorted(now - before)
            if started and not self.replay_on:
                ok, msg = self.start_replay()
                if ok:
                    self.owned = started[0]
                self.notify(msg if not ok else f"{started[0]} started: instant replay is on.", "ok" if ok else "error")

    def status(self) -> dict:
        return {"replay": self.replay_on or (self._wanted and bool(self._retry_at)), "restarting": bool(self._retry_at),
                "replay_error": self.replay_error, "recording": self.recording,
                "rec_seconds": int(time.time() - self.rec_started) if self.recording else 0, "download": self.dl,
                "installed": bool(ffmpeg_path())}

    def shutdown(self) -> None:
        self._wanted = False
        if self._rec:
            self.stop_record()
        if self.core.replay:
            self.core.replay.destroy()
            self.core.replay = None


def describe(action: str, ok: bool, msg: str, clips: "Clips") -> tuple[str, str, str, bool] | None:
    """(icon, title, line under it, error) for a clip action's result; None = nothing to show."""
    name = msg.split(": ", 1)[1] if ": " in msg else ""
    if not ok:
        title = {"save": "Couldn't save the clip", "record": "Recording problem", "screenshot": "Couldn't take the screenshot",
                 "replay": "Instant replay problem"}.get(action, "Clips problem")
        return "error", title, msg, True
    if action == "save":
        length = clips.effective().get("length", 30)
        span = f"{length} seconds" if length < 60 else f"{length // 60} minute{'s' if length >= 120 else ''}"
        return "clip", "Clip saved", f"Last {span} · {name}" if name else f"Last {span}", False
    if action == "record":
        if clips.recording:
            return "record", "Recording started", "Press the shortcut again to stop", False
        return "stop", "Recording saved", name, False
    if action == "screenshot":
        return "shot", "Screenshot saved", name, False
    if action == "mic_mute":
        muted = bool(clips.s.get("mic_muted"))
        return ("off" if muted else "replay"), ("Microphone muted" if muted else "Microphone on"), "", False
    if action == "replay":
        if clips.replay_on:
            return "replay", "Instant replay on", f"Saving the last {clips.effective().get('length', 30)} seconds", False
        return "off", "Instant replay off", "", False
    return None
