"""Outputs: encoders, recording, streaming, replay buffer, virtual camera.

Each output keeps its own encoders so the clipper can use different quality than the stream.
Events (started / stopped / saved / error) go into `events`, a thread-safe queue the UI polls.
"""
from __future__ import annotations

import ctypes as C
import logging
import queue
import time
from pathlib import Path

from . import obs as O
from .engine import SIG_CB, Engine

log = logging.getLogger("elkk")

CODEC_ENCODERS = {
    "h264": ["obs_nvenc_h264_tex", "obs_qsv11_v2", "obs_x264"],
    "hevc": ["obs_nvenc_hevc_tex", "obs_qsv11_hevc"],
    "av1": ["obs_nvenc_av1_tex", "obs_qsv11_av1", "ffmpeg_svt_av1"],
}
ENC_LABEL = {"obs_nvenc_h264_tex": "NVIDIA NVENC H.264", "obs_nvenc_hevc_tex": "NVIDIA NVENC HEVC",
             "obs_nvenc_av1_tex": "NVIDIA NVENC AV1", "obs_qsv11_v2": "Intel QuickSync H.264",
             "obs_qsv11_hevc": "Intel QuickSync HEVC", "obs_qsv11_av1": "Intel QuickSync AV1",
             "obs_x264": "Software x264", "ffmpeg_svt_av1": "Software SVT-AV1"}
STOP_TEXT = {0: "", -1: "Bad path: can't write to that folder.", -2: "Couldn't connect to the server.",
             -3: "Invalid stream path / key.", -4: "An error occurred.", -5: "Disconnected from the server.",
             -6: "The server doesn't support this encoder.", -7: "Disk full.", -8: "Encoding error (is the GPU busy?)"}


def available_encoders(eng: Engine, codec: str) -> list[str]:
    have = set(eng.types("encoder"))
    return [e for e in CODEC_ENCODERS.get(codec, []) if e in have]


def pick_encoder(eng: Engine, codec: str, want: str = "auto") -> str | None:
    if want not in ("auto", "cpu") and want in eng.types("encoder"):
        return want                     # picked by name: HEVC / AV1 were silently swapped for H.264 before
    have = available_encoders(eng, codec)
    if want == "cpu":
        return next((e for e in have if e in ("obs_x264", "ffmpeg_svt_av1")), None)
    return have[0] if have else (available_encoders(eng, "h264") or [None])[0]


def video_encoder_settings(enc_id: str, kbps: int, quality: str = "medium", fps: int = 60, keyint: int = 2,
                           rc: str = "VBR", light: bool = False, cq: int = 19) -> dict:
    if "nvenc" in enc_id:
        d = {"rate_control": rc, "bitrate": int(kbps), "max_bitrate": int(kbps * (1 if rc == "CBR" else 2.5)),
             "keyint_sec": keyint, "preset2": "p1" if light else "p5", "multipass": "disabled" if light else "qres",
             "tune": "hq", "bf": 0, "psycho_aq": True, "profile": "high"}
        if rc == "CQP":
            d["cqp"] = cq
        if "av1" in enc_id or "hevc" in enc_id:
            d["profile"] = "main"
        return d
    if "qsv" in enc_id:
        return {"rate_control": "CBR" if rc == "CBR" else "VBR", "bitrate": int(kbps), "keyint_sec": keyint,
                "target_usage": "speed" if light else "balanced"}
    if enc_id == "obs_x264":
        return {"rate_control": "CBR" if rc == "CBR" else "VBR", "bitrate": int(kbps), "keyint_sec": keyint,
                "preset": "ultrafast" if light else "veryfast", "profile": "high"}
    return {"bitrate": int(kbps), "keyint_sec": keyint}


