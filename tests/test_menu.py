"""The menu that opens above any program: what it offers, and what happens to the text and the clipboard."""

import json
import socket
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit, QTextEdit
from test_app import app, qt, say  # noqa: F401
from test_features import until
from test_selection import answer, clipboard, program  # noqa: F401
from test_tray import Background

from speechpad import actions, selection
from speechpad.actions import OFFLINE, ONLINE
from speechpad.app import _Typed
from speechpad.config import Settings
from speechpad.smart import markup
from speechpad.ui import own_text, palette
from speechpad.ui.palette import Palette
from speechpad.win import desktop
from speechpad.win.hotkey import ACTION, MOST_ACTIONS, SLOTS, Hotkey

NOTHING = "Сначала выделите текст"


@pytest.fixture
def menu(app, program, monkeypatch):  # noqa: F811
    """The menu above the other program."""
    monkeypatch.setattr(selection, "QUICK_SECONDS", 0.01)
    monkeypatch.setattr(selection, "BACK_SECONDS", 0.1)
    program.brought, program.erased = [], []

    window = Palette(app)
    own = int(window.winId())

    def bring(handle):
        if handle != own:  # The menu itself asks for the front only in Windows.
            program.brought.append(handle)
            program.window = handle
        return True

    monkeypatch.setattr(desktop, "bring", bring)
    monkeypatch.setattr(desktop, "caret", lambda window: None)
    window.pages, window.words = [], []
    app.assist.page.connect(window.pages.append)
    app.assist.word.connect(window.words.append)
    yield window
    window.close()


def opened(app, qt, menu):  # noqa: F811
    app.hotkey.menu.emit()
    until(qt, lambda: menu.isVisible() and not app.selection.busy)


def titles(part):
    return [part.list.item(i).text() for i in range(part.list.count())]


def pick(app, qt, menu, title):  # noqa: F811
    """Click a line, and let everything end."""
    for part in menu._visible():
        for number in range(part.list.count()):
            if part.list.item(number).text() == title:
                part.list.itemClicked.emit(part.list.item(number))
                until(
                    qt,
                    lambda: (
                        not app.selection.busy
                        and (not app.assist.busy or app.assist.talk)
                        or menu.inside
                        and menu.isVisible()
                    ),
                )
                return
    raise AssertionError(f"{title} is not in {[titles(p) for p in menu._visible()]}")


# What is offered -------------------------------------------------------------------------------------


def test_the_two_parts_are_apart(app, qt, program, menu):  # noqa: F811
    program.selected = "salom dunyo"
    opened(app, qt, menu)
    assert "без интернета" in menu.offline.title.text() and "интернет" in menu.online.title.text()
    offline = {row.id for row in app.assist.rows(OFFLINE)}
    online = {row.id for row in app.assist.rows(ONLINE)}
    assert not any(name.startswith(("ai.", "own.")) for name in offline)
    assert all(name.startswith(("ai.", "own.")) for name in online)
    assert online == {"ai.connect"}  # No service is connected.
    pick(app, qt, menu, "Подключить модель")
    assert menu.pages == ["ai"] and not program.pasted


def test_a_selected_text_brings_its_actions_to_the_top(app, qt, program, menu):  # noqa: F811
    program.selected = "salom dunyo"
    opened(app, qt, menu)
    assert titles(menu.offline)[:4] == ["Сменить алфавит", "Сменить регистр", "Отформатировать", "Добавить в словарь…"]
    assert menu.state.text() == "Выделено слов: 2" and clipboard() == "mine"
    app.assist.leave()
    program.selected = "bir ikki uch tort besh olti"  # Not a word for the dictionary.
    opened(app, qt, menu)
    assert "Добавить в словарь…" not in titles(menu.offline)


def test_nothing_selected_is_a_state_of_its_own(app, qt, program, menu):  # noqa: F811
    opened(app, qt, menu)
    assert "Текст не выделен" in menu.state.text()
    assert titles(menu.offline) == ["Начать диктовку", "Распознать файл", "Конвертер", "История", "Настройки"]
    assert not app.notices and clipboard() == "mine"


