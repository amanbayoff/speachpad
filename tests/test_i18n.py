"""Every text of the interface has a translation, and the windows really use it."""

import re
import string
import sys
from pathlib import Path

import pytest
from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QLineEdit, QTableWidget, QWidget

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

import interface_texts  # noqa: E402
from test_app import app, qt  # noqa: E402, F401

from speechpad import i18n  # noqa: E402
from speechpad.i18n import tr  # noqa: E402

# Spoken phrases and other data in the code that nobody sees as a text of the interface.
SPOKEN = {
    "точка", "запятая", "вопросительный знак", "восклицательный знак", "двоеточие", "новая строка", "новый абзац",
    "удали", "отмени последнее", "скопируй", "отформатируй", "пішімде", "форматта", "нүкте", "үтір", "сұрақ белгісі", "леп белгісі", "қос нүкте", "жаңа жол",
    "жаңа абзац", "өшір", "көшіру", "привет мир это проверка", "В файле",
    "зрения|отсч[её]та|опоры|кипения|невозврата",
}  # fmt: skip


@pytest.fixture(autouse=True)
def russian_again():
    yield
    i18n.set_language("ru")


def _values(text):
    return sorted(name for _, name, _, _ in string.Formatter().parse(text) if name)


def test_every_text_is_translated():
    texts, templates = interface_texts.found()
    known = i18n.catalog()
    assert not templates  # An f-string would be a new, unknown text for each value.
    assert texts - set(known) == SPOKEN
    assert not set(known) - texts  # Nothing is left over from older versions.
    for russian, translations in known.items():
        assert len(translations) == 2
        for text in translations:
            assert text.strip(), russian
            assert _values(text) == _values(russian), russian
            assert text[:1].isspace() == russian[:1].isspace(), russian
            assert text[-1:].isspace() == russian[-1:].isspace(), russian
        assert not re.search("[А-Яа-яЁё]", translations[0]), russian


def test_languages():
    assert tr("Настройки") == "Настройки"
    i18n.set_language("uz")
    assert tr("Настройки") == "Sozlamalar"
    assert "Oʻrnini" in tr("⇄ Поменять местами")
    assert tr("{key} уже занята другой программой", key="Ctrl+F1").startswith("Ctrl+F1 ")
    i18n.set_language("uz_cyrl")
    assert tr("Настройки") == "Созламалар"
    assert tr("Запускать вместе с Windows") == "Windows билан бирга ишга тушириш"
    assert tr("Вместо {{date}}, {{time}} и {{clipboard}} в тексте фрагмента появятся сегодняшняя дата, время и "
              "скопированный текст. Он попадёт и в историю").count("{{") == 3  # fmt: skip
    i18n.set_language("kk")
    assert tr("Настройки") == "Баптаулар"
    i18n.set_language("something else")
    assert tr("Настройки") == "Настройки"


def _shown(window: QWidget):
    for widget in window.findChildren(QWidget):
        yield widget.toolTip()
        yield widget.accessibleName()
        if isinstance(widget, QLabel | QAbstractButton):
            yield widget.text()
        elif isinstance(widget, QLineEdit):
            yield widget.placeholderText()
        elif isinstance(widget, QComboBox):
            yield from (widget.itemText(i) for i in range(widget.count()))
        elif isinstance(widget, QTableWidget):
            yield from (widget.horizontalHeaderItem(i).text() for i in range(widget.columnCount()))


def test_the_windows_change_their_language_at_once(app, qt):  # noqa: F811
    from speechpad.ui.window import KEYS, Interface, Wizard

    app.settings.change(wizard_done=True, profiles_enabled=True)
    ui = Interface(qt, app)
    ui.window.show()
    ui.window.open("look")
    app.history.add("salom dunyo", "uz", 2, None)
    for _ in range(3):  # Old windows must not answer the signals any more.
        for code in ("kk", "uz"):
            app.change(ui_language=code)
            qt.processEvents()
    assert KEYS[ui.window.current] == "look"
    assert ui.window.isVisible()
    assert ui.tray.leave.text() == "Chiqish"
    app.notice.emit("test", "info")
    for key in KEYS:
        ui.window.open(key)
        qt.processEvents()
    wizard = Wizard(app, ui.window)
    for step in range(4):
        wizard._go(step)
    names = set(i18n.UI_LANGUAGES.values())
    russian = {t for w in (ui.window, ui.floating, ui.toast, wizard) for t in _shown(w)
               if re.search("[А-Яа-яЁё]", t) and t not in names}  # fmt: skip
    assert not russian
    app.change(ui_language="ru")
    qt.processEvents()
    assert ui.tray.leave.text() == "Выход"
    app.settings_changed.emit()
    app.status_changed.emit()
    ui.window.hide()


def test_the_wizard_can_change_the_language(app, qt):  # noqa: F811
    from speechpad.ui.window import Wizard

    wizard = Wizard(app)
    wizard._language("uz")
    assert wizard.again
    assert not app.settings["wizard_done"]
    assert app.settings["ui_language"] == "uz"
