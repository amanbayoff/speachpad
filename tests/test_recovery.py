"""Nothing stops the next dictation: a closed window, an engine that hangs, a service that does not answer."""

import wave

import pytest
from fake_engine import run
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QLabel
from test_ai import Service, heard, online, service, wait_for, window  # noqa: F401
from test_app import FakeEngine, app, qt, say  # noqa: F401
from test_features import connect, until
from test_menu import menu, opened, pick  # noqa: F401
from test_selection import program  # noqa: F401

from speechpad import app as app_module
from speechpad import selection
from speechpad.assist import Row
from speechpad.engine import client
from speechpad.ui.answer import AnswerWindow, TextWindow
from speechpad.ui.window import Interface

pytestmark = pytest.mark.filterwarnings("error::pytest.PytestUnhandledThreadExceptionWarning")


def deleted(qt):  # noqa: F811
    """What the event loop of the program does with windows that were closed."""
    qt.processEvents()
    qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# The window of a task --------------------------------------------------------------------------------


@pytest.fixture
def windows_of_windows(monkeypatch):
    """Windows tells about the lost keyboard only after the window was hidden: until then Qt believes it is active."""
    hide = AnswerWindow.hide

    def late(self):
        self.isActiveWindow = lambda: True
        QApplication.instance().sendEvent(self, QEvent(QEvent.Type.WindowDeactivate))
        hide(self)

    monkeypatch.setattr(AnswerWindow, "hide", late)


@pytest.mark.parametrize("ends", ["used", "closed", "recording", "recognising"])
def test_a_closed_window_takes_no_more_dictations(online, qt, program, menu, window, ends, windows_of_windows):  # noqa: F811
    """Until 1.6.0 every dictation after the first own task went into a window that was deleted, and was lost."""
    opened(online, qt, menu)
    pick(online, qt, menu, "Своё задание…")
    shown = wait_for(qt, window, "write")
    if ends in ("recording", "recognising"):
        shown.mic.click()
        assert online.recording
        if ends == "recognising":
            shown.mic.click()
            assert online.status == "working"
        shown.leave.click()
    elif ends == "used":
        shown.order.setPlainText("salom yoz")
        shown.send.click()
        wait_for(qt, window, "ready").use.click()
    else:
        shown.leave.click()
    del shown
    deleted(qt)
    until(qt, lambda: not online.selection.busy)
    assert online.assist.hears is None
    if ends == "recognising":
        online.engine.result.emit(1, "kerak emas", 2.0, 0.1)
    assert online.status == "ready"
    program.pasted.clear()
    say(online, "oddiy gap")
    assert [text for text, *_ in program.pasted] == ["Oddiy gap "] and online.status == "ready"
    online.speak("en")
    heard(online, "yana bir gap")
    until(qt, lambda: len(program.pasted) == 2)
    assert program.pasted[-1][0] == "<Yana bir gap> " and online.status == "ready"


def test_a_receiver_that_fails_stops_nothing(app):  # noqa: F811
    def gone(*_):
        raise RuntimeError("Internal C++ object already deleted")

    states = []
    app.status_changed.connect(lambda: states.append(app.status))
    app.start_recording(done=gone)
    app.stop_recording()
    app.engine.result.emit(1, "bu gap yo'qolmaydi", 2.0, 0.1)
    assert states[-1] == "ready" and app.last.text == "bu gap yo'qolmaydi"
    say(app, "keyingi gap")
    assert app.last.text == "Keyingi gap" and states[-1] == "ready"


def test_a_failure_while_a_text_is_delivered(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app, "_deliver", lambda *_: 1 / 0)
    say(app, "bu gap yo'qolmaydi")
    assert app.status == "ready" and app.last.text.startswith("bu gap") and "скопировать" in app.notices[-1]


# Esc -------------------------------------------------------------------------------------------------


def dictate(app):  # noqa: F811
    app.toggle()
    app.toggle()
    assert app.status == "working"


def test_esc_ends_the_waiting_and_keeps_what_was_said(app, qt, program):  # noqa: F811
    dictate(app)
    app.hotkey.escape.emit()
    assert app.status == "ready" and app.engine.forgotten == [1] and "сохранена в истории" in app.notices[-1]
    row = app.history.search()[0]
    until(qt, lambda: app.history.audio_path(row))
    with wave.open(str(app.history.audio_path(row))) as file:
        assert file.getnframes() == 32_000 and file.getframerate() == 16_000
    app.engine.result.emit(1, "kech kelgan matn", 2.0, 0.1)
    assert not program.pasted and not app.last.text and app.history.get(row["id"])["text"] == ""
    assert not app.history.search(filled=True)
    app.hear_again()
    assert app.redoing == {row["id"]} and app.status == "ready"
    app.engine.file_done.emit(2, [("kech", 0, 1), ("matn", 1, 2)], 2.0)
    assert app.history.get(row["id"])["text"] == "Kech matn" and not app.unheard and app.last.text == "Kech matn"
    assert not program.pasted and app.history.total_words() == 2


