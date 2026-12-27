"""Weak and unusual computers: little memory, an old processor, a full disk, a folder nobody may write into."""

import importlib.util
import logging
import os
import signal
import sqlite3
import time
from pathlib import Path

import numpy as np
import pytest
from test_app import app, qt, say  # noqa: F401

from speechpad import computer, packs, trouble
from speechpad.config import DEFAULTS, Settings
from speechpad.engine import asr, client, mapped, vad, worker

GB = 2**30


@pytest.fixture
def machine(monkeypatch):
    def become(memory: float, cores: int, free: float = 0.5):
        info = type("Memory", (), {"total": int(memory * GB), "available": int(free * GB), "percent": 50})
        monkeypatch.setattr(computer.psutil, "virtual_memory", lambda: info)
        monkeypatch.setattr(computer.psutil, "cpu_count", lambda logical=True: cores * 2 if logical else cores)

    monkeypatch.delenv("SPEECHPAD_LITTLE_MEMORY", raising=False)
    return become


@pytest.mark.parametrize(
    ("memory", "cores", "changed"),
    [
        (2, 2, {"preview": False, "unload_minutes": 5}),
        (3.9, 4, {"preview": False, "unload_minutes": 5}),
        (16, 2, {"preview": False}),
        (7.8, 4, {}),
    ],
)
def test_a_weak_computer_starts_with_lighter_settings(machine, tmp_path, memory, cores, changed):
    machine(memory, cores)
    settings = Settings(tmp_path / "settings.json")
    assert dict(settings) == {**DEFAULTS, **changed}
    settings.change(preview=True, unload_minutes=30)  # A choice of the person is stronger.
    assert (Settings(settings.path)["preview"], Settings(settings.path)["unload_minutes"]) == (True, 30)


def test_nothing_changes_for_who_already_has_settings(machine, tmp_path):
    machine(16, 8)
    Settings(tmp_path / "settings.json").save()
    machine(2, 1)
    assert dict(Settings(tmp_path / "settings.json")) == DEFAULTS


def test_the_light_model_brings_a_light_preview_only_in_the_wizard(app):  # noqa: F811
    app.installer.finished.emit(packs.LITE.key)
    assert (app.settings["model"], app.settings["preview"]) == ("lite", False)
    app.change(preview=True, wizard_done=True)
    app.installer.finished.emit(packs.LITE.key)
    assert app.settings["preview"]


@pytest.mark.parametrize(
    ("memory", "free", "spare"), [(2, 1.9, False), (3.9, 3, False), (7.8, 1.5, False), (7.8, 3, True), (16, 10, True)]
)
def test_only_spare_memory_is_used_for_speed(machine, monkeypatch, memory, free, spare):
    machine(memory, 4, free)
    assert computer.spare_memory() is spare
    monkeypatch.setenv("SPEECHPAD_LITTLE_MEMORY", "1")
    assert not computer.spare_memory()


def test_threads(machine):
    for cores, threads in ((1, 1), (2, 2), (4, 4), (6, 5), (10, 8), (16, 8)):
        machine(8, cores)
        assert worker.threads_for_this_cpu() == threads


def test_a_long_recording_is_not_copied_at_once():
    pcm = np.arange(-20_000, 20_000, dtype=np.int16)
    parts = list(worker.sound(pcm))
    assert max(map(len, parts)) == worker.BLOCK and worker.BLOCK % vad.HOP == 0
    assert (np.concatenate(parts) == pcm.astype(np.float32) / 32768).all()
    assert list(worker.sound(pcm[:0])) == []


def test_exit_codes_are_explained():
    assert "SSE4.2" in trouble.explain(0xC000001D) and "SSE4.2" in trouble.explain(-signal.SIGILL)
    assert "SSE4.2" in trouble.explain(0xC000001D - 2**32)  # The same number with a sign.
    assert "заново" in trouble.explain(0xC0000135) and "памяти" in trouble.explain(0xC0000017)
    assert trouble.explain(None) == trouble.explain(0) == trouble.explain(1) == trouble.explain(-15) == ""


