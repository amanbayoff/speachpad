"""What only a real Windows can answer. The other systems skip this file."""

import sys

import pytest

from speechpad import connections
from speechpad.win import secret, volume

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")


def test_the_key_is_kept_by_windows(monkeypatch):
    monkeypatch.setattr(secret, "_TARGET", "SpeechPad/test")
    monkeypatch.setattr(secret, "_TARGETS", "SpeechPad/test/")
    assert secret.load() == ("", "")
    assert secret.save("sk-тест-123")
    assert secret.load()[0] == "sk-тест-123"
    assert not secret.save("x" * 5000)
    assert secret.save("sk-2", "c1", "https://a.example:443") and secret.save("sk-3", "c2", "https://b.example:443")
    assert secret.load("c1") == ("sk-2", "https://a.example:443")
    assert secret.save("", "c1") and secret.load("c1") == ("", "")
    assert secret.load("c2")[0] == "sk-3" and secret.load()[0] == "sk-тест-123"
    assert secret.save("", "c2") and secret.save("")
    assert secret.load() == ("", "")


def test_the_key_of_an_older_version_moves(monkeypatch):
    monkeypatch.setattr(secret, "_TARGET", "SpeechPad/test")
    monkeypatch.setattr(secret, "_TARGETS", "SpeechPad/test/")
    first = {"id": "c1", "name": "OpenAI", "url": "https://api.openai.com/v1", "model": "m", "prompt": ""}
    assert secret.save("sk-old")
    connections.move_old_key({"ai_connections": [first]})
    assert secret.load() == ("", "") and connections.key_of(first) == "sk-old"
    assert connections.key_of(first | {"url": "https://evil.example/v1"}) == ""
    connections.drop_key("c1")
    assert connections.key_of(first) == ""


def test_the_loudness_of_this_computer(tmp_path, monkeypatch):
    monkeypatch.setenv("SPEECHPAD_DATA", str(tmp_path))
    try:
        speaker = volume.Endpoint()
    except OSError as error:
        ducker = volume.Ducker()
        ducker.lower(20)  # Nothing to lower, and no crash.
        assert not ducker.lowered
        pytest.skip(f"no sound device: {error}")
    speaker.set(0.6)
    ducker = volume.Ducker()
    ducker.lower(50)
    assert speaker.get() == pytest.approx(0.3, abs=0.02)
    ducker.restore()
    assert speaker.get() == pytest.approx(0.6, abs=0.02)
    speaker.close()
