"""The note after an update and the changelog."""
from elkapp import __version__
from elkapp.changelog import CHANGES, since
from elkapp.settings import Store


def test_the_running_version_has_notes():
    assert CHANGES[0][0] == __version__


def test_only_what_is_new():
    assert [v for v, _ in since("1.2.5", "1.2.7")] == ["1.2.7", "1.2.6"]
    assert [v for v, _ in since("", "1.2.7")] == ["1.2.7"]
    assert since("1.2.7", "1.2.7") == []


def test_fresh_only_before_the_first_run(tmp_path):
    assert Store(tmp_path).fresh
    assert not Store(tmp_path).fresh
