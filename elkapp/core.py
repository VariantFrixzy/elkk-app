"""Application core (no Qt): ties engine, settings, outputs, scenes and the clipper together."""
from __future__ import annotations

import logging
import json
import queue
import re
import time
from dataclasses import replace
from pathlib import Path

from . import obs as O
from . import outputs as OUT
from . import winutil
from .engine import AudioCfg, Engine, VideoCfg
from .settings import Store, safe_name

log = logging.getLogger("elkk")

SCALE = {"bicubic": O.SCALE_BICUBIC, "bilinear": O.SCALE_BILINEAR, "lanczos": O.SCALE_LANCZOS, "area": O.SCALE_AREA}
SPEAKERS = {"mono": O.SPK_MONO, "stereo": O.SPK_STEREO, "5.1": O.SPK_5_1, "7.1": O.SPK_7_1}
REC_BITRATE = {"small": 6000, "medium": 12000, "high": 20000, "ultra": 40000}
STD_DISPLAY, STD_DESKTOP, STD_MIC = "Display Capture", "Desktop Audio", "Mic/Aux"
PRESET2 = {"speed": "p3", "balanced": "p5", "quality": "p6"}


def default_videos() -> Path:
    return Path.home() / "Videos"


def fmt_name(pattern: str, t: float | None = None) -> str:
    """OBS-style filename pattern (%CCYY %MM %DD %hh %mm %ss) -> text."""
    tm = time.localtime(t or time.time())
    m = {"%CCYY": f"{tm.tm_year:04d}", "%YY": f"{tm.tm_year % 100:02d}", "%MM": f"{tm.tm_mon:02d}", "%DD": f"{tm.tm_mday:02d}",
         "%hh": f"{tm.tm_hour:02d}", "%mm": f"{tm.tm_min:02d}", "%ss": f"{tm.tm_sec:02d}"}
    for k, v in m.items():
        pattern = pattern.replace(k, v)
    return safe_name(pattern, "Recording")


