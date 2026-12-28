"""The background program: the handoff of a recording, and when SpeechPad may leave the icon to it."""

import importlib.util
import json
import multiprocessing as mp
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from test_app import app, qt, say  # noqa: F401

from speechpad import packs
from speechpad import updater as updates
from speechpad.audio import RATE
from speechpad.engine import client
from speechpad.ui.window import Interface
from speechpad.win import autostart, tray

SOUND = (np.sin(np.arange(RATE) / 5) * 9000).astype(np.int16).tobytes()  # One second.


class Background:
    """Plays the other side of the pipe: it answers like `tray/src/pipe.rs`."""

    def __init__(self, state="recording", slot="hotkey", held=False, window=0, before=(), after=()):
        ours, self.theirs = mp.Pipe()
        self.handoff = tray.Handoff(ours)
        head = {"slot": slot, "window": window, "held": held, "state": state}
        self.got = []
        self.before, self.after = (b"S" + json.dumps(head).encode(), *before), after
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            for message in self.before:  # On Windows this waits for the reader.
                self.theirs.send_bytes(message)
            while True:
                self.got.append(self.theirs.recv_bytes())
                if self.got[-1] == b"R":
                    self.theirs.send_bytes(b"K")
                    for message in self.after:
                        if message == b"broken off":
                            self.theirs.close()
                            return
                        self.theirs.send_bytes(message)
                elif self.got[-1] == b"X":
                    self.theirs.send_bytes(b"P" + SOUND[:200])  # The rest of the buffer.
                    self.theirs.send_bytes(b"E")
        except (EOFError, OSError):
            self.got.append(b"closed")


def send(conn, *messages):
    """Write from a thread: on Windows a large message waits for its reader."""

    def run():
        try:
            for message in messages:
                conn.send_bytes(message)
        except OSError:  # It was refused and closed.
            pass

    threading.Thread(target=run, daemon=True).start()


def until(qt, condition):  # noqa: F811
    limit = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < limit
        qt.processEvents()
        time.sleep(0.005)


def test_a_recording_goes_on_after_the_handoff(app, qt):  # noqa: F811
    other = Background(before=[b"P" + SOUND[:20_000], b"P" + SOUND[20_000:]], after=[b"P" + SOUND])
    assert other.handoff.join()
    app.take_over(other.handoff)
    assert app.recording and not app._held
    until(qt, lambda: app.recorder.seconds >= 2)
    app.stop_recording()
    until(qt, lambda: b"closed" in other.got)
    assert other.got == [b"R", b"X", b"closed"]
    assert app.engine.requests[-1][0] == SOUND + SOUND + SOUND[:200]  # Nothing is lost and nothing comes twice.
    app.engine.result.emit(1, "salom", 2.0, 0.1)
    assert app.last.text


def test_a_short_recording_may_be_over_before_the_program_is_there(app):  # noqa: F811
    other = Background(before=[b"P" + SOUND, b"E"])
    assert other.handoff.join()
    app.take_over(other.handoff)
    assert not app.recording and app.engine.requests[-1][0] == SOUND
    other = Background(before=[b"P" + SOUND, b"C"])
    assert other.handoff.join()
    app.take_over(other.handoff)
    assert not app.recording and len(app.engine.requests) == 1 and "отменена" in app.notices[-1]


def test_the_end_may_come_between_the_handoff_and_the_hotkeys(app, qt):  # noqa: F811
    other = Background(before=[b"P" + SOUND], after=[b"E"])
    assert other.handoff.join()
    app.take_over(other.handoff)
    until(qt, lambda: app.engine.requests)
    assert not app.recording


def test_esc_belongs_to_the_background_program_until_its_recording_ends(app, qt, monkeypatch):  # noqa: F811
    other = Background(before=[b"P" + SOUND], after=[b"P" + SOUND])
    assert other.handoff.join()
    app.take_over(other.handoff)
    until(qt, lambda: app.recorder.seconds >= 2)
    active = []
    monkeypatch.setattr(app, "_watch_escape", lambda: active.append(app.recorder.active))
    other.theirs.send_bytes(b"C")
    until(qt, lambda: not app.recording)
    assert not app.engine.requests and "отменена" in app.notices[-1]
    assert active and not any(active)  # Esc is taken for something else only when it is free.


def test_a_held_second_hotkey(app, qt, monkeypatch):  # noqa: F811
    app.change(hotkey_mode="hold", hotkey2="Ctrl+Alt+R", hotkey2_output="raw")
    down = [True]
    monkeypatch.setattr(app.hotkey, "is_down", lambda: down[0])
    other = Background(slot="hotkey2", held=True, before=[b"P" + SOUND])
    assert other.handoff.join()
    app.take_over(other.handoff)
    assert app.recording and app.hotkey._last == (3, ord("R"))
    app._while_recording()
    assert app.recording
    down[0] = False
    app._while_recording()
    assert not app.recording and app._jobs[1].settings["output"] == "raw"