def test_a_text_that_comes_late_changes_the_open_menu(app, qt, program, menu, monkeypatch):  # noqa: F811
    monkeypatch.setattr(selection, "COPY_SECONDS", 5)
    app.hotkey.menu.emit()
    until(qt, menu.isVisible)
    assert app.selection.busy and "Сменить регистр" not in titles(menu.offline)
    program.selected = "kechikkan matn"
    program.press_copy()
    until(qt, lambda: not app.selection.busy)
    assert titles(menu.offline)[1] == "Сменить регистр" and clipboard() == "mine"


def test_a_closed_menu_stays_closed(app, qt, program, menu, monkeypatch):  # noqa: F811
    """The program still waits for the copied text when the person closes the menu at once."""
    monkeypatch.setattr(selection, "COPY_SECONDS", 5)
    app.hotkey.menu.emit()
    until(qt, menu.isVisible)
    assert app.selection.busy
    QTest.keyClick(menu.search, Qt.Key.Key_Escape)
    until(qt, lambda: not app.selection.busy)
    qt.processEvents()
    assert not menu.isVisible() and not app.assist.busy
    app.hotkey.menu.emit()  # It can be opened again.
    until(qt, menu.isVisible)


def test_what_is_impossible_is_not_offered(app, qt, program, menu):  # noqa: F811
    app.change(snippets=[{"phrase": "manzil", "text": "Toshkent"}])
    program.window = 0
    say(app, "oxirgi matn")
    program.window = 5
    app.last.typed.append(_Typed(5, "x"))
    opened(app, qt, menu)
    shown = titles(menu.offline)
    for title in ("Вставить последний текст", "Отменить последнюю вставку", "Фрагменты", "Последние тексты"):
        assert title in shown


def test_the_order_and_what_is_hidden(app, qt, program, menu):  # noqa: F811
    app.change(menu_hidden=["open.file"], menu_order=["open.history", "open.converter", "talk.start"])
    opened(app, qt, menu)
    assert titles(menu.offline) == ["История", "Конвертер", "Начать диктовку", "Настройки"]
    order = actions.moved(app.settings, OFFLINE, "open.converter", -1)
    assert order[:2] == ["open.converter", "open.history"] and len(order) == len(actions.ALL)
    assert actions.moved({**app.settings, "menu_order": order}, OFFLINE, "open.converter", -1) == order


def test_the_search(app, qt, program, menu):  # noqa: F811
    program.selected = "salom"
    opened(app, qt, menu)
    menu.search.setText("регистр")
    assert titles(menu.offline) == ["Сменить регистр"] and not titles(menu.online)
    menu.search.setText("yo'q narsa")
    assert menu.current[1] == -1 and menu.offline.empty.isVisibleTo(menu)
    QTest.keyClick(menu.search, Qt.Key.Key_Return)  # There is nothing to choose.
    assert menu.isVisible()


def test_everything_works_with_the_keyboard(app, qt, program, menu):  # noqa: F811
    app.change(snippets=[{"phrase": "manzil", "text": "Toshkent"}, {"phrase": "ism", "text": "Ali"}])
    program.selected = "salom"
    opened(app, qt, menu)
    keys = Qt.Key
    assert menu.current == (menu.offline, 0)
    QTest.keyClick(menu.search, keys.Key_Down)
    assert menu.current == (menu.offline, 1)
    QTest.keyClick(menu.search, keys.Key_Up)
    QTest.keyClick(menu.search, keys.Key_Up)  # Before the first line is the last one of the other part.
    assert menu.current == (menu.online, 0)
    QTest.keyClick(menu.search, keys.Key_Left)
    assert menu.current[0] is menu.offline
    QTest.keyClick(menu.search, keys.Key_Tab)
    assert menu.current[0] is menu.online
    QTest.keyClick(menu.search, keys.Key_Tab)
    while menu.current[1] != titles(menu.offline).index("Фрагменты"):
        QTest.keyClick(menu.search, keys.Key_Down)
    QTest.keyClick(menu.search, keys.Key_Right)
    assert menu.inside == "insert.snippets" and titles(menu.single) == ["manzil", "ism"]
    QTest.keyClick(menu.search, keys.Key_Left)
    assert not menu.inside
    QTest.keyClick(menu.search, keys.Key_Escape)
    assert not menu.isVisible() and not app.assist.busy and not program.pasted


