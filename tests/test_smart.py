"""The offline formatting: the check of the answers, the process with the model and what the program does with a text."""

import json
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
import pytest
from test_app import app, qt, say  # noqa: F401
from test_features import until

from speechpad import app as app_module
from speechpad import packs
from speechpad.config import DEFAULTS, Settings, clean
from speechpad.history import History, blocks_of
from speechpad.smart import engine, markup, plan, prompts, service
from speechpad.smart.engine import CPU, Device, Failure, Writer
from speechpad.smart.markup import Block

UZ = (
    "Bugun yig'ilishda 5 kishi qatnashdi. Akmal aka yangi narxni aytdi, u 25 million so'm. Nodira opa bu qimmat dedi va "
    "boshqasini topishni taklif qildi. Keyingi yig'ilish payshanba kuni soat 14:00 da bo'ladi, uni qoldirmaymiz."
)
RU = (
    "Сегодня на встрече было 6 человек. Павел назвал цену станка, она выросла до 90 тысяч. Наталья не согласилась и "
    "предложила починить старый. Следующая встреча будет в четверг в 15:30, переносить её не будем."
)
SHORT = "Bu juda qisqa matn."
RAW = " ".join(f"so'z{i}" for i in range(40))


def read(answer: str, text: str, lang: str = "uz", rewrite: bool = False) -> list[Block]:
    made = plan.make(text, lang)
    return markup.read(answer, made, set(made.spare()) if rewrite else set(), rewrite)


# The check of the answers --------------------------------------------------------------------------


def test_marks_paragraphs_and_lists_come_from_the_answer():
    text = "Bugun bozordan nimalar olishimiz kerakligini aytaman. 2 kilo go'sht, 5 kilo kartoshka va non. Keyin uyga qaytamiz."
    answer = (
        "# Bozor\n\nBugun bozordan nimalar olishimiz kerakligini aytaman:\n- 2 kilo go'sht\n- 5 kilo kartoshka\n- va non\n\nKeyin uyga "
        "qaytamiz."
    )
    blocks = read(answer, text)
    assert [b.kind for b in blocks] == ["title", "text", "list", "text"]
    assert blocks[2].lines == ["2 kilo go'sht", "5 kilo kartoshka", "Va non"]
    assert markup.to_plain(blocks).startswith(
        "Bozor\n\nBugun bozordan nimalar olishimiz kerakligini aytaman:\n- 2 kilo go'sht\n- 5"
    )


@pytest.mark.parametrize(
    "answer",
    [
        "",
        "Men bugun 6 ta kitob oldim, lekin o'qimadim.",  # Another number.
        "Men bugun 5 ta kitob oldim, lekin o'qidim.",  # The negation is lost.
        "Men bugun 5 ta kitob oldim.",  # The end is missing.
        "Men bugun bugun 5 ta kitob oldim, lekin o'qimadim.",  # Repeated.
        "Men bugun 5 ta kitob oldim, lekin o'qimadim. Yana bir gap.",  # Added.
        "Мен бугун 5 та китоб олдим, лекин ўқимадим.",  # Another alphabet.
        "Сегодня я взял 5 книг, но не читал.",  # Another language.
        "bugun Men 5 ta kitob oldim, lekin o'qimadim.",  # Another order.
        "Mana natija:\n\nMen bugun 5 ta kitob oldim, lekin o'qimadim.",
    ],
)
def test_an_answer_with_other_words_is_refused(answer):
    text = "Men bugun 5 ta kitob oldim, lekin o'qimadim."
    for rewrite in (False, True):
        with pytest.raises(markup.Mismatch):
            read(answer, text, rewrite=rewrite)


def test_a_title_that_says_something_new_is_dropped():
    text = "Yangi do'kon ochildi va unda 12 ta mahsulot bor. Narxlar hozircha arzon."
    for title, stays in (("Yangi do'kon", True), ("Yangi mashina", False), ("13 ta mahsulot", False), ("Va", False)):
        blocks = read(f"# {title}\n\n{text}", text)
        assert (blocks[0].kind == "title") is stays, title
        assert markup.to_plain(blocks).endswith(text)


