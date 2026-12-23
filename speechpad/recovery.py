"""Undo an update that was cut off by a crash or a power failure.

Runs before anything else is imported, so it uses only the standard library.
"""

import json
import os
from pathlib import Path

JOURNAL = "update.journal"
OLD = ".old-version"
_ASIDE = ".unfinished" + OLD  # Deleted by the usual clean-up.


def recover(folder: Path) -> bool:
    """Put the old files back. Returns True when files were changed and the program must start again."""
    journal = folder / JOURNAL
    try:
        names = json.loads(journal.read_text(encoding="utf-8"))
    except OSError:
        return False
    except ValueError:  # The journal itself was cut off, so no file had been touched yet.
        names = []
    changed = False
    for name in names:
        target, old = folder / name, folder / (name + OLD)
        if old.exists():
            if target.exists():  # It may be in use, and Windows allows to rename such a file but not to replace it.
                os.replace(target, folder / (name + _ASIDE))
            os.replace(old, target)
            changed = True
    journal.unlink(missing_ok=True)
    return changed
