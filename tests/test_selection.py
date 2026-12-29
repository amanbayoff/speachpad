"""The text that is selected in another program: taken, changed and put back, or left alone."""

import json
import time

import pytest
from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtGui import QGuiApplication
from test_app import app, qt, say  # noqa: F401
from test_features import until

from speechpad import selection
from speechpad.app import _Job
from speechpad.config import Settings
from speechpad.smart import markup, ready
from speechpad.smart.engine import CPU, Outcome
from speechpad.text.change import next_case, other_alphabet
from speechpad.win.hotkey import SELECTED

WEB = 'application/x-qt-windows-mime;value="Chromium Web Custom MIME Data Format"'


class Program:
    """Another program with a text field, and Windows between it and SpeechPad."""

    def __init__(self):
        self.window, self.field, self.name = 5, 51, "notepad.exe"
        self.terminal = self.answers = False
        self.answers = True
        self.selected: str | QMimeData = ""
        self.number, self.copies, self.pasted, self.marked = 1, 0, [], []
        self.held = 0  # So many more looks at the keyboard find Ctrl pressed.

    def press_copy(self):
        self.copies += 1
        if self.selected:
            data = self.selected
            if isinstance(data, str):
                data = QMimeData()
                data.setText(self.selected)
            else:
                data = copy_of(data)
            QGuiApplication.clipboard().setMimeData(data)
            self.number += 3

    def keys_are_free(self):
        self.held -= 1
        return self.held < 0

    def insert(self, text, with_shift, give_back, html="", saved=None):
        self.pasted.append((text, html, saved.text() if saved else None))
        QGuiApplication.clipboard().setText(saved.text() if saved and give_back else text)
        self.selected = ""
        return True


def copy_of(data):
    new = QMimeData()
    for name in data.formats():
        new.setData(name, data.data(name))
    return new


@pytest.fixture
def program(app, monkeypatch):  # noqa: F811
    program = Program()
    desktop = selection.desktop
    monkeypatch.setattr(desktop, "foreground", lambda: program.window)
    monkeypatch.setattr(desktop, "focus", lambda window: program.field)
    monkeypatch.setattr(desktop, "is_ours", lambda window: window == 9)
    monkeypatch.setattr(desktop, "is_terminal", lambda window: program.terminal)
    monkeypatch.setattr(desktop, "program", lambda window: program.name)
    monkeypatch.setattr(desktop, "clipboard_answers", lambda: program.answers)
    monkeypatch.setattr(desktop, "clipboard_number", lambda: program.number)
    monkeypatch.setattr(desktop, "free_keys", lambda: None)
    monkeypatch.setattr(desktop, "take_back", lambda: program.pasted.append("undo"))
    monkeypatch.setattr(desktop, "select_back", program.marked.append)
    for name in ("press_copy", "keys_are_free", "insert"):
        monkeypatch.setattr(desktop, name, getattr(program, name))
    monkeypatch.setattr(selection, "COPY_SECONDS", 0.05)
    monkeypatch.setattr(selection, "SELECT_SECONDS", 0.01)
    monkeypatch.setattr(selection.service, "ready", lambda: True)
    QGuiApplication.clipboard().setText("mine")
    program.asked = []
    monkeypatch.setattr(app.formatter, "ask", lambda *args, **options: program.asked.append((args, options)))
    monkeypatch.setattr(app.formatter, "cancel", lambda numbers=None: None)
    return program


def run(app, qt, action):  # noqa: F811
    app.hotkey.selected.emit(action)
    until(qt, lambda: not app.selection.busy or app.selection.formatting)


def clipboard():
    return QGuiApplication.clipboard().text()


def answer(app, *lines, why=""):  # noqa: F811
    blocks = [markup.Block(markup.TEXT, [line]) for line in lines]
    app.formatter.done.emit(app.selection._number, Outcome(blocks, CPU) if lines else None, why)