def test_rewriting_leaves_out_only_words_without_a_fact():
    def spare(text, lang):
        made = plan.make(text, lang)
        return [made.words[i] for i in made.spare()]

    assert spare("Короче говоря, вчера мы не спорили с ним, а объясняли порядок.", "ru")[:2] == ["Короче", "говоря"]
    assert "а" not in spare("Мы не спорим с ним, а объясняем порядок возврата.", "ru")
    assert spare("Купили ещё 5 стульев и стол для этого зала сегодня.", "ru") == []
    assert spare("Сонымен бірге Жер өз осінен айналады екен дейді.", "kk") == []
    assert spare("Бу йил олма яхши ҳосил берди, уни сотамиз.", "uz") == []
    assert spare("Shu bilan birga yetkazib berish narxini ham so'raymiz.", "uz") == []
    assert spare("Сенбі мен жексенбіде жұмыс істемеймін мүлде.", "kk") == []
    for text, lang in ((UZ, "uz"), (RU, "ru")):
        for word in spare(text, lang):
            assert not any(c.isdigit() for c in word) and not plan.negative(word, lang)


def test_a_cut_title_above_the_same_bold_line_goes():
    text = "Oshxonamizning yozgi ishi haqida aytib beraman. Biz iyunda ochildik. Hozir 14 kishi ishlaydi."
    answer = (
        "# Oshxonamizning yozgi\n\nOshxonamizning yozgi ishi haqida aytib beraman:\n- Biz iyunda ochildik.\n"
        "- Hozir 14 kishi ishlaydi."
    )
    assert [b.kind for b in read(answer, text)] == ["text", "list"]


def test_the_engine_gets_the_marks_of_the_person():
    rules = plan.make("Ertaga, soat 9 da kelaman. Kutib tur.", "uz").rules("keep")
    assert rules["marks"] == {"1": ",", "5": "."}


def test_a_greeting_does_not_begin_a_list():
    rules = plan.make("Hammaga salom. Bugun mashg'ulot bekor qilinmadi. Soat 19:00 da yig'ilamiz.", "uz").rules(
        "rewrite"
    )
    assert rules["colon"] == []
    assert plan.make("Mashg'ulot haqida. U bekor qilinmadi. Soat 19:00 da.", "uz").rules("rewrite")["colon"] == [2]


def test_the_commas_of_the_person_stay():
    text = "Если покупатель хочет вернуть товар, не спорим с ним, а объясняем порядок."
    answer = "Если покупатель, хочет вернуть товар не спорим, с ним а объясняем порядок."
    assert markup.to_plain(read(answer, text, "ru")) == text


def test_html_is_escaped():
    text = 'Yozing <script>alert(1)</script> va <b>qalin</b> & "qo\'shtirnoq" belgisi bilan tamom.'
    page = markup.to_html(read(text, text))
    assert "<script" not in page and "<b>" not in page
    assert "&lt;script&gt;" in page and "&amp;" in page
    blocks = [Block("title", ["<i>"]), Block("text", ["<u>"], True), Block("list", ["<a href=x>", "&"])]
    assert markup.to_html(blocks) == (
        "<h2>&lt;i&gt;</h2><p><b>&lt;u&gt;</b></p><ul><li>&lt;a href=x&gt;</li><li>&amp;</li></ul>"
    )


def test_signs_of_markdown_in_a_dictation_stay_letters():
    text = "# bu sarlavha emas. **Bu ham** qalin emas. - bu esa ro'yxat emas."
    made = plan.make(text, "uz")
    assert all(word[0] not in "#*-" for word in made.words)
    shown = markup.to_plain(markup.read(" ".join(made.words), made, set()))
    assert "**Bu" in shown and "#" in shown


def test_the_plain_text_has_no_signs_of_formatting():
    blocks = [Block("title", ["Reja"]), Block("text", ["Bugun:"], True), Block("list", ["Bir", "Ikki"])]
    assert markup.to_plain(blocks) == "Reja\n\nBugun:\n- Bir\n- Ikki"
    assert markup.unpack(json.loads(json.dumps(markup.pack(blocks)))) == blocks


