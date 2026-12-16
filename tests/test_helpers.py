"""Unit tests for the pure helpers (no libobs, no Qt). Run: .venv\\Scripts\\python -m pytest -q"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from elkapp import clips, editor, settings, winutil  # noqa: E402
from elkapp.core import fmt_name  # noqa: E402


def test_bitrate_scales_with_resolution_fps_and_codec():
    a = clips.bitrate("source", 30, "h264", "high", height=1080)
    b = clips.bitrate("source", 60, "h264", "high", height=1080)
    c = clips.bitrate("source", 60, "hevc", "high", height=1080)
    assert b > a and c < b
    assert clips.bitrate("source", 60, "h264", "high", custom_mbps=40) == 40000
    assert clips.bitrate("source", 60, "h264", "high", custom_mbps=9999) == 150000


def test_unique_path(tmp_path):
    p = tmp_path / "a.mp4"
    assert clips.unique_path(p) == p
    p.write_bytes(b"x")
    assert clips.unique_path(p).name == "a (2).mp4"
    (tmp_path / "a (2).mp4").write_bytes(b"x")
    assert clips.unique_path(p).name == "a (3).mp4"


def test_clean_exe_rejects_paths_and_junk():
    assert clips.clean_exe(r'"C:\Games\Foo Bar\game.exe"') == "game.exe"
    assert clips.clean_exe("notexe") == ""
    assert clips.clean_exe("a;b.exe") == ""


def test_scaled_size_never_upscales():
    assert clips.scaled_size("720", (1920, 1080)) == (1280, 720)
    assert clips.scaled_size("1080", (1920, 1080)) is None
    assert clips.scaled_size("1440", (1920, 1080)) is None


def test_kind_of():
    assert clips.kind_of(Path("a.PNG")) == "image"
    assert clips.kind_of(Path("a.gif")) == "gif"
    assert clips.kind_of(Path("a.mp3")) == "audio"
    assert clips.kind_of(Path("a.mkv")) == "video"


def test_parse_hotkey():
    mods, vk = winutil.parse_hotkey("<alt>+<shift>+<f10>")
    assert vk == 0x79 and mods & winutil.MOD["alt"] and mods & winutil.MOD["shift"]
    assert winutil.parse_hotkey("") is None or winutil.parse_hotkey("")[1] == 0


def test_dpapi_round_trip():
    token = settings.protect("secret-stream-key")
    assert "secret" not in token
    assert settings.unprotect(token) == "secret-stream-key"


def test_safe_name_and_fmt_name():
    assert settings.safe_name('a<b>:c/"d"') == "abcd"
    assert settings.safe_name("...", "x") == "x"
    assert fmt_name("%CCYY-%MM-%DD", 86400 * 400).startswith("19")
    assert "/" not in fmt_name("a/b")


def test_store_stream_key_is_encrypted_on_disk(tmp_path):
    st = settings.Store(tmp_path)
    st.set_stream_key("live_abc123")
    st.save()
    raw = "".join(p.read_text("utf-8", "ignore") for p in tmp_path.rglob("*.json"))
    assert "live_abc123" not in raw
    assert settings.Store(tmp_path).stream_key() == "live_abc123"


def test_editor_build_makes_filter_graph(tmp_path):
    probes = {"a.mp4": {"duration": 20.0, "w": 1920, "h": 1080, "fps": 60.0, "audio": True}}
    spec = {"segments": [{"src": "a.mp4", "in": 2, "out": 8, "speed": 2.0}], "aspect": "9:16", "res": 720, "fps": 30,
            "titles": [{"text": "hi", "start": 0, "end": 2}], "format": "mp4"}
    inputs, filt, dur, size = editor.build(spec, probes, tmp_path)
    assert inputs and any("a.mp4" in x for x in inputs)
    assert abs(dur - 3.0) < 0.2                      # 6 s at 2x
    assert size[0] < size[1]                         # portrait
    assert any("drawtext" in x or "atempo" in x for x in filt)


def test_tiktok_paste_sorting():
    from elkapp.ui.settingsui import sort_paste
    assert sort_paste(' rtmp://push.tiktokcdn.com/game/ ') == ('server', 'rtmp://push.tiktokcdn.com/game/')
    assert sort_paste('stream-123456?expire=1&sign=ab') == ('key', 'stream-123456?expire=1&sign=ab')
    assert sort_paste('https://tiktok.com/live') == ('', '')
    assert sort_paste('two words here') == ('', '')


def test_monitor_ids_follow_position_not_order(monkeypatch):
    """The Clips screen list and libobs list monitors in different orders: match them by desktop position."""
    from types import SimpleNamespace
    from elkapp import winutil
    from elkapp.clips import Clips
    monkeypatch.setattr(winutil, "monitors", lambda: [{"x": 0, "y": 0}, {"x": -1080, "y": -595}])
    choices = [("B: 1080x1920 @ -1080,-595", "b"), ("A: 1920x1080 @ 0,0 (Primary Monitor)", "a")]
    fake = SimpleNamespace(core=SimpleNamespace(engine=SimpleNamespace(property_choices=lambda *a: choices)))
    assert Clips.monitor_ids(fake) == ["a", "b"]
