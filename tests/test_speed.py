"""Work that is not repeated, and proof that nothing is missed because of that."""

from datetime import date, timedelta

import numpy as np
from test_app import app, qt, say  # noqa: F401

from speechpad import app as app_module
from speechpad import packs
from speechpad.audio import RATE, Recorder
from speechpad.ui import theme


def test_the_disk_is_not_asked_again_and_again(tmp_path, monkeypatch):
    monkeypatch.setenv("SPEECHPAD_MODELS", str(tmp_path))
    pack = packs.Pack("base", "1", "", (packs.Item("cpu", 3, ""),))
    looked, now = [], [100.0]
    complete = packs._complete
    monkeypatch.setattr(packs, "_complete", lambda p: looked.append(p) or complete(p))
    monkeypatch.setattr(packs.time, "monotonic", lambda: now[0])
    packs._known.clear()
    assert not any(packs.installed(pack) for _ in range(50))
    assert len(looked) == 1
    monkeypatch.setattr(packs.net, "fetch", lambda _urls, path, *_: path.write_bytes(b"abc"))
    packs.install(pack)
    assert packs.installed(pack)  # At once, not some seconds later.
    (tmp_path / "cpu").unlink()  # An antivirus did it.
    now[0] += packs.FRESH_SECONDS + 1
    assert not packs.installed(pack)
    packs.install(pack)
    assert packs.installed(pack)
    packs.remove(pack)
    assert not packs.installed(pack)
    packs._known.clear()


def test_an_icon_is_drawn_once(qt):  # noqa: F811
    one = theme.icon_pixmap("mic", "#123456", 44)
    assert theme.icon_pixmap("mic", "#123456", 44).cacheKey() == one.cacheKey()
    others = [("stop", "#123456", 44), ("mic", "#123457", 44), ("mic", "#123456", 43), ("mic", "#123456", 44, True)]
    assert all(theme.icon_pixmap(*other).cacheKey() != one.cacheKey() for other in others)


def test_length_of_a_recording(monkeypatch):
    recorder = Recorder()
    assert recorder.seconds == 0
    for _ in range(3):
        recorder._add(np.ones(RATE // 2, dtype=np.int16))
    assert recorder.seconds == 1.5
    assert len(recorder.stop()) == 1.5 * RATE
    assert recorder.seconds == 0 and len(recorder.tail(0, 100)[0]) == 0
    recorder._add(np.ones(RATE, dtype=np.int16))  # A late block of the sound card.
    monkeypatch.setenv("SPEECHPAD_FAKE_MIC", "x")
    monkeypatch.setattr("speechpad.audio._FakeStream", lambda *_: object())
    recorder.start()
    assert recorder.seconds == 0


def test_only_the_level_and_the_time_follow_the_microphone(app, qt):  # noqa: F811
    from speechpad.ui.window import Interface

    ui = Interface(qt, app)
    home, changes = ui.window.page("home"), []
    app.toggle()
    app.status_changed.connect(lambda: changes.append(1))
    app._while_recording()
    assert ui.floating.time.text() == "00:02" and "00:02" in home.status.text()
    app.recorder._add(np.full(RATE, 9000, dtype=np.int16))
    app._while_recording()
    assert ui.floating.time.text() == "00:03" and "00:03" in home.status.text()
    assert home.mic.recording and home.mic.level == app.recorder.level > 0.5
    assert not changes
    old = ui.floating.dot.styleSheet()
    app.change(theme="dark" if theme.colors["red"] == theme.LIGHT["red"] else "light")
    assert ui.floating.dot.styleSheet() != old  # The colours of the new theme come at once.
    app.change(indicator=False)
    assert not ui.floating.isVisible()
    app.stop_recording()
    assert changes and not home.mic.recording and "00:0" not in home.status.text()
    app.change(theme="system")


def test_the_history_is_cleaned_once_a_day(app, monkeypatch):  # noqa: F811
    cleaned = []
    monkeypatch.setattr(app.history, "clean_up", lambda *days: cleaned.append(days))
    say(app, "bir")
    say(app, "ikki")
    assert not cleaned  # The start of the program did it.
    tomorrow = type("Tomorrow", (date,), {"today": classmethod(lambda _: date.today() + timedelta(days=1))})
    monkeypatch.setattr(app_module, "date", tomorrow)
    say(app, "uch")
    say(app, "tort")
    assert len(cleaned) == 1
    app.change(text_days=30)
    assert cleaned[-1][1] == 30