# Letters ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "setting", "expected"),
    [
        ("Ўзбекистон — менинг Ватаним!", "old", "O'zbekiston — mening Vatanim!"),
        ("Шошилма, чақир.", "new", "Şoşilma, çaqir."),
        ("Шошилма, чақир.", "cyrillic", "Shoshilma, chaqir."),
        ("O'g'lim shu yerda", "old", "Ўғлим шу ерда"),
        ("Oʻgʻlim shu yerda", "new", "Ўғлим шу ерда"),
        ("Bu matn, faqat бир so'z boshqacha", "old", "Бу матн, фақат бир сўз бошқача"),
        ("Бу матн, фақат bitta сўз бошқача", "old", "Bu matn, faqat bitta so'z boshqacha"),
        ("Бу Shell дастури ҳақида ёзилган", "new", "Bu Shell dasturi haqida yozilgan"),
        ("XXI asr, https://a.uz/shu va ali@shu.uz", "old", "XXI аср, https://a.uz/shu ва ali@shu.uz"),
        ("Сәлем, қалайсың? Іні", "old", "Сәлем, қалайсың? Іні"),
        ("  Салом\n\n\tдунё \n", "old", "  Salom\n\n\tdunyo \n"),
        ("12 — 5", "old", "12 — 5"),
    ],
)
def test_the_other_alphabet(text, setting, expected):
    assert other_alphabet(text, setting) == expected


@pytest.mark.parametrize(
    "forms",
    [
        ("salom. qalaysan? yaxshi", "Salom. Qalaysan? Yaxshi", "SALOM. QALAYSAN? YAXSHI"),
        ("o'g'lim shu yerda, chaqir", "O'g'lim shu yerda, chaqir", "O'G'LIM SHU YERDA, CHAQIR"),
        ("oʻzim «ha» dedim", "Oʻzim «ha» dedim", "OʻZIM «HA» DEDIM"),
        ("әке, ғалым, қала, іні, өмір, ұлт, үй, һ", "Әке, ғалым, қала, іні, өмір, ұлт, үй, һ",
         "ӘКЕ, ҒАЛЫМ, ҚАЛА, ІНІ, ӨМІР, ҰЛТ, ҮЙ, Һ"),
        ("ўғлим\nҳозир келди", "Ўғлим\nҲозир келди", "ЎҒЛИМ\nҲОЗИР КЕЛДИ"),
        ("- ёлка\n- ёж", "- Ёлка\n- Ёж", "- ЁЛКА\n- ЁЖ"),
        ("iki ılık gün", "İki ılık gün", "İKİ ILIK GÜN"),
        ("söz", "Söz", "SÖZ"),
    ],
)  # fmt: skip
def test_letters_go_round_as_in_word(forms):
    small, sentence, capital = forms
    assert next_case(small) == sentence
    assert next_case(sentence) == capital
    assert next_case(capital) == small
    assert all(len(form) == len(small) for form in forms)


def test_letters_of_unusual_texts():
    assert next_case("SaLoM") == "salom"
    assert next_case("a") == "A" and next_case("A") == "a"
    assert next_case("12, 5!") == "12, 5!"
    assert next_case("5 ta olma") == "5 TA OLMA"


# Taking and putting back -----------------------------------------------------------------------------


def test_the_alphabet_of_the_selected_text(app, qt, program):  # noqa: F811
    program.selected, program.held = "Салом, дунё", 5  # The person still holds the hotkey for a moment.
    run(app, qt, "alphabet")
    assert program.pasted == [("Salom, dunyo", "", "mine")]
    assert clipboard() == "mine" and not program.marked and not app.notices
    assert not app.selection._timer.isActive()  # Nothing runs any more.
    assert app.can_undo
    app.undo()
    assert program.pasted[-1] == "undo"


def test_letters_are_selected_again(app, qt, program):  # noqa: F811
    program.selected = "salom 😀\ndunyo"
    run(app, qt, "case")
    assert program.pasted[-1][0] == "Salom 😀\nDunyo"
    assert program.marked == [13]
    program.selected, program.field = "salom", 0  # Windows does not know the field.
    run(app, qt, "case")
    program.selected, program.field = "salom " * 300, 51
    run(app, qt, "case")
    assert len(program.pasted) == 3 and len(program.marked) == 1