class Core:
    def __init__(self, store: Store | None = None) -> None:
        self.store = store or Store()
        self.engine = Engine()
        self.events: queue.Queue = queue.Queue()
        self.notify = lambda msg, kind="ok": log.info("notify[%s] %s", kind, msg)
        self.scene_name = ""
        self.studio = False
        self.preview_scene_name = ""
        self.stream: OUT.Streamer | None = None
        self.record: OUT.Recorder | None = None
        self.replay: OUT.ReplayBuffer | None = None
        self.vcam: OUT.VirtualCam | None = None
        self.rec_started = 0.0
        self.stream_started = 0.0
        self.last_error = ""
        self.clips = None   # set by clips.Clips
        self.scene_order: list[str] = []

    # ---------------------------------------------------------------- lifecycle
    def start(self) -> None:
        v = self.store["video"]
        mons = winutil.monitors()
        bw, bh = (mons[0]["w"], mons[0]["h"]) if mons else (1920, 1080)
        self.engine.start(VideoCfg(bw, bh, int(v["out_w"]), int(v["out_h"]), int(v["fps"]), SCALE.get(v["scale"], O.SCALE_BICUBIC)),
                          AudioCfg(int(self.store["audio"]["rate"]), SPEAKERS.get(self.store["audio"]["speakers"], O.SPK_STEREO)))
        self.load_collection(self.store.cfg.get("collection", "Default"))

    def shutdown(self) -> None:
        for o in (self.stream, self.record, self.replay, self.vcam):
            if o:
                o.destroy()
        self.stream = self.record = self.replay = self.vcam = None
        self.save_collection()
        self.store.save()
        self.engine.shutdown()

    def apply_video_settings(self) -> bool:
        """Put the saved video settings on the canvas. False: an output is running, so they have to wait."""
        v = self.store["video"]
        want = replace(self.engine.video, out_w=int(v["out_w"]), out_h=int(v["out_h"]), fps=int(v["fps"]),
                       scale=SCALE.get(v["scale"], O.SCALE_BICUBIC))
        if want == self.engine.video:
            return True
        if self.streaming or self.recording or self.replay_on or self.vcam_on:
            return False
        return self.engine.apply_video(want) == 0

    # ---------------------------------------------------------------- collections
    def collection_path(self) -> Path:
        return self.store.collection_path(self.store.cfg.get("collection", "Default"))

    def save_collection(self) -> None:
        E = self.engine
        extra = {"current_scene": self.scene_name, "scene_order": "\n".join(self.ordered_scenes()), "audio_ok": "1"}
        for ch in range(1, 5):
            s = E.lib.obs_get_output_source(ch)
            if s:
                extra[f"chan{ch}"] = E.name_of(s)
                E.release(s)
        E.save_collection(self.collection_path(), extra)

    def load_collection(self, name: str) -> None:
        E, L = self.engine, self.engine.lib
        self.store.cfg["collection"] = name
        self.store.save_cfg()
        for ch in range(1, 5):
            L.obs_set_output_source(ch, None)
        path = self.collection_path()
        meta = E.load_collection(path)
        # re-attach the global audio devices (output channels 1..4)
        if path.exists():
            import json
            try:
                raw = json.loads(path.read_text("utf-8"))
            except (OSError, ValueError):
                raw = {}
            self.scene_order = [x for x in str(raw.get("scene_order", "")).split("\n") if x]
            self._load_global_audio(raw)
        if meta.get("transition"):
            E.set_transition(meta["transition"], meta.get("transition_ms", 300))
        scenes = E.scenes()
        names = [E.name_of(s) for s in scenes]
        E.release_all(scenes)
        if not names:
            self.make_default_collection()
            names = self.scene_names()
        self._fit_displays()
        want = meta.get("current") if meta.get("current") in names else names[0]
        self.set_scene(want, animate=False)

    def _load_global_audio(self, raw: dict) -> None:
        """Desktop audio and mic belong to no scene, so libobs has already dropped them: load each one again."""
        E, L = self.engine, self.engine.lib
        saved = {s.get("name"): s for s in raw.get("sources") or [] if isinstance(s, dict)}
        found = 0
        for ch in range(1, 5):
            name = raw.get(f"chan{ch}")
            if not name:
                continue
            src = E.get_source(name)
            if not src and name in saved:
                data = L.obs_data_create_from_json(json.dumps(saved[name]).encode("utf-8"))
                src = L.obs_load_source(data)
                E.release_data(data)
            if src:
                L.obs_set_output_source(ch, src)        # the channel keeps it alive
                E.release(src)
                found += 1
        # Versions up to 1.1.0 lost both devices on the first restart and then saved without them: put them back once.
        if not found and not raw.get("audio_ok") and not any(str(s.get("id", "")).startswith("wasapi_") for s in saved.values()):
            self._add_global_audio()

    def _add_global_audio(self) -> None:
        E, L = self.engine, self.engine.lib
        for ch, kind, name in ((1, "wasapi_output_capture", STD_DESKTOP), (2, "wasapi_input_capture", STD_MIC)):
            src = E.create_source(kind, name, {"device_id": "default"})
            L.obs_set_output_source(ch, src)
            E.release(src)

    def _fit_displays(self) -> None:
        """Version 1.0.0 added display captures unscaled, cutting off other sizes. Fit the ones never moved by hand."""
        E = self.engine
        scenes = E.scenes()
        for s in scenes:
            items = E.items(E.scene_of(s))
            for it in items:
                t = E.item_xform(it)
                if (E.id_of(E.item_source(it)) == "monitor_capture" and t["btype"] == O.BOUNDS_NONE
                        and (t["x"], t["y"], t["sx"], t["sy"], t["rot"]) == (0, 0, 1, 1, 0) and not any(t["crop"])):
                    E.fit_item(it)
            E.release_items(items)
        E.release_all(scenes)

    def make_default_collection(self) -> None:
        E, L = self.engine, self.engine.lib
        scene = E.create_scene("Scene")
        mons = E.property_choices("monitor_capture", "monitor_id")
        cap = E.create_source("monitor_capture", STD_DISPLAY, {"monitor_id": mons[0][1] if mons else "", "method": 2,
                                                                "capture_cursor": True})
        E.fit_item(E.add_item(scene, cap))
        E.release(cap)
        self._add_global_audio()
        L.obs_scene_release(scene)

    # ---------------------------------------------------------------- scenes
    def scene_names(self) -> list[str]:
        E = self.engine
        scenes = E.scenes()
        names = [E.name_of(s) for s in scenes]
        E.release_all(scenes)
        return names

    def ordered_scenes(self) -> list[str]:
        names = self.scene_names()
        order = [n for n in self.scene_order if n in names]
        order += sorted((n for n in names if n not in order), key=str.lower)
        self.scene_order = order
        return order

    def move_scene(self, name: str, d: int) -> None:
        order = self.ordered_scenes()
        i = order.index(name)
        j = i + d
        if 0 <= j < len(order):
            order[i], order[j] = order[j], order[i]
            self.scene_order = order

    def set_scene(self, name: str, animate: bool = True) -> None:
        E = self.engine
        s = E.get_source(name)
        if not s:
            return
        if self.studio:
            self.preview_scene_name = name
        else:
            E.switch_to(s, animate)
            self.scene_name = name
        E.release(s)

    def take_preview(self) -> None:
        """Studio mode: send the preview scene to the program output with the chosen transition."""
        E = self.engine
        s = E.get_source(self.preview_scene_name)
        if s:
            E.switch_to(s, True)
            self.scene_name = self.preview_scene_name
            E.release(s)

    def set_studio(self, on: bool) -> None:
        self.studio = on
        if on:
            self.preview_scene_name = self.scene_name
        self.store["ui"]["studio_mode"] = on

    def add_scene(self, name: str) -> str:
        sc = self.engine.create_scene(name)
        nm = self.engine.name_of(self.engine.scene_source(sc))
        self.engine.lib.obs_scene_release(sc)
        return nm

    def remove_scene(self, name: str) -> bool:
        E = self.engine
        if len(self.scene_names()) <= 1:
            return False
        s = E.get_source(name)
        if not s:
            return False
        if name == self.scene_name:
            other = next(n for n in self.scene_names() if n != name)
            self.set_scene(other, animate=False)
        E.lib.obs_source_remove(s)
        E.release(s)
        return True

    def rename_source(self, old: str, new: str) -> bool:
        E = self.engine
        s = E.get_source(old)
        if not s:
            return False
        ok = True
        chk = E.get_source(new)
        if chk and new != old:
            E.release(chk)
            ok = False
        else:
            E.lib.obs_source_set_name(s, O.b(new))
            if old == self.scene_name:
                self.scene_name = new
            self.scene_order = [new if n == old else n for n in self.scene_order]
            if old == self.preview_scene_name:
                self.preview_scene_name = new
        E.release(s)
        return ok

    def duplicate_scene(self, name: str) -> str:
        """New scene with the same items (sources are shared, like 'Duplicate (refs)')."""
        E = self.engine
        src = E.get_source(name)
        new = self.add_scene(name + " copy")
        ns = E.get_source(new)
        if src and ns:
            old_sc, new_sc = E.scene_of(src), E.scene_of(ns)
            for it in E.items(old_sc):
                item = E.add_item(new_sc, E.item_source(it))
                E.set_item_xform(item, **{k: v for k, v in E.item_xform(it).items() if k != "align"})
                E.lib.obs_sceneitem_set_visible(item, E.lib.obs_sceneitem_visible(it))
            E.release_items(E.items(old_sc))
        E.release(src)
        E.release(ns)
        return new

    # ---------------------------------------------------------------- outputs
    def _out_cfg(self, kind: str = "stream") -> dict:
        """The Output settings for the stream or for the recording (each has its own page)."""
        o = dict(self.store["output"])
        if kind == "record":
            for key in ("encoder", "audio_bitrate", "preset"):
                o[key] = o.get("rec_" + key) or o.get(key)
            o["rate_control"] = o.get("rec_rate_control") or "VBR"
            if o.get("rec_keyint", -1) >= 0:
                o["keyint"] = o["rec_keyint"]
        if o.get("mode") != "advanced":         # Simple: sensible values
            o.update(rate_control="CBR" if kind == "stream" else "VBR", keyint=2, preset="quality", tracks=1)
        return o

    def rec_dir(self) -> Path:
        p = Path(self._out_cfg().get("rec_path") or default_videos())
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _encoder_for(self, bitrate: int, kind: str = "stream", light: bool = False):
        o = self._out_cfg(kind)
        enc = OUT.pick_encoder(self.engine, o.get("codec", "h264"), o.get("encoder", "auto"))
        if not enc:
            raise RuntimeError("No video encoder is available on this PC.")
        preset = PRESET2.get(o.get("preset", "quality"), "p5")
        st = OUT.video_encoder_settings(enc, bitrate, rc=o.get("rate_control", "CBR"), keyint=int(o.get("keyint", 2)), light=light)
        if "nvenc" in enc and not light:
            st["preset2"] = preset
        elif not light:                     # the same three choices for CPU and Intel encoders
            how = o.get("preset", "quality")
            if enc == "obs_x264":
                st["preset"] = {"speed": "ultrafast", "balanced": "veryfast", "quality": "faster"}.get(how, "veryfast")
            elif "qsv" in enc:
                st["target_usage"] = {"speed": "speed", "balanced": "balanced", "quality": "quality"}.get(how, "balanced")
        return enc, st

    @property
    def streaming(self) -> bool:
        return bool(self.stream and self.stream.active)

    @property
    def recording(self) -> bool:
        return bool(self.record and self.record.active)

    @property
    def replay_on(self) -> bool:
        return bool(self.replay and self.replay.active)

    @property
    def vcam_on(self) -> bool:
        return bool(self.vcam and self.vcam.active)

    def start_stream(self) -> tuple[bool, str]:
        if self.streaming:
            return True, "Already streaming."
        o, s = self._out_cfg(), self.store["stream"]
        key = self.store.stream_key()
        if not s.get("server") and s.get("service") in ("Custom", "", None):
            return False, "Set the server and stream key in Settings > Stream."
        try:
            enc, st = self._encoder_for(int(o["stream_bitrate"]))
            if self.stream:
                self.stream.destroy()
            self.stream = OUT.Streamer(self.engine, self.events, "Elkk stream")
            self.stream.build(s.get("service", "Custom"), s.get("server", ""), key, enc, st, int(o["audio_bitrate"]))
        except Exception as e:  # noqa: BLE001
            return False, str(e)
        if not self.stream.start():
            return False, self.stream.last_error or "The stream failed to start."
        self.stream_started = time.time()
        return True, "Streaming."

    def stop_stream(self) -> None:
        if self.stream:
            self.stream.stop()

    def start_record(self, path: Path | None = None) -> tuple[bool, str]:
        if self.recording:
            return True, "Already recording."
        if winutil.free_gb(self.rec_dir()) < 1.0:
            return False, "Less than 1 GB free. Free up space before recording."
        o = self._out_cfg("record")
        fmt = o.get("rec_format", "mkv")
        path = path or self.rec_dir() / f"{fmt_name(o.get('rec_name', '%CCYY-%MM-%DD %hh-%mm-%ss'))}.{fmt}"
        try:
            enc, st = self._encoder_for(REC_BITRATE.get(o.get("rec_quality", "high"), 20000), "record")
            if self.record:
                self.record.destroy()
            self.record = OUT.Recorder(self.engine, self.events, "Elkk recording")
            self.record.build(path, enc, st, tracks=max(1, int(o.get("tracks", 1))), fmt=fmt,
                              abitrate=int(o["audio_bitrate"]))
        except Exception as e:  # noqa: BLE001
            return False, str(e)
        if not self.record.start():
            return False, self.record.last_error or "Recording failed to start."
        self.rec_started = time.time()
        self.rec_path = path
        return True, f"Recording to {path.name}"

    def stop_record(self) -> None:
        if self.record:
            self.record.stop()

    def start_vcam(self) -> tuple[bool, str]:
        try:
            if not self.vcam:
                self.vcam = OUT.VirtualCam(self.engine, self.events, "Elkk virtual camera")
                self.vcam.build()
            if not self.vcam.start():
                return False, ("The virtual camera driver isn't installed. Run 'Install virtual camera' in the Tools menu "
                               "(needs administrator rights once).")
        except Exception as e:  # noqa: BLE001
            self.vcam = None
            return False, str(e)
        return True, "Virtual camera on."

    def stop_vcam(self) -> None:
        if self.vcam:
            self.vcam.stop()

    def start_replay_basic(self) -> tuple[bool, str]:
        """Replay buffer with the normal Output settings (the clipper uses its own: see clips.py)."""
        o = self._out_cfg("record")
        if self.replay_on:
            return True, "Replay buffer is on."
        try:
            enc, st = self._encoder_for(REC_BITRATE.get(o.get("rec_quality", "high"), 20000), "record")
            if self.replay:
                self.replay.destroy()
            self.replay = OUT.ReplayBuffer(self.engine, self.events, "Elkk replay buffer")
            sec = int(o.get("replay_seconds", 30))
            self.replay.build(self.rec_dir(), sec + 2, enc, st, tracks=1, ext="mp4", max_mb=2048,
                              abitrate=int(o["audio_bitrate"]))
        except Exception as e:  # noqa: BLE001
            return False, str(e)
        return (True, "Replay buffer on.") if self.replay.start() else (False, self.replay.last_error or "Replay buffer failed.")

    def stop_replay(self) -> None:
        if self.replay:
            self.replay.stop()

    # ---------------------------------------------------------------- misc
    def stats(self) -> dict:
        E = self.engine
        d = E.stats()
        d["streaming"], d["recording"] = self.streaming, self.recording
        for key, o in (("stream", self.stream), ("record", self.record)):
            if o and o.active:
                d[key] = o.stats()
        d["free_gb"] = winutil.free_gb(self.rec_dir())
        return d

    def drain(self) -> list[tuple]:
        out = []
        try:
            while True:
                out.append(self.events.get_nowait())
        except queue.Empty:
            return out
