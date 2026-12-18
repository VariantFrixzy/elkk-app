"""Auto settings: look at this PC and its internet connection and pick video settings and a stream server to match.

Nothing runs until the person presses the button. The speed test sends and receives some throw-away test data with
speed.cloudflare.com, and the Twitch server list comes from ingest.twitch.tv. No account, no personal data.
`recommend()` is pure (numbers in, settings out) so it can be tested without a PC or a network.
"""
from __future__ import annotations

import ctypes as C
import json
import logging
import os
import re
import socket
import statistics
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("elkk")

# (width, height, fps, lowest sensible bitrate in kbit/s, highest useful bitrate)
LADDER = [(1920, 1080, 60, 6000, 9000), (1920, 1080, 30, 4500, 6000), (1280, 720, 60, 4500, 6000),
          (1280, 720, 30, 2500, 4500), (854, 480, 30, 1200, 2500), (640, 360, 30, 700, 1200)]
SERVICE_CAP = {"twitch": 8000, "youtube": 20000, "facebook": 4000}      # kbit/s a service accepts / recommends


def _ps(cmd: str, timeout: float = 15) -> str:
    if sys.platform != "win32":
        return ""
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True, text=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), encoding="utf-8", errors="replace")
        return r.stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _json(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return None


# ------------------------------------------------------------------ this PC
def ram_gb() -> float:
    if sys.platform != "win32":
        return 0.0

    class MS(C.Structure):
        _fields_ = [("l", C.c_ulong), ("load", C.c_ulong), ("total", C.c_ulonglong), ("avail", C.c_ulonglong), ("pt", C.c_ulonglong), ("pa", C.c_ulonglong),
                    ("vt", C.c_ulonglong), ("va", C.c_ulonglong), ("ve", C.c_ulonglong)]
    m = MS()
    m.l = C.sizeof(MS)
    C.windll.kernel32.GlobalMemoryStatusEx(C.byref(m))
    return round(m.total / 1024 ** 3, 1)


def gpu_kind(name: str) -> str:
    n = name.lower()
    if "nvidia" in n or "geforce" in n or "rtx" in n or "gtx" in n or "quadro" in n:
        return "nvidia"
    if "amd" in n or "radeon" in n:
        return "amd-igpu" if re.search(r"radeon\(tm\) graphics|radeon graphics|vega \d+ graphics", n) else "amd"
    if "intel" in n:
        return "intel-arc" if "arc" in n else "intel"
    return "other"


def probe_hardware() -> dict:
    cpu = ""
    d = _json(_ps("Get-CimInstance Win32_Processor | Select-Object -First 1 Name,NumberOfCores,NumberOfLogicalProcessors | ConvertTo-Json -Compress"))
    if isinstance(d, dict):
        cpu = str(d.get("Name") or "").strip()
    g = _json(_ps("Get-CimInstance Win32_VideoController | Select-Object Name | ConvertTo-Json -Compress")) or []
    gpus = [str(x.get("Name") or "") for x in (g if isinstance(g, list) else [g]) if isinstance(x, dict)]
    gpus = [n for n in gpus if n and "basic render" not in n.lower() and "remote" not in n.lower() and "virtual" not in n.lower()]
    return {"cpu": cpu or "Unknown CPU", "threads": os.cpu_count() or 4, "ram_gb": ram_gb(), "gpus": gpus, "gpu_kinds": [gpu_kind(n) for n in gpus]}


# ------------------------------------------------------------------ the connection
def parse_wlan(text: str) -> dict:
    """`netsh wlan show interfaces` -> {'connected': bool, 'signal': int, 'rate': float, 'radio': str, 'band': str}."""
    def f(label: str) -> str:
        m = re.search(rf"^\s*{label}\s*:\s*(.+)$", text, re.I | re.M)
        return m.group(1).strip() if m else ""
    state = f("State").lower()
    sig = re.sub(r"\D", "", f("Signal"))
    rate = re.search(r"[\d.]+", f(r"Receive rate \(Mbps\)") or "")
    return {"connected": state == "connected", "signal": int(sig) if sig else 0, "rate": float(rate.group()) if rate else 0.0,
            "radio": f("Radio type"), "band": f("Band")}


def connection_kind() -> dict:
    """Which adapter carries the internet: 'wifi', 'ethernet' or 'unknown', plus Wi-Fi signal details."""
    alias = _ps("(Get-NetRoute -DestinationPrefix 0.0.0.0/0 | Sort-Object RouteMetric | Select-Object -First 1).InterfaceAlias").strip()
    ad = _json(_ps("Get-NetAdapter -Physical | Where-Object Status -eq 'Up' | Select-Object Name,MediaType,LinkSpeed | ConvertTo-Json -Compress")) or []
    ad = ad if isinstance(ad, list) else [ad]
    mine = next((a for a in ad if isinstance(a, dict) and a.get("Name") == alias), None)
    kind = "unknown"
    if mine:
        kind = "wifi" if "802.11" in str(mine.get("MediaType", "")) else "ethernet"
    wifi = parse_wlan(subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, errors="replace",
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout) if sys.platform == "win32" and kind in ("wifi", "unknown") else {}
    if kind == "unknown" and wifi.get("connected"):
        kind = "wifi"
    return {"kind": kind, "link": str((mine or {}).get("LinkSpeed", "")), "wifi": wifi}


def tcp_ms(host: str, port: int, tries: int = 3, timeout: float = 1.6) -> float | None:
    best = None
    for _ in range(tries):
        t = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout):
                pass
        except OSError:
            continue
        ms = (time.perf_counter() - t) * 1000
        best = ms if best is None else min(best, ms)
    return best


