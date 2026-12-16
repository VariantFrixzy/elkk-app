"""Video editor engine (ported from ELKK Tweaks): probing, waveforms and an FFmpeg renderer for timelines
(cuts, speed, color, titles, fades, aspect). The Qt window that drives it is ui/editor.py."""
from __future__ import annotations

import logging
import re
import subprocess
import tempfile
import threading
from pathlib import Path

log = logging.getLogger("elkk")
NOWIN = 0x08000000
ASPECTS = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1), "4:5": (4, 5), "source": None}
FONT = "C:/Windows/Fonts/arialbd.ttf"
MEDIA_EXT = {".mp4", ".mkv", ".mov", ".webm", ".ts"}


def parse_probe(text: str) -> dict:
    """Read duration, size, fps and audio presence from `ffmpeg -i` output."""
    info = {"duration": 0.0, "w": 1920, "h": 1080, "fps": 60.0, "audio": False}
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if m:
        info["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", text)
    if m:
        info["w"], info["h"] = int(m[1]), int(m[2])
    m = re.search(r"([\d.]+) fps", text)
    if m:
        info["fps"] = float(m[1])
    info["audio"] = "Audio:" in text
    return info


def out_size(aspect: str, short: int, src_w: int, src_h: int) -> tuple[int, int]:
    """Output size; `short` is the short side (1080 -> 1920x1080 or 1080x1920)."""
    even = lambda v: max(2, int(round(v / 2)) * 2)  # noqa: E731
    if aspect not in ASPECTS or ASPECTS[aspect] is None:
        if not short or short >= min(src_w, src_h):
            return even(src_w), even(src_h)
        k = short / min(src_w, src_h)
        return even(src_w * k), even(src_h * k)
    a, b = ASPECTS[aspect]
    return (even(short * a / b), even(short)) if a >= b else (even(short), even(short * b / a))


def atempo(speed: float) -> list[str]:
    """atempo only takes 0.5-2.0, so chain it."""
    out, s = [], speed
    while s > 2.0:
        out.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        out.append("atempo=0.5")
        s /= 0.5
    out.append(f"atempo={s:.4f}")
    return out


def fpath(p: str | Path) -> str:
    """Path for use inside an FFmpeg filter option."""
    return str(p).replace("\\", "/").replace(":", "\\:").replace("'", "")


def hexcolor(c: str) -> str:
    c = (c or "#ffffff").lstrip("#")
    return "0x" + (c if re.fullmatch(r"[0-9a-fA-F]{6}", c) else "ffffff")


def clamp(v, lo, hi, d):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return d


def timeline_length(segs: list[dict]) -> float:
    return sum((s["out"] - s["in"]) / s["speed"] for s in segs)


