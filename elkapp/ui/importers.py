"""Bring settings over from ELKK Tweaks, OBS Studio and Streamlabs.

Only reads the other app's files. Scenes arrive as a new scene collection and settings as a new profile,
so nothing you had is overwritten. Stream keys stay on this PC and are stored encrypted."""
from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path

from PySide6.QtGui import QColor

from .looks import DEFAULTS, SKINS, look
from .sounds import AUDIO_EXT, MAX_SOUND, SLOTS

MB = 1024 * 1024
FONT_EXT = (".ttf", ".otf")
PICTURE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".mp4", ".webm", ".mov", ".mkv")
KINDS = {"bg": (PICTURE_EXT, 300 * MB), "font": (FONT_EXT, 20 * MB), "music": (AUDIO_EXT, 100 * MB),
         **{slot: (AUDIO_EXT, MAX_SOUND) for slot, _ in SLOTS}}
NOT_COPIED = ("bg_file", "own_font", "music_file", "sound_own", "sound_presets", "nav_hidden", "nav_order",
              "nav_pinned", "studio_order", "clips_order")


def appdata() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")


def tweaks_dir() -> Path:
    return appdata() / "ELKK"


def obs_dir() -> Path:
    return appdata() / "obs-studio"


def streamlabs_dir() -> Path:
    return appdata() / "slobs-client"


