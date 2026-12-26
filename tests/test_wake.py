"""The wake phrase. Tests with the real keyword model run when `SPEECHPAD_WAKE_TEST_MODELS` holds it."""

import json
import os
import queue
import threading
import wave
from multiprocessing import Pipe
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QObject, Signal
from test_app import app, qt  # noqa: F401
from test_features import until

from speechpad import app as app_module
from speechpad import packs, paths, wake_words
from speechpad.config import DEFAULTS, Settings, clean
from speechpad.engine import listener
from speechpad.engine.media import decode
from speechpad.engine.wake import Listener

HERE = Path(__file__).parent
MODELS = os.environ.get("SPEECHPAD_WAKE_TEST_MODELS")
PIECES = {p: -5.0 for p in "▁ABCDEFGHIJKLMNOPQRSTUVWXYZ'"} | {"▁HE": -1.0, "▁SP": -1.0, "CH": -1.0}


def test_which_phrases_can_be_heard():
    assert not wake_words.problem("Hey Speechbot") and not wake_words.problem("o'key computer")
    assert "ў" in wake_words.problem("Салом ўртоқ")
    assert wake_words.problem("") and wake_words.problem("Hey 2000") and wake_words.problem("a" * 61)
    assert wake_words.warning("Hi") and not wake_words.warning("Hey Speechbot")
    assert wake_words.variants(" Hey   Speechbot ") == ["hey speechbot", "hey speech bot"]
    assert wake_words.variants("Hey Computer") == ["hey computer"]


def test_a_phrase_is_split_into_pieces_of_the_model():
    assert wake_words.tokenize("hey speech", PIECES) == ["▁HE", "Y", "▁SP", "E", "E", "CH"]
    assert wake_words.tokenize("hey", {"▁HE": -1.0}) is None  # A letter the dictionary does not have.
    assert wake_words.keywords("hey speechbot", PIECES).count("@") == 2
    with pytest.raises(ValueError):
        wake_words.keywords("hey", {"▁HE": -1.0})


def test_the_settings_are_kept(tmp_path):
    path = tmp_path / "settings.json"
    Settings(path).change(wake_enabled=True, wake_word="Hey Computer", wake_actions=["window", "commands"])
    saved = Settings(path)
    assert saved["wake_enabled"] and saved["wake_word"] == "Hey Computer"
    assert saved["wake_actions"] == ["window", "commands"]
    assert DEFAULTS["wake_enabled"] is False and DEFAULTS["wake_actions"] == ["dictation"]
    for bad in ([], ["format the disk"], [1], [["x"]], ["window", "window"], "dictation"):
        assert clean({"wake_actions": bad})["wake_actions"] == ["dictation"]
    assert clean({"wake_word": "a" * 1000})["wake_word"] == wake_words.DEFAULT
    assert json.loads(path.read_text(encoding="utf-8"))["wake_word"] == "Hey Computer"


# The listening process without models ----------------------------------------------------------------


class Model:
    """Stands for the keyword model and for the voice detector."""

    def __init__(self):
        self.fed, self.hit, self.voice, self.resets = 0, False, True, 0

    def accept(self, samples):
        self.fed += len(samples)
        return self.hit

    def __call__(self, samples):
        return self.voice

    def reset(self):
        self.resets += 1


QUIET = np.zeros(listener.BLOCK, dtype=np.int16)
LOUD = (np.sin(np.arange(listener.BLOCK) / 3) * 8000).astype(np.int16)


def test_nothing_is_computed_in_a_quiet_room():
    spotter, speech = Model(), Model()
    speech.__class__ = type("Counting", (Model,), {"__call__": lambda self, s: pytest.fail("asked in silence")})
    ear = listener.Ear(spotter, speech)
    for _ in range(200):
        assert not ear.block(QUIET)
    assert spotter.fed == 0