@pytest.mark.parametrize("data", [None, 7, "x", [1], [["title"]], [["script", ["x"], False]], [["text", [7], False]]])
def test_a_damaged_formatting_is_an_error(data):
    with pytest.raises(ValueError):
        markup.unpack(data)


def test_long_texts_are_divided_between_sentences():
    sentence = "Bu yerda sakkizta so'z bor va u tugaydi. "
    parts = engine.split(sentence * 60)
    assert len(parts) == 3 and all(p.endswith("tugaydi.") for p in parts)
    assert " ".join(parts).split() == (sentence * 60).split()
    parts = engine.split(" ".join(["so'z"] * 500))  # Without any marks.
    assert all(len(p.split()) <= engine.PART_WORDS + engine.MIN_WORDS for p in parts)
    assert sum(len(p.split()) for p in parts) == 500


# The choice of the device --------------------------------------------------------------------------

GB = 1 << 30


def card(name, free, kind="gpu"):
    return Device(name, name, kind, free * GB, 16 * GB)


def test_the_device():
    small, large, inside = card("small", 1), card("large", 6), card("inside", 8, "igpu")
    nvidia = card("NVIDIA GeForce", 4)
    assert engine.choose("cpu", [large]) is CPU
    assert engine.choose("auto", []) is CPU
    assert engine.choose("auto", [small]) is CPU  # Not enough memory.
    assert engine.choose("auto", [inside]) is CPU  # Only a person chooses it.
    assert engine.choose("gpu", [inside]) == inside
    assert engine.choose("gpu", [inside, large]) == large
    assert engine.choose("auto", [nvidia, large, small]) == large
    # Speech recognition goes first, and it works only on NVIDIA cards.
    assert engine.choose("auto", [nvidia], reserved=3 * GB) is CPU
    assert engine.choose("auto", [nvidia, large], reserved=3 * GB) == large


# The process ---------------------------------------------------------------------------------------


@pytest.fixture
def fake(monkeypatch):
    """The process of tests/fake_format.py. Returns a function that says how it behaves."""
    monkeypatch.setattr(engine, "_command", lambda _: [sys.executable, str(Path(__file__).with_name("fake_format.py"))])
    monkeypatch.setattr(service, "program", lambda: Path(__file__))
    monkeypatch.setattr(service, "model", lambda: Path("model.gguf"))
    monkeypatch.setattr(service, "ready", lambda: True)
    monkeypatch.setattr(service, "memory_is_short", lambda: False)
    monkeypatch.setenv("SPEECHPAD_FAKE_FORMAT", "cards=none")
    return lambda **modes: monkeypatch.setenv("SPEECHPAD_FAKE_FORMAT", ",".join(f"{k}={v}" for k, v in modes.items()))


def test_the_process_answers_and_ends_with_us(fake):
    writer = Writer(Path(__file__), Path("model"), CPU)
    outcome = engine.write(writer, UZ, "uz", prompts.KEEP)
    assert markup.to_plain(outcome.blocks).replace("\n\n", " ").endswith(UZ.split(". ", 1)[1])
    process = psutil.Process(writer.pid)
    writer.close()
    assert not runs(process.pid)


