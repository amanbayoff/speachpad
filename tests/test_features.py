"""Profiles, hotkeys, quiet recording, fillers, variables, files, the player, word lists and the assistant."""

import json
import threading
import time
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pytest
from test_app import app, qt, say  # noqa: F401

from speechpad import ai, connections, export, works
from speechpad import app as app_module
from speechpad.config import DEFAULTS, Settings
from speechpad.files import DONE, EMPTY, FAILED, STOPPED, WAITING, WORKING, make_lines, save_all
from speechpad.history import History
from speechpad.player import Player
from speechpad.text import snippets, wordlist
from speechpad.text.fillers import DEFAULT_FILLERS, remove_fillers
from speechpad.text.pipeline import finish
from speechpad.win.hotkey import SELECTED, SLOTS, Hotkey
from speechpad.win.volume import Ducker

SOUND = Path(__file__).with_name("uzbek.ogg")


def until(qt, condition, seconds=5):  # noqa: F811
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "nothing happened"
        qt.processEvents()
        time.sleep(0.002)


# Settings ------------------------------------------------------------------------------------------


def test_a_settings_file_of_an_older_version(tmp_path, monkeypatch):
    old = {"hotkey": "Ctrl+Alt+D", "output": "raw", "snippets": [{"phrase": "manzil", "text": "Toshkent"}],
           "dictionary": [{"heard": "a", "write": "b"}], "last_version": "1.4.1", "wizard_done": True}  # fmt: skip
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(old), encoding="utf-8")
    settings = Settings(path)
    assert {key: settings[key] for key in old} == old
    # What is new leaves the program as it was.
    assert settings["ui_language"] == "ru"
    assert settings["add_space"] and settings["restore_clipboard"] and settings["save_history"]
    for key in ("duck_audio", "fillers_enabled", "snippet_variables", "ai_auto"):
        assert settings[key] is False
    assert settings["hotkey2"] == settings["hotkey_paste"] == ""
    assert settings["dictionary_enabled"] and settings["snippets_enabled"]


# Profiles and hotkeys ------------------------------------------------------------------------------

WORD = {"exe": "WinWord.exe", "language": "uz", "output": "", "alphabet": "cyrillic", "paste": "ctrl_v"}
TERMINAL = {"exe": "cmd.exe", "language": "auto", "output": "raw", "alphabet": "", "paste": "ctrl_shift_v"}


@pytest.fixture
def programs(app, monkeypatch):  # noqa: F811
    """Pretend that windows of other programs exist. Returns the window in front and what was typed."""
    state = {"front": 1, "typed": []}
    names = {1: "winword.exe", 2: "cmd.exe", 3: "notepad.exe"}
    monkeypatch.setattr(app_module.desktop, "foreground", lambda: state["front"])
    monkeypatch.setattr(app_module.desktop, "is_ours", lambda window: window == 9)
    monkeypatch.setattr(app_module.desktop, "activate", lambda window: False)
    monkeypatch.setattr(app_module.desktop, "program", lambda window: names.get(window, ""))
    monkeypatch.setattr(app_module.desktop, "erase", lambda count: None)
    monkeypatch.setattr(
        app_module.desktop, "insert", lambda *args: bool(state["typed"].append((state["front"], *args))) or True
    )
    return state


def test_each_program_has_its_own_settings(app, programs):  # noqa: F811
    app.change(profiles=[WORD, TERMINAL])
    say(app, "Bugun havo yaxshi.")
    assert app.engine.requests[-1][1:3] == ("uz", True)
    assert programs["typed"][-1] == (1, "Бугун ҳаво яхши. ", False, True)
    programs["front"] = 2
    say(app, "bugun havo yaxshi")  # The model itself writes the raw text.
    assert app.engine.requests[-1][2] is False
    assert programs["typed"][-1][1:3] == ("bugun havo yaxshi ", True)
    programs["front"] = 3
    say(app, "Bugun havo yaxshi.")
    assert programs["typed"][-1] == (3, "Bugun havo yaxshi. ", False, True)
    app.change(profiles_enabled=False)
    programs["front"] = 1
    say(app, "Bugun havo yaxshi.")
    assert programs["typed"][-1][1] == "Bugun havo yaxshi. "