def build(spec: dict, probes: dict[str, dict], tmp: Path) -> tuple[list[str], list[str], float, tuple[int, int]]:
    """Turn an editor spec into FFmpeg input args + filter args.
    spec: segments [{src, in, out, speed, volume, mute, fade_in, fade_out}], aspect, res, fps,
          crop_x, crop_y, color {brightness, contrast, saturation, gamma, temp, vignette},
          fade_in, fade_out, titles [{text, start, end, x, y, size, color, box}], format."""
    srcs: list[str] = []
    segs = []
    for s in spec.get("segments") or []:
        p = probes.get(s.get("src"))
        if not p:
            continue
        a = clamp(s.get("in"), 0, p["duration"], 0)
        b = clamp(s.get("out"), 0, p["duration"], p["duration"])
        if b - a < 0.05:
            continue
        if s["src"] not in srcs:
            srcs.append(s["src"])
        segs.append({**s, "in": a, "out": b, "speed": clamp(s.get("speed"), 0.25, 4, 1),
                     "volume": clamp(s.get("volume"), 0, 2, 1), "i": srcs.index(s["src"]), "p": p})
    if not segs:
        raise ValueError("The timeline is empty.")
    first = segs[0]["p"]
    W, H = out_size(spec.get("aspect", "16:9"), int(spec.get("res") or 1080), first["w"], first["h"])
    fps = int(clamp(spec.get("fps"), 24, 120, 60))
    cx, cy = clamp(spec.get("crop_x"), 0, 1, .5), clamp(spec.get("crop_y"), 0, 1, .5)
    gif = spec.get("format") == "gif"
    parts, chain = [], []
    for k, s in enumerate(segs):
        d = (s["out"] - s["in"]) / s["speed"]
        v = (f"[{s['i']}:v]trim=start={s['in']:.3f}:end={s['out']:.3f},setpts=(PTS-STARTPTS)/{s['speed']:.4f},fps={fps},"
             f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}:(in_w-out_w)*{cx:.3f}:(in_h-out_h)*{cy:.3f},setsar=1")
        fi, fo = clamp(s.get("fade_in"), 0, d / 2, 0), clamp(s.get("fade_out"), 0, d / 2, 0)
        if fi:
            v += f",fade=t=in:st=0:d={fi:.2f}"
        if fo:
            v += f",fade=t=out:st={d - fo:.3f}:d={fo:.2f}"
        parts.append(v + f",format=yuv420p[v{k}]")
        if not gif:
            if s["p"]["audio"] and not s.get("mute"):
                a = (f"[{s['i']}:a]atrim=start={s['in']:.3f}:end={s['out']:.3f},asetpts=PTS-STARTPTS,"
                     + ",".join(atempo(s["speed"])) + f",volume={s['volume']:.2f},aresample=48000,aformat=channel_layouts=stereo")
                if fi:
                    a += f",afade=t=in:st=0:d={fi:.2f}"
                if fo:
                    a += f",afade=t=out:st={d - fo:.3f}:d={fo:.2f}"
            else:
                a = f"anullsrc=r=48000:cl=stereo,atrim=duration={d:.3f}"
            parts.append(a + f"[a{k}]")
        chain.append(f"[v{k}]" + ("" if gif else f"[a{k}]"))
    n = len(segs)
    total = timeline_length(segs)
    parts.append("".join(chain) + f"concat=n={n}:v=1:a={0 if gif else 1}[cv]" + ("" if gif else "[ca]"))

    c = spec.get("color") or {}
    post = []
    eq = (clamp(c.get("brightness"), -.5, .5, 0), clamp(c.get("contrast"), .5, 2, 1),
          clamp(c.get("saturation"), 0, 3, 1), clamp(c.get("gamma"), .5, 2, 1))
    if eq != (0, 1, 1, 1):
        post.append(f"eq=brightness={eq[0]:.3f}:contrast={eq[1]:.3f}:saturation={eq[2]:.3f}:gamma={eq[3]:.3f}")
    t = clamp(c.get("temp"), 2000, 12000, 6500)
    if abs(t - 6500) > 50:
        post.append(f"colortemperature=temperature={int(t)}")
    if clamp(c.get("vignette"), 0, 1, 0) > 0:
        post.append(f"vignette=angle={0.2 + 0.6 * float(c['vignette']):.3f}")
    gi, go = clamp(spec.get("fade_in"), 0, total / 2, 0), clamp(spec.get("fade_out"), 0, total / 2, 0)
    if gi:
        post.append(f"fade=t=in:st=0:d={gi:.2f}")
    if go:
        post.append(f"fade=t=out:st={total - go:.3f}:d={go:.2f}")
    for j, ti in enumerate(spec.get("titles") or []):
        text = str(ti.get("text") or "").strip()
        if not text:
            continue
        f = tmp / f"title{j}.txt"
        f.write_text(text, encoding="utf-8")
        st, en = clamp(ti.get("start"), 0, total, 0), clamp(ti.get("end"), 0, total, total)
        size = int(clamp(ti.get("size"), 12, 400, 72) * H / 1080)
        box = ":box=1:boxcolor=black@0.55:boxborderw=" + str(max(4, size // 4)) if ti.get("box") else ""
        post.append(f"drawtext=fontfile='{fpath(FONT)}':textfile='{fpath(f)}':expansion=none:fontsize={size}:fontcolor={hexcolor(ti.get('color'))}"
                    f":borderw={max(2, size // 22)}:bordercolor=black@0.85{box}"
                    f":x=(w-text_w)*{clamp(ti.get('x'), 0, 1, .5):.3f}:y=(h-text_h)*{clamp(ti.get('y'), 0, 1, .85):.3f}"
                    f":enable='between(t,{st:.2f},{en:.2f})'")
    if gif:
        gw = min(W, 640)
        post.append(f"fps=15,scale={gw}:-2:flags=lanczos,split[g1][g2];[g1]palettegen=max_colors=192[pal];[g2][pal]paletteuse=dither=bayer")
        parts.append("[cv]" + ",".join(post) + "[ov]")
    else:
        parts.append("[cv]" + (",".join(post) if post else "null") + "[ov]")
        aud = []
        if gi:
            aud.append(f"afade=t=in:st=0:d={gi:.2f}")
        if go:
            aud.append(f"afade=t=out:st={total - go:.3f}:d={go:.2f}")
        parts.append("[ca]" + (",".join(aud) if aud else "anull") + "[oa]")
    inputs: list[str] = []
    for s in srcs:
        inputs += ["-i", s]
    maps = ["-map", "[ov]"] + ([] if gif else ["-map", "[oa]"])
    return inputs, ["-filter_complex", ";".join(parts), *maps], total, (W, H)


class Editor:
    def __init__(self, clips) -> None:
        self.clips = clips
        self._probe: dict[str, dict] = {}
        self.job = {"state": "idle", "pct": 0, "msg": ""}
        self._proc = None

    def probe(self, path: Path) -> dict:
        from .clips import ffmpeg_path
        k = f"{path}|{path.stat().st_mtime}"
        if k not in self._probe:
            r = subprocess.run([ffmpeg_path(), "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                               errors="replace", timeout=30, creationflags=NOWIN)
            self._probe[k] = parse_probe(r.stderr)
        return self._probe[k]

    def waveform(self, path: Path) -> str:
        from .clips import ffmpeg_path
        out = path.parent / ".thumbs" / (path.name + ".wave.png")
        if not out.exists() or out.stat().st_mtime < path.stat().st_mtime:
            out.parent.mkdir(exist_ok=True)
            subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(path), "-filter_complex",
                            "aformat=channel_layouts=mono,showwavespic=s=1600x80:colors=0x8be08b", "-frames:v", "1", str(out)],
                           capture_output=True, timeout=120, creationflags=NOWIN)
        return str(out) if out.exists() else ""

    def render(self, spec: dict) -> tuple[bool, str]:
        from .clips import ffmpeg_path
        from .settings import safe_name
        if self.job["state"] == "running":
            return False, "A render is already running."
        if not ffmpeg_path():
            return False, "Install the export tools first (Clips > Controls)."
        try:
            probes, segs = {}, []
            for s in spec.get("segments") or []:
                p = self.clips.path_of(s["name"])
                probes[str(p)] = self.probe(p)
                segs.append({**s, "src": str(p)})
            spec = {**spec, "segments": segs}
            tmp = Path(tempfile.mkdtemp(prefix="elkk-ed-"))
            inputs, filt, total, (W, H) = build(spec, probes, tmp)
        except (ValueError, FileNotFoundError, KeyError) as e:
            return False, str(e)
        fmt = spec.get("format", "mp4")
        ext = {"mp4": "mp4", "mov": "mov", "webm": "webm", "gif": "gif"}.get(fmt, "mp4")
        folder = self.clips.folder()
        stem = safe_name(spec.get("name") or "Edit")
        out, n = folder / f"{stem}.{ext}", 2
        while out.exists():
            out, n = folder / f"{stem} ({n}).{ext}", n + 1
        fps = int(clamp(spec.get("fps"), 24, 120, 60))
        q = {"low": .05, "medium": .075, "high": .11}.get(spec.get("quality"), .075)
        kbps = int(W * H * fps * q / 1000)
        if fmt == "webm":
            enc = ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "6", "-row-mt", "1", "-b:v", f"{kbps}k",
                   "-c:a", "libopus", "-b:a", "160k"]
        elif fmt == "gif":
            enc = []
        else:
            enc = [*self.clips._h264_encoder_args(), "-b:v", f"{kbps}k", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
        cmd = [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y", "-progress", "pipe:1", "-nostats",
               *inputs, *filt, *enc, str(out)]
        self.job = {"state": "running", "pct": 0, "msg": "Rendering...", "out": out.name}
        threading.Thread(target=self._run, args=(cmd, total, out, tmp), daemon=True).start()
        return True, "Render started."

    def _run(self, cmd, total, out, tmp) -> None:
        try:
            self._proc = p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                              errors="replace", creationflags=NOWIN)
            err: list[str] = []
            threading.Thread(target=lambda: err.extend(p.stderr), daemon=True).start()
            for line in p.stdout:
                if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                    try:
                        self.job["pct"] = min(99, int(int(line.split("=")[1]) / 1e6 / max(total, .1) * 100))
                    except ValueError:
                        pass
            p.wait()
            if self.job["state"] == "cancelled":
                out.unlink(missing_ok=True)
            elif p.returncode == 0 and out.exists():
                try:
                    self.clips._thumb(out)
                except Exception:  # noqa: BLE001
                    pass
                self.job = {"state": "done", "pct": 100, "msg": f"Saved {out.name}", "out": out.name}
            else:
                log.warning("render failed: %s", "".join(err)[-800:])
                self.job = {"state": "error", "pct": 0, "msg": "Render failed: " + "".join(err).strip()[-200:]}
        except Exception as e:  # noqa: BLE001
            self.job = {"state": "error", "pct": 0, "msg": f"Render failed: {e}"}
        finally:
            self._proc = None
            for f in tmp.glob("*"):
                f.unlink(missing_ok=True)
            try:
                tmp.rmdir()
            except OSError:
                pass

    def cancel(self) -> bool:
        if self._proc:
            self.job["state"] = "cancelled"
            self._proc.terminate()
        return True
