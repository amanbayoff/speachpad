"""Drive the real program without a person: dictate, transcribe a file and save a picture of every page.

Usage: screens.py <folder for pictures> <audio file> [dark] [language of the interface]
"""

import json
import os
import sys
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication


def main(folder: Path, sound: str, dark: bool, language: str) -> None:
    """Run the scenario and print what happened as JSON."""
    from speechpad import export, i18n, updater
    from speechpad.app import App
    from speechpad.ui.dialogs import MULTILINE, EntryDialog, NewsDialog
    from speechpad.ui.window import KEYS, Interface, Wizard

    folder.mkdir(parents=True, exist_ok=True)
    qt = QApplication(sys.argv[:1])
    qt.setStyle("Fusion")
    app = App()
    app.settings.update(wizard_done=True, theme="dark" if dark else "light", check_updates=False, ui_language=language)
    i18n.set_language(language)
    ui = Interface(qt, app)
    report: dict = {"notices": []}
    app.notice.connect(lambda text, kind: report["notices"].append(text))

    def wait(condition, seconds: float = 40) -> None:
        end = time.monotonic() + seconds
        while not condition():
            if time.monotonic() > end:
                raise TimeoutError
            qt.processEvents()
            time.sleep(0.005)

    def settle() -> None:
        end = time.monotonic() + 0.15
        wait(lambda: time.monotonic() > end)

    def shot(widget, name: str) -> None:
        settle()
        widget.grab().save(str(folder / f"{name}.png"))

    ui.start()
    started = time.monotonic()
    app.toggle()
    shot(ui.floating, "floating-recording")
    shot(ui.window, "home-recording")
    app.toggle()
    shot(ui.floating, "floating-loading")
    ui.toast.show_text("Микрофон недоступен. Проверьте подключение и доступ в Windows.", "error")
    shot(ui.toast, "toast")
    wait(lambda: app.last.text)
    report["first_dictation"] = {"text": app.last.text, "seconds": round(time.monotonic() - started, 2)}
    before = app.last.text
    app.toggle()
    wait(lambda: app.preview)
    report["preview"] = app.preview
    report["preview_is_not_a_result"] = app.last.text == before and len(app.history.search()) == 1
    shot(ui.floating, "floating-preview")
    started = time.monotonic()
    app.last.text = ""
    app.toggle()
    wait(lambda: app.last.text)
    report["second_dictation_seconds"] = round(time.monotonic() - started, 2)
    app.toggle()
    app.cancel_recording()
    report["cancelled"] = not app.engine.busy and app.status == "ready"
    address = "Toshkent sh., Chilonzor tumani, 12-uy, 45-xonadon"
    app.change(
        profiles=[
            {
                "exe": "winword.exe",
                "language": "",
                "output": "",
                "alphabet": "cyrillic",
                "paste": "ctrl_v",
                "smart": "always",
            }
        ]
    )
    app.change(snippets=[{"phrase": "manzil", "text": address}, {"phrase": "менің мекенжайым", "text": "Шымкент қ."}])
    for name in KEYS:
        ui.window.open(name)
        page = ui.window.page(name)
        if name == "files":
            page.open([sound, sound, __file__])  # The last one has no sound: it must not stop the queue.
            wait(lambda: not app.files.busy, 90)
            lines = app.files.items[0].lines
            report["files"] = [item.state for item in app.files.items]
            report["file"] = {"text": page.text.toPlainText(), "words": sum(map(len, lines))}
            export.save(str(folder / "file.txt"), "txt_time", lines, "file")
        elif name == "models":
            page._bench()
            wait(lambda page=page: page.test.isEnabled())
            report["bench"] = page.bench.text()
        elif name == "converter":
            page.source.setPlainText("O'zbekiston — kelajagi buyuk davlat. Yangi yo'llar, shahar va qishloqlar.")
            page._convert()
        elif name == "microphone":
            page.test._start()
            settle()
            app.stop_recording()
            wait(lambda page=page: page.test.tested)
        elif name == "history":
            row = app.history.search()[0]
            app.recognise_again(row["id"], "uz")
            shot(ui.window, "history-again")
            wait(lambda: not app.redoing)
            report["again"] = app.history.get(row["id"])["text"]
            app.teach_word(row["id"], "internet", "Internet tarmog'i")
            report["taught"] = app.history.get(row["id"])["text"]
        shot(ui.window, name)
    if not dark:
        fields = [("heard", "Сейчас", "ibrohim", None), ("write", "Правильно", "Ibrohim", None)]
        word = EntryDialog(ui.window, "Добавить в словарь", fields, "Исправленное слово появится в тексте.")
        word.show()
        shot(word, "word")
        word.close()
        fields = [("phrase", "Фраза", "manzil", None), ("text", "Текст", address, MULTILINE)]
        hint = "Например, фраза «manzil», а текст — ваш полный адрес. Текст хранится только на этом компьютере."
        snippet = EntryDialog(ui.window, "Добавить", fields, hint, lambda _: "Фрагмент с такой фразой уже есть")
        snippet.show()
        snippet._save()
        shot(snippet, "snippet")
        snippet.close()
        ui.window.showMaximized()
        shot(ui.window, "maximized")
        ui.window.showNormal()
        wizard = Wizard(app, ui.window)
        for index in range(4):
            wizard._go(index)
            wizard.show()
            shot(wizard, f"wizard-{index + 1}")
        wizard.close()
        news = NewsDialog(ui.window, updater.changelog())
        news.show()
        shot(news, "news")
        news.close()
    pid = app.engine.pid
    app.free_memory()
    import psutil

    wait(lambda: not psutil.pid_exists(pid), 5)
    report["engine_gone"] = True
    app.close()
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    os.environ.setdefault("QT_SCALE_FACTOR", "1")
    main(Path(sys.argv[1]), sys.argv[2], "dark" in sys.argv[3:], next((a for a in sys.argv[3:] if a != "dark"), "ru"))
