"""Work that is not repeated, and proof that nothing is missed because of that."""

import time
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest
from test_app import app, qt, say  # noqa: F401

from speechpad import app as app_module
from speechpad import packs
from speechpad.audio import RATE, Recorder
from speechpad.engine import asr, client, media, vad
from speechpad.engine.worker import Worker
from speechpad.text import commands, snippets
from speechpad.ui import theme
from speechpad.ui.glass import Roll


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


class Loud:
    """Stands for the voice detector: a loud frame is speech. It also checks the end of the frame before."""

    def __init__(self):
        self.before = np.zeros(vad.CONTEXT, dtype=np.float32)

    def run(self, _names, inputs):
        window = inputs["input"]
        assert window.shape == (1, vad.CONTEXT + vad.HOP) and window.dtype == np.float32
        assert (window[0, : vad.CONTEXT] == self.before).all()
        self.before = window[0, -vad.CONTEXT :].copy()
        return np.array([[np.abs(window[0, vad.CONTEXT :]).max()]]), inputs["state"]


def pieces(sound, sizes):
    segmenter = vad.Segmenter.__new__(vad.Segmenter)
    segmenter._session, segmenter._threshold = Loud(), 0.45
    blocks, at = [], 0
    while at < len(sound):
        blocks.append(sound[at : at + sizes[len(blocks) % len(sizes)]])
        at += len(blocks[-1])
    return list(segmenter.split(blocks))


def test_the_pieces_do_not_depend_on_the_blocks():
    noise = np.random.default_rng(1)
    parts = []
    for speech, pause in ((3, 2), (0.05, 2), (12, 0.7), (60, 3), (1, 0.3)):
        parts += [noise.uniform(0.5, 1, int(speech * RATE)), noise.uniform(0, 0.2, int(pause * RATE))]
    sound = np.concatenate(parts).astype(np.float32)
    whole = pieces(sound, [len(sound)])
    assert len(whole) >= 5 and max(len(piece) for _, piece in whole) <= vad.MAX_SECONDS * RATE
    for start, piece in whole:
        begin = round(start * RATE)
        assert (piece[: len(sound) - begin] == sound[begin : begin + len(piece)]).all()
    for sizes in ([1000], [512], [7, 100, 3000, 511, 1], [100_000, 5]):
        found = pieces(sound, sizes)
        assert [start for start, _ in found] == [start for start, _ in whole]
        assert all((one == two).all() for (_, one), (_, two) in zip(found, whole, strict=True))


class Pipe:
    """The app side of the worker: gives requests and keeps the answers."""

    def __init__(self, *requests):
        self.requests, self.answers = list(requests), []

    def recv(self):
        if not self.requests:
            raise EOFError
        return self.requests.pop(0)

    def send(self, message):
        self.answers.append(message)


@pytest.fixture
def worker(monkeypatch):
    """A worker without a model that writes recordings slowly."""

    class Model:
        load_seconds = 0.0

        def __init__(self, *_): ...

        def warm_up(self):
            return 0.0

        def recognize(self, *_):
            return [asr.Word("salom", 0.0, 1.0)]

    def slow(path, pcm):
        time.sleep(0.2)
        if path == "broken":
            raise OSError("disk is full")
        Path(path).write_bytes(pcm.tobytes())

    monkeypatch.setattr(asr, "Recognizer", Model)
    monkeypatch.setattr(
        vad, "Segmenter", lambda _: type("Whole", (), {"split": lambda _, b: [(0.0, np.concatenate(list(b)))]})()
    )
    monkeypatch.setattr(media, "save_opus", slow)
    return lambda *requests: Worker(Pipe(*requests), "")


def test_the_next_dictation_does_not_wait_for_the_file(worker, tmp_path):
    sound = np.arange(100, dtype=np.int16).tobytes()
    paths = [str(tmp_path / name) for name in ("a", "b")]
    running = worker(
        *(("dictate", n, sound, "uz", True, path) for n, path in enumerate([paths[0], "broken", paths[1]]))
    )
    running.run("cpu")
    kinds = [answer[0] for answer in running._conn.answers]
    assert kinds == ["loaded", "result", "result", "result", "saved", "saved", "saved"]
    assert [Path(path).read_bytes() for path in paths] == [sound, sound]  # The end of the worker waited for both.


def test_a_recording_is_complete_before_it_is_read_again(worker, tmp_path, monkeypatch):
    path, sizes = tmp_path / "a", []
    monkeypatch.setattr(media, "duration", lambda p: sizes.append(Path(p).stat().st_size) or 0.0)
    monkeypatch.setattr(media, "decode", lambda _: iter(()))
    sound = np.ones(100, dtype=np.int16).tobytes()
    worker(("dictate", 1, sound, "uz", True, str(path)), ("file", 2, str(path), "uz", True)).run("cpu")
    assert sizes == [200]