def test_the_same_hotkey_and_a_click_outside_close_it(app, qt, program, menu):  # noqa: F811
    opened(app, qt, menu)
    app.hotkey.menu.emit()
    assert not menu.isVisible()
    opened(app, qt, menu)
    menu.windowHandle()
    from PySide6.QtCore import QEvent

    qt.sendEvent(menu, QEvent(QEvent.Type.WindowDeactivate))
    assert not menu.isVisible() and not app.assist.busy


# What happens ----------------------------------------------------------------------------------------


def test_a_text_is_changed_at_once(app, qt, program, menu):  # noqa: F811
    program.selected = "salom dunyo"
    opened(app, qt, menu)
    program.window = 9  # The menu is in front now.
    pick(app, qt, menu, "Сменить алфавит")
    assert program.pasted == [("салом дунё", "", "mine")] and program.brought == [5] and clipboard() == "mine"
    assert not app.notices
    program.selected = "salom dunyo"
    opened(app, qt, menu)
    pick(app, qt, menu, "Сменить регистр")
    assert program.pasted[-1][0] == "Salom dunyo" and program.marked == [11]


def test_the_formatting_from_the_menu(app, qt, program, menu):  # noqa: F811
    program.selected = "bir ikki uch " * 10
    opened(app, qt, menu)
    pick_format = next(r for r in app.assist.rows(OFFLINE) if r.id == "text.format")
    menu._choose(pick_format)
    until(qt, lambda: app.selection.formatting)
    answer(app, "Bir ikki uch.", "Yana.")
    until(qt, lambda: program.pasted)
    assert program.pasted[0][0].strip() == "Bir ikki uch.\n\nYana."


def test_without_its_model_the_formatting_opens_the_page(app, qt, program, menu, monkeypatch):  # noqa: F811
    monkeypatch.setattr(selection.service, "ready", lambda: False)
    program.selected = "bir ikki uch " * 10
    opened(app, qt, menu)
    pick(app, qt, menu, "Отформатировать")
    assert menu.pages == ["smart"] and not program.pasted and not program.asked


@pytest.mark.parametrize("what", ["window", "field", "selection", "closed"])
def test_a_text_is_never_written_into_the_wrong_place(app, qt, program, menu, monkeypatch, what):  # noqa: F811
    program.selected = "salom dunyo"
    opened(app, qt, menu)
    if what == "window":
        monkeypatch.setattr(desktop, "bring", lambda window: True)  # Windows keeps another one in front.
        program.window = 6
    elif what == "field":
        program.field = 52
    elif what == "selection":
        program.selected = "boshqa matn"
    else:
        program.window = 6
        monkeypatch.setattr(desktop, "bring", lambda window: False)
    pick(app, qt, menu, "Сменить алфавит")
    assert not program.pasted and clipboard() == "салом дунё" and "изменилось" in app.notices[-1]


def test_snippets_and_recent_texts_are_written_at_the_cursor(app, qt, program, menu):  # noqa: F811
    app.change(snippets=[{"phrase": "manzil", "text": "Toshkent\nChilonzor"}])
    program.window = 0
    say(app, "oxirgi matn")
    program.window = 5
    opened(app, qt, menu)
    pick(app, qt, menu, "Фрагменты")
    pick(app, qt, menu, "manzil")
    assert program.pasted[-1][0] == "Toshkent\nChilonzor "
    menu.inside = ""
    opened(app, qt, menu)
    pick(app, qt, menu, "Последние тексты")
    pick(app, qt, menu, "Oxirgi matn")
    assert program.pasted[-1][0] == "Oxirgi matn "
    menu.inside = ""
    opened(app, qt, menu)
    pick(app, qt, menu, "Вставить последний текст")
    assert program.pasted[-1][0] == "Oxirgi matn "


def test_the_dictation_begins_in_the_window_of_the_person(app, qt, program, menu):  # noqa: F811
    opened(app, qt, menu)
    program.window = 9
    pick(app, qt, menu, "Начать диктовку")
    assert app.recording and app._target.window == 5
    app.hotkey.menu.emit()  # Nothing disturbs a dictation.
    assert not menu.isVisible() and "Сначала закончите диктовку" in app.notices[-1]
    app.cancel_recording()
    opened(app, qt, menu)
    program.window = 9
    app.hotkey.pressed.emit()  # The usual hotkey while the menu is open.
    assert app.recording and app._target.window == 5 and not menu.isVisible()


