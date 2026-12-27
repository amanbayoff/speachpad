"""The window must go on whatever a driver, another program or the disk does."""

import faulthandler
import sys
import threading
import time

import pytest
from _pytest.faulthandler import fault_handler_stderr_fd_key
from PySide6.QtCore import QAbstractEventDispatcher, QByteArray, QEvent, QObject, QTimer, Signal
from PySide6.QtWidgets import QWidget
from test_app import app, engine, qt  # noqa: F401

from speechpad import audio, packs, watch
from speechpad.engine import client
from speechpad.ui.frame import Dialog
from speechpad.win import desktop


class Dispatcher(QObject):
    awake = Signal()
    aboutToBlock = Signal()  # noqa: N815


@pytest.fixture
def traces(tmp_path, monkeypatch, request):
    monkeypatch.setenv("SPEECHPAD_DATA", str(tmp_path))
    monkeypatch.setattr(watch, "_file", None)
    yield tmp_path / "crash.log"
    faulthandler.cancel_dump_traceback_later()
    # As pytest had it: else a crash in a later test would leave no trace at all.
    faulthandler.enable(request.config.stash[fault_handler_stderr_fd_key])


def test_a_frozen_window_leaves_a_trace(qt, traces):  # noqa: F811
    dispatcher = Dispatcher()
    watching = watch.Watch(dispatcher, limit=0.3)
    for _ in range(20):  # Many events in a row are not a frozen window.
        dispatcher.awake.emit()
        time.sleep(0.03)
    dispatcher.aboutToBlock.emit()
    time.sleep(0.6)
    assert watching.frozen == 0 and not traces.read_text("utf-8")
    dispatcher.awake.emit()
    time.sleep(1)
    dispatcher.aboutToBlock.emit()
    time.sleep(0.4)
    assert watching.frozen == 1
    assert "test_freeze.py" in traces.read_text("utf-8")


@pytest.mark.skipif(sys.platform != "win32", reason="Elsewhere Qt sends these signals in another order")
def test_the_real_event_loop_is_watched(qt, traces):  # noqa: F811
    watching = watch.Watch(QAbstractEventDispatcher.instance(), limit=0.5)
    QTimer.singleShot(200, lambda: time.sleep(1.5))
    QTimer.singleShot(2500, qt.quit)
    qt.exec()
    assert watching.frozen == 1
    assert "test_freeze.py" in traces.read_text("utf-8")


def test_a_driver_that_keeps_the_microphone(monkeypatch):
    monkeypatch.setattr(audio, "CLOSE_SECONDS", 0.1)
    monkeypatch.delenv("SPEECHPAD_FAKE_MIC", raising=False)
    release = threading.Event()
    stream = type("Stream", (), {"stop": lambda _: release.wait(5), "close": lambda _: None})()
    recorder = audio.Recorder()
    recorder._stream = stream
    recorder._add(b"\1\0" * 1600)
    began = time.monotonic()
    assert len(recorder.stop()) == 1600  # What was said is not lost.
    assert time.monotonic() - began < 1
    with pytest.raises(audio.MicrophoneError):
        recorder.start()
    release.set()


def test_only_useful_formats_of_the_clipboard_are_copied():
    asked = []

    class Slow:
        def formats(self):
            return ["text/plain", "text/html", 'application/x-qt-windows-mime;value="Embed Source"']

        def data(self, name):
            asked.append(name)
            return QByteArray(b"text")

    saved = desktop.backup(Slow())
    assert bytes(saved.data("text/plain")) == b"text" and saved.hasHtml()
    assert not any("Embed" in name for name in asked)
    assert desktop.backup(None).formats() == []


def test_the_window_does_not_wait_for_the_engine(qt):  # noqa: F811
    done = []

    class Process:
        def join(self, _):
            time.sleep(0.5)
            done.append(1)

        def is_alive(self):
            return False

    engine = client.Engine("")  # noqa: F811
    engine._process, engine._conn = Process(), type("Conn", (), {"close": lambda _: None})()
    began = time.monotonic()
    engine.unload()
    assert time.monotonic() - began < 0.3 and engine.state == client.UNLOADED
    engine.unload(wait=True)  # Also waits for a process that was given up before.
    assert done


def test_the_chosen_model_or_the_other_one(engine):  # noqa: F811
    assert engine.cpu_pack is None
    engine.have.add("lite")
    assert engine.model_ready and engine.cpu_pack is packs.LITE  # The chosen one is not there.
    engine.have.add("base")
    assert engine.cpu_pack is packs.BASE
    engine.state, engine.device, engine.light = client.READY, "cpu", False
    assert not engine._outdated
    engine.set_model("lite")
    assert engine.cpu_pack is packs.LITE and engine._outdated


def test_a_downloaded_model_is_used(app):  # noqa: F811
    app.installer.finished.emit("lite")
    assert app.settings["model"] == "lite"
    app.installer.finished.emit("base")
    assert app.settings["model"] == "base"


def test_the_light_model_shares_the_small_files():
    names = [{i.name for i in pack.items} for pack in (packs.BASE, packs.LITE)]
    assert len(names[0] & names[1]) == 7
    assert packs.LITE.size < 540 << 20


def test_a_closed_dialog_is_deleted(qt):  # noqa: F811
    parent = QWidget()
    for _ in range(3):
        dialog = Dialog(parent, "x")
        QTimer.singleShot(0, dialog.reject)
        dialog.exec()
    qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # The event loop of the program does it itself.
    assert not parent.findChildren(Dialog)
