"""The API keys in the Windows Credential Manager: encrypted there for this user, never in our files."""

import ctypes
import logging
import sys
from ctypes import wintypes

from speechpad import APP_NAME

log = logging.getLogger(__name__)
_TARGET = f"{APP_NAME}/api-key"  # The only key of the versions before 1.6.0.
_TARGETS = f"{APP_NAME}/ai/"
_GENERIC, _LOCAL_MACHINE = 1, 2
MAX_LENGTH = 1000


class _Credential(ctypes.Structure):
    _fields_ = [
        ("flags", wintypes.DWORD),
        ("type", wintypes.DWORD),
        ("target", wintypes.LPWSTR),
        ("comment", wintypes.LPWSTR),
        ("written", wintypes.FILETIME),
        ("size", wintypes.DWORD),
        ("blob", ctypes.c_void_p),
        ("persist", wintypes.DWORD),
        ("attributes", wintypes.DWORD),
        ("attribute", ctypes.c_void_p),
        ("alias", wintypes.LPWSTR),
        ("user", wintypes.LPWSTR),
    ]


def _library():
    library = ctypes.WinDLL("advapi32", use_last_error=True)
    library.CredWriteW.argtypes = (ctypes.POINTER(_Credential), wintypes.DWORD)
    library.CredReadW.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.POINTER(_Credential)),
    )
    library.CredDeleteW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD)
    library.CredFree.argtypes = (ctypes.c_void_p,)
    library.CredFree.restype = None
    return library


def available() -> bool:
    """Only Windows has the store."""
    return sys.platform == "win32"


def _target(name: str) -> str:
    return _TARGETS + name if name else _TARGET


def save(value: str, name: str = "", owner: str = "") -> bool:
    """Store the key of a connection together with the address it belongs to; an empty one deletes it."""
    if not available() or len(value) > MAX_LENGTH:
        return False
    library = _library()
    if not value:
        library.CredDeleteW(_target(name), _GENERIC, 0)
        return True
    data = value.encode()
    blob = ctypes.create_string_buffer(data, len(data))
    entry = _Credential(type=_GENERIC, target=_target(name), size=len(data), persist=_LOCAL_MACHINE)
    entry.user = owner or APP_NAME
    entry.blob = ctypes.cast(blob, ctypes.c_void_p)
    if library.CredWriteW(ctypes.byref(entry), 0):
        return True
    log.error("The key was not saved: error %d", ctypes.get_last_error())
    return False


def load(name: str = "") -> tuple[str, str]:
    """Return the key of a connection and the address it was saved for, or two empty strings."""
    if not available():
        return "", ""
    library, found = _library(), ctypes.POINTER(_Credential)()
    if not library.CredReadW(_target(name), _GENERIC, 0, ctypes.byref(found)):
        return "", ""
    try:
        value = ctypes.string_at(found.contents.blob, found.contents.size).decode(errors="replace")
        return value, found.contents.user or ""
    finally:
        library.CredFree(found)
