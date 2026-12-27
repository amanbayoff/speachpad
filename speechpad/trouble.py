"""Says in plain words why a process of the program ended by itself."""

import ctypes
import sys

from speechpad.i18n import tr

# Exit codes of Windows. Python gives them as they are, and signals of Linux as negative numbers.
_ILLEGAL = {0xC000001D, -4}
_MISSING = {0xC0000135, 0xC0000139, 0xC000007B, 0xC0000142}
_MEMORY = {0xC0000017, 0xC000012D, -9}
_SSE4_2 = 38  # PF_SSE4_2_INSTRUCTIONS_AVAILABLE


def old_processor() -> str:
    """The message for a processor without instructions that the libraries need (made before about 2009)."""
    return tr("Процессор этого компьютера слишком старый: программе нужны инструкции SSE4.2")


def not_started(reason: str) -> str:
    """The message when the window cannot be shown at all."""
    return tr("SpeechPad не запустился.\n{reason}", reason=reason)


def explain(code: int | None) -> str:
    """Return the reason behind an exit code, or an empty string when it says nothing."""
    if code is None:
        return ""
    code = code & 0xFFFFFFFF if code < -255 else code
    if code in _ILLEGAL:
        return old_processor()
    if code in _MISSING:
        return tr("Не хватает файлов программы. Установите SpeechPad заново")
    if code in _MEMORY:
        return tr("Компьютеру не хватило памяти. Закройте лишние программы или выберите лёгкую модель")
    return ""


def processor_fits() -> bool:
    """Whether the processor can run the libraries. Windows 10 itself also starts on older ones."""
    return sys.platform != "win32" or bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(_SSE4_2))


def message(text: str) -> None:
    """Show a message without any library: this also works when Qt cannot be loaded."""
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, text, "SpeechPad", 0x10010)  # An error, in front of the others.