def test_the_keyword_model_hears_only_speech():
    spotter, speech = Model(), Model()
    ear = listener.Ear(spotter, speech)
    speech.voice = False  # A loud noise.
    for _ in range(20):
        ear.block(LOUD)
    assert spotter.fed == 0
    ear.listen()
    speech.voice = True
    for _ in range(3):
        ear.block(QUIET)
    ear.block(LOUD)
    assert spotter.fed == 4 * listener.BLOCK  # With what came just before the voice.
    spotter.hit = True
    assert ear.block(LOUD) == "detected"
    ear.pause()
    assert not ear.block(LOUD)


def test_the_end_of_the_dictation_is_noticed():
    speech = Model()
    ear = listener.Ear(Model(), speech)
    ear.follow()
    for _ in range(listener.SETTLE + 5):
        assert not ear.block(LOUD)
    speech.voice = False
    heard = [ear.block(QUIET) for _ in range(listener.END_OF_SPEECH)]
    assert heard[-1] == "silence" and not any(heard[:-1]) and ear.mode == "pause"
    ear.follow()
    heard = [ear.block(QUIET) for _ in range(listener.NOTHING_SAID)]
    assert heard[-1] == "nothing" and not any(heard[:-1])


def test_a_paused_listener_closes_the_microphone(tmp_path, monkeypatch):
    with wave.open(str(tmp_path / "quiet.wav"), "wb") as file:
        file.setparams((1, 2, 16_000, 0, "NONE", ""))
        file.writeframes(QUIET.tobytes())
    monkeypatch.setenv("SPEECHPAD_FAKE_WAKE", str(tmp_path / "quiet.wav"))
    events: queue.Queue = queue.Queue()
    microphone = listener.Microphone("", events)
    ours, theirs = Pipe()
    thread = threading.Thread(target=listener.serve, args=(theirs, listener.Ear(Model(), Model()), microphone, events))
    thread.start()
    assert ours.recv() == ("ready",)
    ours.send("pause")
    ours.send("quit")
    thread.join(5)
    assert not thread.is_alive() and not microphone.open


# The app ---------------------------------------------------------------------------------------------


class FakeListener(QObject):
    detected = Signal()
    silence = Signal()
    nothing = Signal()
    problem = Signal(str)

    def __init__(self, *_):
        super().__init__()
        self.running, self.phrase, self.mode = False, "", "listen"

    def start(self, phrase, microphone):
        self.running, self.phrase = True, phrase

    def stop(self):
        self.running = False

    def set_mode(self, mode):
        self.mode = mode


@pytest.fixture
def woken(app, monkeypatch):  # noqa: F811
    """The app with the wake phrase on. Returns it and what was typed."""
    wake = FakeListener()
    for name in ("detected", "silence", "nothing", "problem"):
        getattr(wake, name).connect(getattr(app, f"_on_wake{'' if name == 'detected' else '_' + name}"))
    app.wake = wake
    monkeypatch.setattr(app_module.packs, "installed", lambda pack: True)
    typed = []
    monkeypatch.setattr(app, "_type", lambda text, window: typed.append(text))
    app.change(wake_enabled=True, wizard_done=True)
    return app, typed


def answer(app, text):  # noqa: F811
    app.engine.result.emit(len(app.engine.requests), text, 2.0, 0.1)


def test_the_phrase_starts_a_dictation_that_ends_by_itself(woken):
    app, typed = woken  # noqa: F811
    assert app.wake.running and app.wake.phrase == "Hey Speechbot"
    app.wake.detected.emit()
    assert app.recording and app.wake.mode == "follow"
    app.wake.silence.emit()
    assert not app.recording and app.wake.mode == "listen"
    answer(app, "Salom dunyo.")
    assert typed == ["Salom dunyo."]
    app.wake.detected.emit()
    app.wake.nothing.emit()
    assert not app.recording and len(app.engine.requests) == 1
    app.toggle()  # A recording started by hand is not ended by the listener.
    assert app.wake.mode == "pause"
    app.wake.silence.emit()
    assert app.recording
    app.cancel_recording()