@pytest.mark.parametrize("action", SELECTED.values())
def test_nothing_is_selected(app, qt, program, action):  # noqa: F811
    run(app, qt, action)
    assert app.notices == ["Сначала выделите текст"]
    assert not program.pasted and clipboard() == "mine" and not program.asked


@pytest.mark.parametrize("action", SELECTED.values())
def test_a_terminal_gets_no_keys(app, qt, program, action):  # noqa: F811
    program.selected, program.terminal = "salom dunyo va hamma do'stlar", True
    run(app, qt, action)
    program.terminal = False
    app.change(profiles=[dict.fromkeys(("language", "output", "alphabet"), "") | {"exe": "Notepad.exe", "paste": "ctrl_shift_v"}])  # fmt: skip # noqa: E501
    run(app, qt, action)
    assert program.copies == 0 and not program.pasted
    assert len(app.notices) == 2 and all("терминал" in text.lower() for text in app.notices)


def test_the_hotkey_is_pressed_again_and_again(app, qt, program):  # noqa: F811
    program.selected = "Салом"
    app.hotkey.selected.emit("alphabet")
    app.hotkey.selected.emit("alphabet")
    app.hotkey.selected.emit("case")
    until(qt, lambda: not app.selection.busy)
    assert [text for text, *_ in program.pasted] == ["Salom"] and program.copies == 1


def test_a_recording_goes_on(app, qt, program):  # noqa: F811
    program.selected = "Салом"
    app.toggle()
    run(app, qt, "alphabet")
    assert app.recording and not program.copies and "Сначала закончите диктовку" in app.notices[-1]
    app.toggle()
    run(app, qt, "alphabet")  # The text is being recognised and will be inserted in a moment.
    assert not program.copies
    app.engine.result.emit(1, "Gap.", 2.0, 0.1)
    run(app, qt, "alphabet")
    assert program.copies == 1


def mime(text="", **formats):
    data = QMimeData()
    if text:
        data.setText(text)
    for name, content in formats.items():
        data.setData(name, content)
    return data


def windows(name):
    return f'application/x-qt-windows-mime;value="{name}"'


def line_copied(empty: bool) -> bytes:
    return f'vscode-editor-data{{"version":1,"isFromEmptySelection":{str(empty).lower()}}}'.encode("utf-16-le")


def files():
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile("/tmp/a.txt")])
    return data


def table():
    data = mime("bir\nikki")
    data.setHtml("<table><tr><td>bir</td></tr><tr><td>ikki</td></tr></table>")
    return data


@pytest.mark.parametrize(
    ("data", "name", "notice"),
    [
        (files, "explorer.exe", "не текст"),
        (lambda: mime(**{"image/png": b"png"}), "mspaint.exe", "не текст"),
        (lambda: mime("Салом\n", **{WEB: line_copied(True)}), "code.exe", "выделите"),
        (lambda: mime("Салом", **{windows("MSDEVLineSelect"): b"x"}), "notepad++.exe", "выделите"),
        (lambda: mime("Салом\n"), "sublime_text.exe", "выделите"),
        (lambda: mime("  \n "), "notepad.exe", "выделите"),
        (lambda: mime("с" * 200_001), "notepad.exe", "по частям"),
    ],
)
def test_what_is_not_a_selected_text_stays(app, qt, program, data, name, notice):  # noqa: F811
    program.selected, program.name = data(), name
    run(app, qt, "alphabet")
    assert notice in app.notices[-1]
    assert not program.pasted and clipboard() == "mine"


WORD = (
    "<html xmlns:w='urn:schemas-microsoft-com:office:word'><head><meta name=Generator content='Microsoft Word 15'>"
    "<!--[if gte mso 10]><style> table.MsoNormalTable {mso-style-name:'Table'} </style>"
    "<table><tr><td>1</td><td>2</td></tr></table><![endif]--></head>"
    "<body><!--StartFragment--><p class=MsoNormal>{}</p><!--EndFragment--></body></html>"
)
OF_WORD = ("Rich Text Format", "Embed Source", "Object Descriptor", "Link Source", "Link Source Descriptor",
           "ObjectLink", "OwnerLink", "HyperlinkWordBkmk")  # fmt: skip


