"""Entry script of the packaged program."""

import multiprocessing
import sys


def repaired() -> bool:
    """Undo an interrupted update and start again. Returns True when this process must end."""
    from pathlib import Path

    from speechpad.recovery import recover

    folder = Path(sys.executable).parent
    if not recover(folder):
        return False
    from speechpad.updater import restart

    restart(folder, sys.argv[1:])
    return True


def run() -> int:
    """Start the program, or say why it cannot start instead of disappearing without a word."""
    from speechpad import trouble

    reason = ""
    try:
        if trouble.processor_fits():
            from speechpad.__main__ import main

            return main()
    except Exception as error:  # A library is missing or blocked, the folder of the settings cannot be written.
        import logging
        import traceback

        logging.critical("The program did not start", exc_info=True)
        reason = "".join(traceback.format_exception_only(error)).strip()
    language()
    trouble.message(trouble.not_started(reason or trouble.old_processor()))
    return 1


def language() -> None:
    """Choose the language of the message. The settings may be what is broken."""
    import json

    from speechpad import i18n
    from speechpad.paths import data_dir

    try:
        i18n.set_language(json.loads((data_dir() / "settings.json").read_text("utf-8"))["ui_language"])
    except (OSError, ValueError, KeyError, TypeError):
        pass


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if not repaired():
        raise SystemExit(run())