def test_commands_only_types_no_speech(woken):
    app, typed = woken  # noqa: F811
    app.change(wake_actions=["commands"])
    undone = []
    app.undo = lambda: undone.append(1)
    for said in ("Men bugun uyga ketaman.", "o'chir.", "nuqta", "ikki nuqta vergul"):
        app.wake.detected.emit()
        app.wake.silence.emit()
        answer(app, said)
    assert undone == [1] and typed == ["."]
    app.change(commands_enabled=False)
    app.wake.detected.emit()
    app.wake.silence.emit()
    answer(app, "o'chir")
    assert undone == [1]


def test_the_phrase_can_only_open_the_window(woken):
    app, _ = woken  # noqa: F811
    wanted = []
    app.window_wanted.connect(lambda: wanted.append(1))
    app.change(wake_actions=["window"])
    app.wake.detected.emit()
    assert wanted == [1] and not app.recording


def test_without_the_model_the_program_goes_on(app, qt, monkeypatch):  # noqa: F811
    app.change(wake_enabled=True)
    assert not app.wake.running
    assert "пробуждения" in app.notices[-1]
    app.toggle()
    assert app.recording
    app.cancel_recording()
    from speechpad.ui.window import Interface

    ui = Interface(qt, app)
    page = ui.window.page("wake")
    page.word.setCurrentText("Салом")
    page._word()
    assert app.settings["wake_word"] == "Hey Speechbot" and "латинскими" in page.problem.text()
    page.word.setCurrentText("Hey Computer")
    page._word()
    assert app.settings["wake_word"] == "Hey Computer" and not page.problem.text()


def test_a_lost_listener_ends_its_recording(woken):
    app, _ = woken  # noqa: F811
    app.wake.detected.emit()
    app.wake.problem.emit("failed")
    assert not app.recording and not app.engine.requests


# The real model -----------------------------------------------------------------------------------------

real = pytest.mark.skipif(not MODELS, reason="the keyword model is not downloaded")


def sound(name):
    return (np.concatenate(list(decode(str(HERE / name)))) * 32767).astype(np.int16)


def hear(ear, samples):
    ear.listen()
    samples = np.concatenate([np.zeros(32_000, np.int16), samples, np.zeros(32_000, np.int16)])
    return sum(
        ear.block(samples[i : i + listener.BLOCK]) == "detected"
        for i in range(0, len(samples) - listener.BLOCK + 1, listener.BLOCK)
    )


@real
def test_the_model_hears_the_phrase_and_nothing_else(tmp_path, monkeypatch):
    monkeypatch.setenv("SPEECHPAD_MODELS", MODELS)
    packs._known.clear()
    assert packs.installed(packs.WAKE)
    folder = Path(MODELS) / "wake"
    keywords = tmp_path / "keywords.txt"
    keywords.write_text(wake_words.keywords("Hey Speechbot", wake_words.pieces(folder / "bpe.model")), "utf-8")
    ear = listener.Ear(listener.Spotter(folder, keywords), listener.Speech(paths.assets() / "silero_vad.onnx"))
    assert hear(ear, sound("hey_speechbot.ogg")) == 1
    for other in ("hey_siri.ogg", "uzbek.ogg"):
        assert hear(ear, sound(other)) == 0


@real
def test_the_listening_process(app, qt, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SPEECHPAD_MODELS", MODELS)
    with wave.open(str(tmp_path / "hey.wav"), "wb") as file:
        file.setparams((1, 2, 16_000, 0, "NONE", ""))
        file.writeframes(np.concatenate([np.zeros(16_000, np.int16), sound("hey_speechbot.ogg")]).tobytes())
    monkeypatch.setenv("SPEECHPAD_FAKE_WAKE", str(tmp_path / "hey.wav"))
    wake, heard = Listener(MODELS), []
    wake.detected.connect(lambda: heard.append(1))
    wake.start("Hey Speechbot", "")
    try:
        until(qt, lambda: heard, 30)
    finally:
        wake.stop()
    assert not wake.running
