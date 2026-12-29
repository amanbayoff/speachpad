"""The controller and the windows with a fake engine: no model, no microphone, no real keyboard."""

import os
import wave

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from speechpad import app as app_module  # noqa: E402
from speechpad import packs  # noqa: E402
from speechpad.engine import client  # noqa: E402
from speechpad.engine.gpu import GpuInfo  # noqa: E402

CARD = GpuInfo("Test card", 8 << 30, 1 << 30, 7 << 30, 12_080)


@pytest.fixture(scope="session")
def qt():
    qt = QApplication.instance() or QApplication([])
    qt.setStyle("Fusion")
    yield qt
    # The clipboard of the "offscreen" platform lives longer than Python, and what Python has put there does not.
    qt.clipboard().clear()


class FakeEngine(QObject):
    """Remembers the requests; the test sends the answers."""

    state_changed = Signal(str)
    result = Signal(int, str, float, float)
    partial = Signal(int, object, float)
    progress = Signal(int, float, float, str)
    file_done = Signal(int, object, float)
    cancelled = Signal(int)
    failed = Signal(int, str)
    bench = Signal(float, float, str, float)
    fallback = Signal(str)
    broken = Signal(str)
    saved = Signal(str)

    def __init__(self, *_):
        super().__init__()
        self.state, self.device, self.model_ready, self.gpu_only = client.UNLOADED, "cpu", True, False
        self.ending = False
        self.avoid_gpu, self.busy, self.pid, self.load_seconds = False, False, None, 0.0
        self.requests, self.loads, self.previews, self.forgotten = [], 0, 0, []

    def load(self):
        self.loads += 1

    def unload(self, wait=False): ...

    def set_device(self, _): ...

    def set_model(self, _): ...

    def forget(self, number):
        self.forgotten.append(number)

    def dictate(self, *request):
        self.requests.append(request)
        return len(self.requests)

    transcribe = dictate

    def preview(self, *_):
        self.previews += 1
        return 1000 + self.previews


