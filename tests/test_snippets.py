"""Snippets: one short phrase becomes a saved text."""

import json

import pytest
from test_app import app, qt, say  # noqa: F401

from speechpad.config import DEFAULTS, Settings
from speechpad.text.pipeline import finish
from speechpad.text.snippets import find

ADDRESS = "Toshkent sh., Chilonzor tumani, 12-uy, 45-xonadon"


def row(phrase, text=ADDRESS):
    return {"phrase": phrase, "text": text}


@pytest.mark.parametrize(
    ("phrase", "said"),
    [
        ("manzil", "Manzil."), ("Manzil", "MANZIL!"), ("manzil", " manzil… "), ("mening manzilim", "Mening, manzilim."),
        ("манзил", "Manzil."), ("manzil", "Манзил"), ("ish joyi", "Иш жойи."), ("tug'ilgan kun", "Tugʻilgan kun."),
        ("туғилган кун", "Tug‘ilgan kun"), ("tuğilgan kun", "Tug'ilgan kun"), ("tog'", "Tog’."), ("iş joyi", "Ish joyi"),
        ("мекенжай", "Мекенжай."), ("үй мекенжайы", "Үй мекенжайы?"), ("қолтаңба", "ҚОЛТАҢБА"), ("әже", "Әже."),
        ("мой адрес", "Мой адрес."), ("e-mail", "E-mail."), ("e mail", "E-mail."),
    ],
)  # fmt: skip
def test_phrase_is_found(phrase, said):
    assert find(said, [row("boshqa", "x"), row(phrase)]) == ADDRESS


@pytest.mark.parametrize(
    ("phrase", "said"),
    [
        ("manzil", "Manzil noto'g'ri yozilgan."),
        ("manzil", "manzilim"),
        ("мел", "Мель."),
        ("!!!", "?"),
        ("", ""),
        ("a", ""),
    ],
)
def test_ordinary_speech_is_safe(phrase, said):
    assert find(said, [row(phrase)]) is None


def test_exact_phrase_wins_over_another_alphabet():
    assert find("manzil", [row("манзил", "1"), row("manzil", "2")]) == "2"


def settings(**values):
    return {**DEFAULTS, **values}


@pytest.mark.parametrize("alphabet", ["old", "new", "cyrillic"])
def test_text_is_written_exactly_as_saved(alphabet):
    text = "Shahar nuqta yangi qator\nchoy"
    result = finish("Manzil.", settings(snippets=[row("manzil", text)], uz_alphabet=alphabet))
    assert (result.text, result.action, result.words) == (text, None, 1)


def test_snippets_work_when_commands_are_off():
    assert finish("Manzil.", settings(snippets=[row("manzil")], commands_enabled=False)).text == ADDRESS


@pytest.mark.parametrize(
    ("phrase", "text", "action"),
    [
        ("yangi qator", "\n", None),
        ("nuqta", ".", None),
        ("o'chir", "", "undo"),
        ("точка", ".", None),
        ("өшір", "", "undo"),
    ],
)
def test_voice_commands_win(phrase, text, action):
    result = finish(phrase.capitalize() + ".", settings(snippets=[row(phrase)]))
    assert (result.text, result.action) == (text, action)


def test_commands_inside_a_phrase_still_work():
    result = finish("Manzil nuqta yangi qator salom", settings(snippets=[row("manzil")]))
    assert result.text == "Manzil.\nSalom"


def test_dictation_puts_the_saved_text_everywhere(app):  # noqa: F811
    typed = []
    app._type = lambda text, _: typed.append(text)
    app.change(snippets=[row("manzil")])
    say(app, "Manzil.")
    assert typed == [ADDRESS] == [app.last.text] == [app.history.search()[0]["text"]]
    heard = []
    app.start_recording(lambda text, note: heard.append(text))  # A microphone test shows what was heard.
    app.stop_recording()
    app.engine.result.emit(len(app.engine.requests), "Manzil.", 2.0, 0.1)
    assert heard == ["Manzil."]


def test_snippets_are_saved_and_restored(tmp_path):
    first = Settings(tmp_path / "settings.json")
    first.change(snippets=[row("manzil", "bir\nikki")])
    assert Settings(first.path)["snippets"] == [row("manzil", "bir\nikki")]
    old = json.loads(first.path.read_text(encoding="utf-8"))
    del old["snippets"], old["preview"]  # The file of the version before.
    first.path.write_text(json.dumps(old), encoding="utf-8")
    assert (Settings(first.path)["snippets"], Settings(first.path)["preview"]) == ([], True)


def test_page_adds_changes_and_deletes(app, monkeypatch):  # noqa: F811
    from speechpad.ui import settings_pages
    from speechpad.ui.dialogs import EntryDialog

    answers, problems = [], []

    def fill(dialog):
        phrase, text = answers.pop(0)
        dialog.fields["phrase"].setText(phrase)
        dialog.fields["text"].setPlainText(text)
        dialog._save()
        problems.append(dialog.error.text())
        return dialog.result()

    monkeypatch.setattr(EntryDialog, "exec", fill)
    page = settings_pages.CommandsPage(app)
    answers += [("manzil", ADDRESS), ("Манзил", "x"), ("nuqta", "x"), ("...", "x"), ("telefon", "")]
    answers += [("telefon", "x" * 5001), ("telefon", "+998\n00")]
    for _ in range(7):
        page.add_snippet.click()
    assert app.settings["snippets"] == [row("manzil"), row("telefon", "+998\n00")]
    assert [bool(p) for p in problems] == [False, True, True, True, True, True, False]
    assert page.snippets.rowCount() == 2
    answers.append(("manzil", "yangi"))  # The phrase of the row itself is not a repetition.
    page._edit("snippets", 0)
    assert app.settings["snippets"][0] == row("manzil", "yangi")
    page._delete("snippets", 0)
    assert app.settings["snippets"] == [row("telefon", "+998\n00")]