def from_word(text):
    """What Word puts into the clipboard together with an ordinary text."""
    data = mime(text, **{windows(name): b"x" for name in OF_WORD})
    data.setHtml(WORD.replace("{}", "</p><p class=MsoNormal>".join(text.split("\n"))))
    return data


@pytest.mark.parametrize("text", ["Салом дунё", "Салом\nдунё\n", "Салом\tдунё"])
def test_an_ordinary_text_of_word_is_no_table(app, qt, program, text):  # noqa: F811
    """Until 1.6.0 "Link Source Descriptor" counted as a table, but Word adds it to every text."""
    program.selected, program.name = from_word(text), "winword.exe"
    run(app, qt, "alphabet")
    assert program.pasted[-1][0] == other_alphabet(text, "old") and clipboard() == "mine"
    program.selected = from_word(text)
    run(app, qt, "case")
    assert program.pasted[-1][0] == next_case(text)
    assert not app.notices


def test_a_text_of_word_is_formatted(app, qt, program):  # noqa: F811
    program.selected, program.name = from_word(LONG), "winword.exe"
    run(app, qt, "format")
    answer(app, "Bugun bozorga bordim.", "Uyga qaytdim.")
    until(qt, lambda: not app.selection.busy)
    assert program.pasted and not app.notices


def of_sheets():
    data = mime("Салом\tдунё")
    data.setHtml('<google-sheets-html-origin><table data-sheets-root="1"><td>Салом<td>дунё</table>')
    return data


@pytest.mark.parametrize(
    "data",
    [
        table,
        of_sheets,
        lambda: mime("Салом", **{windows("Biff12"): b"x"}),
        lambda: mime("Салом", **{windows("XML Spreadsheet"): b"x"}),
    ],
)
def test_a_table_is_never_changed_but_the_result_is_shown(app, qt, program, data):  # noqa: F811
    shown = []
    app.text_shown.connect(lambda *what: shown.append(what))
    program.selected = data()
    text = program.selected.text()
    run(app, qt, "case")
    assert not program.pasted and clipboard() == "mine"
    assert shown[-1][2] == next_case(text) and "таблица" in shown[-1][1] and shown[-1][4]


def test_a_frame_around_a_text_is_no_table():
    data = mime("bir\nikki")
    data.setHtml("<table><tr><td>bir<br>ikki</td></tr></table>")
    assert not isinstance(selection.text_of(data), selection.Table)


def test_a_whole_line_that_is_selected_in_an_editor(app, qt, program):  # noqa: F811
    program.selected, program.name = mime("Салом\n", **{WEB: line_copied(False)}), "code.exe"
    run(app, qt, "alphabet")
    assert program.pasted[-1][0] == "Salom\n"


def test_a_program_that_hangs_with_the_clipboard(app, qt, program):  # noqa: F811
    program.selected, program.answers = "Салом", False
    run(app, qt, "alphabet")
    assert not program.copies and "Буфер обмена занят" in app.notices[-1]


def test_our_own_window(app, qt, program):  # noqa: F811
    program.window = 9
    run(app, qt, "case")
    assert "Конвертер" in app.notices[-1] and not program.copies


# Formatting ------------------------------------------------------------------------------------------

LONG = "\n Bugun bozorga bordim non va sut oldim keyin uyga qaytdim va ovqat pishirdim \n"