def test_space_and_clipboard_can_be_chosen(app, programs):  # noqa: F811
    app.change(add_space=False, restore_clipboard=False)
    say(app, "Salom.")
    assert programs["typed"][-1] == (1, "Salom.", False, False)


def test_second_hotkey(app, programs):  # noqa: F811
    app.change(profiles=[WORD], hotkey2="Ctrl+Alt+R", hotkey2_language="ru", hotkey2_output="raw")
    app.hotkey.second.emit()
    assert app.recording
    app.hotkey.second.emit()
    assert app.engine.requests[-1][1:3] == ("ru", False)
    app.engine.result.emit(len(app.engine.requests), "привет", 2.0, 0.1)
    app.hotkey.pressed.emit()
    app.hotkey.second.emit()  # Any of the two ends the recording; the first one decided about the language.
    assert app.engine.requests[-1][1:3] == ("uz", True)


def test_hotkeys_do_not_collide(app):  # noqa: F811
    assert app.set_hotkey("Ctrl+Alt+R", "hotkey2") == ""
    assert "уже выбрана" in app.set_hotkey("Alt+Ctrl+R", "hotkey_paste")  # The order of the keys does not matter.
    assert "уже выбрана" in app.set_hotkey(app.settings["hotkey"], "hotkey2")
    assert app.set_hotkey("R", "hotkey_paste")
    assert app.settings["hotkey_paste"] == ""
    app.drop_hotkey("hotkey2")
    assert app.settings["hotkey2"] == ""


def test_every_hotkey_has_its_own_signal(qt):  # noqa: F811
    hotkey, seen = Hotkey(), []
    hotkey.pressed.connect(lambda: seen.append("hotkey"))
    hotkey.second.connect(lambda: seen.append("hotkey2"))
    hotkey.paste.connect(lambda: seen.append("hotkey_paste"))
    hotkey.smart.connect(lambda: seen.append("smart_hotkey"))
    hotkey.selected.connect(lambda action: seen.append(next(s for s, a in SELECTED.items() if a == action)))
    hotkey.menu.connect(lambda: seen.append("hotkey_menu"))
    hotkey.escape.connect(lambda: seen.append("escape"))
    for number in (*SLOTS.values(), 2, 3, 77):
        hotkey._arrived(number)
    assert seen == [*SLOTS, "escape", "escape"]


def test_paste_the_last_text_again(app, programs):  # noqa: F811
    app.paste_last()
    assert "Пока нет текста" in app.notices[-1]
    say(app, "Birinchi matn.")
    programs["front"] = 3
    app.hotkey.paste.emit()
    assert programs["typed"][-1][:2] == (3, "Birinchi matn. ")
    app.last.text = ""  # After a new start the history knows it.
    app.paste_last()
    assert len(programs["typed"]) == 3
    programs["front"] = 9
    app.paste_last()
    assert len(programs["typed"]) == 3
    assert "Поставьте курсор" in app.notices[-1]


def test_profiles_page(app, monkeypatch):  # noqa: F811
    from speechpad.ui import dialogs, list_pages

    page, problems = list_pages.ProfilesPage(app), []

    def fill(names):
        def run(dialog):
            for name in names:
                dialog.fields["exe"].setCurrentText(name)
                dialog._save()
                if dialog.result():
                    return True
                problems.append(dialog.error.text())
            return False

        monkeypatch.setattr(dialogs.EntryDialog, "exec", run)

    fill(["", "winword", "C:\\a\\winword.exe", " WINWORD.exe "])
    page.add_profile.click()
    assert len(problems) == 3
    assert app.settings["profiles"][0]["language"] == ""  # "As in the common settings" is a complete answer.
    fill(["winword.EXE"])
    page.add_profile.click()
    assert "уже есть" in problems[-1]
    page._edit("profiles", 0)
    assert len(app.settings["profiles"]) == 1
    page._delete("profiles", 0)
    assert not app.settings["profiles"]


# Quiet while recording -----------------------------------------------------------------------------


class Speaker:
    """An output device that remembers its loudness."""

    level, present, history = 0.8, True, []

    def __init__(self, name=""):
        if not Speaker.present:
            raise OSError("no device")
        self.name = name or "speaker"

    def get(self):
        return Speaker.level

    def set(self, value):
        Speaker.level = value
        Speaker.history.append(value)

    def close(self): ...


