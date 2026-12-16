"""Twitch sign-in against a stand-in for Twitch: no network."""
import sys
import threading
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from elkapp import connect  # noqa: E402


class Twitch:
    def __init__(self, *token_answers):
        self.answers, self.calls = list(token_answers), []

    def __call__(self, url, form=None, headers=None):
        self.calls.append(url)
        if url.endswith("device"):
            return 200, {"device_code": "d", "user_code": "ABCD", "verification_uri": "https://www.twitch.tv/activate",
                         "interval": 1, "expires_in": 30}
        if url.endswith("token"):
            return self.answers.pop(0)
        if url.endswith("users"):
            return 200, {"data": [{"id": "7", "display_name": "Elk"}]}
        if "streams/key" in url:
            return 200, {"data": [{"stream_key": "live_7_x"}]}
        return 200, {}


class Instant(threading.Event):
    def wait(self, timeout=None):
        return self.is_set()


def test_key_is_fetched_and_the_token_revoked():
    t = Twitch((400, {"message": "authorization_pending"}), (200, {"access_token": "a"}))
    assert connect.twitch_finish(connect.twitch_start(t), Instant(), t) == ("Elk", "live_7_x")
    assert t.calls[-1].endswith("revoke")


def test_refusal_is_reported():
    t = Twitch((400, {"message": "authorization_declined"}))
    with pytest.raises(ValueError, match="declined"):
        connect.twitch_finish(connect.twitch_start(t), Instant(), t)


def youtube(streams):
    def call(url, form=None, headers=None):
        call.calls.append((url, form))
        if url == connect.GOOGLE_TOKEN:
            return 200, {"access_token": "a"}
        if "channels?" in url:
            return 200, {"items": [{"snippet": {"title": "Elk"}}]}
        if "liveStreams?" in url:
            return 200, {"items": streams}
        return 200, {}
    call.calls = []
    return call


CLIENT = {"client_id": "i", "client_secret": "s"}


def browser_answers(start, query):
    """What the browser does after sign-in: open the local page."""
    state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(start["verification_uri"]).query))["state"]

    def get():
        try:
            urllib.request.urlopen(f"{start['redirect']}/?state={state}&{query}", timeout=10).read()
        except OSError:
            pass
    threading.Thread(target=get, daemon=True).start()


def test_youtube_key_and_address():
    api = youtube([{"cdn": {"ingestionInfo": {"streamName": "k-1", "rtmpsIngestionAddress": "rtmps://y/live2"}}}])
    start = connect.youtube_start(CLIENT)
    browser_answers(start, "code=c")
    assert connect.youtube_finish(start, CLIENT, threading.Event(), api, limit=10) == ("Elk", "k-1", "rtmps://y/live2")
    assert api.calls[0][1]["code_verifier"] == start["verifier"] and api.calls[-1][0] == connect.GOOGLE_REVOKE


def test_youtube_without_a_key_says_what_to_do():
    start = connect.youtube_start(CLIENT)
    browser_answers(start, "code=c")
    with pytest.raises(ValueError, match="live streaming"):
        connect.youtube_finish(start, CLIENT, threading.Event(), youtube([]), limit=10)


def test_youtube_refused():
    start = connect.youtube_start(CLIENT)
    browser_answers(start, "error=access_denied")
    with pytest.raises(ValueError, match="not approved"):
        connect.youtube_finish(start, CLIENT, threading.Event(), youtube([]), limit=10)


def test_google_client_file(tmp_path):
    assert connect.google_client([tmp_path]) is None
    (tmp_path / "google_client.json").write_text('{"installed":{"client_id":"i","client_secret":"s"}}', "utf-8")
    assert connect.google_client([tmp_path]) == CLIENT


def test_cancel_stops_without_asking_twitch():
    t, cancel = Twitch(), Instant()
    cancel.set()
    assert connect.twitch_finish({"device_code": "d"}, cancel, t) is None
    assert not t.calls


def test_a_target_that_can_be_sent_to():
    from elkapp.outputs import SERVERS, YOUTUBE, fix_target
    assert fix_target("YouTube - RTMPS", "auto") == (YOUTUBE, SERVERS[YOUTUBE])          # was "bad path"
    assert fix_target("YouTube - HLS", "https://a.upload.youtube.com/x") == (YOUTUBE, SERVERS[YOUTUBE])
    assert fix_target("YouTube - RTMPS", "rtmps://b.example/live2") == (YOUTUBE, "rtmps://b.example/live2")
    assert fix_target("Facebook Live", "") == ("Facebook Live", SERVERS["Facebook Live"])
    assert fix_target("Twitch", "auto") == ("Twitch", "auto")
    assert fix_target("Custom", "rtmp://x/y") == ("Custom", "rtmp://x/y")