def test_the_selected_text_is_formatted(app, qt, program):  # noqa: F811
    program.selected = LONG
    app.change(ai_auto=True, smart_always=True)
    run(app, qt, "format")
    assert app.status == "formatting" and app.in_use and clipboard() == "mine"  # The model needs its time.
    (number, text, lang, *_), options = program.asked[0]
    assert (text, lang, options) == (LONG, "uz", {"written": True, "title": False}) and number < 0
    answer(app, "Bugun bozorga bordim.", "Uyga qaytdim.")
    until(qt, lambda: not app.selection.busy)
    text, html, saved = program.pasted[-1]
    assert text == "\n Bugun bozorga bordim.\n\nUyga qaytdim. \n"  # Around it all stays, and no space is added.
    assert html == "<p>Bugun bozorga bordim.</p><p>Uyga qaytdim.</p>" and saved == "mine"
    assert app.status != "formatting" and not app.in_use and not app._pending


def test_formatting_that_ends_without_a_text(app, qt, program):  # noqa: F811
    for end, notice in (
        (lambda: app.hotkey.escape.emit(), "отменено"),
        (lambda: answer(app, why="time"), "не успел"),
        (lambda: answer(app, LONG.strip()), "уже в порядке"),
    ):
        program.selected = LONG
        run(app, qt, "format")
        end()
        until(qt, lambda: not app.selection.busy)
        assert notice in app.notices[-1]
        assert not program.pasted and clipboard() == "mine"


@pytest.mark.parametrize("change", ["window", "field", "selected", "nothing", "recording"])
def test_the_person_has_gone_on_meanwhile(app, qt, program, change):  # noqa: F811
    program.selected = LONG
    run(app, qt, "format")
    if change == "recording":
        app.toggle()
    elif change == "nothing":
        program.selected = ""
    else:
        setattr(program, change, "Boshqa matn" if change == "selected" else 77)
    answer(app, "Bugun bozorga bordim.", "Uyga qaytdim.")
    until(qt, lambda: not app.selection.busy)
    assert not program.pasted
    assert clipboard().strip() == "Bugun bozorga bordim.\n\nUyga qaytdim."
    assert "в буфере обмена" in app.notices[-1]


@pytest.mark.parametrize(
    ("text", "notice"),
    [
        ("Salom do'stlar", "хотя бы 5"),
        ("so'z " * 3001, "слишком длинный"),
        ("a\tb\tc\n1\t2\t3\n" * 5, "таблица"),
    ],
)
def test_texts_that_are_not_formatted(app, qt, program, text, notice):  # noqa: F811
    program.selected = text
    run(app, qt, "format")
    assert notice in app.notices[-1] and not program.asked and not program.pasted
    assert clipboard() == "mine" and not app.selection.busy


def test_without_the_model_it_is_offered(app, qt, program, monkeypatch):  # noqa: F811
    wanted = []
    app.smart_model_needed.connect(lambda: wanted.append(1))
    monkeypatch.setattr(selection.service, "ready", lambda: False)
    program.selected = LONG
    run(app, qt, "format")
    assert wanted and not program.copies and "не загружена" in app.notices[-1]


def test_a_mistake_of_the_program_does_not_block_the_hotkeys(app, qt, program, monkeypatch):  # noqa: F811
    program.selected = "Салом"
    monkeypatch.setattr(selection, "other_alphabet", lambda *_: 1 / 0)
    run(app, qt, "alphabet")
    assert "Не удалось" in app.notices[-1] and clipboard() == "mine" and not app.selection.busy
    run(app, qt, "case")
    assert program.pasted


# The background program ------------------------------------------------------------------------------


class Given:
    """What the background program hands over without any recording."""

    def __init__(self, slot, window=5):
        self.slot, self.window, self.state, self.end, self.held = slot, window, "selected", "", False
        self.closed = []

    def stop(self):
        self.closed.append("stop")

    def close(self):
        self.closed.append("close")


def test_the_background_program_asks_for_it(app, qt, program):  # noqa: F811
    program.selected = "Салом"
    given = Given("hotkey_alphabet")
    app.take_over(given)
    until(qt, lambda: not app.selection.busy)
    assert program.pasted[-1][0] == "Salom" and given.closed == ["stop", "close"]
    program.selected = "Салом"
    app.take_over(Given("hotkey_alphabet", window=6))  # The person has another window in front now.
    app.take_over(Given("hotkey"))  # No program of ours says so.
    assert len(program.pasted) == 1 and not app.recording