def runs(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:  # It can end between two questions.
        return False


def test_the_process_ends_when_the_program_disappears(fake):
    helper = (
        "import subprocess, sys, os\n"
        f"p = subprocess.Popen([sys.executable, {str(Path(__file__).with_name('fake_format.py'))!r}, '--device', 'cpu'],"
        " stdin=subprocess.PIPE, stdout=subprocess.PIPE)\n"
        "p.stdout.readline(); print(p.pid, flush=True); os._exit(1)\n"
    )
    pid = int(subprocess.run([sys.executable, "-c", helper], capture_output=True, timeout=30).stdout)
    end = time.monotonic() + 10
    while runs(pid):
        assert time.monotonic() < end, "it still runs"
        time.sleep(0.05)


@pytest.mark.parametrize(
    ("mode", "why"), [("crash", "ended"), ("stuck", "stuck"), ("wrong", "check"), ("noload", "model")]
)
def test_failures_of_the_process(fake, mode, why):
    fake(cpu=mode)
    with pytest.raises(Failure) as failure:
        engine.write(Writer(Path(__file__), Path("model"), CPU), UZ, "uz", prompts.KEEP)
    assert failure.value.why == why


def test_a_hanging_process_is_ended(fake, monkeypatch):
    fake(cpu="hang")
    monkeypatch.setattr(engine, "time_limit", lambda _: 0.5)
    monkeypatch.setattr(engine, "ANSWER_SECONDS", 0.2)
    writer = Writer(Path(__file__), Path("model"), CPU)
    with pytest.raises(Failure) as failure:
        engine.write(writer, UZ, "uz", prompts.KEEP)
    assert failure.value.why == "hang" and not writer.alive


def test_cancelling_is_quick(fake):
    fake(cpu="slow")
    writer, stop = Writer(Path(__file__), Path("model"), CPU), threading.Event()
    threading.Timer(0.3, stop.set).start()
    began = time.monotonic()
    with pytest.raises(Failure) as failure:
        engine.write(writer, UZ, "uz", prompts.KEEP, stop)
    assert failure.value.why == "cancelled" and time.monotonic() - began < 2
    assert writer.alive  # The model stays in memory for the next text.
    writer.close()


@pytest.mark.parametrize("mode", ["crash", "hang", "none"])
def test_a_driver_that_fails_means_no_cards(fake, mode):
    fake(cards=mode)
    assert engine.devices(Path(__file__), timeout=1.5) == []


def test_a_missing_program(tmp_path):
    assert engine.devices(tmp_path / "missing.exe") == []
    with pytest.raises(Failure) as failure:
        Writer(tmp_path / "missing.exe", Path("model"), CPU)
    assert failure.value.why == "start"


# The service: video card first, then the processor --------------------------------------------------


@pytest.fixture
def formatter(qt, fake):  # noqa: F811
    made = service.Formatter()
    made.answers = []
    made.done.connect(lambda number, outcome, why: made.answers.append((number, outcome, why)))
    yield made
    made.close()


def ask(qt, formatter, number=1, wish="auto", text=UZ):  # noqa: F811
    count = len(formatter.answers)
    formatter.ask(number, text, "uz", prompts.KEEP, wish)
    until(qt, lambda: len(formatter.answers) > count, 30)
    return formatter.answers[-1]


def test_the_video_card_works(qt, fake, formatter):  # noqa: F811
    fake(cards="one")
    number, outcome, why = ask(qt, formatter)
    assert (number, why, outcome.device.id) == (1, "", "Vulkan0")
    assert formatter.device.kind == "gpu"
    assert ask(qt, formatter, wish="cpu")[1].device is CPU
    formatter.unload(wait=True)
    assert not formatter.loaded


@pytest.mark.parametrize("mode", ["noload", "nomemory", "crash", "stuck", "wrong"])
def test_the_processor_takes_over_from_a_broken_card(qt, fake, formatter, mode):  # noqa: F811
    fake(Vulkan0=mode)
    _, outcome, why = ask(qt, formatter)
    assert not why and outcome.device is CPU
    assert not formatter.gpu_problem
    assert ask(qt, formatter, 2)[1].device is CPU
    assert formatter.gpu_problem  # Twice in a row: it is left alone now.
    fake()
    assert ask(qt, formatter, 3)[1].device is CPU


def test_a_hanging_card(qt, fake, formatter, monkeypatch):  # noqa: F811
    fake(Vulkan0="hang")
    monkeypatch.setattr(engine, "time_limit", lambda _: 1.0)
    monkeypatch.setattr(engine, "ANSWER_SECONDS", 0.2)
    assert ask(qt, formatter)[1].device is CPU


def test_an_answer_that_is_wrong_everywhere_is_not_the_fault_of_the_card(qt, fake, formatter):  # noqa: F811
    fake(Vulkan0="wrong", cpu="wrong")
    for number in range(3):
        assert ask(qt, formatter, number)[1:] == (None, "check")
    assert not formatter.gpu_problem


def test_the_thread_survives_everything(qt, fake, formatter, monkeypatch):  # noqa: F811
    monkeypatch.setattr(engine, "write", lambda *_: 1 / 0)
    assert ask(qt, formatter)[1:] == (None, "ended")
    monkeypatch.undo()


def test_warming_up_loads_the_model(qt, fake, formatter):  # noqa: F811
    formatter.warm("uz", prompts.KEEP, "auto")
    until(qt, lambda: formatter.loaded, 20)
    pid = formatter._writer.pid
    ask(qt, formatter)
    assert formatter._writer.pid == pid


# The program ---------------------------------------------------------------------------------------


@pytest.fixture
def ready(app, fake, monkeypatch):  # noqa: F811
    """The program with a formatting model. Returns what was put into other programs."""
    typed = []
    monkeypatch.setattr(app_module.desktop, "foreground", lambda: 1)
    monkeypatch.setattr(app_module.desktop, "is_ours", lambda _: False)
    monkeypatch.setattr(
        app_module.desktop, "insert", lambda text, *_, html="": bool(typed.append((text, html))) or True
    )
    app.typed = typed
    return app


def smart(app, text):  # noqa: F811
    """Dictate with the hotkey for formatting."""
    app.hotkey.smart.emit()
    app.toggle()
    app.engine.result.emit(len(app.engine.requests), text, 2.0, 0.1)


def test_the_ordinary_hotkey_does_not_format(qt, ready):  # noqa: F811
    say(ready, UZ)
    assert ready.typed == [(UZ + " ", "")]
    assert not ready.formatter.loaded and ready.formatter._thread is None


def test_a_formatted_text_is_inserted_once(qt, ready):  # noqa: F811
    smart(ready, UZ)
    assert ready.typed == [] and ready.status == "formatting" and ready.in_use and not ready.may_rest
    until(qt, lambda: ready.typed, 30)
    ((text, html),) = ready.typed
    assert html.startswith("<h2>") and "#" not in text and text.endswith("\n")
    row = ready.history.search()[0]
    assert (row["plain"], row["text"]) == (UZ, text.strip()) and blocks_of(row) == ready.last.blocks
    assert len(ready.history.search()) == 1 and ready.last.plain == UZ
    assert ready.status == "ready"
    ready.paste_last()
    assert ready.typed[1] == ready.typed[0]
    ready.last.text, ready.last.blocks = "", []  # After a new start the history knows it.
    ready.paste_last()
    assert ready.typed[2] == ready.typed[0]


def test_always_and_short_texts(qt, ready):  # noqa: F811
    ready.change(smart_always=True)
    say(ready, SHORT)
    assert ready.typed == [(SHORT + " ", "")]
    say(ready, UZ)
    until(qt, lambda: len(ready.typed) == 2, 30)
    assert ready.typed[1][1]


@pytest.mark.parametrize(
    ("always", "wish", "formatted"),
    [(False, "always", 1), (True, "never", 0), (True, "", 1), (False, "", 0), (False, None, 0), (True, None, 1)],
)
def test_each_program_decides_about_the_formatting(qt, ready, monkeypatch, always, wish, formatted):  # noqa: F811
    monkeypatch.setattr(app_module.desktop, "program", lambda window: "winword.exe")
    profile = {"exe": "WinWord.exe", "language": "", "output": "", "alphabet": "", "paste": "ctrl_v"}
    ready.change(smart_always=always, profiles=[profile if wish is None else profile | {"smart": wish}])
    say(ready, UZ)
    assert len(ready._pending) == formatted
    ready.escape()
    smart(ready, UZ)  # The hotkey of the formatting is stronger than everything else.
    assert len(ready._pending) == 1


def test_profiles_of_an_older_version_are_kept(tmp_path):
    old = {"exe": "a.exe", "language": "uz", "output": "", "alphabet": "", "paste": "ctrl_v"}
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"profiles": [old]}), encoding="utf-8")
    assert Settings(path)["profiles"] == [old | {"smart": ""}]