def test_the_recording_of_the_engine_takes_the_place_of_ours(app, qt):  # noqa: F811
    dictate(app)
    path = app_module.Path(app.engine.requests[0][3])
    app.escape()
    row = app.history.search()[0]
    until(qt, lambda: app.history.audio_path(row))
    path.write_bytes(b"opus")
    app.engine.saved.emit(str(path))
    assert app.history.audio_path(app.history.get(row["id"])) == path
    assert [p.suffix for p in app.history.audio_dir.iterdir()] == [".ogg"] and app.history.size()[:2] == (1, 1)
    app.clear_history()
    assert app.history.empty() and not app.unheard


def test_without_a_history_nothing_is_written(app, program):  # noqa: F811
    app.change(save_history=False)
    dictate(app)
    app.escape()
    assert not list(app.history.audio_dir.iterdir()) and not app.history.search()
    assert "пока программа открыта" in app.notices[-1] and not app.may_rest
    app.hear_again()
    assert app.status == "working" and len(app.engine.requests[1][0]) == 64_000 and app.engine.requests[1][3] is None
    app.engine.result.emit(2, "qayta tanildi", 2.0, 0.1)
    assert app.last.text == "Qayta tanildi" and not program.pasted and not app.unheard
    assert not list(app.history.audio_dir.iterdir())


def test_an_engine_that_fails_loses_nothing(app, qt):  # noqa: F811
    from speechpad.ui.pages import HistoryPage, HomePage, UnheardBar

    home = HomePage(app)
    home.show()
    dictate(app)
    app.engine.failed.emit(1, "сбой")
    assert app.status == "ready" and app.unheard and "сбой" in app.notices[-1] and "истории" in app.notices[-1]
    again = home.findChild(UnheardBar).again
    assert again.isVisible() and again.isEnabled()
    page = HistoryPage(app)
    page.show()
    page.shown()
    assert "Эта запись ещё не распознана" in [w.text() for w in page.findChildren(QLabel)]
    app.drop_unheard()
    assert not again.isVisible()
    assert not app.unheard and len(app.history.search()) == 1
    say(app, "keyingi gap")
    assert app.last.text == "Keyingi gap"


def test_the_program_ends_while_it_recognises(app):  # noqa: F811
    dictate(app)
    folder = app.history.audio_dir
    app.close()
    assert [p.suffix for p in folder.iterdir()] == [".wav"]


# A service that is late ------------------------------------------------------------------------------


@pytest.fixture
def texts(online):  # noqa: F811
    found = []
    online.text_shown.connect(lambda *what: found.append(what))
    return found


def asked(app, qt, service, text):  # noqa: F811
    app.speak("en")
    heard(app, text)
    until(qt, lambda: service.seen)


def test_the_next_dictation_does_not_wait_for_the_service(online, qt, program, service, texts):  # noqa: F811
    service.go.clear()
    asked(online, qt, service, "birinchi")
    assert not program.pasted and online.status == "correcting" and not online.recognising
    say(online, "ikkinchi")
    assert [text for text, *_ in program.pasted] == ["Ikkinchi "]
    service.go.set()
    until(qt, lambda: texts)
    assert len(program.pasted) == 1 and texts[0][2] == "<Birinchi>" and texts[0][0] == "Перевод: Английский"
    assert online.last.text == "Ikkinchi" and online.status == "ready"
    assert {row["text"] for row in online.history.search()} == {"<Birinchi>", "Ikkinchi"}


def test_an_answer_for_another_window(online, qt, program, service, texts):  # noqa: F811
    service.go.clear()
    asked(online, qt, service, "birinchi")
    program.window = 7
    service.go.set()
    until(qt, lambda: texts)
    assert not program.pasted and online.last.text == "<Birinchi>" and not texts[0][4]


def test_an_answer_in_time_goes_to_its_place(online, qt, program, service, texts):  # noqa: F811
    asked(online, qt, service, "birinchi")
    until(qt, lambda: program.pasted)
    assert program.pasted[0][0] == "<Birinchi> " and not texts


