"""Start together with Windows through the Run key of the current user."""

import logging
import sys
from pathlib import Path

from speechpad import APP_NAME
from speechpad.win import tray

log = logging.getLogger(__name__)
_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
# The task manager keeps its own switch here: an odd first byte means "disabled".
_APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
IN_TRAY = "--tray"


def available() -> bool:
    """Only the installed program can be started by Windows."""
    return sys.platform == "win32" and getattr(sys, "frozen", False)


def _read(key: str):
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as entry:
            return winreg.QueryValueEx(entry, APP_NAME)[0]
    except OSError:
        return None


def _delete(key: str) -> None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as entry:
            winreg.DeleteValue(entry, APP_NAME)
    except OSError:
        pass


def _command() -> str:
    """The background program, or SpeechPad itself in the tray when that one is missing."""
    path = tray.program()
    return f'"{path}"' if path else f'"{sys.executable}" {IN_TRAY}'


def refresh() -> None:
    """Point an existing entry at what this version starts, without a change of the switch of the task manager."""
    if not available() or not (old := _read(_RUN)) or old == _command():
        return
    # Another copy of the program may have its own entry here, for example in another folder.
    if Path(sys.executable).parent.as_posix().lower() not in Path(str(old).strip('"')).as_posix().lower():
        return
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN, 0, winreg.KEY_SET_VALUE) as entry:
            winreg.SetValueEx(entry, APP_NAME, 0, winreg.REG_SZ, _command())
    except OSError:
        log.exception("Autostart was not changed")


def enabled() -> bool:
    """Whether Windows starts the program. The registry is the only place where this is kept."""
    if not available() or not _read(_RUN):
        return False
    approved = _read(_APPROVED)
    return not (isinstance(approved, bytes) and approved and approved[0] & 1)


def switch(on: bool) -> bool:
    """Turn it on or off. Returns whether that worked."""
    import winreg

    _delete(_APPROVED)
    if not on:
        _delete(_RUN)
        return not enabled()
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN) as entry:
            winreg.SetValueEx(entry, APP_NAME, 0, winreg.REG_SZ, _command())
    except OSError:
        log.exception("Autostart was not changed")
    return enabled()
