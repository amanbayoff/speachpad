"""The controller: connects the microphone, the engine, the windows and the settings."""

import logging
import math
import sys
from dataclasses import dataclass, field
from datetime import date, datetime

import psutil
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from speechpad import VERSION, audio, packs, updater
from speechpad.config import Settings
from speechpad.engine.client import LOADING, READY, UNLOADED, Engine
from speechpad.history import History
from speechpad.languages import LANGUAGES
from speechpad.paths import data_dir, models_folder
from speechpad.preview import Preview
from speechpad.text.commands import apply_dictionary
from speechpad.text.pipeline import finish, plain, spelling
from speechpad.win import desktop
from speechpad.win.hotkey import Hotkey

log = logging.getLogger(__name__)
MIN_SECONDS = 0.3
PREVIEW_MS = 1000  # How often the text on the screen follows the speech.
MAX_SECONDS = 3600  # A forgotten recording must not fill the memory.


@dataclass
class _Job:
    window: int = 0
    audio: object = None
    done: object = None  # A test recording gives its text and a note to this function and to nobody else.


@dataclass
class _Typed:
    window: int
    text: str


@dataclass
class Last:
    """The newest result for the home page."""

    text: str = ""
    at: datetime | None = None
    row: int = 0
    lang: str = ""
    typed: list = field(default_factory=list)