def test_escape_inserts_the_plain_text_at_once(qt, ready, fake):  # noqa: F811
    fake(cards="none", cpu="slow")
    smart(ready, UZ)
    ready.hotkey.escape.emit()
    assert ready.typed == [(UZ + " ", "")]
    assert "отменено" in ready.notices[-1] and not ready.in_use
    qt.processEvents()
    time.sleep(0.3)
    qt.processEvents()
    assert len(ready.typed) == 1 and len(ready.history.search()) == 1


@pytest.mark.parametrize("mode", ["crash", "wrong", "stuck", "noload"])
def test_every_failure_ends_with_the_plain_text(qt, ready, fake, mode):  # noqa: F811
    fake(cards="none", cpu=mode)
    smart(ready, UZ)
    until(qt, lambda: ready.typed, 30)
    assert ready.typed == [(UZ + " ", "")]
    assert "обычный текст" in ready.notices[-1]
    assert ready.history.search()[0]["text"] == UZ


def test_two_recordings_in_a_row_keep_their_order(qt, ready):  # noqa: F811
    smart(ready, UZ)
    say(ready, SHORT)  # It is ready at once, but it was said later.
    smart(ready, RU)
    assert ready.typed == []
    until(qt, lambda: len(ready.typed) == 3, 40)
    assert "yig'ilishda" in ready.typed[0][0] and ready.typed[1][0] == SHORT + " " and "встрече" in ready.typed[2][0]


