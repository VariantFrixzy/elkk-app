import json

from elkapp import link


def test_follows_the_hub_file(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert link.pending("studio") == (None, 0)
    d = tmp_path / "ElkHub"
    d.mkdir()
    (d / "link.json").write_text(json.dumps({"rev": 2, "studio": "Stream", "tweaks": "FPS"}))
    assert link.pending("studio") == ("Stream", 2)
    link.ack("studio", 2)
    assert link.pending("studio") == (None, 2)
    (d / "link.json").write_text(json.dumps({"rev": 3, "studio": ""}))
    assert link.pending("studio") == ("", 3)
    (d / "link.json").write_text("{bad")
    assert link.pending("studio") == (None, 0)
