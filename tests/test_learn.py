"""Correcting a text by hand, and what the dictionary learns from it."""

import time

import pytest
from test_app import app, qt, say  # noqa: F401

from speechpad.smart import markup
from speechpad.text.learn import corrected
from speechpad.ui.pages import HomePage, LessonBar

SAID = "Bugun Toshkanda yangi maktab ochildi. Unda Karimof ishlaydi."


@pytest.mark.parametrize(
    ("old", "new", "pairs"),
    [
        (SAID, SAID.replace("Karimof", "Karimov"), [("Karimof", "Karimov")]),
        ("Men ozbekman.", "Men o'zbekman.", [("ozbekman", "o'zbekman")]),
        ("Мен Казакстанда", "Мен Қазақстанда", [("Казакстанда", "Қазақстанда")]),
        ("Bir gap", "Bir gap.", []),  # Only a mark.
        ("bir gap", "Bir Gap", []),  # Only capitals.
        ("oʻzbek tili", "o'zbek tili", []),  # Only another apostrophe.
        ("men kitobni oldim", "men kitobga oldim", []),  # Another ending is no spelling.
        ("men kitob oldim", "men kitobni oldim", []),
        ("men olma yedim", "men nok yedim", []),  # Another word.
        ("5 kilo", "6 kilo", []),
        ("в 10 домов", "в 12 домов", []),
        ("bu ish yaxshi bo'ldi", "ertaga hammamiz shaharga boramiz", []),  # Another sentence.
        ("bir ikki", "bir ikki uch", []),
        ("bir ikki uch", "bir uch", []),
        ("", "salom", []),
        ("salom", "", []),
        ("aaa bbbb cccc dddd eeee", "aaa bbbc cccd ddde eeef", []),  # Neighbours were changed together.
    ],
)
def test_what_is_a_corrected_word(old, new, pairs):
    assert corrected(old, new) == pairs


def test_a_long_text_does_not_stop_the_window():
    text = " ".join(f"so'z{i % 700} yana" for i in range(9000))
    begin = time.monotonic()
    assert corrected(text, text.replace("so'z5 ", "so'zz ", 1) + " Karimov") == []
    corrected(text, " ".join(reversed(text.split())))
    corrected("a" * 200_000, "b" * 200_000)
    corrected("a-" * 50_000, "a'" * 50_000)
    assert time.monotonic() - begin < 5


def edit(page, old, new):
    """Do what a person does with the keyboard."""
    cursor = page.text.document().find(old)
    assert not cursor.isNull()
    cursor.insertText(new)


@pytest.fixture
def page(app):  # noqa: F811
    say(app, SAID)
    page = HomePage(app)
    page.bar = page.findChild(LessonBar)
    return page


def test_the_last_result_is_corrected(app, page):  # noqa: F811
    assert page.keep.isHidden() and page.bar.isHidden() and not page.text.isReadOnly()
    edit(page, "Karimof", "Karimov")
    assert not page.keep.isHidden() and app.last.text == SAID
    app.history_changed.emit()  # Something else happens in the history: the correction stays.
    assert "Karimov" in page.text.toPlainText()
    page.keep.click()
    right = SAID.replace("Karimof", "Karimov")
    assert app.last.text == app.history.get(app.last.row)["text"] == right and page.keep.isHidden()
    assert not page.bar.isHidden() and "Karimov" in page.bar.question.text()
    assert app.settings["dictionary"] == []  # Not without a consent.
    page.bar.yes.click()
    assert app.settings["dictionary"] == [{"heard": "Karimof", "write": "Karimov"}] and page.bar.isHidden()
    say(app, SAID)
    assert app.last.text == right


def test_what_was_rejected_is_not_offered_again(app, page):  # noqa: F811
    for number in (2, 3):
        edit(page, "Karimof", "Karimov")
        page.keep.click()
        assert page.bar.isHidden() == (number == 3)
        page.bar.no.click()
        say(app, SAID)
    assert app.settings["dictionary"] == []
    assert app.settings["dictionary_rejected"] == [{"heard": "Karimof", "write": "Karimov"}]


@pytest.mark.parametrize("key", ["learn_words", "dictionary_enabled"])
def test_it_can_be_switched_off(app, page, key):  # noqa: F811
    app.change(**{key: False})
    edit(page, "Karimof", "Karimov")
    page.keep.click()
    assert "Karimov" in app.last.text and page.bar.isHidden()


@pytest.mark.parametrize("save", [True, False])
def test_a_new_text_does_not_eat_the_correction(app, page, save):  # noqa: F811
    app.change(save_history=save)
    if not save:
        say(app, SAID)
    row = app.last.row
    edit(page, "Karimof", "Karimov")
    say(app, "Boshqa gap keldi.")
    assert app.last.text == page.text.toPlainText() == "Boshqa gap keldi." and page.keep.isHidden()
    if save:
        assert "Karimov" in app.history.get(row)["text"]
    edit(page, "gap", "xabar")
    app.learn(SAID, SAID.replace("Karimof", "Karimov"), "uz")
    assert not page.bar.isHidden()
    app.clear_history()
    assert page.bar.isHidden() and page.text.toPlainText() == "" and page.text.isReadOnly() and not app.history.search()


def test_the_copy_is_the_corrected_text(app, page):  # noqa: F811
    from PySide6.QtGui import QGuiApplication

    edit(page, "Karimof", "Karimov")
    page.copy.click()
    assert "Karimov" in QGuiApplication.clipboard().text()
    edit(page, "Karimov", "Karimova")
    page.hidden()
    assert "Karimova" in app.last.text


def test_the_formatting_stays(app, page):  # noqa: F811
    blocks = [markup.Block(markup.TITLE, ["Reja"]), markup.Block(markup.LIST, ["olma", "anorr"])]
    app.history.set_formatted(app.last.row, blocks, "reja olma anorr")
    app._show_last(markup.to_plain(blocks), blocks, "reja olma anorr")
    app.history_changed.emit()
    edit(page, "anorr", "nanor")
    page.keep.click()
    assert app.last.blocks == [blocks[0], markup.Block(markup.LIST, ["olma", "nanor"])]
    assert app.history.get(app.last.row)["plain"] == "reja olma anorr"
    edit(page, "olma", "olma\nnok")  # One more line: the text wins over its formatting.
    page.keep.click()
    assert app.last.blocks == [] and app.last.text == "Reja\n\n- olma\nnok\n- nanor"


def test_uzbek_cyrillic_is_learned_in_the_letters_of_the_model(app):  # noqa: F811
    app.change(uz_alphabet="cyrillic")
    app.learn("Бугун Каримоф келди", "Бугун Каримов келди", "uz")
    app.answer_lesson(True)
    assert app.settings["dictionary"] == [{"heard": "Karimof", "write": "Karimov"}]
    say(app, "Bugun Karimof keldi va ishladi.")
    assert app.last.text == "Бугун Каримов келди ва ишлади."


def test_the_text_of_a_file_teaches_too(app, tmp_path):  # noqa: F811
    from speechpad.ui.files_page import FilesPage

    page, path = FilesPage(app), tmp_path / "a.mp3"
    bar = page.findChild(LessonBar)
    path.write_bytes(b"x")
    page.open([str(path)])
    words = [[word, i, i + 0.5] for i, word in enumerate(SAID.split())]
    app.engine.file_done.emit(app.files._job, words, 9.0)
    edit(page, "Karimof", "Karimov")
    assert bar.isHidden()  # Not while the person types.
    page.text.left.emit()
    assert not bar.isHidden()
    bar.no.click()
    assert bar.isHidden() and "Karimov" in app.files.items[0].text