def test_without_a_model_the_text_is_inserted_as_usual(qt, ready, monkeypatch):  # noqa: F811
    monkeypatch.setattr(service, "ready", lambda: False)
    wanted = []
    ready.smart_model_needed.connect(lambda: wanted.append(1))
    smart(ready, UZ)
    assert ready.typed == [(UZ + " ", "")] and wanted == [1]
    assert "не загружена" in ready.notices[-1]


def test_a_card_that_fails_twice_is_reported_once(qt, ready, fake):  # noqa: F811
    fake(Vulkan0="crash")
    for count in (1, 2, 3):
        smart(ready, UZ)
        until(qt, lambda n=count: len(ready.typed) == n, 30)
    assert all(html for _, html in ready.typed)
    assert sum("Видеокарта" in note for note in ready.notices) == 1


def test_only_the_offline_formatting_when_both_are_on(qt, ready, monkeypatch):  # noqa: F811
    first = {"id": "c1", "name": "x", "url": "https://example.com/v1", "model": "x", "prompt": ""}
    ready.change(ai_connections=[first], ai_main="c1", ai_auto=False, smart_always=True)
    monkeypatch.setattr(ready.works, "start", lambda *_, **__: pytest.fail("the text was sent to the service"))
    say(ready, SHORT)
    say(ready, UZ)
    until(qt, lambda: len(ready.typed) == 2, 30)


def test_the_uzbek_alphabet_comes_last(qt, ready):  # noqa: F811
    ready.change(uz_alphabet="cyrillic")
    smart(ready, UZ)
    until(qt, lambda: ready.typed, 30)
    assert "Бугун йиғилишда 5 киши" in ready.typed[0][0]
    assert ready.last.plain.startswith("Бугун йиғилишда")


def test_a_terminal_never_gets_new_lines(qt, ready, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app_module.desktop, "program", lambda _: "cmd.exe")
    ready.change(profiles=[{"exe": "cmd.exe", "language": "", "output": "", "alphabet": "", "paste": "ctrl_shift_v"}])
    smart(ready, UZ)
    until(qt, lambda: ready.typed, 30)
    assert ready.typed == [(UZ + " ", "")]  # It would run every line as a command.
    ready.last.text, ready.last.blocks, ready.last.plain = "", [], ""
    ready.paste_last()
    assert "\n" not in ready.typed[1][0] and ready.typed[1][1] == ""


def test_undo_of_a_formatted_text(qt, ready, monkeypatch):  # noqa: F811
    pressed = []
    monkeypatch.setattr(app_module.desktop, "erase", lambda count: pressed.append(count))
    monkeypatch.setattr(app_module.desktop, "take_back", lambda: pressed.append("Ctrl+Z"))
    smart(ready, UZ)
    until(qt, lambda: ready.typed, 30)
    ready.undo()
    assert pressed == ["Ctrl+Z"]


