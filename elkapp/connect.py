"""Sign in with a streaming service and fetch the stream key, so nobody has to copy it.

No password passes through this app: the user signs in on the service's own page. The sign-in token is used once to
read the key and is revoked straight away; only the key is kept (encrypted, with the other stream settings).
Twitch uses its device code flow, YouTube the desktop-app flow (browser, answer page on this PC, PKCE).
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

TWITCH_CLIENT_ID = "1k2h0r8ml11qsdgskdhvapascm7n97"      # public: it names the app, it grants nothing
TWITCH_SCOPE = "channel:read:stream_key"
ID = "https://id.twitch.tv/oauth2/"
HELIX = "https://api.twitch.tv/helix/"


def _call(url: str, form: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = urllib.parse.urlencode(form).encode() if form is not None else None
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "Elkk-Studio", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        body, status = e.read(), e.code
    try:
        return status, json.loads(body) if body else {}
    except ValueError:
        return status, {}


GOOGLE_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE = "https://oauth2.googleapis.com/revoke"
YOUTUBE = "https://www.googleapis.com/youtube/v3/"


def google_client(folders: list[Path] | None = None) -> dict | None:
    """{client_id, client_secret} of the desktop app registered with Google; None if this copy came without it."""
    for folder in folders or [Path(sys.executable).parent, Path(__file__).parent]:
        try:
            got = json.loads((folder / "google_client.json").read_text("utf-8"))["installed"]
            return {"client_id": got["client_id"], "client_secret": got["client_secret"]}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


class _Answer(HTTPServer):
    """The page Google sends the browser back to, on this PC only."""

    def __init__(self, state: str) -> None:
        super().__init__(("127.0.0.1", 0), _AnswerPage)
        self.state, self.code, self.error = state, "", ""
        self.timeout = .5


class _AnswerPage(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
        if q.get("state") != self.server.state:          # favicon, or not our sign-in
            self.send_error(404)
            return
        self.server.code, self.server.error = q.get("code", ""), q.get("error", "")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        text = "Signed in. You can close this tab and go back to Elkk Studio." if self.server.code else "Not signed in."
        self.wfile.write(f"<!doctype html><title>Elkk Studio</title><p>{text}</p>".encode())

    def log_message(self, *_a) -> None:     # the request line holds the code: keep it out of logs
        pass


def youtube_start(client: dict) -> dict:
    """Opens the answer page; {verification_uri, ...} for the browser. youtube_finish closes it."""
    verifier = secrets.token_urlsafe(64)
    server = _Answer(secrets.token_urlsafe(24))
    redirect = f"http://127.0.0.1:{server.server_port}"
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    url = GOOGLE_AUTH + "?" + urllib.parse.urlencode({
        "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": GOOGLE_SCOPE,
        "code_challenge": challenge, "code_challenge_method": "S256", "state": server.state})
    return {"verification_uri": url, "server": server, "verifier": verifier, "redirect": redirect}


def youtube_finish(start: dict, client: dict, cancel: threading.Event, call=_call,
                   limit: float = 600) -> tuple[str, str, str] | None:
    """Wait for the browser. (channel name, stream key, server address), or None if cancelled."""
    server = start["server"]
    end = time.monotonic() + limit
    try:
        while not (server.code or server.error):
            if cancel.is_set():
                return None
            if time.monotonic() > end:
                raise ValueError("The sign-in ran out of time. Try again.")
            server.handle_request()
    finally:
        server.server_close()
    if server.error:
        raise ValueError("Google sign-in was not approved." if server.error == "access_denied" else server.error)
    status, got = call(GOOGLE_TOKEN, {**client, "code": server.code, "code_verifier": start["verifier"],
                                      "grant_type": "authorization_code", "redirect_uri": start["redirect"]})
    if status != 200 or not got.get("access_token"):
        raise ValueError(got.get("error_description") or f"Google answered with error {status}.")
    return _youtube_key(got["access_token"], call)


def _youtube_key(token: str, call) -> tuple[str, str, str]:
    head = {"Authorization": f"Bearer {token}"}

    def ask(path: str) -> list:
        status, got = call(YOUTUBE + path, None, head)
        if status != 200:
            raise ValueError((got.get("error") or {}).get("message") or f"YouTube answered with error {status}.")
        return got.get("items") or []

    try:
        channel = ask("channels?part=snippet&mine=true")
        if not channel:
            raise ValueError("That Google account has no YouTube channel.")
        for stream in ask("liveStreams?part=cdn&mine=true&maxResults=50"):
            info = (stream.get("cdn") or {}).get("ingestionInfo") or {}
            address = info.get("rtmpsIngestionAddress") or info.get("ingestionAddress")
            if info.get("streamName") and address:
                return channel[0]["snippet"]["title"], info["streamName"], address
        raise ValueError("This channel has no stream key yet. Turn on live streaming in YouTube Studio "
                         "(Create > Go live), then connect again.")
    finally:
        try:
            call(GOOGLE_REVOKE, {"token": token})
        except OSError:
            pass                            # it expires by itself


def twitch_start(call=_call) -> dict:
    """{device_code, user_code, verification_uri, interval, expires_in}. Raises OSError or ValueError."""
    status, got = call(ID + "device", {"client_id": TWITCH_CLIENT_ID, "scopes": TWITCH_SCOPE})
    if status != 200 or not str(got.get("verification_uri", "")).startswith("https://www.twitch.tv/"):
        raise ValueError(got.get("message") or "Twitch did not start the sign-in.")
    return got


def twitch_finish(start: dict, cancel: threading.Event, call=_call) -> tuple[str, str] | None:
    """Wait for the user to approve in the browser. (channel name, stream key), or None if cancelled."""
    wait, left = max(1, int(start.get("interval", 5))), int(start.get("expires_in", 1800))
    while left > 0:
        if cancel.wait(wait):
            return None
        left -= wait
        status, got = call(ID + "token", {"client_id": TWITCH_CLIENT_ID, "scopes": TWITCH_SCOPE,
                                          "device_code": start["device_code"],
                                          "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        if status == 200:
            return _twitch_key(got["access_token"], call)
        message = str(got.get("message", ""))
        if message == "slow_down":
            wait += 5
        elif message != "authorization_pending":
            raise ValueError(message or f"Twitch answered with error {status}.")
    raise ValueError("The sign-in ran out of time. Try again.")


def _twitch_key(token: str, call) -> tuple[str, str]:
    head = {"Authorization": f"Bearer {token}", "Client-Id": TWITCH_CLIENT_ID}
    try:
        status, got = call(HELIX + "users", None, head)
        if status != 200 or not got.get("data"):
            raise ValueError("Twitch did not say which channel signed in.")
        user = got["data"][0]
        status, got = call(HELIX + "streams/key?" + urllib.parse.urlencode({"broadcaster_id": user["id"]}), None, head)
        if status != 200 or not got.get("data") or not got["data"][0].get("stream_key"):
            raise ValueError(got.get("message") or "Twitch did not send a stream key.")
        return user.get("display_name") or user.get("login", ""), got["data"][0]["stream_key"]
    finally:
        try:
            call(ID + "revoke", {"client_id": TWITCH_CLIENT_ID, "token": token})
        except OSError:
            pass                            # it expires by itself
