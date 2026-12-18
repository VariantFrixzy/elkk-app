from elkapp import autoset as A

BIG = {"cpu": "Ryzen 7", "threads": 16, "ram_gb": 32, "gpus": ["NVIDIA GeForce RTX 3060"], "gpu_kinds": ["nvidia"]}
OFFICE = {"cpu": "Core i3", "threads": 4, "ram_gb": 8, "gpus": ["Intel(R) UHD Graphics"], "gpu_kinds": ["intel"]}


def rec(hw, up, kind="ethernet", **kw):
    return A.recommend(hw, {"up": up, "kind": kind, "ping": 20, "wifi": kw.pop("wifi", {})}, **kw)


def test_fast_pc_and_fast_line_gets_1080p60():
    r = rec(BIG, 30)
    assert (r["video"]["out_w"], r["video"]["out_h"], r["video"]["fps"]) == (1920, 1080, 60)
    assert r["output"]["stream_bitrate"] == 8000 and r["output"]["preset"] == "quality" and r["clips"]["quality"] == "high"


def test_slow_upload_lowers_picture_not_below_what_it_can_send():
    r = rec(BIG, 3)
    assert r["video"]["out_h"] <= 720 and r["output"]["stream_bitrate"] <= 3000 * 0.7 + 1
    r = rec(BIG, 0.8)
    assert r["video"]["out_h"] <= 480 and any("very low" in n for n in r["notes"])


def test_weak_pc_without_a_graphics_card_stays_small():
    r = rec(OFFICE, 50)
    assert r["video"]["out_h"] <= 720 and r["video"]["fps"] == 30 and r["output"]["preset"] == "speed" and r["clips"]["res"] == "720"


def test_wifi_cuts_bitrate_and_warns():
    wired, wifi = rec(BIG, 12), rec(BIG, 12, "wifi", wifi={"signal": 90})
    assert wifi["output"]["stream_bitrate"] < wired["output"]["stream_bitrate"]
    assert any("network cable" in n for n in wifi["notes"])
    weak = rec(BIG, 12, "wifi", wifi={"signal": 40})
    assert weak["output"]["stream_bitrate"] < wifi["output"]["stream_bitrate"] and any("weak" in n for n in weak["notes"])


def test_service_caps_and_unknown_speed():
    assert rec(BIG, 100, service="Facebook Live")["output"]["stream_bitrate"] <= 4000
    assert rec(BIG, 100, service="YouTube - RTMPS")["output"]["stream_bitrate"] <= 9000
    r = A.recommend(BIG, {"up": None, "kind": "ethernet"})
    assert any("did not finish" in n for n in r["notes"]) and r["output"]["stream_bitrate"] > 0


def test_goals_move_one_step():
    q, b, s = rec(OFFICE, 50, goal="quality"), rec(OFFICE, 50), rec(OFFICE, 50, goal="smooth")
    order = lambda r: (r["video"]["out_h"], r["video"]["fps"])  # noqa: E731
    assert order(q) >= order(b) >= order(s)


def test_apply_changes_only_what_differs_and_sets_server():
    profile = {"video": {"out_w": 1280, "out_h": 720, "fps": 30, "scale": "bicubic"}, "output": {"stream_bitrate": 6000}, "stream": {"server": ""}}
    r = rec(BIG, 30)
    done = A.apply(profile, r, {"url": "rtmp://live.example/app", "name": "X", "ms": 9})
    assert profile["video"]["out_w"] == 1920 and profile["video"]["scale"] == "bicubic" and profile["stream"]["server"] == "rtmp://live.example/app"
    assert any(d.startswith("video.out_w") for d in done) and A.apply(profile, r, {"url": "rtmp://live.example/app"}) == []


def test_parse_wlan_and_gpu_kind():
    txt = "    State                  : connected\n    Radio type             : 802.11ac\n    Band                   : 5 GHz\n    Receive rate (Mbps)    : 866.7\n    Signal                 : 83%\n"
    w = A.parse_wlan(txt)
    assert w == {"connected": True, "signal": 83, "rate": 866.7, "radio": "802.11ac", "band": "5 GHz"}
    assert A.parse_wlan("")["connected"] is False
    assert A.gpu_kind("NVIDIA GeForce GTX 1650") == "nvidia" and A.gpu_kind("AMD Radeon RX 6600") == "amd" and A.gpu_kind("AMD Radeon(TM) Graphics") == "amd-igpu"
    assert A.gpu_kind("Intel(R) Arc(TM) A750") == "intel-arc" and A.gpu_kind("Intel(R) UHD Graphics 630") == "intel"


def test_twitch_pick_uses_fastest(monkeypatch):
    import io
    import json
    import urllib.request
    data = {"ingests": [{"name": "A (1)", "url_template": "rtmp://a.example/app/{stream_key}"}, {"name": "B (2)", "url_template": "rtmp://b.example/app/{stream_key}"}]}

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: R(json.dumps(data).encode()))
    monkeypatch.setattr(A, "tcp_ms", lambda h, p, tries=3, timeout=1.6: {"a.example": 80.0, "b.example": 12.0}[h])
    best = A.best_twitch_ingest()
    assert best == {"name": "B", "url": "rtmp://b.example/app", "ms": 12}
