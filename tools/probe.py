"""Developer probe: start libobs from an OBS install and list loaded modules/types."""
import ctypes as C
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from elkapp import obs as O

root = sys.argv[1] if len(sys.argv) > 1 else r"C:\Program Files\obs-studio"
pat = sys.argv[2] if len(sys.argv) > 2 else "core/%module%"
lib = O.Lib(os.path.join(root, "bin", "64bit"))
logs = []


@O.LOG_HANDLER_T
def logh(level, msg, args, p):
    buf = C.create_string_buffer(4096)
    C.cdll.msvcrt.vsnprintf(buf, 4095, msg, args) if False else None
    logs.append((level, msg))


os.chdir(os.path.join(root, "bin", "64bit"))
print("startup", lib.obs_startup(b"en-US", None, None))
ovi = O.VideoInfo(b"libobs-d3d11", 60, 1, 1920, 1080, 1920, 1080, O.VIDEO_NV12, 0, True, O.CS_709, O.RANGE_PARTIAL, O.SCALE_BICUBIC)
print("reset_video", lib.obs_reset_video(C.byref(ovi)))
oai = O.AudioInfo2(48000, O.SPK_STEREO, 0, False)
print("reset_audio", lib.obs_reset_audio2(C.byref(oai)))
R = root.replace(chr(92), "/")
O._SIGS.append(("obs_open_module", C.c_int, [O.P, O.c_char_p, O.c_char_p]))
O._SIGS.append(("obs_init_module", O.c_bool, [O.P]))
lib._sigs = {s[0]: s for s in O._SIGS}
for m in ("win-capture","win-wasapi","win-dshow","obs-ffmpeg","obs-nvenc","obs-x264","obs-outputs","rtmp-services","obs-filters","obs-transitions","text-freetype2","image-source","obs-text"):
    h = C.c_void_p()
    rc = lib.obs_open_module(C.byref(h), O.b(R + "/core/" + m + "/" + m), O.b(R + "/core/" + m + "/data"))
    ok = lib.obs_init_module(h) if rc == 0 else None
    print("module", m, rc, ok)
lib.obs_post_load_modules()
for name, fn in (("input", lib.obs_enum_input_types), ("filter", lib.obs_enum_filter_types),
                 ("transition", lib.obs_enum_transition_types), ("output", lib.obs_enum_output_types),
                 ("encoder", lib.obs_enum_encoder_types), ("service", lib.obs_enum_service_types)):
    ids, i = [], 0
    p = C.c_char_p()
    while fn(i, C.byref(p)):
        ids.append(p.value.decode())
        i += 1
    print(name, len(ids), ids)