def illegal(*_args) -> None:
    os.kill(os.getpid(), signal.SIGILL)


def cut_off(*_args) -> None:
    os._exit(1)


@pytest.mark.skipif(os.name == "nt", reason="uses signals")
@pytest.mark.parametrize(("end", "words", "tries"), [(illegal, "SSE4.2", 1), (cut_off, "остановился", 2)])
def test_an_engine_that_cannot_run_says_why(qt, monkeypatch, end, words, tries):  # noqa: F811
    monkeypatch.setattr(client.start, "engine", end)
    monkeypatch.setattr(client.Engine, "_choose", lambda self, quiet=False: "cpu")
    engine, failed, broken, starts = client.Engine("nowhere"), [], [], []
    engine.failed.connect(lambda _, text: failed.append(text))
    engine.broken.connect(broken.append)
    engine.state_changed.connect(lambda state: starts.append(state) if state == client.LOADING else None)

    def wait(condition):
        limit = time.monotonic() + 20
        while not condition():
            assert time.monotonic() < limit
            qt.processEvents()
            time.sleep(0.01)

    engine.dictate(b"\0\0", "uz", True, None)
    wait(lambda: failed)
    assert words in failed[0] and len(starts) == tries  # An impossible instruction is not tried again.
    engine.load()  # Nobody waits for a text, but the person must learn that it does not work.
    wait(lambda: broken)
    assert words in broken[0]


def test_a_folder_without_the_right_to_write(tmp_path, monkeypatch):
    source = tmp_path / "model.onnx"
    source.write_bytes(mapped._message(7, []))

    def refuse(*_args, **_kwargs):
        raise PermissionError(13, "read-only")

    monkeypatch.setattr(Path, "write_bytes", refuse)
    assert mapped.mapped(source) is None  # The model is loaded in the usual way.
    monkeypatch.undo()
    (tmp_path / "model.onnx.mapped").write_bytes(b"not a model")
    os.utime(tmp_path / "model.onnx.mapped", (time.time() + 9, time.time() + 9))
    monkeypatch.setattr(Path, "unlink", refuse)
    assert asr.Recognizer._mapped_encoder(source, 1) is None  # A damaged file that cannot be deleted either.


def test_a_full_disk_does_not_stop_a_dictation(app, monkeypatch):  # noqa: F811
    def full(*_args, **_kwargs):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(app.history, "add", full)
    shown = []
    app.result_ready.connect(shown.append)
    say(app, "salom")
    assert shown and app.last.text and "место" in app.notices[-1] and app.status == "ready"
    monkeypatch.setattr(Path, "write_text", lambda *_a, **_k: (_ for _ in ()).throw(OSError(28, "No space")))
    app.change(theme="dark")
    assert app.settings["theme"] == "dark"


def test_a_log_that_cannot_be_written(tmp_path, monkeypatch):
    from speechpad import watch

    used = {}
    monkeypatch.setattr(logging, "basicConfig", lambda **values: used.update(values))
    watch.start_log(tmp_path / "missing folder" / "a.log", "app")
    assert isinstance(used["handlers"][0], logging.NullHandler)
    watch.start_log(tmp_path / "a.log", "app")
    assert isinstance(used["handlers"][0], logging.FileHandler)
    used["handlers"][0].close()


def test_a_start_that_fails_shows_a_message(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("start", Path(__file__).parents[1] / "packaging/start.py")
    start = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(start)
    monkeypatch.setenv("SPEECHPAD_DATA", str(tmp_path))
    said = []
    monkeypatch.setattr(trouble, "message", said.append)
    import speechpad.__main__ as program

    monkeypatch.setattr(program, "main", lambda: (_ for _ in ()).throw(ImportError("DLL load failed")))
    assert start.run() == 1 and "DLL load failed" in said[-1]
    (tmp_path / "settings.json").write_text('{"ui_language": "uz"}')
    monkeypatch.setattr(trouble, "processor_fits", lambda: False)
    try:
        assert start.run() == 1 and "SSE4.2" in said[-1] and "ishga tushmadi" in said[-1]
    finally:
        from speechpad import i18n

        i18n.set_language("ru")