@pytest.mark.parametrize("late", [False, True])
def test_a_failure_of_the_service_loses_no_text(online, qt, program, service, texts, late):  # noqa: F811
    service.codes = [401]
    service.go.clear()
    asked(online, qt, service, "birinchi")
    if late:
        program.window = 7
    service.go.set()
    until(qt, lambda: "ключ" in "".join(online.notices))
    assert ([t[2] for t in texts], [t for t, *_ in program.pasted]) == (
        (["Birinchi"], []) if late else ([], ["Birinchi "])
    )


def test_the_window_of_a_late_text(online, qt):  # noqa: F811
    window = TextWindow(online, "Перевод", "note", "one two", [])  # noqa: F811
    window.present()
    assert window.isVisible() and online.windows_with_text == 1 and not online.may_rest
    window.copy.click()
    assert qt.clipboard().text() == "one two"
    window.leave.click()
    assert online.windows_with_text == 0


# An engine that hangs --------------------------------------------------------------------------------


@pytest.fixture
def real(qt, tmp_path, monkeypatch, app):  # noqa: F811
    """The real client with a process that knows one sentence. It is watched much faster than usual."""
    app.close()
    folder = tmp_path / "engine"
    folder.mkdir()
    monkeypatch.setenv("SPEECHPAD_TEST_ENGINE", str(folder))
    monkeypatch.setattr(app_module, "Engine", client.Engine)
    monkeypatch.setattr(client.start, "engine", run)
    monkeypatch.setattr(client.packs, "installed", lambda pack: pack is client.packs.BASE)
    monkeypatch.setattr(client, "TICK_MS", 50)
    monkeypatch.setattr(client, "IDLE_SECONDS", 0.6)
    monkeypatch.setattr(client, "_ACTIVE", 0.02)
    made = app_module.App()
    made.folder, made.notices = folder, []
    made.notice.connect(lambda text, _: made.notices.append(text))
    made.settings.change(wizard_done=True, check_updates=False)
    yield made
    made.close()


def finished(app, qt, seconds=20):  # noqa: F811
    until(qt, lambda: not app.recording and not app.recognising and not app.asking, seconds)


def speak(app, qt):  # noqa: F811
    app.last.text = ""
    app.toggle()
    app.toggle()
    finished(app, qt)


def test_a_hung_engine_starts_anew_and_the_text_comes(real, qt, program):  # noqa: F811
    speak(real, qt)
    first = real.engine.pid
    (real.folder / "hang").write_text("1")
    speak(real, qt)
    assert real.last.text == "Oddiy gap" and real.engine.pid != first and not real.unheard and not real.notices
    speak(real, qt)
    assert real.last.text == "Oddiy gap" and real.status == "ready"
    assert (real.folder / "asked").read_text().split().count("dictate") == 4


def test_an_engine_that_hangs_twice(real, qt, program):  # noqa: F811
    speak(real, qt)
    (real.folder / "hang").write_text("2")
    speak(real, qt)
    assert not real.last.text and real.unheard and "не отвечает" in real.notices[-1] and real.status == "ready"
    until(qt, lambda: real.history.audio_path(real.history.get(real.unheard[0].row)))
    speak(real, qt)  # The next one works.
    assert real.last.text == "Oddiy gap"
    real.hear_again()
    until(qt, lambda: not real.unheard)
    assert real.last.text == "Yozilgan gap"


def test_esc_with_a_hung_engine(real, qt, program):  # noqa: F811
    speak(real, qt)
    (real.folder / "hang").write_text("1")
    real.toggle()
    real.toggle()
    until(qt, lambda: "dictate\ndictate" in (real.folder / "asked").read_text())
    real.escape()
    row = real.last.row
    assert real.status == "ready" and len(real.history.search()) == 2 and len(real.history.search(filled=True)) == 1
    until(qt, lambda: real.engine.state == client.UNLOADED)  # It is still looked after.
    speak(real, qt)
    assert real.last.text == "Oddiy gap" and real.last.row > row


def test_a_late_text_goes_nowhere(real, qt, program):  # noqa: F811
    speak(real, qt)
    program.pasted.clear()
    (real.folder / "late").touch()
    real.toggle()
    real.toggle()
    until(qt, lambda: (real.folder / "asked").read_text().count("dictate") == 2)
    real.escape()
    row = real.unheard[0].row
    until(qt, lambda: (real.history.get(row)["audio"] or "").endswith(".ogg"))
    assert not program.pasted and not real.history.get(row)["text"] and real.last.row < row
    assert real.engine._awaited == {} and not real.engine._timer.isActive()


