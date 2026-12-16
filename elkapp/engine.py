"""High-level wrapper over libobs: lifecycle, scenes, sources, items, transitions, properties.

Everything here must be called from one thread (the Qt main thread). libobs callbacks that arrive
on other threads (volume meters, output signals) only push into thread-safe containers.
"""
from __future__ import annotations

import ctypes as C
import json
import logging
import os
import shutil
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from . import obs as O
from . import winutil

log = logging.getLogger("elkk")

PLUGINS = ["win-capture", "win-wasapi", "win-dshow", "obs-ffmpeg", "obs-nvenc", "obs-x264", "obs-outputs",
           "rtmp-services", "obs-filters", "obs-transitions", "text-freetype2", "image-source", "obs-text",
           "obs-qsv11", "obs-webrtc"]


def runtime_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "runtime"
    return Path(__file__).resolve().parent.parent / "runtime"


def data_dir() -> Path:
    p = Path(os.environ.get("APPDATA", str(Path.home()))) / "Elkk App"
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class VideoCfg:
    base_w: int = 1920
    base_h: int = 1080
    out_w: int = 1920
    out_h: int = 1080
    fps: int = 60
    scale: int = O.SCALE_BICUBIC
    colorspace: int = O.CS_709
    range: int = O.RANGE_PARTIAL


@dataclass
class AudioCfg:
    rate: int = 48000
    speakers: int = O.SPK_STEREO


_ENUM_CB = C.CFUNCTYPE(C.c_bool, O.P, O.P)                   # obs_enum_sources / obs_enum_scenes
_ITEM_CB = C.CFUNCTYPE(C.c_bool, O.P, O.P, O.P)              # scene enum items (scene, item, param)
_FILTER_CB = C.CFUNCTYPE(None, O.P, O.P, O.P)                # obs_source_enum_filters (parent, filter, param)
_LOAD_CB = C.CFUNCTYPE(None, O.P, O.P)
_VOL_CB = C.CFUNCTYPE(None, O.P, C.POINTER(C.c_float), C.POINTER(C.c_float), C.POINTER(C.c_float))
DRAW_CB = C.CFUNCTYPE(None, O.P, C.c_uint32, C.c_uint32)
SIG_CB = C.CFUNCTYPE(None, O.P, O.P)                         # signal callback (param, calldata)


