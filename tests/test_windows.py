"""What only a real Windows can answer. The other systems skip this file."""

import sys

import pytest

from speechpad.win import secret, volume

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")


def test_the_key_is_kept_by_windows(monkeypatch):
    monkeypatch.setattr(secret, "_TARGET", "SpeechPad/test")
    assert secret.load() == ""
    assert secret.save("sk-тест-123")
    assert secret.load() == "sk-тест-123"
    assert not secret.save("x" * 5000)
    assert secret.save("")
    assert secret.load() == ""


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
