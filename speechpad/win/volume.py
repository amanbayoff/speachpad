"""Make the other sounds of the computer quieter while the microphone is on.

Windows Core Audio is called directly through ctypes: three small interfaces are not worth a library.
"""

import ctypes
import json
import logging
import sys
import uuid
from ctypes import wintypes

from speechpad.paths import data_dir

log = logging.getLogger(__name__)
_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}", "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
_ENDPOINT_VOLUME = "{5CDF2C82-841E-4546-9722-0CF74078229A}"
_ALL = 0x17  # CLSCTX_ALL
_NO_DEVICE = 0x80070490


def _guid(text: str):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


class _Com:
    """A COM object; its methods are called by their number in the interface."""

    def __init__(self):
        self.pointer = ctypes.c_void_p()

    def call(self, number: int, types: tuple, *values) -> None:
        """Call a method. Raises `OSError` with the code of Windows."""
        table = ctypes.cast(self.pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        kind = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)
        code = kind(table[number])(self.pointer, *values)
        if code < 0:
            raise OSError(code & 0xFFFFFFFF, f"Core Audio error {code & 0xFFFFFFFF:#x}")

    def release(self) -> None:
        """Give the object back."""
        if self.pointer:
            table = ctypes.cast(self.pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(self.pointer)
            self.pointer = ctypes.c_void_p()


class Endpoint:
    """The loudness of one output device."""

    def __init__(self, name: str = ""):
        """Open the device with this id, or the one Windows uses now. Raises `OSError`."""
        void = ctypes.POINTER(ctypes.c_void_p)
        ole = ctypes.OleDLL("ole32")
        ole.CoInitialize.restype = ctypes.c_long  # Qt has usually done it already, then this changes nothing.
        ole.CoInitialize(None)
        ole.CoTaskMemFree.restype = None
        ole.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
        devices, device, self._volume = _Com(), _Com(), _Com()
        try:
            class_id, interface = map(_guid, _ENUMERATOR)
            ole.CoCreateInstance(class_id, None, _ALL, interface, ctypes.byref(devices.pointer))
            if name:
                devices.call(5, (wintypes.LPCWSTR, void), name, ctypes.byref(device.pointer))
            else:  # Output, for music and films.
                devices.call(4, (ctypes.c_int, ctypes.c_int, void), 0, 1, ctypes.byref(device.pointer))
            found = ctypes.c_void_p()
            device.call(5, (void,), ctypes.byref(found))
            self.name = ctypes.wstring_at(found.value)
            ole.CoTaskMemFree(found)
            types = (ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, void)
            device.call(3, types, _guid(_ENDPOINT_VOLUME), _ALL, None, ctypes.byref(self._volume.pointer))
        finally:
            device.release()
            devices.release()

    def get(self) -> float:
        """Return the loudness from 0 to 1."""
        value = ctypes.c_float()
        self._volume.call(9, (ctypes.POINTER(ctypes.c_float),), ctypes.byref(value))
        return value.value

    def set(self, value: float) -> None:
        """Set the loudness."""
        self._volume.call(7, (ctypes.c_float, ctypes.c_void_p), min(1.0, max(0.0, value)), None)

    def close(self) -> None:
        """Release the device."""
        self._volume.release()


class Ducker:
    """Lowers the loudness and gives it back.

    The old value also lies in a small file, so that a crash during a recording cannot leave the computer quiet:
    the next start of the program finds the file and restores the loudness.
    """

    def __init__(self, endpoint=Endpoint):
        self._endpoint = endpoint
        self._note = data_dir() / "volume.json"
        self.lowered = False
        self.restore()

    def lower(self, percent: int) -> None:
        """Leave only this part of the present loudness."""
        if self.lowered:
            return
        self.restore()  # A device that was not reachable the last time may be back.
        try:
            device = self._endpoint()
        except (OSError, AttributeError) as error:  # No output device; another system in the tests.
            log.info("The sound was not lowered: %s", error)
            return
        try:
            before = device.get()
            quiet = before * percent / 100
            self._note.write_text(json.dumps({"device": device.name, "before": before, "quiet": quiet}), "utf-8")
            self.lowered = True
            device.set(quiet)
        except OSError:
            log.exception("The sound was not lowered")
        finally:
            device.close()

    def restore(self) -> None:
        """Give the loudness back, unless the person has changed it in the meantime."""
        self.lowered = False
        if not self._note.exists():
            return
        try:
            note = json.loads(self._note.read_text("utf-8"))
            before, quiet = float(note["before"]), float(note["quiet"])
            device = self._endpoint(str(note["device"]))
            try:
                if abs(device.get() - quiet) < 0.02:
                    device.set(before)
            finally:
                device.close()
        except OSError as error:  # The headphones were unplugged: try again later.
            log.warning("The sound was not restored: %s", error)
            return
        except (AttributeError, ValueError, KeyError, TypeError, RecursionError) as error:
            log.warning("The note about the sound is not usable: %s", error)
        self._note.unlink(missing_ok=True)


def available() -> bool:
    """Only Windows has this kind of sound control."""
    return sys.platform == "win32"