def test_a_word_for_the_dictionary(app, qt, program, menu):  # noqa: F811
    program.selected = " Кaримов "
    opened(app, qt, menu)
    pick(app, qt, menu, "Добавить в словарь…")
    assert menu.words == ["Кaримов"] and not program.pasted
    app.add_word("shohruh", "Shohruh")
    assert app.settings["dictionary"] == [{"heard": "shohruh", "write": "Shohruh"}]


def test_the_pages(app, qt, program, menu):  # noqa: F811
    for title in ("Распознать файл", "Конвертер", "История", "Настройки"):
        opened(app, qt, menu)
        pick(app, qt, menu, title)
    assert menu.pages == ["files", "converter", "history", "menu"]


def test_a_terminal_gets_no_copy_and_no_new_line(app, qt, program, menu):  # noqa: F811
    program.terminal, program.selected = True, "rm -rf"
    app.change(snippets=[{"phrase": "buyruq", "text": "cd /\nrm x\n"}])
    opened(app, qt, menu)
    assert program.copies == 0 and "Терминал" in menu.state.text() and "Сменить регистр" not in titles(menu.offline)
    pick(app, qt, menu, "Фрагменты")
    pick(app, qt, menu, "buyruq")
    assert program.pasted[-1][0] == "cd / rm x " and program.copies == 0


def test_a_formatted_text_stays_one_line_in_a_terminal(app, program, monkeypatch):  # noqa: F811
    program.terminal = True
    app.last.text, app.last.plain = "Bir\nIkki", "bir ikki"
    app.last.blocks = [markup.Block(markup.TEXT, ["Bir"]), markup.Block(markup.TEXT, ["Ikki"])]
    app.paste_last()
    assert program.pasted[-1][:2] == ("bir ikki ", "")


# Our own window --------------------------------------------------------------------------------------


@pytest.fixture
def own(app, qt, program, menu, monkeypatch):  # noqa: F811
    """A field in our own window has the keyboard."""
    program.window = 9
    fields = []
    monkeypatch.setattr(own_text.QApplication, "focusWidget", lambda: fields[-1])
    app.selection.own_text = own_text.find
    yield fields.append


def test_a_text_in_our_own_window(app, qt, program, menu, own):  # noqa: F811
    field = QTextEdit()
    field.setPlainText("salom dunyo, xayr")
    cursor = field.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(11, cursor.MoveMode.KeepAnchor)
    field.setTextCursor(cursor)
    own(field)
    app.hotkey.selected.emit("case")  # Its own hotkey.
    until(qt, lambda: not app.selection.busy)
    assert field.toPlainText() == "Salom dunyo, xayr"
    field.setPlainText("salom dunyo")
    field.selectAll()
    opened(app, qt, menu)
    pick(app, qt, menu, "Сменить алфавит")
    assert field.toPlainText() == "салом дунё" and not program.pasted and not program.copies and clipboard() == "mine"
    field.setPlainText("faqat o'qish")
    field.setReadOnly(True)
    field.selectAll()
    opened(app, qt, menu)
    pick(app, qt, menu, "Сменить алфавит")
    assert field.toPlainText() == "faqat o'qish" and clipboard() == "фақат ўқиш"


def test_a_field_for_a_secret_is_never_read(app, qt, program, menu, own):  # noqa: F811
    field = QLineEdit("sk-secret", echoMode=QLineEdit.EchoMode.Password)
    field.selectAll()
    own(field)
    opened(app, qt, menu)
    assert not app.assist.place.text and app.assist.place.own is None


# Hotkeys ---------------------------------------------------------------------------------------------