@pytest.fixture
def speaker(app):  # noqa: F811
    Speaker.level, Speaker.present, Speaker.history = 0.8, True, []
    app.ducker = Ducker(Speaker)
    app.change(duck_audio=True, duck_level=50, sound=False)
    return Speaker


def test_sound_comes_back_after_every_end(app, qt, speaker, monkeypatch):  # noqa: F811
    def quiet():
        app.start_recording()
        until(qt, lambda: speaker.level < 0.5)
        assert speaker.level == pytest.approx(0.4)

    quiet()
    app.stop_recording()
    assert speaker.level == 0.8
    quiet()
    app.cancel_recording()
    assert speaker.level == 0.8
    quiet()
    with monkeypatch.context() as unplugged:
        unplugged.setattr(type(app.recorder), "lost", True)
        app._while_recording()
    assert not app.recording
    assert speaker.level == 0.8
    quiet()
    app.close()
    assert speaker.level == 0.8


def test_sound_is_left_alone_when_it_is_off_or_changed_by_hand(app, qt, speaker):  # noqa: F811
    app.start_recording()
    until(qt, lambda: speaker.level < 0.5)
    speaker.level = 0.6
    app.stop_recording()
    assert speaker.level == 0.6
    speaker.history.clear()
    app.change(duck_audio=False)
    app.start_recording()
    app.stop_recording()
    assert not speaker.history


def test_sound_comes_back_after_a_crash(speaker):
    Ducker(speaker).lower(0)
    assert speaker.level == 0
    speaker.present = False
    Ducker(speaker)
    assert speaker.level == 0
    speaker.present = True
    Ducker(speaker)  # The next start of the program.
    assert speaker.level == 0.8
    speaker.level = 0.3
    Ducker(speaker)  # Nothing is left to restore.
    assert speaker.level == 0.3


def test_no_sound_device(speaker):
    speaker.present = False
    ducker = Ducker(speaker)
    ducker.lower(20)
    ducker.restore()
    assert not ducker.lowered


# Text ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "lang", "written"),
    [
        ("Эээ, ну, встретимся завтра.", "ru", "Встретимся завтра."),
        ("Эта дорога короче.", "ru", "Эта дорога короче."),
        ("Я, короче, пришёл.", "ru", "Я пришёл."),
        ("Он сделал как бы ничего.", "ru", "Он сделал как бы ничего."),
        ("Haligi, ertaga boramiz.", "uz", "Ertaga boramiz."),
        ("Haligi odam keldi.", "uz", "Haligi odam keldi."),
        ("Men, xoʻsh, bilmayman.", "uz", "Men bilmayman."),
        ("Жаңағы, ертең барамыз.", "kk", "Ертең барамыз."),
        ("Ну, короче.", "ru", "Ну, короче."),  # Only fillers: the person wanted to say just that.
    ],
)
def test_fillers(said, lang, written):
    assert remove_fillers(said, DEFAULT_FILLERS, lang) == written


def _settings(**values):
    return {**DEFAULTS, **values}


def test_fillers_are_only_removed_when_wanted():
    said = "Эээ, встретимся завтра."
    assert finish(said, _settings()).text == said
    assert finish(said, _settings(fillers_enabled=True)).text == "Встретимся завтра."
    raw = "эээ встретимся завтра"
    assert finish(raw, _settings(fillers_enabled=True, output="raw")).text == raw


def test_snippet_variables():
    now = datetime(2026, 12, 5, 9, 7)
    text = "{{date}} {{vaqt}} {{ BUFER }} {{sana}} {{unknown}} {date}"
    assert snippets.expand(text, lambda: "nusxa", now) == "05.12.2026 09:07 nusxa 05.12.2026 {{unknown}} {date}"
    row = [{"phrase": "bugun", "text": "Bugun {{sana}}"}]
    assert finish("bugun", _settings(snippets=row)).text == "Bugun {{sana}}"
    assert finish("bugun", _settings(snippets=row, snippet_variables=True)).text == f"Bugun {date.today():%d.%m.%Y}"
    assert finish("bugun", _settings(snippets=row, snippets_enabled=False)).text != "Bugun {{sana}}"