def test_little_memory_means_taking_turns(qt, ready, monkeypatch):  # noqa: F811
    monkeypatch.setattr(service, "memory_is_short", lambda: True)
    unloaded = []
    monkeypatch.setattr(ready.engine, "unload", lambda wait=False: unloaded.append(1))
    smart(ready, UZ)
    assert unloaded and not ready.formatter._warming
    until(qt, lambda: ready.typed, 30)
    assert ready.formatter.loaded
    ready.start_recording()  # Now the recognition needs the memory.
    until(qt, lambda: not ready.formatter.loaded, 10)
    ready.cancel_recording()


def test_a_game_gets_the_video_memory(qt, ready, fake, monkeypatch):  # noqa: F811
    fake(cards="one")
    smart(ready, UZ)
    until(qt, lambda: ready.typed, 30)
    assert ready.formatter.device.kind == "gpu"
    monkeypatch.setattr(app_module.desktop, "fullscreen", lambda: True)
    ready._watch()
    until(qt, lambda: not ready.formatter.loaded, 10)
    smart(ready, UZ)
    until(qt, lambda: len(ready.typed) == 2, 30)
    assert ready.formatter.last_device is CPU


def test_the_model_leaves_the_memory(qt, ready):  # noqa: F811
    smart(ready, UZ)
    until(qt, lambda: ready.typed, 30)
    qt.processEvents()
    assert ready._unload_timer.isActive()
    ready._unload_when_free()
    until(qt, lambda: not ready.formatter.loaded, 10)


def test_closing_in_the_middle_keeps_the_text(qt, ready, fake, tmp_path):  # noqa: F811
    fake(cards="none", cpu="slow")
    smart(ready, UZ)
    say(ready, SHORT)
    until(qt, lambda: ready.formatter.loaded, 20)
    process = psutil.Process(ready.formatter._writer.pid)
    ready.close()
    history = History(tmp_path / "data")
    assert {row["text"] for row in history.search()} == {UZ, SHORT}
    history.close()
    assert not runs(process.pid)


def test_teaching_a_word_in_a_formatted_text(qt, ready):  # noqa: F811
    smart(ready, UZ)
    until(qt, lambda: ready.typed, 30)
    ready.teach_word(ready.last.row, "Akmal", "Akbar")
    row = ready.history.get(ready.last.row)
    assert "Akbar" in row["text"] and "Akbar" in row["plain"] and "Akbar" in str(blocks_of(row))


def test_the_settings_page(qt, ready):  # noqa: F811
    from speechpad.ui.settings_pages import SmartPage

    page = SmartPage(ready)
    page.show()
    page.test.click()
    assert not page.test.isEnabled() and page.stop.isEnabled()
    until(qt, lambda: page.test.isEnabled(), 30)
    assert "Готово за" in page.state.text() and "процессор" in page.state.text()
    assert page.after.toPlainText().strip()
    page.before.setPlainText(SHORT)
    page.test.click()
    assert "25" in page.state.text()
    assert ready.typed == []
    page.hide()


# History and settings ------------------------------------------------------------------------------


def test_a_history_of_1_5_4_is_kept(tmp_path):
    old = sqlite3.connect(tmp_path / "history.db")
    old.execute(
        "CREATE TABLE history"
        "(id INTEGER PRIMARY KEY, at TEXT NOT NULL, lang TEXT NOT NULL, text TEXT NOT NULL, audio TEXT, low TEXT)"
    )
    insert = "INSERT INTO history(at, lang, text, audio, low) VALUES('2026-01-01T10:00:00','uz','Eski matn',NULL,'eski matn')"
    old.execute(insert)
    old.commit()
    old.close()
    for _ in range(2):  # The second time nothing is left to change.
        history = History(tmp_path)
        (row,) = history.search("eski")
        assert row["text"] == "Eski matn" and row["plain"] is None and blocks_of(row) == []
        history.close()
    old = sqlite3.connect(tmp_path / "history.db")  # The older version can still write into it.
    old.execute(insert)
    old.commit()
    old.close()
    history = History(tmp_path)
    assert len(history.search()) == 2
    history.set_formatted(1, [Block("text", ["Yangi matn."]), Block("list", ["Bir", "Ikki"])], "Eski matn")
    assert history.search("ikki")[0]["plain"] == "Eski matn"
    history.change(1, "Boshqa")
    assert history.get(1)["plain"] is None and blocks_of(history.get(1)) == []
    history.close()