def test_a_lost_background_program_does_not_lose_the_speech(app, qt):  # noqa: F811
    other = Background(before=[b"P" + SOUND], after=[b"broken off"])
    assert other.handoff.join()
    app.take_over(other.handoff)
    until(qt, lambda: not app.recording)
    assert app.engine.requests[-1][0][: len(SOUND)] == SOUND and "отключён" in app.notices[-1]


def test_other_reasons_to_start(app, monkeypatch):  # noqa: F811
    pasted = []
    monkeypatch.setattr(app, "paste_last", lambda: pasted.append(1))
    other = Background(state="paste", slot="hotkey_paste")
    assert other.handoff.join()
    app.take_over(other.handoff)
    assert pasted and not app.recording
    other = Background(state="failed")  # The microphone did not open there: this program tries it itself.
    assert other.handoff.join()
    app.take_over(other.handoff)
    assert app.recording and app.recorder.seconds == 2
    app.cancel_recording()
    app.engine.model_ready = False
    other = Background(before=[b"P" + SOUND])
    assert other.handoff.join()
    app.take_over(other.handoff)
    assert app.needed and not app.recording


def test_only_a_real_name_of_a_pipe_is_used():
    good = "0123456789abcdef" * 2
    assert tray.token(["x", "--handoff", good]) == good
    for bad in ("", "x", good + "0", good.upper(), "..\\..\\server", "\\\\server\\pipe\\x", good + "\n"):
        assert tray.token(["x", "--handoff", bad]) == "" and tray.join(bad) is None
    assert tray.token(["x", "--handoff"]) == tray.token(["x", good]) == ""


@pytest.mark.parametrize(
    "messages",
    [
        [b"P123"],
        [b"S{}"],
        [b"S[]"],
        [b"S" + b"[" * 9000],
        [b"S" + json.dumps({"slot": "ai_url", "window": 0, "held": False, "state": "recording"}).encode()],
        [b"S" + json.dumps({"slot": "hotkey", "window": 2**70, "held": False, "state": "recording"}).encode()],
        [b"S" + json.dumps({"slot": "hotkey", "window": "1", "held": False, "state": "recording"}).encode()],
        [b"P" + bytes(40_000)],
        [],
    ],
)
def test_a_strange_other_side_is_refused(messages):
    ours, theirs = mp.Pipe()
    handoff = tray.Handoff(ours)
    send(theirs, *messages, *([b"K"] if messages and messages[0][:1] == b"P" else []))
    assert not handoff.join(0.2)


def test_a_recording_has_a_limit(monkeypatch):
    monkeypatch.setattr(tray, "_MOST", 5000)
    ours, theirs = mp.Pipe()
    send(theirs, *[b"P" + bytes(2000)] * 4)
    assert not tray.Handoff(ours).join(0.2)


class Successor:
    """Stands for the start of the background program."""

    def __init__(self):
        self.available, self.waiting, self.log = True, False, []

    def __getattr__(self, name):
        return lambda: self.log.append(name)


@pytest.fixture
def ui(app, qt):  # noqa: F811
    app.settings.update(wizard_done=True, check_updates=False)
    interface = Interface(qt, app)
    app.successor = Successor()
    interface.quit = lambda: app.successor.log.append("quit")
    interface.about_to_rest = lambda: app.successor.log.append("server")
    return interface


def test_the_program_leaves_when_nobody_uses_it(ui, app, qt, monkeypatch):  # noqa: F811
    monkeypatch.setattr(tray, "keep_clipboard", lambda: app.successor.log.append("clipboard"))
    app.used()
    assert app._rest_timer.isActive() and app._rest_timer.interval() == 15 * 60_000
    app.change(unload_minutes=5)
    assert app._rest_timer.interval() == 5 * 60_000
    app._unload_when_free()  # The model and the program leave together.
    assert app.successor.log == ["prepare"]
    app.successor.log.clear()
    app._rest_timer.start(1)
    until(qt, lambda: app.successor.log == ["prepare"])
    ui._successor_ready(True)
    assert app.successor.log == ["prepare", "clipboard", "server", "go", "quit"]
    assert app._closed and not app._rest_timer.isActive()


def test_never_means_never(ui, app):  # noqa: F811
    app.change(unload_minutes=0)
    assert not app._rest_timer.isActive()
    app.rest_wanted.emit()
    assert app.successor.log == []


def test_the_usual_icon_stays_without_the_background_program(ui, app):  # noqa: F811
    app.successor.available = False
    app.rest_wanted.emit()
    ui._successor_ready(False)
    assert app.successor.log == [] and not app._closed and not app._rest_timer.isActive()