def test_the_clipboard_is_read_only_when_a_snippet_asks():
    reads = []
    row = [{"phrase": "bugun", "text": "Bugun {{sana}}"}]
    finish("bugun", _settings(snippets=row, snippet_variables=True), lambda: reads.append(1) or "")
    assert not reads


def test_dictionary_can_be_off():
    rows = [{"heard": "ibrohim", "write": "Ibrohim"}]
    assert finish("men ibrohim", _settings(dictionary=rows)).text == "Men Ibrohim"
    assert finish("men ibrohim", _settings(dictionary=rows, dictionary_enabled=False)).text == "Men ibrohim"


@pytest.mark.parametrize("name", ["words.txt", "words.csv"])
def test_word_list_goes_there_and_back(tmp_path, name):
    rows = [{"heard": "ibrohim", "write": "Ibrohim"}, {"heard": "g'azal", "write": "Gʻazal; toʻplam"},
            {"heard": "плюс", "write": "+7"}]  # fmt: skip
    wordlist.write(str(tmp_path / name), rows)
    assert wordlist.read(str(tmp_path / name)) == rows


def test_word_lists_of_people(tmp_path):
    path = tmp_path / "words.txt"
    path.write_bytes("вацап -> WhatsApp\r\n\r\nтелеграм\tTelegram\r\nSpeechPad\r\n".encode("cp1251"))
    assert wordlist.read(str(path)) == [
        {"heard": "вацап", "write": "WhatsApp"},
        {"heard": "телеграм", "write": "Telegram"},
        {"heard": "SpeechPad", "write": "SpeechPad"},
    ]
    rows, lost = wordlist.merge([{"heard": "Вацап", "write": "x"}], wordlist.read(str(path)))
    assert len(rows) == 3
    assert not lost
    many = [{"heard": f"w{i}", "write": "w"} for i in range(wordlist.MAX_WORDS)]
    assert wordlist.merge(many, [{"heard": "new", "write": "New"}])[1] == 1


def test_words_page_imports_and_exports(app, tmp_path, monkeypatch):  # noqa: F811
    from speechpad.ui import list_pages

    page = list_pages.CommandsPage(app)
    path = str(tmp_path / "in.csv")
    Path(path).write_text("a;A\nb;B", encoding="utf-8")
    monkeypatch.setattr(list_pages.QFileDialog, "getOpenFileName", lambda *_: (path, ""))
    page.load_words.click()
    assert app.settings["dictionary"] == [{"heard": "a", "write": "A"}, {"heard": "b", "write": "B"}]
    out = str(tmp_path / "out")
    monkeypatch.setattr(list_pages.QFileDialog, "getSaveFileName", lambda *_: (out, "CSV (*.csv)"))
    page.save_words.click()
    assert wordlist.read(out + ".csv") == app.settings["dictionary"]


# History -------------------------------------------------------------------------------------------


def test_history_filters_and_export(app, tmp_path, monkeypatch):  # noqa: F811
    from speechpad.ui import pages

    history: History = app.history
    for at, lang, text in (("2026-01-10", "uz", "bir"), ("2026-02-10", "ru", "два"), ("2026-02-20", "uz", "=uch")):
        row = history.add(text, lang, 1, None)
        history._db.execute("UPDATE history SET at = ? WHERE id = ?", (f"{at}T10:00:00", row))
    texts = lambda **how: [r["text"] for r in history.search(**how)]  # noqa: E731
    assert texts(lang="uz") == ["=uch", "bir"]
    assert texts(since=date(2026, 2, 1), until=date(2026, 2, 10)) == ["два"]
    assert texts(limit=-1) == ["=uch", "два", "bir"]
    assert set(history.languages()) == {"uz", "ru"}
    page = pages.HistoryPage(app)
    page.reload()
    for suffix in ("txt", "csv"):
        out = str(tmp_path / f"history.{suffix}")
        monkeypatch.setattr(pages.QFileDialog, "getSaveFileName", lambda *_, out=out: (out, ""))
        page.save.click()
        saved = Path(out).read_text(encoding="utf-8-sig")
        assert "bir" in saved and "два" in saved
    assert "'=uch" in saved  # Excel would run it as a formula.