class Output:
    """Base: owns one libobs output + encoders + signal hooks."""
    kind = "output"

    def __init__(self, eng: Engine, events: queue.Queue, name: str) -> None:
        self.eng, self.events, self.name = eng, events, name
        self.out = None
        self.venc = None
        self.aencs: list = []
        self.svc = None
        self._cbs: list = []
        self.last_error = ""

    # -- building blocks
    def make_video_encoder(self, enc_id: str, settings: dict, scaled: tuple[int, int] | None = None):
        L = self.eng.lib
        d = self.eng.new_data(settings)
        enc = L.obs_video_encoder_create(O.b(enc_id), O.b(f"{self.name} video"), d, None)
        self.eng.release_data(d)
        if not enc:
            raise RuntimeError(f"Encoder {enc_id} failed to initialise.")
        L.obs_encoder_set_video(enc, L.obs_get_video())
        v = self.eng.video
        if scaled and tuple(scaled) != (v.out_w, v.out_h):
            L.obs_encoder_set_scaled_size(enc, int(scaled[0]), int(scaled[1]))
            L.obs_encoder_set_gpu_scale_type(enc, v.scale)
        self.venc = enc
        return enc

    def make_audio_encoders(self, tracks: int = 1, kbps: int = 160) -> None:
        L = self.eng.lib
        for i in range(tracks):
            d = self.eng.new_data({"bitrate": kbps})
            enc = L.obs_audio_encoder_create(b"ffmpeg_aac", O.b(f"{self.name} audio {i + 1}"), d, i, None)
            self.eng.release_data(d)
            if not enc:
                raise RuntimeError("AAC encoder failed to initialise.")
            L.obs_encoder_set_audio(enc, L.obs_get_audio())
            self.aencs.append(enc)

    def hook(self, signal: str) -> None:
        """Forward a libobs output signal into the event queue."""
        L = self.eng.lib
        sh = L.obs_output_get_signal_handler(self.out)

        def cb(_p, cd, signal=signal):
            code = C.c_int64(O.cd_int(L, cd, b"code"))
            if signal == "stop":
                self.events.put((self.kind, "stopped", int(code.value)))
            elif signal == "start":
                self.events.put((self.kind, "started", 0))
            elif signal in ("starting", "stopping", "reconnect", "reconnect_success"):
                self.events.put((self.kind, signal, 0))
        c = SIG_CB(cb)
        self._cbs.append(c)
        L.signal_handler_connect(sh, O.b(signal), C.cast(c, O.P), None)

    def finish_build(self, oid: str, settings: dict | None, tracks: int, with_service=None) -> None:
        L = self.eng.lib
        d = self.eng.new_data(settings)
        self.out = L.obs_output_create(O.b(oid), O.b(self.name), d, None)
        self.eng.release_data(d)
        if not self.out:
            raise RuntimeError(f"Couldn't create the {oid} output.")
        L.obs_output_set_video_encoder(self.out, self.venc)
        for i, a in enumerate(self.aencs[:tracks]):
            L.obs_output_set_audio_encoder(self.out, a, i)
        if with_service:
            L.obs_output_set_service(self.out, with_service)
        for s in ("start", "stop"):
            self.hook(s)

    @property
    def active(self) -> bool:
        return bool(self.out and self.eng.lib.obs_output_active(self.out))

    def start(self) -> bool:
        ok = bool(self.out and self.eng.lib.obs_output_start(self.out))
        if not ok:
            self.last_error = O.s_(self.eng.lib.obs_output_get_last_error(self.out)) if self.out else ""
        return ok

    def stop(self, force: bool = False) -> None:
        if self.out:
            (self.eng.lib.obs_output_force_stop if force else self.eng.lib.obs_output_stop)(self.out)

    def destroy(self) -> None:
        L = self.eng.lib
        if self.out and self.active:
            L.obs_output_force_stop(self.out)
            for _ in range(100):
                if not self.active:
                    break
                time.sleep(0.05)
        if self.out:
            L.obs_output_release(self.out)
        for a in self.aencs:
            L.obs_encoder_release(a)
        if self.venc:
            L.obs_encoder_release(self.venc)
        if self.svc:
            L.obs_service_release(self.svc)
        self.out = self.venc = self.svc = None
        self.aencs = []
        self._cbs = []

    # stats
    def stats(self) -> dict:
        L = self.eng.lib
        if not self.out:
            return {"bytes": 0, "dropped": 0, "total": 0}
        return {"bytes": L.obs_output_get_total_bytes(self.out), "dropped": L.obs_output_get_frames_dropped(self.out),
                "total": L.obs_output_get_total_frames(self.out)}


class Recorder(Output):
    kind = "record"

    def build(self, path: Path, enc_id: str, enc_settings: dict, tracks: int = 1, fmt: str = "mkv",
              scaled=None, abitrate: int = 160) -> None:
        self.make_video_encoder(enc_id, enc_settings, scaled)
        self.make_audio_encoders(tracks, abitrate)
        if fmt in ("mp4", "mov"):
            oid, st = ("mp4_output" if fmt == "mp4" else "mov_output"), {"path": str(path)}
        else:
            oid = "ffmpeg_muxer"
            st = {"path": str(path), "muxer_settings": ""}
        self.finish_build(oid, st, tracks)
        self.path = path

    def pause(self, on: bool) -> bool:
        return False