class Engine:
    """One per process."""

    def __init__(self, runtime: Path | None = None) -> None:
        self.rt = runtime or runtime_dir()
        self.lib = O.Lib(str(self.rt / "bin"))
        self.started = False
        self.video = VideoCfg()
        self.audio = AudioCfg()
        self.modules: dict[str, bool] = {}
        self._keep: list = []          # ctypes callbacks that must outlive their registration
        self.transition = None         # private transition source ptr (main output)
        self.transition_id = "fade_transition"
        self.transition_ms = 300
        self.fast_exit = False         # set by the app: skip source teardown at exit (see shutdown)

    # -------------------------------------------------------------------- lifecycle
    def start(self, video: VideoCfg | None = None, audio: AudioCfg | None = None) -> None:
        L = self.lib
        if video:
            self.video = video
        if audio:
            self.audio = audio
        os.chdir(self.rt / "bin")      # some plugins resolve helper files relative to the working dir
        # per-monitor DPI awareness: Desktop Duplication (DXGI) capture refuses to start without it
        C.windll.user32.SetProcessDpiAwarenessContext(C.c_void_p(-4))
        if not L.obs_startup(b"en-US", None, None):
            raise RuntimeError("libobs failed to start")
        self.started = True
        L.obs_add_data_path(O.b(str(self.rt / "data" / "libobs").replace("\\", "/") + "/"))
        self.reset_audio()
        rc = self.reset_video()
        if rc != 0:
            raise RuntimeError(f"Graphics failed to start (code {rc}). Update your graphics driver.")
        base = str(self.rt).replace("\\", "/")
        for m in PLUGINS:
            h = C.c_void_p()
            d = f"{base}/plugins/{m}"
            if not (self.rt / "plugins" / m).exists():
                continue
            rc = L.obs_open_module(C.byref(h), O.b(f"{d}/{m}"), O.b(f"{d}/data/"))
            self.modules[m] = rc == 0 and bool(L.obs_init_module(h))
            if not self.modules[m]:
                log.info("module %s not available", m)
        self._install_hooks()
        L.obs_post_load_modules()
        self.transition = L.obs_source_create_private(b"fade_transition", b"Elkk transition", None)
        L.obs_set_output_source(0, self.transition)
        self._size_transition()

    def _install_hooks(self) -> None:
        """Game Capture injects graphics-hook*.dll from %ProgramData%\\obs-studio-hook (the shared location every
        OBS-based app uses). libobs' own copy step does not find our data folder, so copy them if missing or different."""
        src = self.rt / "plugins" / "win-capture" / "data"
        dst = Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")) / "obs-studio-hook"
        try:
            dst.mkdir(parents=True, exist_ok=True)
            for name in ("graphics-hook32.dll", "graphics-hook64.dll", "obs-vulkan32.json", "obs-vulkan64.json"):
                s, d = src / name, dst / name
                if s.exists() and (not d.exists() or d.stat().st_size != s.stat().st_size):
                    try:
                        shutil.copy2(s, d)
                    except OSError as e:      # in use by a running game: fine, try again next start
                        log.info("hook file %s not updated: %s", name, e)
        except OSError as e:
            log.info("game-capture hook folder unavailable: %s", e)

    def reset_video(self) -> int:
        v = self.video
        ovi = O.VideoInfo(b"libobs-d3d11", v.fps, 1, v.base_w, v.base_h, v.out_w, v.out_h, O.VIDEO_NV12, 0, True,
                          v.colorspace, v.range, v.scale)
        rc = self.lib.obs_reset_video(C.byref(ovi))
        if rc == 0:
            # libobs starts with both levels at 0, which turns every HDR monitor capture black. 300 nits is OBS Studio's
            # default; with HDR on, Windows' own SDR brightness keeps the desktop as bright as it looks on screen.
            self.lib.obs_set_video_levels(winutil.hdr_sdr_white() or 300.0, 1000.0)
        return rc

    def reset_audio(self) -> bool:
        a = self.audio
        return bool(self.lib.obs_reset_audio2(C.byref(O.AudioInfo2(a.rate, a.speakers, 0, False))))

    def apply_video(self, video: VideoCfg) -> int:
        """Changing resolution/fps needs every output stopped (the caller checks)."""
        self.video = video
        rc = self.reset_video()
        self._size_transition()
        return rc

    def _size_transition(self) -> None:
        if self.transition:
            self.lib.obs_transition_set_size(self.transition, self.video.base_w, self.video.base_h)
            self.lib.obs_transition_set_alignment(self.transition, 0)
            self.lib.obs_transition_set_scale_type(self.transition, 1)   # OBS_TRANSITION_SCALE_ASPECT

    def shutdown(self) -> None:
        if not self.started:
            return
        L = self.lib
        L.obs_set_output_source(0, None)
        if self.fast_exit:
            # The app is about to exit: outputs are already stopped and the collection is saved. Tearing every source
            # down just before the process ends races with libobs' capture threads (rare access violation), so let
            # the OS reclaim the memory instead.
            self.started = False
            return
        if self.transition:
            L.obs_source_release(self.transition)
            self.transition = None
        self.clear_sources()
        L.obs_shutdown()
        self.started = False

    # -------------------------------------------------------------------- data helpers
    def new_data(self, d: dict | None = None):
        if not d:
            return self.lib.obs_data_create()
        return self.lib.obs_data_create_from_json(O.b(json.dumps(d)))

    def data_json(self, data) -> dict:
        s = self.lib.obs_data_get_json(data)
        return json.loads(s.decode("utf-8")) if s else {}

    def release_data(self, data) -> None:
        if data:
            self.lib.obs_data_release(data)

    # -------------------------------------------------------------------- type lists
    def types(self, kind: str) -> list[str]:
        fn = {"input": self.lib.obs_enum_input_types, "filter": self.lib.obs_enum_filter_types,
              "transition": self.lib.obs_enum_transition_types, "output": self.lib.obs_enum_output_types,
              "encoder": self.lib.obs_enum_encoder_types, "service": self.lib.obs_enum_service_types}[kind]
        ids, i, p = [], 0, C.c_char_p()
        while fn(i, C.byref(p)):
            ids.append(p.value.decode())
            i += 1
        return ids

    def display_name(self, type_id: str) -> str:
        return O.s_(self.lib.obs_source_get_display_name(O.b(type_id))) or type_id

    def flags(self, type_id: str) -> int:
        return int(self.lib.obs_get_source_output_flags(O.b(type_id)))

    # -------------------------------------------------------------------- sources
    def create_source(self, type_id: str, name: str, settings: dict | None = None):
        d = self.new_data(settings)
        src = self.lib.obs_source_create(O.b(type_id), O.b(name), d, None)
        self.release_data(d)
        return src

    def get_source(self, name: str):
        """Returns a new reference (caller releases) or None."""
        return self.lib.obs_get_source_by_name(O.b(name)) or None

    def release(self, src) -> None:
        if src:
            self.lib.obs_source_release(src)

    def name_of(self, src) -> str:
        return O.s_(self.lib.obs_source_get_name(src))

    def id_of(self, src) -> str:
        return O.s_(self.lib.obs_source_get_id(src))

    def settings_of(self, src) -> dict:
        d = self.lib.obs_source_get_settings(src)
        out = self.data_json(d)
        self.release_data(d)
        return out

    def update_source(self, src, settings: dict) -> None:
        d = self.new_data(settings)
        self.lib.obs_source_update(src, d)
        self.release_data(d)

    def _enum(self, fn) -> list:
        out = []

        def cb(_p, s):
            self.lib.obs_source_get_ref(s)
            out.append(s)
            return True
        c = _ENUM_CB(cb)
        fn(c, None)
        return out

    def scenes(self) -> list:
        """New references; the caller releases them (release_all)."""
        return self._enum(self.lib.obs_enum_scenes)

    def all_sources(self) -> list:
        return self._enum(self.lib.obs_enum_sources)

    def release_all(self, ptrs) -> None:
        for p in ptrs:
            self.lib.obs_source_release(p)

    def clear_sources(self) -> None:
        for s in self.all_sources():
            self.lib.obs_source_remove(s)
            self.lib.obs_source_release(s)
        for s in self.scenes():            # scenes are not always listed as inputs
            self.lib.obs_source_remove(s)
            self.lib.obs_source_release(s)

    def source_flags(self, src) -> int:
        return int(self.lib.obs_source_get_output_flags(src))

    def has_audio(self, src) -> bool:
        return bool(self.source_flags(src) & O.OBS_SOURCE_AUDIO)

    def has_video(self, src) -> bool:
        return bool(self.source_flags(src) & O.OBS_SOURCE_VIDEO)

    def unique_name(self, base: str) -> str:
        n, name = 1, base
        while True:
            s = self.lib.obs_get_source_by_name(O.b(name))
            if not s:
                return name
            self.lib.obs_source_release(s)
            n += 1
            name = f"{base} {n}"

    def property_choices(self, type_id: str, prop: str) -> list[tuple[str, object]]:
        """(label, value) choices of a list property of a source type, with default settings."""
        L = self.lib
        props = L.obs_get_source_properties(O.b(type_id))
        out: list = []
        p = L.obs_properties_first(props) if props else None
        while p:
            if O.s_(L.obs_property_name(p)) == prop and L.obs_property_get_type(p) == 6:
                fmt = L.obs_property_list_format(p)
                for i in range(L.obs_property_list_item_count(p)):
                    val = (O.s_(L.obs_property_list_item_string(p, i)) if fmt == 3 else
                           L.obs_property_list_item_float(p, i) if fmt == 2 else L.obs_property_list_item_int(p, i))
                    out.append((O.s_(L.obs_property_list_item_name(p, i)), val))
                break
            nxt = C.c_void_p(p)
            if not L.obs_property_next(C.byref(nxt)):
                break
            p = nxt.value
        if props:
            L.obs_properties_destroy(props)
        return out

    # -------------------------------------------------------------------- scenes + items
    def create_scene(self, name: str):
        scene = self.lib.obs_scene_create(O.b(self.unique_name(name)))
        return scene

    def scene_source(self, scene):
        return self.lib.obs_scene_get_source(scene)

    def scene_of(self, src):
        return self.lib.obs_scene_from_source(src) or None

    def items(self, scene) -> list:
        """Scene items, bottom to top, each addref'd (release with release_items)."""
        out = []

        def cb(_s, item, _p):
            self.lib.obs_sceneitem_addref(item)
            out.append(item)
            return True
        c = _ITEM_CB(cb)
        self.lib.obs_scene_enum_items(scene, c, None)
        return out

    def release_items(self, items) -> None:
        for i in items:
            self.lib.obs_sceneitem_release(i)

    def add_item(self, scene, src):
        return self.lib.obs_scene_add(scene, src)

    def fit_item(self, item) -> None:
        """Scale an item to fit the canvas, centred, whatever size its source is (portrait or 4K monitors)."""
        self.set_item_xform(item, x=0, y=0, bw=self.video.base_w, bh=self.video.base_h, btype=O.BOUNDS_SCALE_INNER)
        self.lib.obs_sceneitem_set_bounds_alignment(item, 0)

    def item_source(self, item):
        return self.lib.obs_sceneitem_get_source(item)

    def item_xform(self, item) -> dict:
        L = self.lib
        pos, scale, bounds, crop = O.Vec2(), O.Vec2(), O.Vec2(), O.Crop()
        L.obs_sceneitem_get_pos(item, C.byref(pos))
        L.obs_sceneitem_get_scale(item, C.byref(scale))
        L.obs_sceneitem_get_bounds(item, C.byref(bounds))
        L.obs_sceneitem_get_crop(item, C.byref(crop))
        return {"x": pos.x, "y": pos.y, "sx": scale.x, "sy": scale.y, "rot": L.obs_sceneitem_get_rot(item),
                "bw": bounds.x, "bh": bounds.y, "btype": L.obs_sceneitem_get_bounds_type(item),
                "crop": (crop.left, crop.top, crop.right, crop.bottom), "align": L.obs_sceneitem_get_alignment(item)}

    def set_item_xform(self, item, **k) -> None:
        L = self.lib
        if "x" in k or "y" in k:
            pos = O.Vec2()
            L.obs_sceneitem_get_pos(item, C.byref(pos))
            pos.x, pos.y = k.get("x", pos.x), k.get("y", pos.y)
            L.obs_sceneitem_set_pos(item, C.byref(pos))
        if "sx" in k or "sy" in k:
            sc = O.Vec2()
            L.obs_sceneitem_get_scale(item, C.byref(sc))
            sc.x, sc.y = k.get("sx", sc.x), k.get("sy", sc.y)
            L.obs_sceneitem_set_scale(item, C.byref(sc))
        if "rot" in k:
            L.obs_sceneitem_set_rot(item, k["rot"])
        if "btype" in k:
            L.obs_sceneitem_set_bounds_type(item, k["btype"])
        if "bw" in k or "bh" in k:
            b_ = O.Vec2()
            L.obs_sceneitem_get_bounds(item, C.byref(b_))
            b_.x, b_.y = k.get("bw", b_.x), k.get("bh", b_.y)
            L.obs_sceneitem_set_bounds(item, C.byref(b_))
        if "crop" in k:
            c = O.Crop(*[int(v) for v in k["crop"]])
            L.obs_sceneitem_set_crop(item, C.byref(c))
        if "align" in k:
            L.obs_sceneitem_set_alignment(item, k["align"])

    def item_size(self, item) -> tuple[float, float]:
        """On-canvas size of an item (after scale/bounds/crop), before rotation."""
        t = self.item_xform(item)
        src = self.item_source(item)
        w, h = self.lib.obs_source_get_width(src), self.lib.obs_source_get_height(src)
        cl, ct, cr, cb = t["crop"]
        if t["btype"] != O.BOUNDS_NONE:
            return t["bw"], t["bh"]
        return max(0, w - cl - cr) * t["sx"], max(0, h - ct - cb) * t["sy"]

    def item_corners(self, item) -> list[tuple[float, float]]:
        """Four canvas-space corners (TL, TR, BR, BL) of an item's selection box, from libobs' own box transform."""
        m = O.Matrix4()
        self.lib.obs_sceneitem_get_box_transform(item, C.byref(m))
        pts = []
        for ux, uy in ((0, 0), (1, 0), (1, 1), (0, 1)):
            pts.append((m.x.x * ux + m.y.x * uy + m.t.x, m.x.y * ux + m.y.y * uy + m.t.y))
        return pts

    def group_items(self, group_item) -> list:
        out = []

        def cb(_s, item, _p):
            self.lib.obs_sceneitem_addref(item)
            out.append(item)
            return True
        c = _ITEM_CB(cb)
        self.lib.obs_sceneitem_group_enum_items(group_item, c, None)
        return out

    # -------------------------------------------------------------------- filters
    def filters(self, src) -> list:
        out = []

        def cb(_p, _s, f):
            self.lib.obs_source_get_ref(f)
            out.append(f)
        c = _FILTER_CB(cb)
        self.lib.obs_source_enum_filters(src, c, None)
        return out

    def add_filter(self, src, type_id: str, name: str, settings: dict | None = None):
        f = self.create_source(type_id, name, settings)
        if f:
            self.lib.obs_source_filter_add(src, f)
        return f

    # -------------------------------------------------------------------- transitions / program
    def set_transition(self, type_id: str, ms: int | None = None, settings: dict | None = None) -> None:
        new = self.create_private(type_id, "Elkk transition", settings)
        if not new:
            return
        L = self.lib
        active = L.obs_transition_get_active_source(self.transition)
        if active:
            L.obs_transition_set(new, active)
            L.obs_source_release(active)
        old, self.transition = self.transition, new
        L.obs_set_output_source(0, new)
        L.obs_source_release(old)
        self.transition_id = type_id
        if ms is not None:
            self.transition_ms = ms
        self._size_transition()

    def create_private(self, type_id, name, settings=None):
        d = self.new_data(settings)
        s = self.lib.obs_source_create_private(O.b(type_id), O.b(name), d)
        self.release_data(d)
        return s

    def program_source(self):
        """Currently shown scene source (new reference) or None."""
        return self.lib.obs_transition_get_active_source(self.transition) or None

    def switch_to(self, scene_src, animate: bool = True) -> None:
        L = self.lib
        if animate and self.transition_id != "cut_transition" and self.transition_ms > 0:
            L.obs_transition_start(self.transition, 0, self.transition_ms, scene_src)
        else:
            L.obs_transition_set(self.transition, scene_src)

    # -------------------------------------------------------------------- audio
    def meter(self, src, on_level):
        """Attach a volume meter; on_level(peak_db_list, mag_db_list) runs on a libobs thread."""
        L = self.lib
        vm = L.obs_volmeter_create(0)         # OBS_FADER_LOG
        L.obs_volmeter_attach_source(vm, src)

        def cb(_p, mag, peak, ipeak):
            try:
                on_level([mag[i] for i in range(2)], [peak[i] for i in range(2)])
            except Exception:  # noqa: BLE001
                pass
        c = _VOL_CB(cb)
        L.obs_volmeter_add_callback(vm, C.cast(c, O.P), None)
        return vm, c

    def drop_meter(self, handle) -> None:
        vm, c = handle
        self.lib.obs_volmeter_remove_callback(vm, C.cast(c, O.P), None)
        self.lib.obs_volmeter_destroy(vm)

    # -------------------------------------------------------------------- collection save/load
    def save_collection(self, path: Path, extra: dict | None = None) -> None:
        L = self.lib
        root = L.obs_data_create()
        arr = L.obs_save_sources()
        L.obs_data_set_array(root, b"sources", arr)
        L.obs_data_array_release(arr)
        L.obs_data_set_string(root, b"transition", O.b(self.transition_id))
        L.obs_data_set_int(root, b"transition_ms", self.transition_ms)
        for k, v in (extra or {}).items():
            L.obs_data_set_string(root, O.b(k), O.b(v))
        path.parent.mkdir(parents=True, exist_ok=True)
        L.obs_data_save_json_safe(root, O.b(str(path)), b"tmp", b"bak")
        L.obs_data_release(root)

    def load_collection(self, path: Path) -> dict:
        L = self.lib
        self.clear_sources()
        meta: dict = {}
        if not path.exists():
            return meta
        root = L.obs_data_create_from_json_file(O.b(str(path)))
        if not root:
            return meta
        arr = L.obs_data_get_array(root, b"sources")
        if arr:
            L.obs_load_sources(arr, None, None)
            L.obs_data_array_release(arr)
        meta["current"] = O.s_(L.obs_data_get_string(root, b"current_scene"))
        meta["transition"] = O.s_(L.obs_data_get_string(root, b"transition"))
        meta["transition_ms"] = int(L.obs_data_get_int(root, b"transition_ms") or 300)
        L.obs_data_release(root)
        return meta

    # -------------------------------------------------------------------- stats
    def stats(self) -> dict:
        L = self.lib
        return {"fps": L.obs_get_active_fps(), "frame_ms": L.obs_get_average_frame_time_ns() / 1e6,
                "frames": L.obs_get_total_frames(), "lagged": L.obs_get_lagged_frames()}