def _json(path: Path, limit: int = 20 * MB) -> dict:
    try:
        if path.stat().st_size > limit:
            return {}
        data = json.loads(path.read_text("utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _num(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# =================================================================== ELKK Tweaks: looks and sounds
def _apply_look(settings: dict, files: dict, open_file) -> str:
    """settings = Tweaks' saved keys; files = {kind: file name}; open_file(name) -> (size, reader) or None."""
    raw = {k: v for k, v in settings.items() if k in DEFAULTS and k not in NOT_COPIED}
    for key in ("skin", "day_skin", "night_skin", "game_skin"):
        if key in raw and raw[key] not in SKINS and raw[key] not in ("none", ""):
            del raw[key]
    if "accent" in raw and not QColor(str(raw["accent"])).isValid():
        del raw["accent"]
    colors = {part: settings.get(k) for part, k in
              (("small", "logo_elkk_color"), ("big", "logo_tweaks_color"), ("e", "anim_logo_color"))}
    colors = {p: c for p, c in colors.items() if isinstance(c, str) and QColor(c).isValid()}
    if colors:
        raw["logo"] = colors
    if "bg_music_volume" in settings:
        raw["music_volume"] = max(0.0, min(1.0, _num(settings["bg_music_volume"], 0.3)))
    skipped, own, copied = [], dict(look["sound_own"]), 0
    for kind, name in files.items():
        if kind not in KINDS:
            continue
        exts, limit = KINDS[kind]
        name = os.path.basename(str(name))
        ext = os.path.splitext(name)[1].lower()
        found = open_file(name)
        if not found or ext not in exts or found[0] > limit:
            skipped.append(kind)
            continue
        new = f"{kind}-{int(time.time())}{ext}"
        with found[1]() as src, open(look.files / new, "wb") as out:
            shutil.copyfileobj(src, out)
        copied += 1
        if kind == "bg":
            raw["bg_file"] = new
        elif kind == "font":
            raw["own_font"] = new
        elif kind == "music":
            raw["music_file"] = new
        else:
            own[kind] = new
    raw["sound_own"] = own
    look.merge(raw)
    look.save()
    look.changed.emit("")
    note = f"Brought over your colors, layout, motion and sounds, plus {copied} file(s)."
    return note + (f" Left out (too big or a kind this app can't use): {', '.join(skipped)}." if skipped else "")


def _meta_files(settings: dict) -> dict:
    """Tweaks' custom_bg / custom_sounds entries -> {kind: file name}."""
    metas = dict(settings.get("custom_sounds") or {}) if isinstance(settings.get("custom_sounds"), dict) else {}
    if isinstance(settings.get("custom_bg"), dict):
        metas["bg"] = settings["custom_bg"]
    return {k: m.get("file") for k, m in metas.items() if isinstance(m, dict) and m.get("file")}


def from_tweaks(root: Path | None = None) -> str:
    """The ELKK Tweaks installed on this PC."""
    root = root or tweaks_dir()
    settings = _json(root / "ui.json")
    if not settings:
        raise ValueError("ELKK Tweaks has no saved appearance on this PC.")

    def open_file(name):
        p = root / "custom" / name
        return (p.stat().st_size, lambda: open(p, "rb")) if p.is_file() else None

    note = _apply_look(settings, _meta_files(settings), open_file)
    library = root / "sounds"
    added = 0
    for folder in library.iterdir() if library.is_dir() else []:
        if not folder.is_dir():
            continue
        for f in folder.iterdir():
            if f.suffix.lower() in AUDIO_EXT and f.stat().st_size <= MAX_SOUND:
                (look.files / "library" / folder.name).mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, look.files / "library" / folder.name / f.name)
                added += 1
    return note + (f" Added {added} sound(s) to your library." if added else "")


def from_tweaks_file(path: Path) -> str:
    """A profile someone shared from ELKK Tweaks (a .zip with look.json inside)."""
    bad = "That is not an ELKK Tweaks or Elkk Studio file."
    try:
        with zipfile.ZipFile(path) as z:
            infos = {i.filename: i for i in z.infolist()}
            if "look.json" not in infos or infos["look.json"].file_size > 200_000:
                raise ValueError(bad)
            data = json.loads(z.read("look.json").decode("utf-8"))
            settings, wanted = data.get("settings"), data.get("files")
            if not isinstance(settings, dict) or not isinstance(wanted, dict):
                raise ValueError(bad)
            files = {k: m.get("file") for k, m in wanted.items() if isinstance(m, dict) and m.get("file")}

            def open_file(name):          # only ever read by name from inside the zip, never unpacked by path
                i = infos.get(name)
                return (i.file_size, lambda: z.open(i)) if i else None

            return _apply_look(settings, files, open_file)
    except (zipfile.BadZipFile, KeyError, AttributeError, TypeError, UnicodeDecodeError):
        raise ValueError(bad) from None


# =================================================================== OBS Studio and Streamlabs
def _ini(path: Path) -> configparser.ConfigParser:
    c = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        c.read(path, encoding="utf-8-sig")
    except (configparser.Error, UnicodeDecodeError, OSError):
        pass
    return c


def _obs_current(root: Path) -> tuple[Path | None, Path | None]:
    """(profile folder, scene collection file) OBS has open, else the most recently used ones."""
    basic = {}
    for name in ("user.ini", "global.ini"):
        c = _ini(root / name)
        if c.has_section("Basic"):
            basic = dict(c["Basic"])
            break
    profiles = root / "basic" / "profiles"
    profile = profiles / os.path.basename(basic.get("profiledir", "")) if basic.get("profiledir") else None
    if not profile or not profile.is_dir():
        found = sorted((p for p in profiles.glob("*") if p.is_dir()), key=lambda p: p.stat().st_mtime)
        profile = found[-1] if found else None
    scenes = root / "basic" / "scenes"
    name = os.path.basename(basic.get("scenecollectionfile", ""))
    coll = scenes / (name if name.endswith(".json") else name + ".json") if name else None
    if not coll or not coll.is_file():
        found = sorted(scenes.glob("*.json"), key=lambda p: p.stat().st_mtime)
        coll = found[-1] if found else None
    return profile, coll


def _base_of(ini: configparser.ConfigParser) -> tuple[float, float]:
    return (_num(ini.get("Video", "BaseCX", fallback=1920), 1920) or 1920,
            _num(ini.get("Video", "BaseCY", fallback=1080), 1080) or 1080)


def _plain(type_id: str) -> str:
    return re.sub(r"_v\d+$", "", type_id or "")


class _Fit:
    """Positions from their canvas onto ours."""

    def __init__(self, theirs, ours) -> None:
        self.k = min(ours[0] / theirs[0], ours[1] / theirs[1])
        self.dx, self.dy = (ours[0] - theirs[0] * self.k) / 2, (ours[1] - theirs[1] * self.k) / 2

    def pos(self, x, y) -> dict:
        return {"x": _num(x) * self.k + self.dx, "y": _num(y) * self.k + self.dy}

    def size(self, x, y) -> dict:
        return {"x": _num(x) * self.k, "y": _num(y) * self.k}


def _supported(engine):
    inputs = {_plain(t) for t in engine.types("input")} | {"scene", "group"}
    filters = {_plain(t) for t in engine.types("filter")}
    return inputs, filters


def obs_collection(data: dict, engine, base: tuple[float, float]) -> tuple[dict, list[str]]:
    """An OBS scene collection -> one of ours, and the kinds of source that had to be left out."""
    inputs, filters = _supported(engine)
    sources, channels = [], {}
    for key in ("DesktopAudioDevice1", "AuxAudioDevice1", "DesktopAudioDevice2", "AuxAudioDevice2",
                "AuxAudioDevice3", "AuxAudioDevice4"):
        if isinstance(data.get(key), dict) and data[key].get("name") and len(channels) < 4:
            sources.append(data[key])
            channels[f"chan{len(channels) + 1}"] = data[key]["name"]
    sources += [s for s in (data.get("sources") or []) + (data.get("groups") or []) if isinstance(s, dict)]
    left_out = {s.get("name"): _plain(s.get("id", "")) for s in sources if _plain(s.get("id", "")) not in inputs}
    keep = [s for s in sources if s.get("name") not in left_out]
    fit = _Fit(base, (engine.video.base_w, engine.video.base_h))
    for s in keep:
        s["filters"] = [f for f in s.get("filters") or [] if _plain(f.get("id", "")) in filters]
        settings = s.get("settings")
        if _plain(s.get("id", "")) in ("scene", "group") and isinstance(settings, dict):
            items = [i for i in settings.get("items") or [] if i.get("name") not in left_out]
            for i in items:
                if "pos_rel" not in i and s.get("id") == "scene":       # newer files are resolution independent
                    for key, how in (("pos", fit.pos), ("scale", fit.size), ("bounds", fit.size)):
                        if isinstance(i.get(key), dict):
                            v = i[key]
                            i[key] = how(v.get("x"), v.get("y")) if key != "scale" else {
                                "x": _num(v.get("x"), 1) * fit.k, "y": _num(v.get("y"), 1) * fit.k}
            settings["items"] = items
    order = [s.get("name") for s in data.get("scene_order") or [] if isinstance(s, dict)]
    out = {"sources": keep, "current_scene": data.get("current_scene") or (order[0] if order else ""),
           "scene_order": "\n".join(order), "transition_ms": int(_num(data.get("transition_duration"), 300)) or 300,
           "audio_ok": "1", **channels}
    return out, sorted(set(left_out.values()))


def streamlabs_collection(data: dict, engine) -> tuple[dict, list[str]]:
    """A Streamlabs scene collection -> one of ours."""
    inputs, filters = _supported(engine)
    base = data.get("baseResolution") or {}
    wide = (_num(base.get("baseWidth"), 1920) or 1920, _num(base.get("baseHeight"), 1080) or 1080)
    tall = (min(wide), max(wide))
    ours = (engine.video.base_w, engine.video.base_h)
    raw = (data.get("sources") or {}).get("items") or []
    scenes = (data.get("scenes") or {}).get("items") or []
    names = {s.get("id"): s.get("name") for s in raw + scenes}
    sources, left_out, channels = [], set(), {}
    for s in raw:
        type_id = s.get("type", "")
        if _plain(type_id) not in inputs:
            left_out.add(_plain(type_id))
            names.pop(s.get("id"), None)
            continue
        off = s.get("syncOffset") or {}
        src = {"name": s.get("name"), "id": type_id, "settings": s.get("settings") or {},
               "volume": _num(s.get("volume"), 1.0), "muted": bool(s.get("muted")),
               "mixers": int(_num(s.get("audioMixers"), 0x3F)),
               "sync": int(_num(off.get("sec")) * 1e9 + _num(off.get("nsec"))) if isinstance(off, dict) else 0,
               "filters": [{"name": f.get("name"), "id": f.get("type"), "settings": f.get("settings") or {},
                            "enabled": bool(f.get("visible", True))}
                           for f in (s.get("filters") or {}).get("items") or [] if _plain(f.get("type", "")) in filters]}
        sources.append(src)
        if s.get("channel") and len(channels) < 4:
            channels[f"chan{len(channels) + 1}"] = src["name"]
    for scene in scenes:
        every = [i for i in (scene.get("sceneItems") or {}).get("items") or [] if i.get("sceneNodeType", "item") == "item"]
        # dual output keeps a wide and a tall copy of each item: take the wide ones
        chosen = [i for i in every if i.get("display") != "vertical"]
        theirs = wide if chosen else tall
        chosen = chosen or every
        fit = _Fit(theirs, ours)
        unit = data.get("relativeCoordinates") and all(abs(_num(i.get("x"))) <= 2 and abs(_num(i.get("y"))) <= 2 for i in chosen)
        items = []
        for n, i in enumerate(reversed(chosen), 1):        # Streamlabs lists the top item first
            name = names.get(i.get("sourceId"))
            if not name:
                continue
            x, y = _num(i.get("x")), _num(i.get("y"))
            if unit:
                x, y = x * theirs[0], y * theirs[1]
            crop = i.get("crop") or {}
            items.append({"name": name, "id": n, "visible": bool(i.get("visible", True)), "locked": bool(i.get("locked")),
                          "rot": _num(i.get("rotation")), "align": 5, "bounds_type": 0, "pos": fit.pos(x, y),
                          "scale": {"x": _num(i.get("scaleX"), 1) * fit.k, "y": _num(i.get("scaleY"), 1) * fit.k},
                          **{f"crop_{side}": int(_num(crop.get(side))) for side in ("left", "top", "right", "bottom")}})
        sources.append({"name": scene.get("name"), "id": "scene", "settings": {"items": items, "id_counter": len(chosen) + 1}})
    active = next((s.get("name") for s in scenes if s.get("active")), None)
    order = [s.get("name") for s in scenes]
    out = {"sources": sources, "current_scene": active or (order[0] if order else ""), "scene_order": "\n".join(order),
           "audio_ok": "1", **channels}
    return out, sorted(left_out)


# ------------------------------------------------------------------- settings -> a profile
ENCODERS = (("av1", "obs_nvenc_av1_tex"), ("hevc", "obs_nvenc_hevc_tex"), ("nvenc", "obs_nvenc_h264_tex"),
            ("qsv", "obs_qsv11_v2"), ("x264", "obs_x264"))
OBS_HOTKEYS = {"OBSBasic.StartStreaming": "stream", "OBSBasic.StartRecording": "record",
               "OBSBasic.StartReplayBuffer": "replay_toggle", "ReplayBuffer.Save": "replay_save",
               "OBSBasic.StartVirtualCam": "vcam"}
KEYS = {"SPACE": "space", "TAB": "tab", "RETURN": "enter", "ENTER": "enter", "BACKSPACE": "backspace",
        "DELETE": "delete", "INSERT": "insert", "HOME": "home", "END": "end", "PAGEUP": "page_up",
        "PAGEDOWN": "page_down", "LEFT": "left", "UP": "up", "RIGHT": "right", "DOWN": "down", "PAUSE": "pause"}


def hotkey(value: str) -> str:
    """OBS's saved binding -> "<ctrl>+<f9>" ("" when there is none we understand)."""
    try:
        b = json.loads(value)["bindings"][0]
        key = b["key"].removeprefix("OBS_KEY_")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return ""
    if re.fullmatch(r"F\d{1,2}", key):
        name = f"<{key.lower()}>"
    elif re.fullmatch(r"[A-Z0-9]", key):
        name = key.lower()
    elif re.fullmatch(r"NUM\d", key):
        name = f"<{96 + int(key[3])}>"
    elif key in KEYS:
        name = f"<{KEYS[key]}>"
    else:
        return ""
    mods = [f"<{m}>" for m, k in (("ctrl", "control"), ("alt", "alt"), ("shift", "shift"), ("cmd", "command")) if b.get(k)]
    return "+".join(mods + [name])


def _encoder(value: str) -> str:
    low = (value or "").lower()
    return next((ours for word, ours in ENCODERS if word in low), "auto")


def apply_settings(folder: Path, store) -> list[str]:
    """basic.ini + service.json + the encoder files of one OBS-style profile into the active profile."""
    ini = _ini(folder / "basic.ini")
    get = lambda s, k, d="": ini.get(s, k, fallback=d)          # noqa: E731
    did: list[str] = []
    if ini.has_section("Video"):
        v = store["video"]
        w, h = int(_num(get("Video", "OutputCX"))), int(_num(get("Video", "OutputCY")))
        if w >= 320 and h >= 240:
            v.update(out_w=w, out_h=h)
        fps = int(_num(get("Video", "FPSInt") if get("Video", "FPSType") == "1" else get("Video", "FPSCommon")))
        if 1 <= fps <= 240:
            v["fps"] = fps
        if get("Video", "ScaleType") in ("bilinear", "bicubic", "lanczos", "area"):
            v["scale"] = get("Video", "ScaleType")
        did.append("video")
    if ini.has_section("Audio"):
        a = store["audio"]
        rate = int(_num(get("Audio", "SampleRate")))
        if rate in (44100, 48000):
            a["rate"] = rate
        if get("Audio", "ChannelSetup").lower() in ("mono", "stereo"):
            a["speakers"] = get("Audio", "ChannelSetup").lower()
        did.append("audio")
    o = store["output"]
    adv = get("Output", "Mode").lower() == "advanced"
    part = "AdvOut" if adv else "SimpleOutput"
    if ini.has_section(part):
        o["mode"] = "advanced" if adv else "simple"
        path = get(part, "RecFilePath" if adv else "FilePath")
        if path and Path(path).is_dir():
            o["rec_path"] = str(Path(path))
        fmt = (get(part, "RecFormat2") or get(part, "RecFormat")).lower()
        for ours in ("mkv", "mp4", "mov"):
            if ours in fmt:
                o["rec_format"] = ours
        seconds = int(_num(get(part, "RecRBTime")))
        if 5 <= seconds <= 1200:
            o["replay_seconds"] = seconds
        stream_enc = get(part, "Encoder" if adv else "StreamEncoder")
        rec_enc = get(part, "RecEncoder")
        if stream_enc:
            o["encoder"] = _encoder(stream_enc)
        if rec_enc and rec_enc.lower() not in ("none", "stream"):
            o["rec_encoder"] = _encoder(rec_enc)
        if adv:
            tracks = bin(int(_num(get(part, "RecTracks"), 1)) & 0x3F).count("1")
            o["tracks"] = max(1, tracks)
            for name, prefix in (("streamEncoder.json", ""), ("recordEncoder.json", "rec_")):
                e = _json(folder / name)
                if e.get("rate_control") in ("CBR", "VBR"):
                    o[prefix + "rate_control"] = e["rate_control"]
                if 0 <= int(_num(e.get("keyint_sec"), -1)) <= 10:
                    o[prefix + "keyint"] = int(_num(e["keyint_sec"]))
                if not prefix and 500 <= _num(e.get("bitrate")) <= 100000:
                    o["stream_bitrate"] = int(e["bitrate"])
        else:
            kbps = int(_num(get(part, "VBitrate")))
            if 500 <= kbps <= 100000:
                o["stream_bitrate"] = kbps
            ab = int(_num(get(part, "ABitrate")))
            if ab in (96, 128, 160, 192, 256, 320):
                o["audio_bitrate"] = ab
        did.append("output")
    name = get("Output", "FilenameFormatting")
    if name and not re.search(r'[\\/:*?"<>|]', name):
        o["rec_name"] = name
    service = _json(folder / "service.json", MB)
    s = service.get("settings") if isinstance(service.get("settings"), dict) else {}
    if s.get("server") or s.get("key") or s.get("service"):
        common = service.get("type") == "rtmp_common"
        store["stream"].update(service=str(s.get("service") or "Custom") if common else "Custom",
                               server=str(s.get("server") or ""))
        if s.get("key"):
            store.set_stream_key(str(s["key"]))
        did.append("stream server and key" if s.get("key") else "stream server")
    found = 0
    for key, value in (ini.items("Hotkeys") if ini.has_section("Hotkeys") else []):
        ours = next((v for k, v in OBS_HOTKEYS.items() if k.lower() == key), None)
        if ours and hotkey(value):
            store["hotkeys"][ours] = hotkey(value)
            found += 1
    if found:
        did.append("shortcuts")
    return did


# ------------------------------------------------------------------- the whole import
def _free_name(taken: list[str], wanted: str) -> str:
    n, name = 1, wanted
    while name in taken:
        n += 1
        name = f"{wanted} {n}"
    return name


def bring_over(core, app: str, root: Path | None = None) -> str:
    """app = "obs" or "streamlabs". New scene collection + new profile; returns what happened."""
    store, engine = core.store, core.engine
    if app == "obs":
        title, root = "OBS", root or obs_dir()
        folder, coll = _obs_current(root)
    else:
        title, root = "Streamlabs", root or streamlabs_dir()
        folder = root if (root / "basic.ini").is_file() else None
        active = _json(root / "SceneCollections" / "manifest.json").get("activeId")
        coll = root / "SceneCollections" / f"{os.path.basename(str(active))}.json" if active else None
        coll = coll if coll and coll.is_file() else None
    if not folder and not coll:
        raise ValueError(f"No {title} settings were found on this PC.")
    notes = []
    core.save_collection()                  # what is open now is kept as it is
    store.save()
    if folder:
        store.new_profile(_free_name(store.profiles(), f"From {title}"), copy_from=store.cfg["profile"])
        did = apply_settings(folder, store)
        store.save()
        if did:
            notes.append(f"Settings ({', '.join(did)}) are in the new profile '{store.cfg['profile']}'.")
    data = _json(coll) if coll else {}
    if data:
        if app == "obs":
            ours, left_out = obs_collection(data, engine, _base_of(_ini(folder / "basic.ini")) if folder else (1920, 1080))
        else:
            ours, left_out = streamlabs_collection(data, engine)
        if any(s.get("id") == "scene" for s in ours["sources"]):
            name = _free_name(store.collections(), f"From {title}")
            path = store.collection_path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(ours), "utf-8")
            core.load_collection(name)
            notes.append(f"Scenes are in the new collection '{name}'.")
            if left_out:
                notes.append(f"Left out, not available in this app: {', '.join(left_out)}.")
    if not notes:
        raise ValueError(f"Nothing usable was found in the {title} settings.")
    return " ".join(notes)