def test_a_hotkey_for_a_single_action(app, qt, program, menu):  # noqa: F811
    slot = ACTION + "open.history"
    assert app.set_hotkey("Ctrl+Alt+H", slot) == "" and app.key(slot) == "Ctrl+Alt+H"
    assert "уже выбрана" in app.set_hotkey("Ctrl+Alt+H", "hotkey_menu")
    assert "уже выбрана" in app.set_hotkey("Ctrl+Alt+Space", ACTION + "open.file")
    assert app.set_hotkey("Ctrl+Alt+J", slot) == "" and len(app.settings["hotkey_actions"]) == 1
    app.hotkey.action.emit("open.history")
    until(qt, lambda: menu.pages == ["history"])
    app.hotkey.action.emit("insert.snippets")
    assert app.assist.shown and menu.inside == "insert.snippets" and program.copies == 0
    app.assist.leave()
    app.hotkey.action.emit("text.word")
    until(qt, lambda: app.notices)
    assert app.notices[-1] == NOTHING
    app.drop_hotkey(slot)
    assert app.settings["hotkey_actions"] == [] and app.key(slot) == ""
    app.change(hotkey_actions=[{"action": f"own.{n}", "key": f"Ctrl+Alt+F{n}"} for n in range(MOST_ACTIONS)])
    assert "не больше" in app.set_hotkey("Ctrl+Alt+Shift+K", slot)


def test_the_seven_old_hotkeys_stay(tmp_path):
    old = {
        "hotkey": "F8", "hotkey2": "Ctrl+Alt+R", "hotkey_paste": "Ctrl+Alt+V", "smart_hotkey": "Ctrl+Alt+G",
        "smart_selected_hotkey": "Ctrl+Alt+D", "hotkey_alphabet": "Ctrl+Alt+K", "hotkey_case": "Ctrl+Alt+J",
    }  # fmt: skip
    (tmp_path / "settings.json").write_text(json.dumps(old), encoding="utf-8")
    settings = Settings(tmp_path / "settings.json")
    assert {slot: settings[slot] for slot in old} == old and settings["hotkey_menu"] == ""
    assert set(SLOTS) == {*old, "hotkey_menu"} and len(set(SLOTS.values())) == len(SLOTS)


def test_broken_settings_of_the_menu():
    from speechpad.config import clean

    for key, bad in {
        "hotkey_actions": [{"action": 'x"', "key": "F1"}],
        "menu_order": ["../x"],
        "menu_hidden": [5],
    }.items():
        assert clean({key: bad})[key] == []
    assert clean({"hotkey_actions": [{"action": "a", "key": "F1"}] * 25})["hotkey_actions"] == []


def test_the_numbers_of_the_hotkeys(qt):  # noqa: F811
    keys = Hotkey()
    numbers = [keys._number(f"{ACTION}own.{n}") for n in range(MOST_ACTIONS + 1)]
    assert numbers[-1] == 0 and len(set(numbers[:-1])) == MOST_ACTIONS and not set(numbers[:-1]) & set(SLOTS.values())
    heard = []
    keys.action.connect(heard.append)
    keys.menu.connect(lambda: heard.append("menu"))
    keys._arrived(numbers[3])
    keys._arrived(SLOTS["hotkey_menu"])
    assert heard == ["own.3", "menu"]
    keys.unregister()
    assert keys._number(f"{ACTION}own.99") == min(numbers[:-1])
    assert keys._number(f"{ACTION}no such!") == 0


def test_from_the_background_program(app, qt, program, menu):  # noqa: F811
    program.selected = "salom"
    other = Background(state="menu", slot="hotkey_menu", window=5)
    assert other.handoff.join()
    app.take_over(other.handoff)
    until(qt, menu.isVisible)
    assert not app.recording and app.engine.loads == 0
    app.assist.leave()
    other = Background(state="action", slot="action:open.history", window=5)
    assert other.handoff.join()
    app.take_over(other.handoff)
    until(qt, lambda: menu.pages == ["history"])
    assert not Background(state="action", slot='action:x"y').handoff.join(0.2)
    assert not Background(state="menu", slot="action:").handoff.join(0.2)


# Rest ------------------------------------------------------------------------------------------------