def test_history_can_be_off(app):  # noqa: F811
    app.change(save_history=False)
    say(app, "Bu yozuv saqlanmaydi.")
    assert app.engine.requests[-1][3] is None
    assert not app.history.search()
    assert app.last.text == "Bu yozuv saqlanmaydi."
    app.change(save_history=True, audio_days=0)
    say(app, "Bu yozuv saqlanadi.")
    assert app.engine.requests[-1][3]  # "Always" also keeps the sound.


# Files ---------------------------------------------------------------------------------------------


@pytest.fixture
def recordings(tmp_path):
    paths = [tmp_path / f"{name}.mp3" for name in ("bir", "ikki", "uch", "tort")]
    for path in paths:
        path.write_bytes(b"x")
    return [str(p) for p in paths]


def test_files_are_done_one_after_another(app, qt, recordings, tmp_path):  # noqa: F811
    from speechpad.ui.files_page import FilesPage

    page, engine, queue = FilesPage(app), app.engine, app.files
    cancelled = []
    engine.cancel = cancelled.append
    page.open([*recordings, str(tmp_path / "missing.mp3")])
    assert [i.state for i in queue.items] == [WORKING, WAITING, WAITING, WAITING]
    assert len(engine.requests) == 1
    assert app.in_use
    engine.progress.emit(1, 2.0, 4.0, "salom dunyo")
    assert "salom dunyo" in page.text.toPlainText()
    engine.file_done.emit(1, [["salom", 0.0, 0.5], ["dunyo", 0.6, 1.0]], 4.0)
    assert [i.state for i in queue.items] == [DONE, WORKING, WAITING, WAITING]
    engine.failed.emit(2, "broken file")
    engine.file_done.emit(3, [], 3.0)
    page._select(queue.items[3])
    page.stop.click()
    assert cancelled == [4]
    engine.cancelled.emit(4)
    assert [i.state for i in queue.items] == [DONE, FAILED, EMPTY, STOPPED]
    assert not app.in_use
    page._select(queue.items[0])
    assert page.save.isEnabled()
    page.text.moveCursor(page.text.textCursor().MoveOperation.End)
    page.text.insertPlainText("! Yana")
    assert queue.items[0].text == "salom dunyo! Yana"
    page._select(queue.items[1])
    page._select(queue.items[0])
    assert page.text.toPlainText() == "salom dunyo! Yana"  # A correction by hand is kept.
    assert save_all(queue.items, tmp_path, "txt") == 1
    assert save_all(queue.items, tmp_path, "txt") == 1  # Never over an existing file.
    assert (tmp_path / "bir (2).txt").read_text(encoding="utf-8-sig") == "salom dunyo! Yana"
    page.remove.click()
    assert len(queue.items) == 3


def test_words_keep_their_times(app):  # noqa: F811
    words = [("ну", 0.0, 0.2), ("salom", 1.0, 1.5), ("dunyo.", 2.0, 2.5), ("Yangi", 9.0, 9.5), ("gap.", 10.0, 10.5)]
    settings = _settings(dictionary=[{"heard": "salom", "write": "Salom"}])
    lines = make_lines(words, ["ну salom dunyo.", "Yangi gap."], settings)
    assert [[w for w, _, _ in line] for line in lines] == [["ну", "Salom", "dunyo."], ["Yangi", "gap."]]
    assert lines[1][0][1] == 9.0
    assert "[00:09] Yangi gap." in export.to_timed_text(lines)
    assert "00:00:09.000 --> " in export.to_vtt(export.make_cues([w for line in lines for w in line]))


def test_a_click_on_a_word_plays_from_there(app, qt, recordings):  # noqa: F811
    from speechpad.ui.files_page import FilesPage

    page, played = FilesPage(app), []
    page.open(recordings[:1])
    app.engine.file_done.emit(1, [["salom", 0.5, 0.9], ["dunyo", 1.6, 2.0]], 4.0)
    page.player.play = lambda path, start: played.append(start)
    assert page.text.time_at(8) == 1.6
    page._clicked(1.6)
    app.change(click_play=False)
    page._clicked(0.5)
    assert played == [1.6]
    page.text.mark(1.7)
    assert page.text.extraSelections()[0].cursor.selectedText() == "dunyo"


class Output:
    """A loudspeaker that only counts."""

    def __init__(self):
        self.samples, self.closed = 0, False

    def write(self, block):
        self.samples += len(block)

    def stop(self): ...

    abort = stop

    def close(self):
        self.closed = True