def test_a_slow_engine_is_not_a_hung_one(monkeypatch):
    looks = iter([(1, 0.0, 0), *((1, n * 0.3, 0) for n in range(1, 41)), *((1, 12.0, n * 500) for n in range(1, 41))])
    monkeypatch.setattr(client.Pulse, "_look", staticmethod(lambda _: next(looks)))
    pulse = client.Pulse()
    pulse.speed = 2.0
    assert not any(pulse.stopped(1, 24.0, client.IDLE_SECONDS) for _ in range(81))  # It works, then it reads.
    monkeypatch.setattr(client.Pulse, "_look", staticmethod(lambda _: (1, 12.0, 20_000)))
    ticks = next(n for n in range(100) if pulse.stopped(1, 24.0, client.IDLE_SECONDS))
    assert 19 <= ticks <= 21


def test_an_engine_that_works_for_ever_is_stopped_too(monkeypatch):
    looks = iter((1, float(n), 0) for n in range(10_000))
    monkeypatch.setattr(client.Pulse, "_look", staticmethod(lambda _: next(looks)))

    def limit(speed, seconds):
        pulse = client.Pulse()
        pulse.speed = speed
        return next(n for n in range(5000) if pulse.stopped(1, seconds, 20.0))

    assert limit(0.1, 3.0) < 75 < limit(1.0, 24.0) < limit(3.0, 24.0)  # It fits the sound and the computer.


def test_loading_and_files_are_not_a_hung_engine(qt, monkeypatch):  # noqa: F811
    engine, asked = client.Engine(""), []
    monkeypatch.setattr(engine._pulse, "stopped", lambda pid, seconds, idle: asked.append(idle))
    engine._jobs, engine._awaited = {1: ("dictate", 1, b"", "uz", True, None)}, {1: 1.0}
    engine.state = client.LOADING
    engine._look_after()
    engine.state = client.READY
    engine._look_after()
    engine._jobs[2] = ("file", 2, "a.mp4", "uz", True)
    engine._look_after()
    assert asked == [client.LOAD_SECONDS, client.IDLE_SECONDS, client.FILE_SECONDS]


def test_nobody_waits_for_an_engine_that_was_unloaded(qt):  # noqa: F811
    engine, failed = client.Engine(""), []
    engine.failed.connect(lambda *what: failed.append(what[0]))
    engine._jobs = {1: ("dictate", 1, b"", "uz", True, None)}
    engine.unload()
    assert failed == [1] and not engine.busy


# Everything one after another ------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["fast", "slow", "failing", "silent"])
def test_twenty_tasks_and_dictations_in_a_row(real, qt, program, service, monkeypatch, kind):  # noqa: F811
    monkeypatch.setattr(app_module.works, "AGAIN_MS", 1)
    connect(real, service.url)
    monkeypatch.setattr(selection, "QUICK_SECONDS", 0.01)
    monkeypatch.setattr(selection, "BACK_SECONDS", 0.1)
    interface = Interface(qt, real)
    program.bring = lambda handle: setattr(program, "window", handle) or True
    monkeypatch.setattr(app_module.desktop, "bring", program.bring)
    service.reply = lambda system, text: "Javob"
    if kind == "silent":
        service.go.clear()
    if kind == "slow":
        service.wait = 0.05
    for number in range(20):
        if kind == "failing":
            service.codes = [500, 500, 500]
        program.window, program.pasted[:] = 5, []
        real.speak("ru")
        real.stop_recording()
        until(qt, lambda: not real._jobs)
        if kind == "silent":
            until(qt, lambda: real.asking)
        else:
            finished(real, qt)
            assert program.pasted[-1][0] == ("Oddiy gap " if kind == "failing" else "Javob ")
        speak_plainly(real, qt, program)
        real.assist.choose(Row("ai.ask", ""))
        until(qt, lambda: interface.answers)
        window = next(iter(interface.answers.values()))  # noqa: F811
        window.mic.click()
        window.mic.click()
        until(qt, lambda: not real._jobs)
        assert window.order.toPlainText() == "oddiy gap"
        if kind == "failing":
            service.codes = [500, 500, 500]
        window.send.click()
        if kind != "silent":
            until(qt, lambda shown=window: shown.talk.state in ("ready", "problem"))
        assert (window.talk.state == "ready") is (kind in ("fast", "slow"))
        window.use.click() if window.use.isVisible() else window.leave.click()
        window = None  # noqa: F811
        deleted(qt)
        until(qt, lambda: not real.selection.busy)
        program.window = 5
        speak_plainly(real, qt, program)
        assert real.assist.hears is None and not interface.answers, number
    if kind == "silent":
        real.escape()
        assert not real.asking
    assert real.status == "ready" and not interface.floating.isVisible()


def speak_plainly(app, qt, program):  # noqa: F811
    program.pasted.clear()
    app.toggle()
    app.toggle()
    until(qt, lambda: not app._jobs)
    assert [text for text, *_ in program.pasted] == ["Oddiy gap "]
