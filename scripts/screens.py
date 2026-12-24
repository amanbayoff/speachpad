"""Drive the real program without a person: dictate, transcribe a file and save a picture of every page.

Usage: screens.py <folder for pictures> <audio file> [dark]
"""

import json
import os
import sys
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication


def main(folder: Path, sound: str, dark: bool) -> None:
    """Run the scenario and print what happened as JSON."""
    from speechpad import updater
    from speechpad.app import App
    from speechpad.ui.dialogs import EntryDialog, NewsDialog
    from speechpad.ui.window import KEYS, Interface, Wizard

    folder.mkdir(parents=True, exist_ok=True)
    qt = QApplication(sys.argv[:1])
    qt.setStyle("Fusion")
    app = App()
    app.settings.update(wizard_done=True, theme="dark" if dark else "light", check_updates=False)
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
    started = time.monotonic()
    app.last.text = ""
    app.toggle()
    app.toggle()
    wait(lambda: app.last.text)
    report["second_dictation_seconds"] = round(time.monotonic() - started, 2)
    app.toggle()
    app.cancel_recording()
    report["cancelled"] = not app.engine.busy and app.status == "ready"
    for name in KEYS:
        ui.window.open(name)
        page = ui.window.page(name)
        if name == "files":
            page.open(sound)
            wait(lambda page=page: not page.job)
            report["file"] = {"text": page.text.toPlainText(), "words": len(page.words)}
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

    report["engine_gone"] = not psutil.pid_exists(pid)
    app.close()
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    os.environ.setdefault("QT_SCALE_FACTOR", "1")
    main(Path(sys.argv[1]), sys.argv[2], "dark" in sys.argv[3:])
