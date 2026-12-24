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

    restart(folder)
    return True


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if not repaired():
        from speechpad.__main__ import main

        raise SystemExit(main())
