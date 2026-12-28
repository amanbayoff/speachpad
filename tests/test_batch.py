"""Formatting in the background: the queue, the page for texts, the history and the files."""

import html
import re

import pytest
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QPushButton
from test_app import app, qt, say  # noqa: F401

from speechpad.smart import batch, engine, markup, ready
from speechpad.smart.engine import CPU, Outcome

LONG = " ".join(f"So'z{i} yana {i} marta aytildi va yozildi." for i in range(200))


class Model:
    """Answers the pieces one after another when the test wants it."""

    def __init__(self, app):  # noqa: F811
        self.app, self.asked, self.cancelled = app, [], []

    def ask(self, number, text, lang, style, wish, reserved=0, written=False, title=True):
        self.asked.append((number, text, title))

    def cancel(self, numbers=None):
        self.cancelled.append(numbers)

    def answer(self, why=""):
        """Answer the newest piece: every sentence becomes a paragraph."""
        number, text, title = self.asked[-1]
        blocks = [markup.Block(markup.TITLE, ["Sarlavha"])] if title else []
        blocks += [markup.Block(markup.TEXT, [line]) for line in re.split(r"(?<=\.) ", text)]
        self.app.formatter.done.emit(number, None if why else Outcome(blocks, CPU), why)

    def finish(self):
        """Answer until nobody asks any more."""
        count = 0
        while count != len(self.asked):
            count = len(self.asked)
            self.answer()


@pytest.fixture
def model(app, monkeypatch):  # noqa: F811
    model = Model(app)
    monkeypatch.setattr(app.formatter, "ask", model.ask)
    monkeypatch.setattr(app.formatter, "cancel", model.cancel)
    monkeypatch.setattr(batch.ready, "LEAST", 5)
    monkeypatch.setattr("speechpad.smart.service.ready", lambda: True)
    return model


def words(blocks):
    return markup.to_plain([b for b in blocks if b.kind != markup.TITLE]).split()


def test_no_word_is_lost_between_the_pieces(app, model):  # noqa: F811
    text = f"Kirish\n\n{LONG}\n\n- bir\n- ikki\n\n{LONG.replace('.', '')}"
    job = app.batch.start(text, batch.MANY)
    model.finish()
    assert job.state == batch.DONE and job.percent == 100 and not app.batch.busy
    assert words(job.blocks) == words(ready.parts(text)[:1]) + LONG.split() + ["-", "bir", "-", "ikki"] + (
        LONG.replace(".", "").split()
    )
    assert all(len(text.split()) <= engine.PART_WORDS + engine.MIN_WORDS for _, text, _ in model.asked)
    titles = [title for *_, title in model.asked]
    assert titles == [i % batch.TITLE_EVERY == 0 for i in range(len(titles))] and len(titles) > 10


def test_dictation_goes_first(app, model):  # noqa: F811
    seen = []
    app.batch.changed.connect(lambda job: seen.append(job.percent))
    job = app.batch.start(LONG)
    model.answer()
    assert job.position == 1 and app.in_use and not app.may_rest
    app.toggle()
    assert model.cancelled == [{model.asked[-1][0]}]
    model.answer("cancelled")  # The engine answers for the piece that was taken back.
    app.toggle()
    count = len(model.asked)
    app.engine.result.emit(1, "Gap.", 2.0, 0.1)
    assert len(model.asked) == count + 1 and model.asked[-1][1] == model.asked[-2][1]  # The same piece again.
    model.finish()
    assert job.state == batch.DONE and words(job.blocks) == LONG.split()
    assert seen == sorted(seen) and seen[-1] == 100


def test_what_the_model_does_not_manage_stays(app, model):  # noqa: F811
    job = app.batch.start(LONG)
    model.answer()
    model.answer("check")
    model.finish()
    assert job.state == batch.DONE and job.plain == 1 and words(job.blocks) == LONG.split()


@pytest.mark.parametrize(("why", "answers"), [("model", 1), ("memory", 1), ("time", 2)])
def test_a_model_that_does_not_work_ends_it(app, model, why, answers):  # noqa: F811
    job, other = app.batch.start(LONG), app.batch.start("Bir ikki uch to'rt besh olti.")
    for _ in range(answers):
        model.answer(why)
    assert (job.state, job.why) == (batch.FAILED, why)
    model.answer("check")
    assert other.state == batch.FAILED and not app.batch.busy


def test_stopping(app, model):  # noqa: F811
    first, second = app.batch.start(LONG), app.batch.start(LONG)
    app.batch.stop(second)
    assert second.state == batch.STOPPED and not model.cancelled
    app.batch.stop(first)
    assert model.cancelled == [{model.asked[-1][0]}] and not app.batch.busy
    model.answer("cancelled")
    app.batch.stop(first)
    assert len(model.asked) == 1