YOUTUBE = "YouTube - RTMPS"
SERVERS = {YOUTUBE: "rtmps://a.rtmps.youtube.com:443/live2", "Facebook Live": "rtmps://rtmp-api.facebook.com:443/rtmp/"}


def fix_target(service: str, server: str) -> tuple[str, str]:
    """A service and server that can actually be sent to. Only Twitch can pick its own server ("auto"), and
    this app sends RTMP, so YouTube's HLS entry becomes RTMPS."""
    server = (server or "").strip()
    if (service or "").startswith("YouTube"):
        service = YOUTUBE
        if not server.lower().startswith(("rtmp://", "rtmps://")):
            server = SERVERS[YOUTUBE]
    elif service in SERVERS and server.lower() in ("", "auto"):
        server = SERVERS[service]
    return service, server


class Streamer(Output):
    kind = "stream"

    def build(self, service: str, server: str, key: str, enc_id: str, enc_settings: dict,
              abitrate: int = 160, scaled=None) -> None:
        L = self.eng.lib
        service, server = fix_target(service, server)
        proto = (server or "").lower().split("://")[0]
        self.make_video_encoder(enc_id, enc_settings, scaled)
        self.make_audio_encoders(1, abitrate)
        if proto in ("srt", "rist", "udp"):
            # SRT/RIST go through the mpegts muxer, the key is part of the URL (e.g. ?streamid=)
            url = server + (("&" if "?" in server else "?") + "streamid=" + key if key and proto == "srt" else "")
            self.finish_build("ffmpeg_mpegts_muxer", {"url": url}, 1)
            return
        if service and service not in ("Custom", "custom", ""):
            st = {"service": service, "server": server or "auto", "key": key}
            sid = b"rtmp_common"
        else:
            st = {"server": server, "key": key, "use_auth": False}
            sid = b"rtmp_custom"
        d = self.eng.new_data(st)
        self.svc = L.obs_service_create(sid, b"Elkk service", d, None)
        self.eng.release_data(d)
        # rtmp_output works for both rtmp:// and rtmps://
        self.finish_build("rtmp_output", None, 1, with_service=self.svc)
        L.obs_output_set_reconnect_settings(self.out, 20, 10)


class ReplayBuffer(Output):
    kind = "replay"

    def build(self, folder: Path, seconds: int, enc_id: str, enc_settings: dict, tracks: int = 1, ext: str = "mp4",
              scaled=None, max_mb: int = 1024, abitrate: int = 160) -> None:
        self.make_video_encoder(enc_id, enc_settings, scaled)
        self.make_audio_encoders(tracks, abitrate)
        st = {"directory": str(folder), "format": "Replay %CCYY-%MM-%DD %hh-%mm-%ss", "extension": ext,
              "max_time_sec": int(seconds), "max_size_mb": int(max_mb)}
        self.finish_build("replay_buffer", st, tracks)
        self.hook_saved()

    def hook_saved(self) -> None:
        L = self.eng.lib
        sh = L.obs_output_get_signal_handler(self.out)

        def cb(_p, cd):
            self.events.put(("replay", "saved", 0))
        c = SIG_CB(cb)
        self._cbs.append(c)
        L.signal_handler_connect(sh, b"saved", C.cast(c, O.P), None)

    def save(self) -> bool:
        L = self.eng.lib
        ph = L.obs_output_get_proc_handler(self.out)
        cd = O.CallData()
        ok = L.proc_handler_call(ph, b"save", C.byref(cd))
        O.cd_free(L, cd)
        return bool(ok)

    def last_path(self) -> str:
        L = self.eng.lib
        ph = L.obs_output_get_proc_handler(self.out)
        cd = O.CallData()
        L.proc_handler_call(ph, b"get_last_replay", C.byref(cd))
        out = O.cd_str(L, C.byref(cd), b"path")
        O.cd_free(L, cd)
        return out


class VirtualCam(Output):
    kind = "vcam"

    def build(self) -> None:
        L = self.eng.lib
        self.out = L.obs_output_create(b"virtualcam_output", b"Elkk virtual camera", None, None)
        if not self.out:
            raise RuntimeError("The virtual camera isn't available (module not installed).")
        for s in ("start", "stop"):
            self.hook(s)