def test_the_program_waits_for_a_recording_that_is_being_written(qt):  # noqa: F811
    waited = []

    class Process:
        def join(self, seconds):
            waited.append(seconds)

        def is_alive(self):
            return False

    def end(*messages):
        engine = client.Engine("")
        engine._process, engine._conn = Process(), type("Conn", (), {"close": lambda _: None})()
        engine._jobs = {1: ("dictate", 1, b"", "uz", True, "a.ogg"), 2: ("dictate", 2, b"", "uz", True, None)}
        for message in messages:
            engine._on_message(engine._generation, message)
        engine.unload(wait=True)
        return waited.pop()

    assert end(("result", 1, "salom", 1.0, 0.1)) == client.SAVE_SECONDS
    assert end(("result", 1, "salom", 1.0, 0.1), ("saved",)) < 1
    assert end(("result", 1, "", 1.0, 0.1)) < 1  # Nothing was said, so nothing is saved.
    assert end(("result", 2, "salom", 1.0, 0.1)) < 1


def test_a_text_head_is_loaded_when_it_is_needed(monkeypatch):
    made = []

    class Head:
        def __init__(self, _folder, _config, _encoder, e2e):
            made.append(e2e)

        def recognize_batch(self, waves, lengths, language):
            assert waves.dtype == np.float32 and waves.shape == (1, lengths[0])
            yield type("Result", (), {"tokens": None, "timestamps": None, "end_timestamps": None})

    monkeypatch.setattr(asr, "_Head", Head)
    monkeypatch.setattr(asr.ort, "InferenceSession", lambda *_: None)
    monkeypatch.setattr(asr.Path, "read_text", lambda *_, **__: "{}")
    recognizer = asr.Recognizer("")
    assert not made
    recognizer.warm_up()
    recognizer.recognize(np.zeros(10), "uz", True)
    assert made == [True]
    recognizer.recognize(np.zeros(RATE, dtype=np.float32), "uz", False)
    assert made == [True, False]


def test_a_changed_list_counts_at_once():
    words = [{"heard": "spich pad", "write": "SpeechPad"}]
    assert commands.apply_dictionary("bu Spich pad", words) == "bu SpeechPad"
    words[0]["write"] = "Speech Pad"  # The same list object.
    assert commands.apply_dictionary("bu Spich pad", words) == "bu Speech Pad"
    words.append({"heard": "bu", "write": "shu"})
    assert commands.apply_dictionary("bu Spich pad", words) == "shu Speech Pad"

    rows = [{"phrase": "yangi qator", "action": "newline", "lang": "uz"}]
    assert commands.apply_commands("bir yangi qator ikki", rows, ["uz"], False) == ("bir\nikki", None)
    rows[0]["action"] = "comma"
    assert commands.apply_commands("bir yangi qator ikki", rows, ["uz"], False) == ("bir, ikki", None)
    assert commands.whole_command("Yangi qator.", rows, ["uz"]) == "comma"
    assert commands.whole_command("Yangi qator.", rows, ["ru"]) is None
    rows[0]["phrase"] = "vergul"
    assert commands.whole_command("Yangi qator.", rows, ["uz"]) is None

    saved = [{"phrase": "manzil", "text": "Toshkent"}, {"phrase": "манзил", "text": "Тошкент"}]
    assert snippets.find("Manzil.", saved) == "Toshkent"
    assert snippets.find("Манзил", saved) == "Тошкент"  # Not the first one, which is in another alphabet.
    saved[0]["text"] = "Olmaota"
    assert snippets.find("Manzil.", saved) == "Olmaota"
    del saved[1]
    assert snippets.find("Манзил", saved) == "Olmaota"
    saved[0]["phrase"] = "uy"
    assert snippets.find("Manzil.", saved) is None


def test_the_rolling_text_keeps_its_picture(qt):  # noqa: F811
    roll = Roll(2)
    roll.resize(300, 40)
    roll.setText("salom dunyo " * 20)
    first = roll.grab().toImage()
    picture = roll._picture
    roll.setText("boshqa matn")
    other = roll.grab().toImage()
    assert roll._picture is picture and other != first
    roll.setText("salom dunyo " * 20)
    assert roll.grab().toImage() == first  # Nothing of the text before is left.
    roll.resize(200, 40)
    roll.grab()
    assert roll._picture is not picture and roll._picture.width() == round(200 * roll.devicePixelRatioF())