def test_player(qt):  # noqa: F811
    from speechpad.engine.media import decode

    whole = sum(len(b) for b in decode(str(SOUND)))
    tail = np.concatenate(list(decode(str(SOUND), 2.0)))
    assert abs(whole - len(tail) - 2 * 16_000) < 1600
    output = Output()
    player = Player(lambda: output)
    player.play(str(SOUND), 2.0)
    until(qt, lambda: not player.playing)
    assert output.closed
    assert output.samples == len(tail)
    assert player.position == pytest.approx(whole / 16_000, abs=0.2)
    player.play(str(SOUND.with_name("missing.ogg")))
    until(qt, lambda: not player.playing)
    assert player.failed


# The assistant -------------------------------------------------------------------------------------


@pytest.fixture
def service():
    """A local service that answers like Ollama."""

    class Handler(BaseHTTPRequestHandler):
        answer, code, seen = "Tuzatilgan matn.", 200, []

        def do_POST(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            Handler.seen.append((self.path, self.headers.get("Authorization"), body))
            self.send_response(Handler.code)
            if Handler.code == 302:
                self.send_header("Location", "/other")
            self.end_headers()
            self.wfile.write(json.dumps({"choices": [{"message": {"content": Handler.answer}}]}).encode())

        def log_message(self, *_): ...

    Handler.answer, Handler.code, Handler.seen = "Tuzatilgan matn.", 200, []
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Handler.url = f"http://127.0.0.1:{server.server_port}/v1"
    yield Handler
    server.shutdown()


def connect(app, url, model="gemma3", **more):  # noqa: F811
    """Connect a service as the page of the settings does it."""
    connection = {"id": "c1", "name": "Ollama", "url": url, "model": model, "prompt": ""}
    app.change(ai_connections=[connection], ai_main="c1", **more)
    return connection


def test_the_assistant_corrects_a_dictation(app, qt, service, monkeypatch):  # noqa: F811
    monkeypatch.setattr(connections.secret, "load", lambda name="": ("sk-test", ai.origin(service.url)))
    say(app, "tuzatilgan matn")
    assert not service.seen  # Off by default: nothing is ever sent.
    connect(app, service.url)
    say(app, "tuzatilgan matn")
    assert not service.seen  # A connection alone sends nothing either.
    app.change(ai_auto=True)
    say(app, "tuzatilgan matn")
    assert app.status == "correcting"
    assert app.in_use
    until(qt, lambda: app.status != "correcting")
    assert app.last.text == "Tuzatilgan matn."
    path, key, body = service.seen[0]
    assert (path, key, body["model"]) == ("/v1/chat/completions", None, "gemma3")  # No key without encryption.
    app.change(snippets=[{"phrase": "manzil", "text": "Toshkent"}])
    say(app, "manzil")
    assert len(service.seen) == 1  # A saved text is not sent.


@pytest.mark.parametrize("change", [{"code": 500}, {"code": 401}, {"code": 302}, {"answer": ""},
                                    {"answer": "x" * 5000}, {"answer": 5}])  # fmt: skip
def test_without_an_answer_the_text_stays(app, qt, service, change, monkeypatch):  # noqa: F811
    for name, value in change.items():
        setattr(service, name, value)
    connect(app, service.url, ai_auto=True)
    monkeypatch.setattr(works, "AGAIN_MS", 1)
    say(app, "asl matn")
    until(qt, lambda: app.status != "correcting")
    assert app.last.text == "Asl matn"
    assert "ИИ не исправил" in app.notices[-1]
    # A redirect is not followed, and only a broken service is asked once more.
    assert len(service.seen) == (2 if change.get("code") == 500 else 1)


@pytest.mark.parametrize("url", ["http://example.com/v1", "ftp://127.0.0.1", "https://", "", "https://a@b.com/v1",
                                 "file:///etc/passwd", "http://127.0.0.1.example.com/v1", "https://[bad"])  # fmt: skip
def test_unsafe_addresses_of_a_service(url):
    with pytest.raises(ai.AiError):
        ai.address(url)


def test_addresses_of_a_service():
    assert ai.address(" https://api.openai.com/v1/ ") == "https://api.openai.com/v1/chat/completions"
    assert ai.address("http://localhost:11434/v1") == "http://127.0.0.1:11434/v1/chat/completions"