@pytest.fixture
def app(qt, tmp_path, monkeypatch):
    sound = (np.sin(np.arange(32_000) / 5) * 12_000).astype(np.int16)
    with wave.open(str(tmp_path / "mic.wav"), "wb") as file:
        file.setparams((1, 2, 16_000, 0, "NONE", ""))
        file.writeframes(sound.tobytes())
    monkeypatch.setenv("SPEECHPAD_FAKE_MIC", str(tmp_path / "mic.wav"))
    monkeypatch.setenv("SPEECHPAD_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("SPEECHPAD_MODELS", str(tmp_path / "models"))
    monkeypatch.setattr(app_module, "Engine", FakeEngine)
    monkeypatch.setattr(app_module.desktop, "foreground", lambda: 0)  # Never type into a real window.
    app = app_module.App()
    app.notices, app.needed = [], []
    app.notice.connect(lambda text, _: app.notices.append(text))
    app.model_needed.connect(lambda: app.needed.append(1))
    yield app
    app.close()


def say(app, text):
    """Dictate one phrase."""
    app.toggle()
    app.toggle()
    app.engine.result.emit(len(app.engine.requests), text, 2.0, 0.1)


def test_microphone_test_works_without_any_model(app):
    from speechpad.ui.settings_pages import MicrophoneTest

    app.engine.model_ready = False
    test = MicrophoneTest(app, choose=False)
    test.fill()
    test.show()
    assert "проверится только микрофон" in test.text.text()
    test.start.click()
    assert app.recording
    assert "Говорите" in test.text.text()
    test.stop.click()
    assert "Микрофон работает" in test.text.text()
    assert test.start.isEnabled()
    assert app.engine.loads == 0
    assert not app.needed
    app.toggle()  # Real dictation still needs a model.
    assert app.needed
    assert not app.recording


def test_a_microphone_that_does_not_open_is_reported_in_the_test(app, monkeypatch):
    from speechpad.audio import MicrophoneError, Recorder
    from speechpad.ui.settings_pages import MicrophoneTest

    def refuse(*_):
        raise MicrophoneError("Микрофон недоступен")

    monkeypatch.setattr(Recorder, "start", refuse)
    test = MicrophoneTest(app, choose=False)
    test.fill()
    test.show()
    test.start.click()
    assert "Микрофон не включился" in test.text.text()
    assert test.start.isEnabled()


def test_cancelled_recording_leaves_nothing(app):
    app.toggle()
    app.cancel_recording()
    assert not app.recording
    assert not app.engine.requests
    assert not app.history.search()
    app.cancel_recording()  # Nothing to cancel: nothing happens.
    assert len(app.notices) == 1


def test_held_key(app, monkeypatch):
    app.change(hotkey_mode="hold")
    down = [True]
    monkeypatch.setattr(app.hotkey, "is_down", lambda: down[0])
    app.hotkey.pressed.emit()
    app._while_recording()
    assert app.recording
    down[0] = False
    app._while_recording()
    assert not app.recording
    assert len(app.engine.requests) == 1
    app.toggle()  # The button does not need the key.
    app._while_recording()
    assert app.recording


def test_clear_history(app):
    say(app, "bir ikki uch")
    row = app.history.search()[0]
    path = app.history.audio_dir / row["audio"]
    path.write_bytes(b"x")
    orphan = app.history.audio_dir / "lost.ogg"
    orphan.write_bytes(b"x")
    app.clear_history()
    assert app.history.size() == (0, 0, 0)
    assert app.last.text == ""
    assert app.history.total_words() == 3
    assert b"ikki" not in (app.history.audio_dir.parent / "history.db").read_bytes()


def test_recognise_again(app):
    say(app, "noto'g'ri matn")
    row = app.history.search()[0]
    app.recognise_again(row["id"], "kk")  # The recording is not on the disk.
    assert not app.redoing
    (app.history.audio_dir / row["audio"]).write_bytes(b"x")
    app.recognise_again(row["id"], "kk")
    assert app.engine.requests[-1][1] == "kk"
    assert app.redoing == {row["id"]}
    app.recognise_again(row["id"], "ru")  # One at a time.
    assert len(app.engine.requests) == 2
    app.engine.file_done.emit(2, [("Бұл", 0, 1), ("дұрыс", 1, 2), ("мәтін", 2, 3)], 3.0)
    row = app.history.get(row["id"])
    assert (row["text"], row["lang"]) == ("Бұл дұрыс мәтін", "kk")
    assert app.last.text == "Бұл дұрыс мәтін"
    assert app.history.search("ДҰРЫС")
    app.recognise_again(row["id"], "auto")
    app.engine.failed.emit(3, "сбой")
    assert not app.redoing
    assert app.history.get(row["id"])["text"] == "Бұл дұрыс мәтін"


@pytest.mark.parametrize(
    ("alphabet", "seen", "write", "text"),
    [
        ("old", "shaxar", "shahar", "Bu yangi shahar uchun"),
        ("cyrillic", "шахар", "shahar", "Бу янги шаҳар учун"),
        ("new", "shaxar", "shahar", "Bu yangi şahar uçun"),
    ],
)
def test_taught_word_works_next_time(app, alphabet, seen, write, text):
    app.change(uz_alphabet=alphabet)
    say(app, "Bu yangi shaxar uchun")
    seen = seen if alphabet != "new" else "şaxar"
    assert seen in app.last.text
    app.teach_word(app.last.row, seen, write)
    assert app.last.text == app.history.search()[0]["text"] == text
    say(app, "Bu yangi shaxar uchun")
    assert app.last.text == text
    app.teach_word(app.last.row, seen, "Shahar")
    assert len(app.settings["dictionary"]) == 1
    app.history.delete(app.last.row)  # The home page still shows the text.
    app.teach_word(app.last.row, app.last.text.split()[0], "BU")
    assert app.last.text.startswith(("BU", "БУ"))


def test_windows_open_and_notes_are_in_the_middle(app, qt):
    from speechpad.ui.window import KEYS, Interface, Wizard

    ui = Interface(qt, app)
    ui.window.show()
    for key in KEYS:
        ui.window.open(key)
        assert ui.window.children_box.isVisible() == (key not in ("home", "history", "files", "converter", "stats"))
    area = qt.primaryScreen().availableGeometry()
    app.toggle()
    ui.toast.show_text("Проверка", "info")
    for panel in (ui.floating, ui.toast):
        assert panel.isVisible()
        assert abs(panel.geometry().center().x() - area.center().x()) <= 1
        assert area.height() * 0.75 < panel.geometry().center().y() < area.bottom()
    assert not ui.floating.geometry().intersects(ui.toast.geometry())
    app.cancel_recording()
    ui.toast.show_text("Длинное сообщение, которое занимает почти всю ширину панели")
    app.toggle()  # The message was there first.
    assert not ui.floating.geometry().intersects(ui.toast.geometry())
    app.cancel_recording()
    ui.toast.show_text("Коротко")
    assert ui.toast.width() < ui.toast.text.width() + 80
    app.engine.model_ready = False
    wizard = Wizard(app, ui.window)
    assert not wizard.next.isEnabled()
    assert not wizard.skip.isHidden()
    app.engine.model_ready = True
    app.installer.finished.emit(packs.GPU.key)
    assert wizard.next.isEnabled()
    title = "Модель уже установлена"  # An offline setup brings it.
    assert not any(t.text() == title for t in wizard.findChildren(QLabel))
    assert any(t.text() == title for t in Wizard(app, ui.window).findChildren(QLabel))
    ui.tray.hide()


def test_long_hints_do_not_widen_the_page_of_commands(app):
    from speechpad.ui.list_pages import CommandsPage

    # A long line that does not wrap once pushed the buttons out of the window.
    page = CommandsPage(app)
    assert not [text.text() for text in page.findChildren(QLabel) if len(text.text()) > 40 and not text.wordWrap()]


def test_new_theme_and_old_settings_file(app, qt):
    from speechpad.ui import theme

    for name in ("light", "dark"):
        theme.apply(qt, name)
        assert "@" not in qt.styleSheet()
    assert app.settings["hotkey_mode"] == "toggle"


# Models -----------------------------------------------------------------------------------------


@pytest.fixture
def engine(qt, monkeypatch, tmp_path):
    """The real engine client that never starts a process."""
    have = set()
    monkeypatch.setattr(client.packs, "installed", lambda pack: pack.key in have)
    monkeypatch.setattr(client, "gpu_info", lambda: CARD)
    engine = client.Engine(str(tmp_path))
    engine.have, engine.events = have, []

    def load():
        engine.device = engine._choose()
        engine.state = client.LOADING

    monkeypatch.setattr(engine, "load", load)
    for name in ("failed", "fallback", "broken"):
        getattr(engine, name).connect(lambda *data, n=name: engine.events.append((n, *data)))
    return engine


def test_the_card_alone_is_enough(engine):
    assert not engine.model_ready
    engine.have.add("gpu")
    assert engine.model_ready
    engine.avoid_gpu = True  # A game runs, but there is nothing else.
    assert engine._choose() == "gpu"
    engine.wanted_device = "cpu"
    assert not engine.model_ready
    engine.have.add("base")
    assert engine.model_ready
    assert engine._choose() == "cpu"


def test_the_card_alone_fails_with_an_explanation(engine):
    engine.have.add("gpu")
    engine.load()
    engine._restart("gpu_failed", "CUDA error")
    assert engine.events == [("broken", "Ошибка видеокарты")]
    engine.events.clear()
    job = engine.dictate(b"", "uz", True, None)
    engine._restart("gpu_failed", "CUDA error")
    assert engine.events == [("failed", job, "Ошибка видеокарты")]
    assert not engine.busy
    job = engine.dictate(b"", "uz", True, None)
    engine._restart("gone", "")  # A crash is tried once more.
    assert engine.busy
    engine._restart("gone", "")
    assert not engine.busy


def test_the_processor_takes_over_when_its_model_is_there(engine):
    engine.have |= {"gpu", "base"}
    engine.dictate(b"", "uz", True, None)
    assert engine.device == "gpu"
    engine._restart("gpu_failed", "CUDA error")
    assert engine.events == [("fallback", "Ошибка видеокарты")]
    assert engine.device == "cpu"
    assert engine.busy


def test_deleting_one_model_keeps_the_other(tmp_path, monkeypatch):
    monkeypatch.setenv("SPEECHPAD_MODELS", str(tmp_path))
    small = [packs.Item(name, 3, "") for name in ("vocab", "cpu", "gpu")]
    cpu = packs.Pack("base", "1", "", (small[0], small[1]))
    gpu = packs.Pack("gpu", "1", "", (small[0], small[2]))
    monkeypatch.setattr(packs, "PACKS", {"base": cpu, "gpu": gpu})
    for name in ("vocab", "cpu", "gpu"):
        (tmp_path / name).write_bytes(b"abc")
    for key in ("base", "gpu"):
        (tmp_path / f"{key}.ok").write_text("1")
    packs.remove(cpu)
    assert packs.installed(gpu)
    assert not packs.installed(cpu)
    assert packs.remaining(cpu) == 3
    packs.remove(gpu)
    assert [p.name for p in tmp_path.iterdir()] == []


def test_the_shared_files_are_in_both_packs():
    names = [{i.name for i in pack.items} for pack in (packs.BASE, packs.GPU)]
    assert len(names[0] & names[1]) == 7
    assert packs.BASE.size < 900 << 20