def test_nothing_of_the_offline_part_uses_the_network(app, qt, program, menu, monkeypatch):  # noqa: F811
    """Every action of the left part is carried out while the network is a trap."""
    calls = []

    def trap(*args, **_):
        calls.append(args)
        raise OSError("no network here")

    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, trap)
    monkeypatch.setattr(socket, "getaddrinfo", trap)
    monkeypatch.setattr(socket, "create_connection", trap)
    app.change(snippets=[{"phrase": "manzil", "text": "Toshkent"}])
    program.window = 0
    say(app, "oxirgi matn")
    for action in actions.ordered(app.settings, OFFLINE):
        program.window, program.selected = 5, "salom dunyo" if action.text else ""
        app.last.typed.append(_Typed(5, "x"))
        opened(app, qt, menu)
        row = next(r for r in app.assist.rows(OFFLINE) if r.id == action.id)
        menu._choose(row)
        if action.more:
            menu._choose(app.assist.inside(action.id)[0])
        until(qt, lambda: not app.assist.busy and (not app.selection.busy or app.selection.formatting))
        if app.selection.formatting:
            answer(app, "Salom, dunyo.")
            until(qt, lambda: not app.selection.busy)
        if app.recording:
            app.cancel_recording()
    assert not calls


def test_the_place_of_the_menu():
    area, size = QRect(100, 50, 1000, 700), QSize(600, 400)
    at = lambda x, y: palette.position(QPoint(x, y), QPoint(x, y + 20), size, area)  # noqa: E731
    assert at(150, 100) == QPoint(150, 128)
    assert at(150, 600) == QPoint(150, 192)  # Above the cursor.
    assert at(1050, 100) == QPoint(500, 128)
    assert at(150, 380).y() == 350  # Neither below nor above there is room.
    assert at(-500, -500) == QPoint(100, 50)


def test_every_screen_has_its_own_scale():
    def screen(x, y, width, height, ratio):
        return SimpleNamespace(geometry=lambda: QRect(x, y, width, height), devicePixelRatio=lambda: ratio)

    screens = [screen(0, 0, 1280, 720, 1.5), screen(1920, 0, 1920, 1080, 1.0), screen(-2560, 0, 1280, 720, 2.0)]
    assert palette.logical(QPoint(300, 150), screens) == QPoint(200, 100)
    assert palette.logical(QPoint(2000, 500), screens) == QPoint(2000, 500)
    assert palette.logical(QPoint(-1560, 400), screens) == QPoint(-2060, 200)


def test_an_open_menu_keeps_the_program_running(app, qt, program, menu):  # noqa: F811
    assert app.may_rest
    opened(app, qt, menu)
    assert not app.may_rest
    app.assist.leave()
    assert app.may_rest and not app.selection._timer.isActive()


def test_the_settings_page(app, qt, program):  # noqa: F811
    from speechpad.ui.menu_page import MenuPage

    page = MenuPage(app)
    assert set(page.lines) == {a.id for a in actions.ALL}
    page.lines["open.file"].shown.setChecked(False)
    assert app.settings["menu_hidden"] == ["open.file"]
    page.lines["open.file"].up.click()
    names = [a.id for a in actions.ordered(app.settings, OFFLINE)]
    assert names.index("open.file") == 8
    card = page.cards[OFFLINE].body
    assert card.itemAt(8).widget() is page.lines["open.file"]
    page.lines["open.file"].field.captured.emit("Ctrl+Alt+F")
    page.key.captured.emit("Ctrl+Alt+M")
    assert app.key("action:open.file") == "Ctrl+Alt+F" and app.settings["hotkey_menu"] == "Ctrl+Alt+M"
    page.lines["text.case"].field.captured.emit("Ctrl+Alt+J")
    assert app.settings["hotkey_case"] == "Ctrl+Alt+J"  # The setting it always had.
    page.lines["open.file"].off.click()
    page._reset()
    assert app.settings["menu_hidden"] == app.settings["menu_order"] == [] and app.key("action:open.file") == ""
    assert app.settings["hotkey_menu"] == "Ctrl+Alt+M"


def test_the_home_page_offers_the_menu_once(app, qt):  # noqa: F811
    from speechpad.ui.pages import HomePage

    page = HomePage(app)
    assert page.offer.isVisibleTo(page)
    page.offer_key.captured.emit("Ctrl+Alt+M")
    assert app.settings["hotkey_menu"] == "Ctrl+Alt+M" and not page.offer.isVisibleTo(page)
    app.drop_hotkey("hotkey_menu")
    app.change(menu_offered=True)
    assert not page.offer.isVisibleTo(page)
    assert QGuiApplication.clipboard() is not None