def test_new_settings_change_nothing(tmp_path):
    settings = Settings(tmp_path / "settings.json")
    assert not settings["smart_always"] and settings["smart_hotkey"] == ""
    assert settings["smart_device"] == "auto"
    assert clean({"smart_device": 5, "smart_always": "yes"}) == clean({})
    assert DEFAULTS["smart_always"] is False


def test_the_pack_is_complete_only_with_all_files(tmp_path, monkeypatch):
    monkeypatch.setenv("SPEECHPAD_MODELS", str(tmp_path))
    pack, folder = packs.SMART, tmp_path / packs.SMART.folder
    folder.mkdir()
    (tmp_path / "smart.ok").write_text(pack.revision)
    with (tmp_path / pack.items[0].name).open("wb") as file:
        file.truncate(pack.items[0].size)
    assert not packs._complete(pack)
    for member in pack.items[1].members:
        (folder / member).touch()
    assert packs._complete(pack)
    with (tmp_path / pack.items[0].name).open("wb") as file:
        file.truncate(1000)  # Cut by a disk cleaner.
    assert not packs._complete(pack)
    packs.remove(pack)
    assert not folder.exists() and not (tmp_path / pack.items[0].name).exists()
    assert pack.items[0].size < 1.5 * 2**30
    assert all(url.startswith("https://") for item in pack.items for url in item.urls)


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("g++"), reason="needs a C++ compiler")
def test_whatever_the_engine_may_write_passes_the_check(tmp_path):
    """The engine lets the model write only what its rules allow. The check here has to agree with these rules."""
    program = tmp_path / "walk"
    source = Path(__file__).with_name("format") / "walk.cpp"
    subprocess.run(["g++", "-std=c++17", "-O1", "-o", program, source], check=True)
    corpus = (source.with_name("corpus.txt")).read_text("utf-8").split("\n@ ")[1:]
    texts = [(block.split("|")[1].strip(), block.split("\n", 1)[1].strip()) for block in corpus]
    texts += [
        (
            "uz",
            "Agar Wi-Fi ishlamasa, iPhone va USB-C kabelini tekshiring. YouTube ham McDonald's ham XIX asrda yo'q edi.",
        ),
        ("kk", "Ал Шоқан XIX ғасырда өмір сүрген. Wi-Fi қосылғанын тексеріңіз, SMS-хабар келеді, екен."),
        ("ru", "Ну вот, МГУ и СПбГУ в XX веке. Короче, Wi-Fi и т.д. не работает, а он сказал: «нет»."),
    ]
    stuck = walks = 0
    for seed, (lang, text) in enumerate(texts):
        part = engine.split(text)[0]
        made = plan.make(part, lang)
        for style in (prompts.KEEP, prompts.REWRITE, prompts.MARKS):
            rules = {"title": False, "lists": True, "bold": False, "lines": True} | made.rules(style)
            head = [seed, 12, *(int(rules[k]) for k in ("keep", "title", "lists", "bold", "lines")), len(made.words)]
            places = [rules.get(k, []) for k in ("new_lines", "spare", "stop", "item", "colon", "dash")]
            lines = [*head, *made.words, *(x for place in places for x in (len(place), *place))]
            sent = "\n".join(map(str, lines)) + "\n"
            done = subprocess.run([program], input=sent.encode(), capture_output=True, check=True, timeout=60)
            for line in done.stdout.decode().splitlines():
                walks += 1
                if line.startswith("STUCK"):
                    stuck += 1
                    print(lang, seed, style, line[-90:])  # Shown when the test fails.
                    continue
                answer = line.removeprefix("DONE ").replace("\\n", "\n")
                rewrite = style == prompts.REWRITE
                spare = set(made.spare()) if rewrite else set()
                blocks = markup.read(answer, made, spare, rewrite)
                assert blocks, answer
    print(f"{walks} answers, {stuck} without an end")
    assert not stuck
