"""The text on the screen during a recording: it must never become a result."""

import types

import numpy as np
from test_app import app, qt, say  # noqa: F401

from speechpad.audio import RATE, Recorder
from speechpad.engine import client, worker
from speechpad.preview import MAX_CHARS, Preview
from speechpad.ui.glass import Roll


def record(seconds, value=0):
    recorder = Recorder()
    for _ in range(round(seconds * 20)):
        recorder._add(np.full(RATE // 20, value, dtype=np.int16))
    return recorder


def test_tail_of_a_recording():
    recorder = Recorder()
    assert len(recorder.tail(0, 100)[0]) == 0
    recorder._add(np.arange(10, dtype=np.int16))
    recorder._add(np.arange(10, 15, dtype=np.int16))
    assert recorder.tail(0, 100)[0].tolist() == list(range(15))
    samples, first = recorder.tail(8, 100)
    assert (samples.tolist(), first) == (list(range(8, 15)), 8)
    samples, first = recorder.tail(0, 4)
    assert (samples.tolist(), first) == ([11, 12, 13, 14], 11)
    assert len(recorder.tail(15, 100)[0]) == 0


def test_older_words_settle_and_are_not_recognised_again():
    preview = Preview(str)
    assert preview.next_samples(record(0.3)) == b""
    recorder = record(9)
    assert len(preview.next_samples(recorder)) == 9 * RATE * 2
    preview.update([("bir", 0.5, 1.0), ("ikki", 3.0, 4.0), ("uch", 5.0, 6.0), ("tort", 8.0, 8.9)])
    assert preview.text == "bir ikki uch tort"
    assert len(preview.next_samples(recorder)) == round(4.5 * RATE) * 2  # From the gap after "ikki".
    preview.update([("Uch", 0.5, 1.5), ("to'rt", 3.5, 4.4)])
    assert preview.text == "bir ikki uch to'rt"


def test_window_is_bounded():
    preview = Preview(str)
    assert len(preview.next_samples(record(60))) == 10 * RATE * 2
    preview.update([])
    assert preview.text == ""
    for _ in range(200):
        preview._asked = 10 * RATE
        preview.update([("so'zlar", 1.0, 2.0)])
    assert len(preview.text) <= MAX_CHARS + 10


def test_preview_is_shown_and_nothing_else_happens(app):  # noqa: F811
    say(app, "Birinchi matn")
    app.engine.state = client.READY
    words, before, typed = app.history.total_words(), len(app.history.search()), []
    app._type = lambda *data: typed.append(data)
    app.change(snippets=[{"phrase": "o'chir", "text": "X"}])
    app.toggle()
    assert app._preview_timer.isActive()
    app._ask_preview()
    number = app._preview_job
    assert number and not app.engine.busy
    app.engine.partial.emit(number, [("O'chir", 0.1, 0.5)], 0.1)  # A command is not carried out.
    assert app.preview == "O'chir"
    assert app._preview_timer.interval() == 900
    app._ask_preview()
    app.engine.partial.emit(app._preview_job, [("O'chirildi", 0.1, 0.5)], 2.0)
    assert app.preview == "O'chirildi"
    assert app._preview_timer.interval() == 4000
    assert (app.last.text, len(app.history.search()), app.history.total_words()) == ("Birinchi matn", before, words)
    assert not typed
    app.toggle()
    assert not app._preview_timer.isActive()
    assert app.preview == "O'chirildi"  # Stays until the real text is there.
    app.engine.result.emit(len(app.engine.requests), "Yakuniy matn", 2.0, 0.1)
    assert app.preview == ""
    assert app.last.text == "Yakuniy matn"
    assert [t[0] for t in typed] == ["Yakuniy matn"]


def test_final_request_has_the_whole_recording(app):  # noqa: F811
    app.engine.state = client.READY
    app.toggle()
    app._ask_preview()
    app.toggle()
    assert len(app.engine.requests[-1][0]) == 32_000 * 2


def test_escape_clears_the_preview_and_late_answers_are_ignored(app):  # noqa: F811
    app.engine.state = client.READY
    app.toggle()
    app._ask_preview()
    app.engine.partial.emit(app._preview_job, [("salom", 0.1, 0.5)], 0.1)
    app._ask_preview()
    late = app._preview_job
    assert app.preview == "salom"
    app.cancel_recording()
    assert app.preview == ""
    app.engine.partial.emit(late, [("salom", 0.1, 0.5)], 0.1)
    app.toggle()
    app.engine.partial.emit(late, [("salom", 0.1, 0.5)], 0.1)
    assert app.preview == ""


def test_preview_can_be_off_and_survives_a_crash(app):  # noqa: F811
    for off in ({"preview": False}, {"preview": True, "indicator": False}):
        app.change(**off)
        app.toggle()
        assert not app._preview_timer.isActive()
        app.cancel_recording()
    app.change(indicator=True)
    app.toggle()
    app._ask_preview()  # The model is not in memory yet.
    assert not app._preview_job and app._preview_timer.isActive()
    app.engine.state = client.READY
    app._ask_preview()
    app.engine.state = client.UNLOADED
    app.engine.state_changed.emit(client.UNLOADED)
    assert not app._preview_job and app._preview_timer.isActive()
    app.engine.state = client.READY
    app._ask_preview()
    notices = len(app.notices)
    app.engine.failed.emit(app._preview_job, "сбой")
    assert not app._preview_timer.isActive() and len(app.notices) == notices
    assert app.recording


def test_indicator_grows_with_the_text(app, qt):  # noqa: F811
    from speechpad.ui.window import Interface

    ui = Interface(qt, app)
    app.engine.state = client.READY
    ui.toast.show_text("Сообщение")
    app.toggle()
    small, bottom = ui.floating.size(), ui.floating.geometry().bottom()
    app._ask_preview()
    app.engine.partial.emit(app._preview_job, [("salom", i, i + 0.5) for i in range(90)], 0.1)
    assert ui.floating.height() > small.height() and ui.floating.width() > small.width()
    assert ui.floating.geometry().bottom() == bottom
    assert ui.floating.preview.text() == app.preview
    assert not ui.floating.geometry().intersects(ui.toast.geometry())
    app.cancel_recording()
    app.toggle()
    assert ui.floating.size() == small
    app.cancel_recording()
    ui.tray.hide()


def test_engine_client_sends_a_preview_only_when_free(qt, tmp_path, monkeypatch):  # noqa: F811
    engine = client.Engine(str(tmp_path))
    monkeypatch.setattr(engine, "load", lambda: None)
    assert engine.preview(b"", "uz", True) == 0
    engine.state = client.READY
    got = []
    engine.partial.connect(lambda *data: got.append(data))
    number = engine.preview(b"", "uz", True)
    assert number and not engine.busy
    engine._on_message(engine._generation, ("partial", number, [("a", 0, 1)], 0.1))
    assert got == [(number, [("a", 0, 1)], 0.1)]
    engine.dictate(b"", "uz", True, None)
    assert engine.preview(b"", "uz", True) == 0


def test_worker_answers_with_words_and_positions():
    sent = []
    server = worker.Worker(types.SimpleNamespace(send=sent.append), ".")
    word = types.SimpleNamespace(text="salom", start=0.5, end=1.0)
    server._segmenter = types.SimpleNamespace(split=lambda blocks: [(2.0, np.concatenate(list(blocks)))])
    server._recognizer = types.SimpleNamespace(recognize=lambda *_: [word])
    server._handle(("preview", 7, bytes(RATE * 2), "uz", True))
    assert sent[0][:3] == ("partial", 7, [("salom", 2.5, 3.0)])


def test_long_text_keeps_the_newest_words_on_screen(app):  # noqa: F811
    roll = Roll(2)
    roll.resize(440, 40)
    text = " ".join(f"soz{number}" for number in range(120))
    roll.setText(text)
    assert len(roll.lines) > 2
    assert roll.visible_lines()[-1].endswith("soz119")
    assert " ".join(roll.lines) == text
    roll.setText("")
    assert roll.visible_lines() == []