class App(QObject):
    """State of the program. Pages read it and call its methods."""

    status_changed = Signal()
    result_ready = Signal(str)
    history_changed = Signal()
    settings_changed = Signal()
    notice = Signal(str, str)
    model_needed = Signal()

    def __init__(self):
        super().__init__()
        self.settings = Settings()
        self.history = History()
        self.history.clean_up(self.settings["audio_days"], self.settings["text_days"])
        self.recorder = audio.Recorder()
        self.engine = Engine(str(models_folder()), str(data_dir() / "speechpad.log"))
        self.engine.set_device(self.settings["device"])
        self.installer = packs.Installer()
        self.updater = updater.Updater(updater.program_folder())
        self.hotkey = Hotkey()
        self.last = Last()
        self.cpu_only_reason = ""
        self._jobs: dict[int, _Job] = {}
        self._target = _Job()
        self._preview: Preview | None = None
        self._preview_job = 0
        self._held = False  # The recording lasts as long as the hotkey is held.
        self._again: dict[int, tuple[int, str]] = {}

        self.engine.state_changed.connect(self._on_engine_state)
        self.engine.result.connect(self._on_result)
        self.engine.partial.connect(self._on_partial)
        self.engine.failed.connect(self._on_failed)
        self.engine.fallback.connect(self._on_fallback)
        self.engine.broken.connect(self._on_broken)
        self.engine.file_done.connect(self._on_file_done)
        self.hotkey.pressed.connect(self._on_hotkey)
        self.hotkey.escape.connect(self.cancel_recording)
        self.installer.finished.connect(self._on_pack)
        self.updater.found.connect(self._update_checked)
        self.updater.up_to_date.connect(self._update_checked)

        # Every timer below runs only while it is needed: an idle program does nothing.
        self._unload_timer = QTimer(self, singleShot=True, timeout=self._unload_when_free)
        self._watch_timer = QTimer(self, interval=3000, timeout=self._watch)
        self._update_timer = QTimer(self, interval=6 * 3600_000, timeout=self._check_updates_if_due)
        self._preview_timer = QTimer(self, singleShot=True, timeout=self._ask_preview)
        self._record_timer = QTimer(self, interval=60, timeout=self._while_recording)

    # Recording ---------------------------------------------------------------------------------

    @property
    def recording(self) -> bool:
        """Whether the microphone is on."""
        return self.recorder.active

    @property
    def status(self) -> str:
        """`recording`, `working`, `loading`, `missing` or `ready`."""
        if self.recording:
            return "recording"
        if self._jobs:
            return "loading" if self.engine.state == LOADING else "working"
        if self.engine.state == LOADING:
            return "loading"
        return "ready" if self.engine.model_ready else "missing"

    def toggle(self) -> None:
        """The big button: start or stop."""
        self.stop_recording() if self.recording else self.start_recording()

    def _on_hotkey(self) -> None:
        if self.settings["hotkey_mode"] == "hold" and not self.recording:
            self._held = self.start_recording()
        else:
            self.toggle()

    def start_recording(self, done=None) -> bool:
        """Turn the microphone on. The model loads at the same time if it is not in memory.

        A test recording (with `done`) also works without a model: then it checks only the microphone.
        """
        if self.recording:
            return False
        ready = self.engine.model_ready
        if not ready and not done:
            self.model_needed.emit()
            return False
        audio.stop_playing()
        window = desktop.foreground()
        self._target = _Job(window=0 if desktop.is_ours(window) else window, done=done)
        try:
            self.recorder.start(self.settings["microphone"])
        except audio.MicrophoneError as error:
            self.notice.emit(str(error), "error")
            return False
        self._held = False
        self._unload_timer.stop()
        if ready:
            self._prepare_engine()
        if self.settings["escape_cancels"]:
            self.hotkey.watch_escape()
        if self.settings["sound"]:
            audio.signal("start")
        self._record_timer.start()
        self._drop_preview()
        if self.settings["preview"] and self.settings["indicator"] and not done:
            self._preview = Preview(lambda raw: plain(raw, self.settings))
            self._preview_timer.start(PREVIEW_MS)
        log.info("Recording started, engine: %s", self.engine.state)
        self.status_changed.emit()
        return True

    def stop_recording(self) -> None:
        """Turn the microphone off and recognise what was said."""
        if not self.recording:
            return
        held = self._held
        samples = self._end_recording()
        job = self._target
        if len(samples) < MIN_SECONDS * audio.RATE:
            if job.done:
                job.done("", "Запись слишком короткая. Повторите и говорите чуть дольше.")
            elif held:
                self.notice.emit("Удерживайте клавишу, пока говорите", "info")
            self._restart_unload_timer()
        elif not self.engine.model_ready:  # Only a test starts without a model.
            if audio.heard(samples):
                note = "Микрофон работает, звук слышен. Текст появится здесь после загрузки модели."
            else:
                note = "Звук не обнаружен. Проверьте, что выбран нужный микрофон и он не выключен."
            if job.done:
                job.done("", note)
        else:
            if self.settings["audio_days"] and not job.done:
                job.audio = self.history.new_audio_path()
            number = self.engine.dictate(
                samples.tobytes(), self.language_code(), self.settings["output"] == "e2e", str(job.audio or "") or None
            )
            self._jobs[number] = job
        if not self._jobs:
            self._drop_preview()
        self.status_changed.emit()

    def _end_recording(self):
        self._held = False
        self._record_timer.stop()
        self._preview_timer.stop()
        self._preview_job = 0  # An answer that is still on its way is too late.
        self.hotkey.release_escape()
        samples = self.recorder.stop()
        if self.settings["sound"]:
            audio.signal("stop")
        return samples

    def cancel_recording(self) -> None:
        """Turn the microphone off and forget what was said."""
        if not self.recording:
            return
        self._end_recording()
        self._drop_preview()
        log.info("Recording cancelled")
        if self._target.done:
            self._target.done("", "Запись отменена")
        self.notice.emit("Запись отменена, текст не вставлен", "info")
        self._restart_unload_timer()
        self.status_changed.emit()

    def _while_recording(self) -> None:
        if self._held and not self.hotkey.is_down():
            self.stop_recording()
        elif self.recorder.lost:
            self.notice.emit("Микрофон отключён. Запись остановлена.", "error")
            self.stop_recording()
        elif self.recorder.seconds > MAX_SECONDS:
            self.notice.emit("Запись длилась час и остановлена автоматически", "warning")
            self.stop_recording()
        self.status_changed.emit()

    # Preview -----------------------------------------------------------------------------------

    @property
    def preview(self) -> str:
        """What was understood so far. It is only shown: the result comes from the whole recording."""
        return self._preview.text if self._preview else ""

    def _drop_preview(self) -> None:
        self._preview_timer.stop()
        self._preview, self._preview_job = None, 0

    def _ask_preview(self) -> None:
        if not self.recording or self._preview is None:
            return
        samples = self._preview.next_samples(self.recorder) if self.engine.state == READY else b""
        if samples:
            self._preview_job = self.engine.preview(samples, self.language_code(), self.settings["output"] == "e2e")
        if not self._preview_job:  # The model is loading or works on a file.
            self._preview_timer.start(PREVIEW_MS)

    def _on_partial(self, number: int, words: list, took: float) -> None:
        if not number or number != self._preview_job:
            return
        self._preview_job = 0
        self._preview.update(words)
        # A slow computer gets longer pauses: the preview takes a third of the time of the processor at most.
        self._preview_timer.start(round(max(PREVIEW_MS - 1000 * took, 2000 * took)))
        self.status_changed.emit()

    def language_code(self) -> str:
        """What the model is told about the language: one code or all enabled ones."""
        chosen = self.settings["languages"] if self.settings["auto_language"] else [self.settings["language"]]
        return "auto" if len(chosen) == len(LANGUAGES) else "-".join(chosen)

    # Results -----------------------------------------------------------------------------------

    def _on_result(self, number: int, raw: str, seconds: float, took: float) -> None:
        job = self._jobs.pop(number, None)
        log.info("Recognised %.1f s of audio in %.2f s on %s", seconds, took, self.engine.device)
        self._restart_unload_timer()
        if job is None:
            return
        if not self.recording:  # Else it already belongs to the next recording.
            self._drop_preview()
        if job.done:
            job.done(plain(raw, self.settings), "")
            self.status_changed.emit()
            return
        result = finish(raw, self.settings)
        if result.action == "undo":
            self.undo()
        elif result.action == "copy":
            self.copy_last()
        elif result.text:
            self.last.text, self.last.at, self.last.lang = result.text, datetime.now(), result.lang
            self._type(result.text, job.window)
            self.last.row = self.history.add(result.text, result.lang, result.words, job.audio)
            self.history.clean_up(self.settings["audio_days"], self.settings["text_days"])
            self.result_ready.emit(result.text)
            self.history_changed.emit()
        else:
            self.notice.emit("Речь не распознана", "info")
        self.status_changed.emit()

    def _type(self, text: str, window: int) -> None:
        """Put the text where the cursor is now. Inside our own window the page shows it instead."""
        now = desktop.foreground()
        if desktop.is_ours(now) and window and desktop.activate(window):
            now = window
        if not now or desktop.is_ours(now):
            return
        typed = self.last.typed
        if text[0] in ".,!?:;\n" and typed and typed[-1].window == now and typed[-1].text.endswith(" "):
            desktop.erase(1)
            typed[-1].text = typed[-1].text[:-1]
        if not text.endswith("\n"):
            text += " "  # The next phrase continues after a space.
        if desktop.insert(text):
            typed.append(_Typed(now, text))
            del typed[:-20]
        else:
            self.notice.emit("Windows не разрешила вставку. Текст можно скопировать в окне программы.", "error")

    @property
    def can_undo(self) -> bool:
        """Whether there is inserted text to take back."""
        return bool(self.last.typed)

    def undo(self) -> None:
        """Take back the last inserted text."""
        if not self.last.typed:
            return
        typed = self.last.typed.pop()
        if desktop.foreground() != typed.window and not desktop.activate(typed.window):
            self.notice.emit("Окно, куда был вставлен текст, закрыто", "info")
        else:
            desktop.erase(len(typed.text))
        self.status_changed.emit()

    def copy_last(self) -> None:
        """Copy the last result."""
        if self.last.text:
            QGuiApplication.clipboard().setText(self.last.text)

    def _on_failed(self, number: int, message: str) -> None:
        job, again = self._jobs.pop(number, None), self._again.pop(number, None)
        self._restart_unload_timer()
        if number == self._preview_job or not self.recording:
            self._drop_preview()  # A preview that fails is not worth a message.
        if job is not None or again:
            if job and job.done:
                job.done("", f"Не удалось распознать речь: {message}")
            self.notice.emit(f"Не удалось распознать речь: {message}.{self._advice()}", "error")
        if again:
            self.history_changed.emit()
        self.status_changed.emit()

    def _advice(self) -> str:
        """The way out when the only model is the one for the video card and it does not start."""
        return " Модель для процессора можно загрузить в «Настройки → Модели и память»." if self.engine.gpu_only else ""

    # History -----------------------------------------------------------------------------------

    @property
    def redoing(self) -> set[int]:
        """Rows of the history that are being recognised again."""
        return {row for row, _ in self._again.values()}

    def recognise_again(self, row_id: int, language: str) -> None:
        """Recognise a saved recording once more; `language` is a code or `auto`."""
        row = self.history.get(row_id)
        path = self.history.audio_path(row) if row else None
        if path is None or row_id in self.redoing:
            return
        if not self.engine.model_ready:
            self.model_needed.emit()
            return
        self._prepare_engine()
        code = self.language_code() if language == "auto" else language
        number = self.engine.transcribe(str(path), code, self.settings["output"] == "e2e")
        self._again[number] = (row_id, language)
        self.history_changed.emit()

    def _on_file_done(self, number: int, words: list, _seconds: float) -> None:
        if number not in self._again:
            return
        row_id, language = self._again.pop(number)
        self._restart_unload_timer()
        settings = self.settings if language == "auto" else {**self.settings, "languages": [language]}
        result = finish(" ".join(word[0] for word in words), settings)
        if result.text:
            self.history.change(row_id, result.text, result.lang)
            if row_id == self.last.row:
                self.last.text = result.text
            self.notice.emit("Запись распознана заново", "info")
        else:
            self.notice.emit("Речь не распознана, прежний текст сохранён", "info")
        self.history_changed.emit()

    def clear_history(self) -> None:
        """Delete all texts and recordings."""
        audio.stop_playing()
        left = self.history.clear()
        self.last.text, self.last.at, self.last.row = "", None, 0
        self.history_changed.emit()
        self.status_changed.emit()
        if left:
            self.notice.emit(f"Не удалось удалить файлов: {left}. Они заняты другой программой.", "error")
        else:
            self.notice.emit("История очищена", "info")

    def teach_word(self, row_id: int, seen: str, write: str) -> None:
        """Remember the right spelling of a word and correct the text where it was noticed."""
        row = self.history.get(row_id)
        lang = row["lang"] if row else self.last.lang  # The row may have been deleted while the home page shows it.
        heard, shown = spelling(seen, write, lang, self.settings["uz_alphabet"])
        rows = [r for r in self.settings["dictionary"] if r["heard"].lower() != heard.lower()]
        self.change(dictionary=[*rows, {"heard": heard, "write": write}])
        text = apply_dictionary(row["text"] if row else self.last.text, [{"heard": seen, "write": shown}])
        self.history.change(row_id, text)
        if row_id == self.last.row:
            self.last.text = text
        self.history_changed.emit()
        self.notice.emit("Слово добавлено в словарь", "info")

    # Model in memory ---------------------------------------------------------------------------

    def _prepare_engine(self) -> None:
        avoided = self.engine.avoid_gpu
        self.engine.avoid_gpu = self.settings["free_gpu_fullscreen"] and desktop.fullscreen()
        if avoided and not self.engine.avoid_gpu and not self.engine.busy and self.engine.device == "cpu":
            self.engine.unload()  # The game is over: the next load may use the GPU again.
        self.engine.load()

    def load_model(self) -> None:
        """Load the model now, if it is downloaded."""
        if self.engine.model_ready:
            self._prepare_engine()

    def free_memory(self) -> None:
        """The button "free memory now"."""
        if self.in_use:
            self.notice.emit("Сейчас идёт распознавание. Память освободится после него.", "info")
        else:
            self.engine.unload()

    @property
    def in_use(self) -> bool:
        """Whether a recording or a recognition is going on."""
        return self.recording or self.engine.busy

    def _on_engine_state(self, state: str) -> None:
        if state == READY:
            self._restart_unload_timer()
        elif state == UNLOADED:
            self._unload_timer.stop()
            if self._preview_job:  # The engine stopped in the middle of a preview.
                self._preview_job = 0
                self._preview_timer.start(PREVIEW_MS)
        self._update_watch()
        self.status_changed.emit()

    def _update_watch(self) -> None:
        gpu = self.engine.device == "gpu" and self.settings["free_gpu_fullscreen"]
        wanted = self.engine.state != UNLOADED and (gpu or self.settings["ram_unload"])
        self._watch_timer.start() if wanted else self._watch_timer.stop()

    def _restart_unload_timer(self) -> None:
        minutes = self.settings["unload_minutes"]
        if minutes and self.engine.state != UNLOADED:
            self._unload_timer.start(minutes * 60_000)
        else:
            self._unload_timer.stop()

    def _unload_when_free(self) -> None:
        if self.in_use:
            self._restart_unload_timer()
        else:
            log.info("Model unloaded: not used for %d minutes", self.settings["unload_minutes"])
            self.engine.unload()

    def _watch(self) -> None:
        if self.in_use or self.engine.state != READY:
            return
        if self.engine.device == "gpu" and self.settings["free_gpu_fullscreen"] and desktop.fullscreen():
            log.info("Model unloaded: full-screen program")
            self.engine.unload()
        elif self.settings["ram_unload"] and psutil.virtual_memory().percent >= self.settings["ram_percent"]:
            log.info("Model unloaded: memory is over %d%%", self.settings["ram_percent"])
            self.engine.unload()

    def _on_fallback(self, reason: str) -> None:
        self.cpu_only_reason = reason
        self.notice.emit("GPU недоступен. Выполнено переключение на CPU.\n" + reason, "warning")

    def _on_broken(self, reason: str) -> None:
        self.notice.emit(f"Модель не запустилась: {reason}.{self._advice()}", "error")

    def _on_pack(self, key: str) -> None:
        if key == packs.GPU.key:
            self.engine.set_device(self.settings["device"])
        if self.settings["load"] == "start":
            self.load_model()
        self.status_changed.emit()

    # Settings ----------------------------------------------------------------------------------

    def change(self, **values) -> None:
        """Save settings and apply them at once."""
        self.settings.change(**values)
        if "device" in values:
            self.engine.set_device(values["device"])
        if "unload_minutes" in values:
            self._restart_unload_timer()
        if "ram_unload" in values or "free_gpu_fullscreen" in values:
            self._update_watch()
        if "audio_days" in values or "text_days" in values:
            self.history.clean_up(self.settings["audio_days"], self.settings["text_days"])
            self.history_changed.emit()
        self.settings_changed.emit()

    def set_languages(self, languages: list[str]) -> None:
        """Enable languages; the current one must stay among them."""
        current = self.settings["language"]
        self.change(languages=languages, language=current if current in languages else languages[0])

    def set_hotkey(self, text: str) -> str:
        """Try a new hotkey. Returns an error text or an empty string."""
        if not text:
            return "Нужна клавиша F1–F24 или сочетание с Ctrl, Alt или Win"
        if self.hotkey.register(text) or sys.platform != "win32":
            self.change(hotkey=text)
            return ""
        self.hotkey.register(self.settings["hotkey"])
        return f"{text} уже занято другой программой"

    def import_settings(self, path: str) -> None:
        """Load settings from a file. Raises `ValueError`."""
        done = self.settings["wizard_done"]
        self.settings.import_from(path)
        self.settings["wizard_done"] = done or self.settings["wizard_done"]
        self.settings.save()
        self.engine.set_device(self.settings["device"])
        if not self.hotkey.register(self.settings["hotkey"]) and sys.platform == "win32":
            self.notice.emit(f"Клавиша {self.settings['hotkey']} занята. Выберите другую.", "error")
        self.settings_changed.emit()

    # Start and end -----------------------------------------------------------------------------

    def started(self) -> None:
        """Called once the window exists."""
        if not self.hotkey.register(self.settings["hotkey"]) and sys.platform == "win32":
            self.notice.emit(
                f"Клавиша {self.settings['hotkey']} занята. Выберите другую в «Настройки → Диктовка».", "error"
            )
        if self.settings["load"] == "start":
            self.load_model()
        QTimer.singleShot(5000, self._check_updates_if_due)
        self._update_timer.start()  # The program may stay in the tray for weeks.

    def _check_updates_if_due(self) -> None:
        if self.settings["check_updates"] and self.settings["last_update_check"] != date.today().isoformat():
            self.check_updates()

    def check_updates(self) -> None:
        """Look for a new version."""
        self.updater.check()

    def _update_checked(self, *_) -> None:
        self.settings.change(last_update_check=date.today().isoformat())  # Only a check that worked counts.

    def install_update(self) -> bool:
        """Swap the program files and start the new version. The caller quits on True."""
        folder, staging, update = self.updater.folder, self.updater.staging, self.updater.update
        self.engine.unload()
        try:
            updater.apply(folder, staging, update)
        except OSError:
            self.notice.emit("Не удалось заменить файлы. Прежняя версия сохранена.", "error")
            return False
        updater.restart(folder)
        return True

    def news(self) -> dict[str, list[str]]:
        """Changes to show once after an update; empty on the first start."""
        old = self.settings["last_version"]
        if old == VERSION:
            return {}
        self.settings.change(last_version=VERSION)
        if self.updater.folder:
            updater.clean_up(self.updater.folder)
            updater.register_version(self.updater.folder)
        return updater.changes_since(updater.changelog(), old) if old else {}

    def close(self) -> None:
        """Release everything."""
        self.recorder.stop()
        self.hotkey.release_escape()
        self.installer.cancel()
        self.updater.cancel()
        self.hotkey.unregister()
        self.engine.unload()
        self.history.close()


def megabytes(size: float) -> str:
    """Format a size in Russian."""
    if size >= 1000 * 2**20:
        return f"{size / 2**30:.1f}".replace(".", ",") + " ГБ"
    return f"{max(1, math.ceil(size / 2**20))} МБ"