def speed_test(timeout: float = 15) -> dict:
    """Download and upload speed in Mbit/s and latency in ms, or None for a part that failed."""
    out: dict = {"down": None, "up": None, "ping": None}
    pings = [tcp_ms("speed.cloudflare.com", 443, 1) for _ in range(5)]
    pings = [p for p in pings if p]
    if pings:
        out["ping"] = round(statistics.median(pings), 1)
    try:
        t = time.perf_counter()
        with urllib.request.urlopen(urllib.request.Request("https://speed.cloudflare.com/__down?bytes=8000000", headers={"User-Agent": "ElkkStudio"}), timeout=timeout) as r:
            n = len(r.read())
        out["down"] = round(n * 8 / (time.perf_counter() - t) / 1e6, 1)
    except Exception as e:  # noqa: BLE001
        log.info("download test failed: %s", e)
    try:
        body = os.urandom(5_000_000)
        t = time.perf_counter()
        urllib.request.urlopen(urllib.request.Request("https://speed.cloudflare.com/__up", data=body, method="POST",
                                                      headers={"User-Agent": "ElkkStudio", "Content-Type": "application/octet-stream"}), timeout=timeout).read()
        out["up"] = round(len(body) * 8 / (time.perf_counter() - t) / 1e6, 1)
    except Exception as e:  # noqa: BLE001
        log.info("upload test failed: %s", e)
    return out


def best_twitch_ingest(timeout: float = 6) -> dict | None:
    """The Twitch server with the quickest connection from here: {'name', 'url', 'ms'} or None."""
    try:
        with urllib.request.urlopen(urllib.request.Request("https://ingest.twitch.tv/ingests", headers={"User-Agent": "ElkkStudio"}), timeout=timeout) as r:
            data = json.loads(r.read(2_000_000))
        servers = [i for i in data.get("ingests", []) if str(i.get("url_template", "")).startswith("rtmp")]
    except Exception as e:  # noqa: BLE001
        log.info("twitch ingest list failed: %s", e)
        return None

    def probe(i: dict):
        m = re.match(r"rtmps?://([^/:]+)(?::(\d+))?", i["url_template"])
        return (tcp_ms(m.group(1), int(m.group(2) or 1935), 2), i) if m else (None, i)
    with ThreadPoolExecutor(24) as ex:
        res = [r for r in ex.map(probe, servers[:120]) if r[0] is not None]
    if not res:
        return None
    ms, i = min(res, key=lambda r: r[0])
    return {"name": re.sub(r"\s*\(\d+\)\s*$", "", str(i.get("name", ""))), "url": i["url_template"].replace("/{stream_key}", ""), "ms": round(ms)}


