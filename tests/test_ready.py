"""Texts that somebody has written: what the model may change in them, and what it may not."""

import re

import pytest
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QGuiApplication
from test_app import qt  # noqa: F401

from speechpad.smart import engine, markup, prompts, ready
from speechpad.smart.engine import CPU, Failure
from speechpad.smart.markup import LIST, TEXT, Block
from speechpad.win import desktop


class Model:
    """Gives prepared answers. `None` repeats the text."""

    device, load_seconds = CPU, 0.0

    def __init__(self, *answers):
        self.answers, self.styles, self.titles = list(answers), [], []

    def ask(self, text, part, style, seconds, stop=None):
        self.styles.append(style)
        self.titles.append(part.titled)
        return {"text": self.answers.pop(0) or text}


def write(text, *answers, title=False):
    return ready.write(Model(*answers), text, "uz", title=title).blocks


def test_the_marks_of_the_person_stay():
    text = "— Prof. Karimov (Toshkent) keldi... Nega?! iPhone va https://a.uz/b, «Ha» — dedi u; lekin bormadi…"
    answer = "Prof. Karimov (Toshkent) keldi.\n\nNega!\n\niPhone va https://a.uz/b «Ha» dedi u, lekin, bormadi."
    # The last answer has lost the dashes and the dots, and it has put commas and full stops.
    assert markup.to_plain(write(text, answer)) == text


def test_only_whole_sentences_make_paragraphs():
    text = "Ertaga soat 9 da keling, chunki yig'ilish erta boshlanadi va hamma shu yerda bo'lishi kerak ekan. Rahmat sizga."
    answer = (
        "Ertaga soat 9 da keling.\n\nChunki yig'ilish erta boshlanadi va hamma shu yerda. "
        "Bo'lishi kerak ekan.\n\nRahmat sizga."
    )
    assert markup.to_plain(write(text, answer)) == text  # And two paragraphs with 17 and 2 words are one.


def test_a_text_without_marks_gets_them():
    text = "ertaga kelaman iPhone olib kel tez tez yur"
    marked = "Ertaga kelaman. iPhone olib kel, tez-tez yur."
    assert markup.to_plain(write(text, marked, None)) == "Ertaga kelaman. iPhone olib kel, tez tez yur."


def test_an_enumeration_becomes_a_list():
    text = "Nima kerak? Olish kerak: 2 kilo non, sut, tuz va choy. Pulni unutma!"
    answer = "Nima kerak? Olish kerak:\n- 2 kilo non\n- sut\n- tuz\n- va choy.\n\nPulni unutma."
    blocks = write(text, answer)
    assert [(b.kind, b.lines) for b in blocks] == [
        (TEXT, ["Nima kerak? Olish kerak:"]),
        (LIST, ["2 kilo non", "Sut", "Tuz", "Va choy"]),
        (TEXT, ["Pulni unutma!"]),
    ]


def test_the_question_before_a_list_stays_a_question():
    blocks = write("Nima kerak? Non, sut, tuz, choy.", "Nima kerak:\n- Non\n- Sut\n- Tuz\n- Choy.")
    assert blocks == [Block(TEXT, ["Nima kerak?"], lead=True), Block(LIST, ["Non", "Sut", "Tuz", "Choy"])]


@pytest.mark.parametrize(
    "answer",
    [
        "Bugun men bozorga bormadim va sut oldim.",
        "Bugun bozorga men bordim va sut oldim.",
        "Bugun men bozorga bordim va sut.",
        "Bugun men bozorga bordim va sut oldim. Rahmat.",
        "",
    ],
)
def test_no_word_can_change(answer):
    with pytest.raises(Failure) as failure:
        write("Bugun men bozorga bordim va sut oldim.", answer or "\n")
    assert failure.value.why == "check"


def test_nothing_is_added_to_the_end():
    for text in ("Bugun men bozorga bordim va (sut oldim)", 'U menga "bugun kelmayman, kutma" dedi, "xayr."'):
        assert markup.to_plain(write(text, None, None)) in (text, text + ".")
    for text in ("Batafsil ma'lumot olish uchun https://a.uz/yangi", "Savollar bo'lsa, telefon raqami 998901234567"):
        assert markup.to_plain(write(text, None, None)) == text  # A full stop would become a part of the address.
    assert markup.to_plain(write("Kerakli narsalar ro'yxati, u uzun, quyidagicha:", None, None))[-1] == ":"


def test_a_greeting_stands_alone_and_short_paragraphs_are_joined():
    text = "Assalomu alaykum, hamkasblar! Bugun ish kam. Ertaga ko'p. Keling."
    blocks = write(text, text.replace(". ", ".\n\n").replace("! ", "!\n\n"))
    assert [b.lines[0] for b in blocks] == ["Assalomu alaykum, hamkasblar!", "Bugun ish kam. Ertaga ko'p. Keling."]


def test_only_a_file_gets_a_title():
    text = "Yangi loyiha haqida gaplashdik. " + "Ishni ertaga boshlaymiz va hammani chaqiramiz. " * 6
    model = Model(None)
    ready.write(model, text, "uz")
    assert model.titles == [False] and model.styles == [prompts.KEEP]
    blocks = write(text, f"# Yangi loyiha\n{text}", title=True)
    assert blocks[0] == Block(markup.TITLE, ["Yangi loyiha"])


def test_a_long_text_keeps_every_word():
    said = " ".join(f"So'z{i} yana {i} marta aytildi." for i in range(400))
    text = f"{said}\n\n- bir\n- ikki\n\n{said}"
    model = Model(*[None] * 40)
    shown = markup.to_plain(ready.write(model, text, "uz").blocks)
    assert re.findall(r"[\w']+", shown) == re.findall(r"[\w']+", text)
    assert len(model.styles) > 2000 / engine.PART_WORDS


# The clipboard -----------------------------------------------------------------------------------------


@pytest.fixture
def clipboard(qt, monkeypatch):  # noqa: F811
    monkeypatch.setattr(desktop, "_loan", None)
    clipboard = QGuiApplication.clipboard()
    monkeypatch.setattr(clipboard, "ownsClipboard", lambda: True)
    clipboard.setText("mine")
    return clipboard


def test_the_clipboard_comes_back_after_two_insertions_in_a_row(clipboard):
    first = desktop._Loan(desktop.borrow(), "ours")
    clipboard.setText("ours")
    desktop._loan = first
    assert desktop.lent()
    second = desktop._Loan(desktop.borrow(), "ours too")  # The first text has not been taken away yet.
    assert second.saved.text() == "mine" and not desktop.lent()
    clipboard.setText("ours too")
    desktop._loan = second
    desktop._return(first)  # The timer of the first one comes too late.
    assert clipboard.text() == "ours too"
    desktop._return(second)
    assert clipboard.text() == "mine"


def test_what_the_person_copies_meanwhile_stays(clipboard):
    loan = desktop._loan = desktop._Loan(desktop.borrow(), "ours")
    clipboard.setText("newer")
    assert not desktop.lent()
    desktop._return(loan)
    assert clipboard.text() == "newer"
    desktop.give_back(QMimeData())  # It was empty before.
    assert clipboard.text() == ""