@pytest.mark.parametrize(
    "reason", ["window", "recording", "wake", "files", "download", "update", "loading", "text", "ending"]
)
def test_the_program_stays_while_it_is_needed(ui, app, monkeypatch, reason):  # noqa: F811
    assert ui._can_rest()
    if reason == "window":
        ui.window.show()
    elif reason == "recording":
        app.start_recording()
    elif reason == "wake":
        app.settings["wake_enabled"] = True
    elif reason == "files":
        app.files.add([__file__])
    elif reason == "download":
        app.installer.current = packs.BASE.key
    elif reason == "update":
        app.updater.staging = Path("x")
    elif reason == "loading":
        app.engine.state = client.LOADING
    elif reason == "text":  # It exists nowhere else, and the key pastes it.
        app.settings.update(save_history=False, hotkey_paste="Ctrl+Alt+P")
        say(app, "salom")
    elif reason == "ending":
        app.engine.ending = True
    if reason != "ending":
        app.rest_wanted.emit()
        assert app.successor.log == [] and app._rest_timer.isActive()  # It looks again later.
    ui._successor_ready(True)  # The reason may also come while the other program starts.
    assert app.successor.log == ["dismiss"] and not app._closed
    ui.window.hide()


def test_a_background_program_that_does_not_start(qt, monkeypatch, tmp_path):  # noqa: F811
    bad, fine = "#!/bin/sh\nexit 3\n", "#!/bin/sh\necho ready\nread word\n"
    if sys.platform == "win32":
        bad, fine = "@exit 3\n", "@echo ready\n@set /p word=\n"
    for content, good in ((bad, False), (fine, True)):
        file = tmp_path / "tray.bat"
        file.write_text(content)
        file.chmod(0o755)
        monkeypatch.setattr(tray, "program", lambda file=file: file)
        successor, answers = tray.Successor(), []
        successor.ready.connect(answers.append)
        assert successor.available
        successor.prepare()
        until(qt, lambda answers=answers: answers)
        assert answers == [good] and successor.failed is not good
        if good:
            assert successor.waiting and successor.go() and not successor.waiting
    monkeypatch.setattr(tray, "program", lambda: tmp_path / "missing")
    successor.failed = False
    successor.prepare()
    assert successor.failed and not successor.available


def test_a_start_for_a_recording_shows_no_window(app, qt, monkeypatch):  # noqa: F811
    app.settings.update(wizard_done=True, check_updates=False)
    other = Background(before=[b"P" + SOUND])
    monkeypatch.setattr(tray, "join", lambda _: other.handoff if other.handoff.join() else None)
    ui = Interface(qt, app)
    ui.start("a" * 32)
    until(qt, lambda: app.recording)
    assert not ui.window.isVisible()
    app.cancel_recording()


def test_quit_in_the_middle_of_the_start(app, qt, monkeypatch):  # noqa: F811
    app.settings.update(wizard_done=True, check_updates=False)
    other = Background(before=[b"P" + SOUND, b"C", b"Q"])
    monkeypatch.setattr(tray, "join", lambda _: other.handoff if other.handoff.join() else None)
    ui, ended = Interface(qt, app), []
    ui.quit = lambda: ended.append(1)
    ui.start("a" * 32)
    until(qt, lambda: ended)
    assert not app.recording and not app.engine.requests


def test_the_shared_file_is_current():
    root = Path(__file__).parents[1]
    spec = importlib.util.spec_from_file_location("tray_data", root / "scripts/tray_data.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert (root / "tray/data.json").read_text(encoding="utf-8") == script.content(), "run scripts/tray_data.py"
    from speechpad import VERSION

    assert f'version = "{VERSION}"' in (root / "tray/Cargo.toml").read_text(encoding="utf-8")


def test_the_login_starts_the_small_program(monkeypatch, tmp_path):
    monkeypatch.setattr(tray, "program", lambda: None)
    assert autostart._command().endswith('" --tray')
    monkeypatch.setattr(tray, "program", lambda: tmp_path / tray.NAME)
    assert autostart._command() == f'"{tmp_path / tray.NAME}"'


def test_an_update_restarts_with_the_same_arguments(monkeypatch, tmp_path):
    started = []
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", "x")
    monkeypatch.setattr(updates.subprocess, "Popen", lambda command, **more: started.append((command, more["env"])))
    updates.restart(tmp_path, ["--handoff", "a"])
    command, environment = started[0]
    assert command[1:] == ["--updated", "--handoff", "a"] and "_PYI_APPLICATION_HOME_DIR" not in environment


def test_the_hotkey_for_formatting_comes_through_the_background_program(app, qt, monkeypatch):  # noqa: F811
    from speechpad.smart import service

    monkeypatch.setattr(service, "ready", lambda: True)
    asked = []
    monkeypatch.setattr(app.formatter, "ask", lambda *request: asked.append(request))
    app.change(smart_hotkey="Ctrl+Alt+F")
    text = " ".join(["Bugun havo juda yaxshi bo'ldi."] * 6)
    for slot, wanted in (("smart_hotkey", True), ("hotkey", False)):
        other = Background(slot=slot, before=[b"P" + SOUND], after=[b"E"])
        assert other.handoff.join()
        app.take_over(other.handoff)
        until(qt, lambda: app._jobs)
        assert next(iter(app._jobs.values())).smart is wanted
        app.engine.result.emit(len(app.engine.requests), text, 2.0, 0.1)
        assert bool(asked) is wanted
        app.cancel_formatting()
        asked.clear()