# The page for texts ------------------------------------------------------------------------------------


def test_the_page_for_texts(app, model):  # noqa: F811
    from speechpad.ui.pages import ConverterPage

    page = ConverterPage(app)
    assert not page.format.isEnabled() and not page.copy.isEnabled()
    page.source.setPlainText("bugun havo yaxshi. ertaga yomg'ir yog'adi.")
    for expected in ("Bugun havo yaxshi. Ertaga yomg'ir yog'adi.", "BUGUN HAVO YAXSHI. ERTAGA YOMG'IR YOG'ADI."):
        page.case.click()
        assert page.target.toPlainText() == expected
    page.convert.click()
    assert page.target.toPlainText() == "бугун ҳаво яхши. эртага ёмғир ёғади."
    page.format.click()
    assert page.format.text() == "Остановить" and not page.convert.isEnabled() and "0 %" in page.state.text()
    model.finish()
    assert page.format.text() == "Отформатировать" and page.convert.isEnabled() and not page.state.text()
    page.copy.click()
    data = QGuiApplication.clipboard().mimeData()
    assert data.text() == "bugun havo yaxshi.\n\nertaga yomg'ir yog'adi."
    assert html.unescape(data.html()) == "<p>bugun havo yaxshi.</p><p>ertaga yomg'ir yog'adi.</p>"
    page.swap.click()
    assert page.source.toPlainText() == "bugun havo yaxshi.\n\nertaga yomg'ir yog'adi."
    page.source.setPlainText(LONG)
    page.format.click()
    page.format.click()  # It was "stop".
    assert "отменено" in page.state.text() and page.job is None


def test_the_page_for_texts_refuses(app, model, monkeypatch):  # noqa: F811
    from speechpad.ui.pages import ConverterPage

    page, wanted = ConverterPage(app), []
    app.smart_model_needed.connect(lambda: wanted.append(1))
    page.source.setPlainText("Ikki so'z")
    page.format.click()
    assert "хотя бы 5" in app.notices[-1] and not wanted
    monkeypatch.setattr("speechpad.smart.service.ready", lambda: False)
    page.source.setPlainText(LONG)
    page.format.click()
    assert wanted and not model.asked and page.job is None


# The history -------------------------------------------------------------------------------------------


def test_a_text_of_the_history(app, model):  # noqa: F811
    from speechpad.history import blocks_of
    from speechpad.ui.pages import HistoryPage

    say(app, "Bugun havo yaxshi. Ertaga yomg'ir yog'adi.")
    row, page = app.last.row, HistoryPage(app)
    page.show()
    page.shown()

    def find(text):
        return next((b for b in page.list.itemAt(0).widget().findChildren(QPushButton) if b.text() == text), None)

    find("Отформатировать").click()
    assert app.row_jobs and find("Остановить") and model.asked[-1][2]  # The first piece may get a title.
    find("Остановить").click()
    model.answer("cancelled")
    assert not app.row_jobs and not blocks_of(app.history.get(row))
    find("Отформатировать").click()
    model.finish()
    saved = app.history.get(row)
    assert saved["plain"] == "Bugun havo yaxshi. Ertaga yomg'ir yog'adi."
    assert saved["text"] == app.last.text == "Sarlavha\n\nBugun havo yaxshi.\n\nErtaga yomg'ir yog'adi."
    assert find("Отформатировать") is None
    find("Копировать").click()
    assert QGuiApplication.clipboard().mimeData().html().startswith("<h2>Sarlavha</h2>")
    find("Как сказано").click()
    find("Копировать").click()
    assert QGuiApplication.clipboard().text() == saved["plain"]
    page.close()


@pytest.mark.parametrize("change", ["other", "delete", "clear", "fail"])
def test_the_history_has_changed_meanwhile(app, model, change):  # noqa: F811
    say(app, "Bugun havo yaxshi. Ertaga yomg'ir yog'adi.")
    row = app.last.row
    app.format_row(row)
    if change == "other":
        app.history.change(row, "Boshqa matn")
    elif change == "delete":
        app.history.delete(row)
    elif change == "clear":
        app.clear_history()
    model.answer("model" if change == "fail" else "")
    assert not app.row_jobs and not app.batch.busy
    texts = [r["text"] for r in app.history.search()]
    kept = {"other": ["Boshqa matn"], "fail": ["Bugun havo yaxshi. Ertaga yomg'ir yog'adi."]}
    assert texts == kept.get(change, [])
    app.format_row(999)