# What is given to the model --------------------------------------------------------------------------


def shape(text):
    return [part if isinstance(part, str) else (part.kind, part.lines, part.lead) for part in ready.parts(text)]


def test_lists_and_short_lines_stay():
    long = "Bu uzun abzas unda kamida o'n ikkita so'z bor shuning uchun uni model tartibga soladi"
    text = f"Sarlavha\n\n{long}\n\nKerak:\n- non\n- sut\n\n1.\tBir\n2.\tIkki\n   • ichkarida\r\n\r\n{long}"
    assert shape(text) == [
        ("text", ["Sarlavha"], False),
        long,
        ("text", ["Kerak:"], True),
        ("list", ["non", "sut"], False),
        ("text", ["1. Bir", "2. Ikki", "   • ichkarida"], False),
        long,
    ]
    assert not ready.is_table(text) and ready.is_table("a\tb")
    assert ready.words(text) == 2 * len(long.split())


def test_a_paragraph_of_broken_lines_is_one():
    text = "Уважаемые жители! С 27 июня в нашем доме начинается ремонт\nлифтов, поэтому первые две недели лифт в третьем подъезде\nработать не будет."  # noqa: E501
    assert shape(text) == [text.replace("\n", " ")]
    poem = "Она идёт по жизни смеясь, она легка как ветер и\nНигде на свете она лицом не ударит в грязь, и\nИспытанный прием: в компании друзей она"  # noqa: E501
    assert len(shape(poem)) == 1 and shape(poem)[0][0] == "text"


def test_time_of_a_long_text():
    started = time.monotonic()
    text = "Салом дунё, " * 16_000
    assert next_case(other_alphabet(text, "old"))
    ready.parts("so'z " * 3000)
    assert time.monotonic() - started < 2


# The voice command -----------------------------------------------------------------------------------


@pytest.mark.parametrize("phrase", ["Formatla.", "formatla", "Отформатируй!", "Пішімде", "форматта"])
def test_the_voice_command(app, qt, program, phrase):  # noqa: F811
    program.selected = LONG
    say(app, phrase)
    until(qt, lambda: program.asked)
    answer(app, "Bugun bozorga bordim.", "Uyga qaytdim.")
    until(qt, lambda: not app.selection.busy)
    assert "Uyga qaytdim." in program.pasted[-1][0] and not app.history.search()


def test_the_same_word_inside_of_a_sentence(app, qt, program, monkeypatch):  # noqa: F811
    monkeypatch.setattr(selection.desktop, "activate", lambda window: False)
    program.selected = LONG
    say(app, "Bu matnni formatla dedim.")
    assert not program.copies and "formatla dedim" in program.pasted[-1][0]


def test_the_voice_command_after_the_wake_phrase(app, qt, program):  # noqa: F811
    program.selected = LONG
    app._do_command(_Job(window=5, settings=dict(app.settings)), "Formatla.")
    until(qt, lambda: program.asked)


def test_an_older_list_of_commands_gets_the_new_ones_once(tmp_path):
    own = [
        {"phrase": "Yoz", "action": "newline", "lang": "uz"},
        {"phrase": "Formatla!", "action": "copy", "lang": "uz"},
    ]
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"commands": own, "snippets": [{"phrase": "форматта", "text": "x"}]}), encoding="utf-8")
    settings = Settings(path)
    assert settings["commands"][:2] == own
    assert [c["phrase"] for c in settings["commands"][2:]] == ["отформатируй", "пішімде"]  # The others mean something.
    settings.change(commands=own)
    assert Settings(path)["commands"] == own  # The person has deleted them.
    settings.export_to(str(tmp_path / "copy.json"))
    settings.import_from(str(tmp_path / "copy.json"))
    assert settings["commands"] == own


@pytest.mark.parametrize("version", ["1", None, True, -5, 99, [1]])
def test_a_strange_version_of_the_commands(tmp_path, version):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"commands": [], "commands_version": version}), encoding="utf-8")
    assert Settings(path)["commands_version"] == 1