# ------------------------------------------------------------------ the decision (pure)
def encode_power(hw: dict) -> int:
    """How big a picture this PC can encode while a game runs: 3 = 1080p60, 2 = 1080p30 or 720p60, 1 = 720p30, 0 = 480p."""
    kinds = hw.get("gpu_kinds") or []
    t = int(hw.get("threads") or 4)
    if any(k in ("nvidia", "amd", "intel-arc") for k in kinds):
        return 3                                    # a graphics card has a hardware video encoder that barely loads the game
    if "intel" in kinds or "amd-igpu" in kinds:
        return 2 if t >= 8 else 1
    return 3 if t >= 16 else 2 if t >= 10 else 1 if t >= 6 else 0


def recommend(hw: dict, net: dict, service: str = "twitch", goal: str = "balanced") -> dict:
    """{'video': {...}, 'output': {...}, 'clips': {...}, 'notes': [...]} for this PC and connection. goal: balanced | quality | smooth."""
    notes: list[str] = []
    svc = "twitch" if "twitch" in service.lower() else "youtube" if "youtube" in service.lower() else "facebook" if "facebook" in service.lower() else "other"
    up = net.get("up")
    kind = (net.get("kind") or "unknown")
    wifi = net.get("wifi") or {}
    if up is None:
        up = 5.0
        notes.append("The upload speed test did not finish, so I assumed a modest connection (5 Mbit/s).")
    share = 0.7                                          # leave room for the game, voice chat and spikes
    if kind == "wifi":
        share = 0.5 if int(wifi.get("signal") or 100) >= 70 else 0.35
        notes.append("You are on Wi-Fi. A network cable is steadier for streaming: Wi-Fi speed jumps around, and that makes streams stutter.")
        if wifi.get("signal") and int(wifi["signal"]) < 60:
            notes.append(f"Your Wi-Fi signal is weak ({wifi['signal']}%). Move closer to the router for a smoother stream.")
    if (net.get("ping") or 0) > 120:
        share *= 0.85
        notes.append("Your connection has high latency, so I picked a lower bitrate to avoid drops.")
    budget = int(up * 1000 * share)
    budget = min(budget, SERVICE_CAP.get(svc, 8000))
    power = encode_power(hw)
    max_rung = {3: 0, 2: 1, 1: 3, 0: 4}[power] if goal != "quality" else {3: 0, 2: 0, 1: 2, 0: 3}[power]
    if goal == "smooth":
        max_rung = min(len(LADDER) - 1, max_rung + 1)
    pick = len(LADDER) - 1
    for i, (w, h, fps, lo, hi) in enumerate(LADDER):
        if i >= max_rung and budget >= lo:
            pick = i
            break
    w, h, fps, lo, hi = LADDER[pick]
    kbps = max(500, min(budget, hi))
    if budget < LADDER[-1][3]:
        notes.append("Your upload speed is very low. Streaming will be rough; recording and clips are not affected.")
    gpu = "graphics card" if any(k in ("nvidia", "amd", "intel-arc") for k in hw.get("gpu_kinds") or []) else "processor"
    notes.append(f"Streaming at {w}x{h} {fps} fps, {kbps // 1000 if kbps % 1000 == 0 else kbps / 1000:g} Mbit/s, encoded by your {gpu}.")
    rec_res = "1080" if power >= 2 else "720"
    rec_fps = 60 if power >= 3 else 30
    return {
        "video": {"out_w": w, "out_h": h, "fps": fps},
        "output": {"encoder": "auto", "stream_bitrate": kbps, "audio_bitrate": 160 if kbps >= 2500 else 128, "rate_control": "CBR", "keyint": 2,
                   "preset": "quality" if gpu == "graphics card" else "speed", "rec_quality": "high" if power >= 2 else "medium"},
        "clips": {"res": rec_res, "fps": rec_fps, "quality": "high" if power >= 3 and float(hw.get("ram_gb") or 0) >= 16 else "medium", "encoder": "auto"},
        "notes": notes,
    }


def apply(profile: dict, rec: dict, server: dict | None = None) -> list[str]:
    """Write a recommendation into a profile dict; returns what changed, in words."""
    changed: list[str] = []
    for section in ("video", "output", "clips"):
        for k, v in rec[section].items():
            cur = profile.setdefault(section, {}).get(k)
            if cur != v:
                profile[section][k] = v
                changed.append(f"{section}.{k}: {cur} -> {v}")
    if server and server.get("url"):
        st = profile.setdefault("stream", {})
        if st.get("server") != server["url"]:
            changed.append(f"stream.server: {st.get('server') or 'auto'} -> {server['url']}")
            st["server"] = server["url"]
    return changed
