"""The controller: connects the microphone, the engine, the windows and the settings."""

import logging
import math
import os
import sqlite3
import sys
import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import psutil
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from speechpad import VERSION, actions, ai, audio, connections, i18n, packs, tasks, updater, works
from speechpad.assist import Assist
from speechpad.config import Settings
from speechpad.engine.client import LOADING, READY, UNLOADED, Engine
from speechpad.engine.gpu import REQUIRED_VRAM
from speechpad.engine.wake import Listener
from speechpad.files import FileQueue
from speechpad.history import History, blocks_of
from speechpad.i18n import tr
from speechpad.languages import LANGUAGES, guess_language
from speechpad.paths import data_dir, models_folder
from speechpad.player import Player
from speechpad.preview import Preview
from speechpad.selection import FORMAT, Selection
from speechpad.smart import markup, prompts, service
from speechpad.smart.batch import DONE, FAILED, FIRST, NONE, Batch, Job
from speechpad.smart.engine import MIN_WORDS
from speechpad.tasks import Task
from speechpad.text.commands import INSERT, apply_dictionary, whole_command
from speechpad.text.learn import MAX_REJECTED, Lesson, lessons
from speechpad.text.pipeline import finish, plain, spelling, uzbek
from speechpad.text.wordlist import MAX_WORDS
from speechpad.win import autostart, desktop, tray, volume
from speechpad.win.hotkey import ACTION, MOST_ACTIONS, RECORDING, SELECTED, SLOTS, Hotkey, parse

log = logging.getLogger(__name__)
MIN_SECONDS = 0.3
PREVIEW_MS = 1000  # How often the text on the screen follows the speech.
DUCK_MS = 250  # The start signal is heard before the other sounds become quieter.
MAX_SECONDS = 3600  # A forgotten recording must not fill the memory.
_MINUTE = 1000 if os.environ.get("SPEECHPAD_TEST_MINUTES_ARE_SECONDS") else 60_000  # In milliseconds.
MOST_UNHEARD = 3  # Recordings without a text that are offered: an hour of speech takes 115 MB of the memory.
MAX_WOKEN_SECONDS = 120  # A recording nobody started by hand must end even in a very noisy room.


@dataclass
class _Job:
    window: int = 0
    audio: object = None
    settings: dict = field(default_factory=dict)  # The common settings with those of the program or the hotkey.
    done: object = None  # A test recording gives its text and a note to this function and to nobody else.
    smart: bool = False  # The text is formatted before it is inserted.
    task: Task | None = None  # What an AI service does with the text before it is inserted.
    commands_only: bool = False  # After the wake phrase nothing but a voice command is carried out.
    samples: bytes = b""  # What was said, until its text is there.
    quiet: bool = False  # The text is only shown and not typed anywhere.


@dataclass
class _Typed:
    window: int
    text: str
    formatted: bool = False


@dataclass
class _Pending:
    """A text that is being formatted or sent to a service, or that waits because an earlier one is."""

    job: _Job
    result: object
    row: int = 0  # Its place in the history: the plain text is saved before anything can go wrong.
    ready: bool = False
    blocks: list = field(default_factory=list)
    work: works.Work | None = None  # The request to a service.
    window: int = 0  # What was in front when the text was sent to a service.
    late: bool = False  # Meanwhile the person has begun to dictate something else.


@dataclass
class Unheard:
    """A recording without a text: the engine did not answer, or the person did not want to wait."""

    settings: dict
    row: int = 0  # Its place in the history.
    samples: bytes = b""  # Without a history it is only in the memory.


@dataclass
class Last:
    """The newest result for the home page."""

    text: str = ""
    blocks: list = field(default_factory=list)  # The same text with its formatting.
    plain: str = ""  # What was dictated, when the text is another one.
    changed: bool = False  # A service has written the text: then the dictated one cannot take its place.
    at: datetime | None = None
    row: int = 0
    lang: str = ""
    typed: list = field(default_factory=list)


class App(QObject):
    """State of the program. Pages read it and call its methods."""

    status_changed = Signal()
    recording_tick = Signal()  # Many times a second while recording: only the loudness and the time are new.
    result_ready = Signal(str)
    history_changed = Signal()
    settings_changed = Signal()
    notice = Signal(str, str)
    model_needed = Signal()
    lesson_changed = Signal()  # A corrected word is offered for the dictionary, or not any more.
    smart_model_needed = Signal()  # Somebody wants the formatting, but its model is not there.
    window_wanted = Signal()  # The wake phrase asks for the window.
    rest_wanted = Signal()  # Nobody has used the program for some time.
    unheard_changed = Signal()  # A recording without a text can be recognised again, or not any more.
    # A text for a window of its own: title, explanation, text, blocks, and whether the person waits for it.
    text_shown = Signal(str, str, str, object, bool)
    _written = Signal()  # A thread has written a recording.

    def __init__(self):
        super().__init__()
        self.settings = Settings()
        i18n.set_language(self.settings["ui_language"])
        self.history = History()
        self._cleaned: date | None = None  # The day of the last clean-up of the history.
        self._clean_history()
        self.recorder = audio.Recorder()
        self.engine = Engine(str(models_folder()), str(data_dir() / "speechpad.log"))
        self.engine.set_model(self.settings["model"])
        self.engine.set_device(self.settings["device"])
        self.installer = packs.Installer()
        self.updater = updater.Updater(updater.program_folder())
        self.successor = tray.Successor()
        self.hotkey = Hotkey()
        self.ducker = volume.Ducker()
        self.player = Player()
        self.works = works.Works(self, ai.Assistant())
        self.formatter = service.Formatter()
        self.selection = Selection(self)
        self.assist = Assist(self)
        self.batch = Batch(self)
        self.files = FileQueue(self)
        self.lessons: list[Lesson] = []  # Corrected words that are offered for the dictionary.
        self.row_jobs: dict[int, Job] = {}  # Rows of the history that are being formatted.
        self.wake = Listener(str(models_folder()), str(data_dir() / "speechpad.log"))
        self._closed = False
        self._gpu_told = False  # That the video card is not used for formatting any more.
        self._woken = False  # The running recording was started by the wake phrase.
        self.last = Last()
        self.cpu_only_reason = ""
        self._jobs: dict[int, _Job] = {}
        self._target = _Job()
        self._preview: Preview | None = None
        self._preview_job = 0
        self._held = False  # The recording lasts as long as the hotkey is held.
        self._again: dict[int, tuple[int, str]] = {}
        self._pending: dict[int, _Pending] = {}  # In the order in which they were dictated.
        self.unheard: list[Unheard] = []
        self.windows_with_text = 0  # Texts that are only in a window of ours: the program must not rest then.
        self._late_audio: dict[str, int] = {}  # Recordings the engine may still write, and their rows.
        self._writing: list[threading.Thread] = []

        self.engine.state_changed.connect(self._on_engine_state)
        self.engine.result.connect(self._on_result)
        self.engine.partial.connect(self._on_partial)
        self.engine.failed.connect(self._on_failed)
        self.engine.fallback.connect(self._on_fallback)
        self.engine.broken.connect(self._on_broken)
        self.engine.file_done.connect(self._on_file_done)
        self.engine.saved.connect(self._on_saved)
        self._written.connect(self.history_changed)
        self.hotkey.pressed.connect(self._on_hotkey)
        self.hotkey.second.connect(lambda: self._on_hotkey(second=True))
        self.hotkey.paste.connect(self.paste_last)
        self.hotkey.smart.connect(self._on_smart_hotkey)
        self.hotkey.selected.connect(self.selection.start)
        self.hotkey.menu.connect(self.assist.open)
        self.hotkey.action.connect(self.assist.press)
        self.works.changed.connect(self._on_work)
        self.formatter.done.connect(self._on_formatted)
        self.batch.changed.connect(self._on_batch)
        self.formatter.state_changed.connect(self._on_formatter_state)
        self.hotkey.escape.connect(self.escape)
        self.installer.finished.connect(self._on_pack)
        self.wake.detected.connect(self._on_wake)
        self.wake.silence.connect(self._on_wake_silence)
        self.wake.nothing.connect(self._on_wake_nothing)
        self.wake.problem.connect(self._on_wake_problem)
        self.updater.found.connect(self._update_checked)
        self.updater.up_to_date.connect(self._update_checked)

        # Every timer below runs only while it is needed: an idle program does nothing.
        self._unload_timer = QTimer(self, singleShot=True, timeout=self._unload_when_free)
        self._watch_timer = QTimer(self, interval=3000, timeout=self._watch)
        self._update_timer = QTimer(self, interval=6 * 3600_000, timeout=self._check_updates_if_due)
        self._preview_timer = QTimer(self, singleShot=True, timeout=self._ask_preview)
        self._duck_timer = QTimer(self, singleShot=True, timeout=self._duck)
        self._rest_timer = QTimer(self, singleShot=True, timeout=self.rest_wanted.emit)
        self.status_changed.connect(self.used)
        self._record_timer = QTimer(self, interval=60, timeout=self._while_recording)

    # Recording ---------------------------------------------------------------------------------

    @property
    def recording(self) -> bool:
        """Whether the microphone is on."""
        return self.recorder.active

    @property
    def status(self) -> str:
        """`recording`, `working`, `formatting`, `correcting`, `loading`, `missing` or `ready`."""
        if self.recording:
            return "recording"
        if self._jobs:
            return "loading" if self.engine.state == LOADING else "working"
        if self.formatting or self.selection.formatting:
            return "formatting"
        if self.asking:
            return "correcting"
        if self.engine.state == LOADING:
            return "loading"
        return "ready" if self.engine.model_ready else "missing"

    @property
    def recognising(self) -> bool:
        """Whether a dictated text is still going to be inserted. Nobody has to wait for the answer of a service."""
        return bool(self._jobs) or any(p.work is None for p in self._pending.values())

    @property
    def dictating(self) -> bool:
        """Whether somebody speaks or the speech is being recognised: the work of a service waits then."""
        return self.recording or bool(self._jobs)

    def toggle(self) -> None:
        """The big button: start or stop."""
        self.stop_recording() if self.recording else self.start_recording()

    def _on_hotkey(self, second: bool = False, smart: bool = False) -> None:
        if self.settings["hotkey_mode"] == "hold" and not self.recording:
            self._held = self.start_recording(second=second, smart=smart)
        elif (second or smart) and not self.recording:
            self.start_recording(second=second, smart=smart)
        else:
            self.toggle()

    def _on_smart_hotkey(self) -> None:
        self._on_hotkey(smart=True)

    def speak(self, language: str = "", key: bool = True) -> None:
        """Record a text that is inserted in another language. `key`: its hotkey was pressed, else the menu was used."""
        if self.recording:
            self.stop_recording()
            return
        task = self.translation(language)
        held = key and self.settings["hotkey_mode"] == "hold"
        self._held = self.start_recording(task=task) and held

    def translation(self, language: str = "") -> Task:
        """Return the task to translate what is said, without a wish into the language that was used last."""
        language = language or self.settings["ai_language_last"] or self.settings["ai_languages"][0]
        return Task(tasks.SPEAK, language=language)

    def escape(self) -> None:
        """Forget the recording, or stop waiting: a dictated text comes plain, a selected one stays as it is."""
        if self.recording:
            self.cancel_recording()
        elif self.selection.formatting:
            self.selection.cancel()
        elif self._jobs:
            self.cancel_recognising()
        else:
            self.cancel_formatting()

    def cancel_recognising(self) -> None:
        """Do not wait for the text. What was said is kept, and a text that comes later goes nowhere."""
        jobs, self._jobs = self._jobs, {}
        log.info("Recognition cancelled")
        kept = False
        for number, job in jobs.items():
            self.engine.forget(number)
            if job.done:
                self._answer(job, "", tr("Распознавание отменено"))
            elif not job.commands_only:
                self._keep_unheard(job)
                kept = True
        self._drop_preview()
        if kept:
            self.notice.emit(tr("Распознавание отменено.") + " " + self._where_unheard(), "info")
        self._restart_unload_timer()
        self.formatting_changed()

    # Recordings without a text -----------------------------------------------------------------

    def _keep_unheard(self, job: _Job) -> None:
        found = Unheard(job.settings, samples=job.samples)
        if self.settings["save_history"]:
            try:
                found.row, thread = self.history.add_unheard(job.samples)
            except (sqlite3.Error, OSError):  # Then it stays in the memory.
                log.exception("The recording was not kept in the history")
            else:
                found.samples = b""
                if job.audio:
                    self._late_audio[str(job.audio)] = found.row
                self._writing = [t for t in self._writing if t.is_alive()] + [thread]
                threading.Thread(target=self._tell_written, args=(thread,), daemon=True).start()
        self.unheard = [*self.unheard, found][-MOST_UNHEARD:]
        self.unheard_changed.emit()
        self.history_changed.emit()

    def _tell_written(self, thread: threading.Thread) -> None:
        thread.join()
        try:
            self._written.emit()
        except RuntimeError:  # The program is closing.
            pass

    def _where_unheard(self) -> str:
        if self.settings["save_history"]:
            return tr("Запись сохранена в истории, там её можно распознать заново.")
        return tr("Запись можно распознать заново на главной странице, пока программа открыта.")

    def hear_again(self) -> None:
        """Recognise the newest recording that has no text once more. Its text is only shown."""
        if not self.unheard or self.recording:
            return
        if not self.engine.model_ready:
            self.model_needed.emit()
            return
        found = self.unheard[-1]
        if found.row:
            row = self.history.get(found.row)
            if row is None or self.history.audio_path(row) is None:
                self.drop_unheard()
                self.notice.emit(tr("Аудио этой записи не сохранено"), "warning")
                return
            self.recognise_again(found.row, "auto")
        else:
            self._prepare_engine()
            job = _Job(settings=found.settings, samples=found.samples, quiet=True)
            self._recognise(job)
            self.drop_unheard()
            self.formatting_changed()

    def drop_unheard(self) -> None:
        """Do not offer the newest one any more. In the history it stays."""
        if self.unheard:
            self.unheard.pop()
            self.unheard_changed.emit()

    def _heard_again(self, row_id: int) -> None:
        if any(found.row == row_id for found in self.unheard):
            self.unheard = [found for found in self.unheard if found.row != row_id]
            self.unheard_changed.emit()

    def _on_saved(self, path: str) -> None:
        if row := self._late_audio.pop(path, 0):
            for thread in self._writing:
                thread.join(1.0)
            self.history.set_audio(row, Path(path))
            self.history_changed.emit()

    def _answer(self, job: _Job, text: str, note: str) -> None:
        """Give a text to the window that asked for it. A window that is gone must not stop anything else."""
        try:
            job.done(text, note)
        except Exception:
            log.exception("Nobody takes the text any more")
            if text:
                self._lost_place(text, [], job.settings)

    def _automatic(self) -> Task | None:
        """Return what a service has to do with every dictation, when the person wants that."""
        s = self.settings
        if not s["ai_auto"]:
            return None
        name = s["ai_auto_action"]
        if name in tasks.AUTO:
            return Task(name)
        own = next((row for row in s["ai_actions"] if tasks.OWN + row["id"] == name), None)
        return Task(name, own["prompt"]) if own else None

    def profile(self, window: int) -> dict | None:
        """Return the profile of the program that owns a window."""
        if not (self.settings["profiles_enabled"] and self.settings["profiles"] and window):
            return None
        name = desktop.program(window)
        return next((p for p in self.settings["profiles"] if name and p["exe"].strip().lower() == name), None)

    def settings_for(self, window: int, second: bool = False) -> dict:
        """Return the settings of one recording. The second hotkey is stronger than the profile of the program."""
        result, wishes = dict(self.settings), []
        if profile := self.profile(window):
            wishes.append((profile["language"], profile["output"], profile["alphabet"]))
            if profile.get("smart"):
                result["smart_always"] = profile["smart"] == "always"
                if result["smart_always"]:  # The wish for one program is stronger than the one for all dictations.
                    result["ai_auto"] = False
        if second:
            wishes.append((self.settings["hotkey2_language"], self.settings["hotkey2_output"], ""))
        for language, output, alphabet in wishes:
            if language == "auto":
                result.update(auto_language=True, languages=self.settings["languages"])
            elif language:
                result.update(auto_language=False, language=language, languages=[language])
            if output:
                result["output"] = output
            if alphabet:
                result["uz_alphabet"] = alphabet
        return result

    def start_recording(self, done=None, second: bool = False, handoff=None, smart: bool = False, task=None) -> bool:
        """Turn the microphone on. The model loads at the same time if it is not in memory.

        A test recording (with `done`) also works without a model: then it checks only the microphone.
        `handoff` is a recording that the background program has started already. `smart` is the wish to format this one,
        `task` what a service has to do with it. A text gets only one of both: first what the pressed hotkey says, then
        the profile of the program, then the automatic action, and at last the formatting of all dictations.
        """
        if self.recording:
            return False
        if done is None and handoff is None and self.assist.hears:  # The window of a task is in front.
            done = self.assist.hears()
        ready = self.engine.model_ready
        if not ready and not done:
            self.model_needed.emit()
            return False
        self.player.pause()
        self.wake.set_mode("pause")
        window = handoff.window if handoff else self.assist.leave() or desktop.foreground()
        window = 0 if desktop.is_ours(window) else window
        chosen = dict(self.settings) if done else self.settings_for(window, second)
        if done or smart:
            task = None
        elif task is None and chosen["ai_auto"]:
            task = self._automatic()
        smart = (smart or chosen["smart_always"]) and not done and task is None
        if smart and not service.ready():
            smart = False
            self.notice.emit(tr("Модель форматирования не загружена, будет вставлен обычный текст"), "warning")
            self.smart_model_needed.emit()
        self._target = _Job(window=window, done=done, settings=chosen, smart=smart, task=task)
        try:
            if handoff:
                self.recorder.adopt(handoff)
            else:
                self.recorder.start(self.settings["microphone"])
        except audio.MicrophoneError as error:
            self.wake.set_mode("listen")
            self.notice.emit(str(error), "error")
            return False
        self._held = self._woken = False
        for pending in self._pending.values():
            pending.late = True  # An answer that comes now would disturb the new text.
        self._unload_timer.stop()
        if ready:
            self._prepare_engine()
        if smart and self.engine.state == READY and not service.memory_is_short():
            self._warm_formatter()
        if self.settings["escape_cancels"]:
            self.hotkey.watch_escape()
        if self.settings["sound"] and not handoff:
            audio.signal("start")
        if self.settings["duck_audio"]:
            self._duck_timer.start(DUCK_MS if self.settings["sound"] else 0)
        self._record_timer.start()
        self._drop_preview()
        if self.settings["preview"] and self.settings["indicator"] and not done:
            self._preview = Preview(lambda raw: plain(raw, chosen))
            self._preview_timer.start(PREVIEW_MS)
        log.info("Recording started, engine: %s", self.engine.state)
        self.status_changed.emit()
        return True

    def take_over(self, handoff) -> None:
        """Go on with what the background program has begun when a hotkey was pressed."""
        second, smart = handoff.slot == "hotkey2", handoff.slot == "smart_hotkey"
        self.hotkey.pressed_before(self.key(handoff.slot))
        log.info("Taken over from the background program: %s", handoff.state)
        if handoff.state == "recording" and not self.recording and self.engine.model_ready:
            spoken = handoff.slot.removeprefix(ACTION) in RECORDING
            task = self.translation() if spoken else None
            self.start_recording(second=second, handoff=handoff, smart=smart, task=task)
            self._held = handoff.held
            if handoff.end == "cancel":
                self.cancel_recording()
            elif handoff.end == "end":
                self.stop_recording()
            return
        handoff.stop()
        handoff.close()
        if handoff.state == "paste":
            self.paste_last()
        elif handoff.state == "selected":
            if handoff.slot in SELECTED:
                self.selection.start(SELECTED[handoff.slot], handoff.window)
        elif handoff.state == "menu":
            self.assist.open()
        elif handoff.state == "action":
            self.assist.press(handoff.slot.removeprefix(ACTION))
        elif handoff.slot.startswith(ACTION):
            if not self.recording and handoff.end != "cancel":
                self.speak()
                self._held = self.recording and handoff.held
        elif not self.recording and handoff.end != "cancel":
            # Without a model this shows what is missing. Else the microphone did not open there: here it says why.
            self._held = self.start_recording(second=second, smart=smart) and handoff.held

    def stop_recording(self) -> None:
        """Turn the microphone off and recognise what was said."""
        if not self.recording:
            return
        held = self._held
        samples = self._end_recording()
        job = self._target
        if len(samples) < MIN_SECONDS * audio.RATE:
            if job.done:
                self._answer(job, "", tr("Запись слишком короткая. Повторите и говорите чуть дольше."))
            elif held:
                self.notice.emit(tr("Удерживайте клавишу, пока говорите"), "info")
            self._restart_unload_timer()
        elif not self.engine.model_ready:  # Only a test starts without a model.
            if audio.heard(samples):
                note = tr("Микрофон работает, звук слышен. Текст появится здесь после загрузки модели.")
            else:
                note = tr("Звук не обнаружен. Проверьте, что выбран нужный микрофон и он не выключен.")
            if job.done:
                self._answer(job, "", note)
        else:
            if self.settings["save_history"] and not job.done:
                job.audio = self.history.new_audio_path()
            job.samples = samples.obj
            self._recognise(job)
        if not self._jobs:
            self._drop_preview()
        self._watch_escape()
        self.status_changed.emit()

    def _recognise(self, job: _Job) -> None:
        try:
            number = self.engine.dictate(
                job.samples,
                self.language_code(job.settings),
                job.settings["output"] == "e2e",
                str(job.audio or "") or None,
            )
        except OSError as error:  # Windows did not start the process.
            log.exception("The engine does not start")
            self._not_heard(job, str(error))
            return
        self._jobs[number] = job

    def _duck(self) -> None:
        if self.recording:
            self.ducker.lower(self.settings["duck_level"])

    def _end_recording(self):
        self._held = self._woken = False
        self.wake.set_mode("listen")
        self._duck_timer.stop()
        self._record_timer.stop()
        self._preview_timer.stop()
        self._preview_job = 0  # An answer that is still on its way is too late.
        self.hotkey.release_escape()
        samples = self.recorder.stop()
        self._watch_escape()  # Until now the background program may have held Esc.
        self.ducker.restore()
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
            self._answer(self._target, "", tr("Запись отменена"))
        self.notice.emit(tr("Запись отменена, текст не вставлен"), "info")
        self._restart_unload_timer()
        self.status_changed.emit()

    def _while_recording(self) -> None:
        if self.recorder.ended:  # By the background program, a moment before it gave the hotkeys away.
            self.cancel_recording() if self.recorder.ended == "cancel" else self.stop_recording()
        elif self._held and not self.hotkey.is_down():
            self.stop_recording()
        elif self.recorder.lost:
            self.notice.emit(tr("Микрофон отключён. Запись остановлена."), "error")
            self.stop_recording()
        elif self._woken and self.recorder.seconds > MAX_WOKEN_SECONDS:
            self.stop_recording()
        elif self.recorder.seconds > MAX_SECONDS:
            self.notice.emit(tr("Запись длилась час и остановлена автоматически"), "warning")
            self.stop_recording()
        else:
            self.recording_tick.emit()

    # Wake phrase -------------------------------------------------------------------------------

    def update_wake(self) -> None:
        """Start, restart or stop the listening as the settings and the files say."""
        if not self.settings["wake_enabled"]:
            self.wake.stop()
            return
        if not packs.installed(packs.WAKE):
            self.wake.stop()
            self.notice.emit(
                tr("Модель слова пробуждения не загружена. Загрузите её в «Настройки → Слово пробуждения»."), "warning"
            )
            return
        try:
            self.wake.start(self.settings["wake_word"], self.settings["microphone"])
        except (ValueError, OSError) as error:
            self.wake.stop()
            self.notice.emit(tr("Слово пробуждения не работает: {reason}", reason=str(error)), "error")

    def _on_wake(self) -> None:
        if self.recording or not self.settings["wake_enabled"] or not self.settings["wizard_done"]:
            return
        wanted = self.settings["wake_actions"]
        log.info("Wake phrase heard")
        # The recording comes first: it remembers the window that is in front now.
        if ("dictation" in wanted or "commands" in wanted) and self.start_recording():
            self._woken = True
            self._target.commands_only = "dictation" not in wanted
            self.wake.set_mode("follow")
        if "window" in wanted:
            self.window_wanted.emit()

    def _on_wake_silence(self) -> None:
        if self._woken:
            self.stop_recording()

    def _on_wake_nothing(self) -> None:
        if self._woken:
            self.cancel_recording()

    def _on_wake_problem(self, kind: str) -> None:
        if self._woken:
            self.cancel_recording()  # Nobody can tell when the speech ends now.
        if kind == "microphone":
            self.notice.emit(tr("Микрофон недоступен. Проверьте подключение и доступ в Windows."), "error")
        else:
            self.notice.emit(
                tr("Слово пробуждения перестало работать. Выключите и включите его в настройках."), "error"
            )

    def _do_command(self, job: _Job, raw: str) -> None:
        """Carry out a phrase heard after the wake phrase, only if it is exactly a voice command."""
        settings = job.settings
        action = None
        if settings["commands_enabled"]:
            text = apply_dictionary(raw.strip(), settings["dictionary"]) if settings["dictionary_enabled"] else raw
            action = whole_command(text, settings["commands"], settings["command_languages"])
        if action == "undo":
            self.undo()
        elif action == "copy":
            self.copy_last()
        elif action == "format":
            self.selection.start(FORMAT, job.window)
        elif action in INSERT:
            self._type(INSERT[action][0].strip(" "), job.window)
        else:
            self.notice.emit(tr("Это не голосовая команда, ничего не сделано"), "info")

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
            chosen = self._target.settings
            self._preview_job = self.engine.preview(samples, self.language_code(chosen), chosen["output"] == "e2e")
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

    def language_code(self, settings: dict | None = None) -> str:
        """What the model is told about the language: one code or all enabled ones."""
        settings = settings or self.settings
        chosen = settings["languages"] if settings["auto_language"] else [settings["language"]]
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
        try:
            self._take(number, job, raw)
        except Exception:  # Whatever happens, the text is not lost and the next dictation works.
            log.exception("The text was not delivered")
            self._pending.pop(number, None)
            self._lost_place(plain(raw, job.settings), [], job.settings)
        self.formatting_changed()

    def _lost_place(self, text: str, blocks: list, settings: dict) -> None:
        """There is nobody to give a text to: it is the last one now, and the person can copy it."""
        self.last.at, self.last.lang, self.last.row = datetime.now(), guess_language(text, settings["languages"]), 0
        self._show_last(text, blocks, "")
        self.result_ready.emit(text)
        self.notice.emit(tr("Текст не вставлен. Он на главной странице, его можно скопировать."), "warning")

    def _take(self, number: int, job: _Job, raw: str) -> None:
        if job.done:
            self._answer(job, plain(raw, job.settings), "")
            return
        if job.commands_only:
            self._do_command(job, raw)
            return
        result = finish(raw, job.settings, desktop.clipboard_text)
        if job.quiet:
            if result.text:
                self._deliver(job, result)
            else:
                self.notice.emit(tr("Речь не распознана"), "info")
            return
        if result.action == "undo":
            self.undo()
        elif result.action == "copy":
            self.copy_last()
        elif result.action == "format":
            self.selection.start(FORMAT, job.window)
        elif result.text and job.smart and not result.saved:
            self._format(number, job, result)
        elif result.text and job.task and not result.saved:
            self._send(number, job, result)
        elif result.text:
            self._deliver_in_turn(number, job, result)
        elif result.saved:
            self.notice.emit(tr("Фрагмент пуст: в буфере обмена нет текста"), "info")
        else:
            self.notice.emit(tr("Речь не распознана"), "info")

    # AI services -------------------------------------------------------------------------------

    @property
    def asking(self) -> bool:
        """Whether a dictated text waits for the answer of a service."""
        return any(p.work and not p.ready for p in self._pending.values())

    def _send(self, number: int, job: _Job, result) -> None:
        """Send a dictated text to the service that the person has chosen for this."""
        name = job.task.action
        connection = connections.for_action(self.settings, name)
        try:
            if connection is None:
                raise ai.AiError(tr("не выбрано подключение. Выберите его в «Настройки → ИИ»"))
            work = self.works.start(job.task, result.text, connection, urgent=True)
        except ai.AiError as error:
            self._deliver_in_turn(number, job, result)
            self._tell_ai_problem(job.task, str(error))
            return
        pending = self._pending[number] = _Pending(job, result, work=work, window=desktop.foreground())
        pending.row = self._remember(job, result)
        self._watch_escape()

    def _on_work(self, work: works.Work) -> None:
        pending = next((p for p in self._pending.values() if p.work is work), None)
        if pending is None or pending.ready or work.open or self._closed:  # The history has what was said.
            return
        pending.ready = True
        problem = work.problem
        if work.state == works.DONE and not work.result.strip():
            problem = tr("сервис ничего не ответил")
        if work.state == works.DONE and not problem:
            pending.blocks = markup.paragraphs(work.result)
        aside = self._moved(pending)
        self._flush()
        if problem:
            self._tell_ai_problem(work.task, problem, aside)

    def _tell_ai_problem(self, task: Task, problem: str, aside: bool = False) -> None:
        if aside:
            text = tr("ИИ не ответил: {problem}. Ваш текст показан в отдельном окне.", problem=problem.rstrip("."))
        elif task.translates:
            text = tr("ИИ не перевёл текст: {problem}. Вставлен текст без перевода.", problem=problem.rstrip("."))
        else:
            text = tr("ИИ не исправил текст: {problem}. Вставлен обычный текст.", problem=problem.rstrip("."))
        self.notice.emit(text, "warning")

    # Offline formatting ------------------------------------------------------------------------

    @property
    def formatting(self) -> bool:
        """Whether a text is being formatted."""
        return any(not p.ready and not p.work for p in self._pending.values())

    def _reserved_vram(self) -> int:
        """Video memory for speech recognition when it is not loaded yet but will want the card."""
        wanted = self.settings["device"] != "cpu" and packs.installed(packs.GPU)
        return REQUIRED_VRAM if wanted and self.engine.device != "gpu" else 0

    def _smart_device(self) -> str:
        game = self.settings["free_gpu_fullscreen"] and desktop.fullscreen()
        return "cpu" if game else self.settings["smart_device"]

    def _warm_formatter(self) -> None:
        chosen = self._target.settings
        # Which language will be spoken is not known: the model reads the instruction of the most likely one.
        lang = self.last.lang if chosen["auto_language"] and self.last.lang else chosen["language"]
        self.formatter.warm(lang, prompts.KEEP, self._smart_device(), self._reserved_vram())

    def _format(self, number: int, job: _Job, result) -> None:
        if len(result.source.split()) < MIN_WORDS:  # One or two sentences have nothing to put in order.
            self._deliver_in_turn(number, job, result)
            return
        pending = self._pending[number] = _Pending(job, result)
        pending.row = self._remember(job, result)
        self._watch_escape()
        self._ask_formatter(number, result.source, result.lang)

    def _ask_formatter(self, number: int, text: str, lang: str, **options) -> None:
        if not self.formatter.loaded and service.memory_is_short() and not self.engine.busy:
            log.info("Speech recognition leaves the memory for the formatting")
            self.engine.unload()
        log.info("Formatting started: %d words", len(text.split()))
        self.formatter.ask(number, text, lang, prompts.KEEP, self._smart_device(), self._reserved_vram(), **options)

    def format_text(self, text: str, title: bool = False) -> int:
        """Format a text that somebody has written. Returns the number of the answer."""
        number = self.formatter.new_number()
        self._ask_formatter(number, text, guess_language(text, self.settings["languages"]), written=True, title=title)
        return number

    def format_later(self, text: str, titles: int = NONE) -> Job | None:
        """Format a text in the background. Without the model, or when there is nothing to do, it says so."""
        problem = service.refusal(text)
        if not problem and not service.ready():
            self.smart_model_needed.emit()
            problem = tr("Модель форматирования не загружена")
        if problem:
            self.notice.emit(problem, "warning")
            return None
        return self.batch.start(text, titles)

    def _on_formatted(self, number: int, outcome, why: str) -> None:
        pending = self._pending.get(number)
        self._restart_unload_timer()
        self._tell_gpu_problem()
        if pending is None or pending.ready or pending.work:  # Cancelled, or a trial of the settings page.
            return
        pending.ready = True
        if outcome:
            blocks, alphabet = outcome.blocks, pending.job.settings["uz_alphabet"]
            if pending.result.lang == "uz" and alphabet != "old":
                blocks = markup.convert(blocks, lambda line: uzbek(line, alphabet))
            pending.blocks = blocks
        self._flush()
        if why and why != "cancelled":
            self.notice.emit(tr("Вставлен обычный текст: {reason}", reason=service.explain(why)), "warning")

    def _tell_gpu_problem(self) -> None:
        if self.formatter.gpu_problem and not self._gpu_told:
            self._gpu_told = True
            reason = service.explain(self.formatter.gpu_problem)
            self.notice.emit(
                tr(
                    "Видеокарта не справилась с форматированием ({reason}). До перезапуска работает процессор.",
                    reason=reason,
                ),
                "warning",
            )

    def try_formatting(self, text: str) -> int:
        """Format a text for the settings page as if it was dictated. Returns the number of the answer."""
        number = self.formatter.new_number()
        self._ask_formatter(number, text, guess_language(text, self.settings["languages"]))
        return number

    def stop_formatting(self) -> None:
        """End the process with the model: its files are going to be deleted."""
        self.cancel_formatting()
        self.selection.cancel()
        self.batch.stop_all()
        self.formatter.unload(wait=True)

    def cancel_formatting(self) -> None:
        """Insert the plain texts at once."""
        formatting, asking = self.formatting, self.asking
        if not formatting and not asking:
            return
        self.formatter.cancel(set(self._pending))
        for pending in self._pending.values():
            pending.ready = True  # Before the request is stopped: its end must not insert anything.
            if pending.work:
                self.works.cancel(pending.work)
        log.info("Formatting cancelled")
        self._flush()
        if asking:
            self.notice.emit(tr("Запрос к ИИ отменён, вставлен обычный текст"), "info")
        else:
            self.notice.emit(tr("Форматирование отменено, вставлен обычный текст"), "info")

    def _deliver_in_turn(self, number: int, job: _Job, result) -> None:
        """Type a text, but not before the earlier ones that are being formatted. A service may take minutes."""
        if any(p.work is None for p in self._pending.values()):
            self._pending[number] = _Pending(job, result, ready=True)
        else:
            self._deliver(job, result)

    def _flush(self) -> None:
        """Type the texts whose turn has come."""
        for number, pending in list(self._pending.items()):
            if not pending.ready:
                if pending.work is None:
                    break
                continue
            if self._pending.pop(number, None) is None:
                continue
            if pending.work and self._moved(pending):
                self._show_aside(pending)
            else:
                self._deliver(pending.job, pending.result, pending.blocks, pending.row, pending.work is not None)
        self.formatting_changed()

    def _moved(self, pending: _Pending) -> bool:
        """Whether the person does something else by now: then the answer of a service must not come between it."""
        busy = self.recording or self.selection.busy or self.assist.shown
        return pending.late or busy or desktop.foreground() != pending.window

    def _show_aside(self, pending: _Pending) -> None:
        """Show an answer that comes too late for its place in a window. It takes neither the cursor nor the focus."""
        text = markup.to_plain(pending.blocks) if pending.blocks else pending.result.text
        if pending.row and pending.blocks:
            try:
                self.history.set_formatted(pending.row, pending.blocks, pending.result.text)
            except (sqlite3.Error, OSError):
                log.exception("The answer was not written")
        if not pending.late:
            self.last.at, self.last.lang, self.last.row = datetime.now(), pending.result.lang, pending.row
            self._show_last(text, pending.blocks, pending.result.text if pending.blocks else "")
            self.last.changed = bool(pending.blocks)
            self.result_ready.emit(text)
        title = tasks.title(pending.work.task, actions.own_names(self.settings))
        note = tr("Вы уже заняты другим, поэтому текст не вставлен. Скопируйте его, если он нужен.")
        self.text_shown.emit(title, note, text, pending.blocks, False)
        self.history_changed.emit()

    def formatting_changed(self) -> None:
        """Take or release Esc and show the state."""
        self._watch_escape()
        if not self._waits and not self.recording:
            self.hotkey.release_escape()
        self.status_changed.emit()

    def changed_text(self, window: int) -> None:
        """Remember that a selected text was replaced: Ctrl+Z takes it back."""
        self._typed(_Typed(window, "", True))

    def _typed(self, typed: _Typed) -> None:
        self.last.typed.append(typed)
        del self.last.typed[:-20]
        self.status_changed.emit()

    def _watch_escape(self) -> None:
        """While somebody waits for a text Esc stops that."""
        if self._waits and not self.recording and self.settings["escape_cancels"]:
            self.hotkey.watch_escape()

    @property
    def _waits(self) -> bool:
        return bool(self._jobs) or self.formatting or self.asking or self.selection.formatting

    def _on_formatter_state(self) -> None:
        self._update_watch()
        self._restart_unload_timer()
        self.status_changed.emit()

    def _remember(self, job: _Job, result) -> int:
        """Save a text in the history. Returns its row, or 0."""
        row = 0
        try:
            if self.settings["save_history"]:
                row = self.history.add(result.text, result.lang, result.words, job.audio)
            else:
                self.history.count(result.words)
            if self._cleaned != date.today():
                self._clean_history()
        except (sqlite3.Error, OSError):  # A full disk. The text itself matters most.
            log.exception("The history was not written")
            self.notice.emit(tr("История не сохранена. Проверьте свободное место на диске."), "warning")
        return row

    def _deliver(self, job: _Job, result, blocks: list | None = None, row: int | None = None, changed=False) -> None:
        """Type a finished text and remember it. A `row` means that the plain text is in the history already."""
        blocks = blocks or []
        text = markup.to_plain(blocks) if blocks else result.text
        self.last.text, self.last.at, self.last.lang = text, datetime.now(), result.lang
        self.last.blocks, self.last.plain = blocks, result.text if blocks else ""
        self.last.changed = changed and bool(blocks)
        if not job.quiet:
            self._type(text, job.window, *([blocks] if blocks else []))
        if row is None:
            row = self._remember(job, result)
        elif row and blocks:
            try:
                self.history.set_formatted(row, blocks, result.text)
            except (sqlite3.Error, OSError):
                log.exception("The formatted text was not written")
        self.last.row = row
        self.result_ready.emit(text)
        self.history_changed.emit()

    def _clean_history(self) -> None:
        """Delete what is too old. The limits are whole days, so once a day is enough."""
        self._cleaned = date.today()
        self.history.clean_up(self.settings["audio_days"], self.settings["text_days"])

    def _type(self, text: str, window: int, blocks: list | None = None) -> bool:
        """Put the text where the cursor is now. Inside our own window the page shows it instead."""
        now = desktop.foreground()
        if desktop.is_ours(now) and window and desktop.activate(window):
            now = window
        if not now or desktop.is_ours(now):
            return False
        typed = self.last.typed
        if text[0] in ".,!?:;\n" and typed and typed[-1].window == now and typed[-1].text.endswith(" "):
            desktop.erase(1)
            typed[-1].text = typed[-1].text[:-1]
        profile = self.profile(now)
        with_shift = profile is not None and profile["paste"] == "ctrl_shift_v"
        formatted = markup.structured(blocks or [])
        if formatted and (with_shift or desktop.is_terminal(now)):  # A terminal would run every line as a command.
            plain = "" if self.last.changed else self.last.plain
            text, formatted = plain or " ".join(text.split()), False
        html = markup.to_html(blocks) if formatted else ""
        if self.settings["add_space"] and not text.endswith("\n"):
            text += "\n" if html else " "  # The next phrase continues after a space or in a new paragraph.
        if desktop.insert(text, with_shift, self.settings["restore_clipboard"], **({"html": html} if html else {})):
            self._typed(_Typed(now, text, bool(html)))
        else:
            self.notice.emit(tr("Windows не разрешила вставку. Текст можно скопировать в окне программы."), "error")
        return True

    def type_text(self, text: str, blocks: list | None = None) -> bool:
        """Put a text that was not dictated where the cursor is. Returns False when there is no place for it."""
        return bool(text) and self._type(text, 0, *([blocks] if blocks else []))

    def paste_last(self) -> None:
        """Put the last text where the cursor is once more. After a new start it comes from the history."""
        if self.recording:
            return
        text, blocks = self.last.text, self.last.blocks
        if not text and (rows := self.history.search(limit=1, filled=True)):
            text, blocks = rows[0]["text"], blocks_of(rows[0])
        if not text:
            self.notice.emit(tr("Пока нет текста, который можно вставить ещё раз"), "info")
        elif self._type(text, 0, *([blocks] if blocks else [])):
            self.status_changed.emit()
        else:
            self.notice.emit(tr("Поставьте курсор в другую программу и нажмите клавишу ещё раз"), "info")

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
            self.notice.emit(tr("Окно, куда был вставлен текст, закрыто"), "info")
        elif typed.formatted:
            desktop.take_back()
        else:
            desktop.erase(len(typed.text))
        self.status_changed.emit()

    def copy_last(self) -> None:
        """Copy the last result."""
        if self.last.text:
            self.copy(self.last.text, self.last.blocks)

    @staticmethod
    def copy(text: str, blocks: list) -> None:
        """Put a text into the clipboard, also with its formatting."""
        QGuiApplication.clipboard().setMimeData(desktop.rich(text, markup.to_html(blocks) if blocks else ""))

    def _on_failed(self, number: int, message: str) -> None:
        job, again = self._jobs.pop(number, None), self._again.pop(number, None)
        self._restart_unload_timer()
        if number == self._preview_job or not self.recording:
            self._drop_preview()  # A preview that fails is not worth a message.
        if self._closed:
            return
        if job:
            self._not_heard(job, message)
        elif again:
            self._tell_not_heard(message)
        if again:
            self.history_changed.emit()
        self.formatting_changed()

    def _not_heard(self, job: _Job, message: str) -> None:
        """The engine gave no text: what was said must not be lost."""
        if job.done:
            self._answer(job, "", tr("Не удалось распознать речь: {message}", message=message))
        elif not job.commands_only:
            self._keep_unheard(job)
            self._tell_not_heard(message, " " + self._where_unheard())
            return
        self._tell_not_heard(message)

    def _tell_not_heard(self, message: str, more: str = "") -> None:
        text = tr("Не удалось распознать речь: {message}.{advice}", message=message, advice=self._advice())
        self.notice.emit(text + more, "error")

    def _advice(self) -> str:
        """The way out when the only model is the one for the video card and it does not start."""
        return (
            tr(" Модель для процессора можно загрузить в «Настройки → Модели и память».")
            if self.engine.gpu_only
            else ""
        )

    # History -----------------------------------------------------------------------------------

    @property
    def redoing(self) -> set[int]:
        """Rows of the history that are being recognised again."""
        return {row for row, _ in self._again.values()}

    def recognise_again(self, row_id: int, language: str) -> None:
        """Recognise a saved recording once more; `language` is a code or `auto`."""
        row = self.history.get(row_id)
        path = self.history.audio_path(row) if row else None
        if path is None or row_id in self.redoing or row_id in self.row_jobs:
            return
        if not self.engine.model_ready:
            self.model_needed.emit()
            return
        self._prepare_engine()
        code = self.language_code() if language == "auto" else language
        number = self.engine.transcribe(str(path), code, self.settings["output"] == "e2e")
        self._again[number] = (row_id, language)
        self.history_changed.emit()

    def format_row(self, row_id: int) -> None:
        """Format a text of the history, or stop that."""
        if job := self.row_jobs.get(row_id):
            self.batch.stop(job)
        elif (row := self.history.get(row_id)) and (job := self.format_later(row["text"], FIRST)):
            self.row_jobs[row_id] = job
            self.history_changed.emit()

    def _on_batch(self, job: Job) -> None:
        row_id = next((r for r, known in self.row_jobs.items() if known is job), None)
        if row_id is None or job.open:
            return
        del self.row_jobs[row_id]
        row = self.history.get(row_id)
        if job.state == FAILED:
            self.notice.emit(tr("Текст не изменён: {reason}", reason=service.explain(job.why)), "warning")
        elif job.state == DONE and row and row["text"] == job.text and not row["blocks"]:  # Nobody has changed it.
            self.history.set_formatted(row_id, job.blocks, job.text)
            if row_id == self.last.row:
                self._show_last(markup.to_plain(job.blocks), job.blocks, job.text)
            self.notice.emit(tr("Текст отформатирован, обычный вариант тоже сохранён"), "info")
        self.history_changed.emit()

    def _show_last(self, text: str, blocks: list, plain: str) -> None:
        self.last.changed = self.last.changed and bool(blocks)
        self.last.text, self.last.blocks, self.last.plain = text, blocks, plain

    def _on_file_done(self, number: int, words: list, _seconds: float) -> None:
        if number not in self._again:
            return
        row_id, language = self._again.pop(number)
        self._restart_unload_timer()
        settings = self.settings if language == "auto" else {**self.settings, "languages": [language]}
        result = finish(" ".join(word[0] for word in words), settings)
        if result.text:
            self._heard_again(row_id)
            if (old := self.history.get(row_id)) and not old["text"]:
                self.history.count(result.words)
                self.last.at, self.last.lang, self.last.row = datetime.now(), result.lang, row_id
            self.history.change(row_id, result.text, result.lang)
            if row_id == self.last.row:
                self._show_last(result.text, [], "")
            self.notice.emit(tr("Запись распознана заново"), "info")
        elif (old := self.history.get(row_id)) and not old["text"]:
            self.notice.emit(tr("Речь не распознана"), "info")
        else:
            self.notice.emit(tr("Речь не распознана, прежний текст сохранён"), "info")
        self.history_changed.emit()

    def clear_history(self) -> None:
        """Delete all texts and recordings."""
        self.player.stop()  # It holds the file open.
        left = self.history.clear()
        for job in list(self.row_jobs.values()):
            self.batch.stop(job)
        self.last.at, self.last.row = None, 0
        self._show_last("", [], "")
        self.unheard = []
        self.unheard_changed.emit()
        self.lessons = []
        self.lesson_changed.emit()
        self.history_changed.emit()
        self.status_changed.emit()
        if left:
            self.notice.emit(tr("Не удалось удалить файлов: {left}. Они заняты другой программой.", left=left), "error")
        else:
            self.notice.emit(tr("История очищена"), "info")

    def correct_row(self, row_id: int, text: str) -> None:
        """Save the last result, or its row of the history, after a person has corrected it."""
        row = self.history.get(row_id) if row_id else None
        own = row_id == self.last.row
        if row is None and not own:
            return
        old = row["text"] if row else self.last.text
        text = text.strip()
        if not text or text == old:
            return
        blocks = markup.corrected(blocks_of(row) if row else self.last.blocks, text)
        plain = (row["plain"] if row else self.last.plain) or "" if blocks else ""
        text = markup.to_plain(blocks) if blocks else text
        try:
            if blocks:
                self.history.set_formatted(row_id, blocks, plain)
            else:
                self.history.change(row_id, text)
        except (sqlite3.Error, OSError):
            log.exception("The correction was not written")
            self.notice.emit(tr("История не сохранена. Проверьте свободное место на диске."), "warning")
        if own:
            self._show_last(text, blocks, plain)
        self.learn(old, text, row["lang"] if row else self.last.lang, row_id)
        self.history_changed.emit()

    def learn(self, old: str, new: str, lang: str, row: int = 0, place: str = "home") -> None:
        """Offer the words that were corrected for the dictionary. Nothing is added without a consent."""
        self.lessons = lessons(old, new, lang, self.settings, row, place) or self.lessons
        self.lesson_changed.emit()

    def answer_lesson(self, agreed: bool) -> None:
        """Take the word that is offered into the dictionary, or never offer it again."""
        if not self.lessons:
            return
        lesson, *self.lessons = self.lessons
        if not agreed:
            rejected = [*self.settings["dictionary_rejected"], lesson.pair]
            self.change(dictionary_rejected=rejected[-MAX_REJECTED:])
        elif len(self.settings["dictionary"]) >= MAX_WORDS:
            self.notice.emit(tr("В словаре может быть до {count} слов", count=MAX_WORDS), "warning")
        else:
            self._learn(lesson.heard, lesson.write)
            self.notice.emit(tr("Слово добавлено в словарь"), "info")
        self.lesson_changed.emit()

    def _learn(self, heard: str, write: str) -> None:
        rows = [r for r in self.settings["dictionary"] if r["heard"].lower() != heard.lower()]
        self.change(dictionary=[*rows, {"heard": heard, "write": write}])

    def add_word(self, seen: str, write: str) -> None:
        """Remember the right spelling of a word that is in no text of ours."""
        if len(self.settings["dictionary"]) >= MAX_WORDS:
            self.notice.emit(tr("В словаре может быть до {count} слов", count=MAX_WORDS), "warning")
            return
        heard, _ = spelling(seen, write, guess_language(seen, self.settings["languages"]), self.settings["uz_alphabet"])
        self._learn(heard, write)
        self.notice.emit(tr("Слово добавлено в словарь"), "info")

    def teach_word(self, row_id: int, seen: str, write: str) -> None:
        """Remember the right spelling of a word and correct the text where it was noticed."""
        row = self.history.get(row_id)
        lang = row["lang"] if row else self.last.lang  # The row may have been deleted while the home page shows it.
        heard, shown = spelling(seen, write, lang, self.settings["uz_alphabet"])
        self._learn(heard, write)
        blocks = blocks_of(row) if row else self.last.blocks
        text, dictated = row["text"] if row else self.last.text, row["plain"] if row else self.last.plain
        if blocks:
            blocks = markup.convert(blocks, lambda line: apply_dictionary(line, [{"heard": seen, "write": shown}]))
            text, dictated = markup.to_plain(blocks), apply_dictionary(dictated, [{"heard": seen, "write": shown}])
            self.history.set_formatted(row_id, blocks, dictated)
        else:
            text = apply_dictionary(text, [{"heard": seen, "write": shown}])
            self.history.change(row_id, text)
        if row_id == self.last.row:
            self._show_last(text, blocks, dictated or "")
        self.history_changed.emit()
        self.notice.emit(tr("Слово добавлено в словарь"), "info")

    # Model in memory ---------------------------------------------------------------------------

    def _prepare_engine(self) -> None:
        avoided = self.engine.avoid_gpu
        self.engine.avoid_gpu = self.settings["free_gpu_fullscreen"] and desktop.fullscreen()
        if avoided and not self.engine.avoid_gpu and not self.engine.busy and self.engine.device == "cpu":
            self.engine.unload()  # The game is over: the next load may use the GPU again.
        if (
            self.formatter.loaded
            and not self.formatter.busy
            and self.engine.state != READY
            and service.memory_is_short()
        ):
            self.formatter.unload()  # Both together do not fit: they take turns.
        self.engine.load()

    def load_model(self) -> None:
        """Load the model now, if it is downloaded."""
        if self.engine.model_ready:
            self._prepare_engine()

    def free_memory(self) -> None:
        """The button "free memory now"."""
        if self.in_use:
            self.notice.emit(tr("Сейчас идёт распознавание. Память освободится после него."), "info")
        else:
            self.engine.unload()
            self.formatter.unload()

    def used(self) -> None:
        """Start the time anew after which the program may leave the icon to the background program."""
        minutes = self.settings["unload_minutes"]
        if minutes and self.successor.available:
            self._rest_timer.start(round(minutes * _MINUTE))
        else:
            self._rest_timer.stop()

    @property
    def may_rest(self) -> bool:
        """Whether nothing would be lost if the program ended now."""
        only_here = self.last.text and self.settings["hotkey_paste"] and not self.settings["save_history"]
        return not (
            self.in_use
            or self.engine.state == LOADING
            or self.settings["wake_enabled"]  # The listening process belongs to this one.
            or not self.settings["unload_minutes"]
            or self.installer.current
            or self.updater.running
            or self.updater.staging
            or self.files.items  # Their texts may not be saved yet.
            or self.player.playing
            or only_here
            or any(found.samples for found in self.unheard)
            or self.windows_with_text
        )

    @property
    def in_use(self) -> bool:
        """Whether a recording or a recognition is going on."""
        busy = self.engine.busy or self.files.busy or self.selection.busy or self.batch.busy
        busy = busy or self.assist.busy or self.works.busy
        return self.recording or self.recognising or busy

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
        gpu = self.settings["free_gpu_fullscreen"] and (self.engine.device == "gpu" or self._formats_on_gpu)
        loaded = self.engine.state != UNLOADED or self.formatter.loaded
        wanted = loaded and (gpu or self.settings["ram_unload"])
        self._watch_timer.start() if wanted else self._watch_timer.stop()

    @property
    def _formats_on_gpu(self) -> bool:
        device = self.formatter.device
        return device is not None and device.kind != "cpu"

    def _restart_unload_timer(self) -> None:
        minutes = self.settings["unload_minutes"]
        if minutes and (self.engine.state != UNLOADED or self.formatter.loaded):
            self._unload_timer.start(round(minutes * _MINUTE))
        else:
            self._unload_timer.stop()

    def _unload_when_free(self) -> None:
        if self.in_use:
            self._restart_unload_timer()
        else:
            log.info("Model unloaded: not used for %d minutes", self.settings["unload_minutes"])
            self.engine.unload()
            self.formatter.unload()
            self.rest_wanted.emit()  # The same time has passed for the program itself.

    def _watch(self) -> None:
        if self.in_use or (self.engine.state != READY and not self.formatter.loaded):
            return
        on_gpu = self.engine.device == "gpu" or self._formats_on_gpu
        if on_gpu and self.settings["free_gpu_fullscreen"] and desktop.fullscreen():
            log.info("Model unloaded: full-screen program")
            if self.engine.device == "gpu":
                self.engine.unload()
            if self._formats_on_gpu:
                self.formatter.unload()
        elif self.settings["ram_unload"] and psutil.virtual_memory().percent >= self.settings["ram_percent"]:
            log.info("Model unloaded: memory is over %d%%", self.settings["ram_percent"])
            self.engine.unload()
            self.formatter.unload()

    def _on_fallback(self, reason: str) -> None:
        self.cpu_only_reason = reason
        self.notice.emit(tr("GPU недоступен. Выполнено переключение на CPU.\n") + reason, "warning")

    def _on_broken(self, reason: str) -> None:
        self.notice.emit(tr("Модель не запустилась: {reason}.{advice}", reason=reason, advice=self._advice()), "error")

    def _on_pack(self, key: str) -> None:
        if key == packs.WAKE.key:
            self.update_wake()
            return
        if key == packs.SMART.key:  # The person still has to turn it on.
            self.settings_changed.emit()
            return
        if key in (packs.BASE.key, packs.LITE.key):  # Who downloads a model wants to use it.
            # Until the wizard is finished nobody has chosen the preview, and the light model is slow enough without it.
            quiet = {"preview": False} if key == packs.LITE.key and not self.settings["wizard_done"] else {}
            self.change(model=key, **quiet)
        if key == packs.GPU.key:
            self.engine.set_device(self.settings["device"])
        if self.settings["load"] == "start":
            self.load_model()
        self.status_changed.emit()

    # Settings ----------------------------------------------------------------------------------

    def change(self, **values) -> None:
        """Save settings and apply them at once."""
        if "ui_language" in values:
            i18n.set_language(values["ui_language"])
        self.settings.change(**values)
        if {"wake_enabled", "wake_word"} & values.keys() or "microphone" in values and self.wake.running:
            self.update_wake()
        if "device" in values:
            self.engine.set_device(values["device"])
        if "model" in values:
            self.engine.set_model(values["model"])
        if "unload_minutes" in values:
            self._restart_unload_timer()
            self.used()
        if "ram_unload" in values or "free_gpu_fullscreen" in values:
            self._update_watch()
        if "audio_days" in values or "text_days" in values:
            self._clean_history()
            self.history_changed.emit()
        self.settings_changed.emit()

    def set_languages(self, languages: list[str]) -> None:
        """Enable languages; the current one must stay among them."""
        current = self.settings["language"]
        self.change(languages=languages, language=current if current in languages else languages[0])

    def key(self, slot: str) -> str:
        """Return the hotkey of a slot: a setting or `action:<name>`."""
        if not slot.startswith(ACTION):
            return self.settings[slot]
        name = slot.removeprefix(ACTION)
        return next((row["key"] for row in self.settings["hotkey_actions"] if row["action"] == name), "")

    def _slots(self) -> list[str]:
        return [*SLOTS, *(ACTION + row["action"] for row in self.settings["hotkey_actions"])]

    def _keep_key(self, slot: str, text: str) -> None:
        if not slot.startswith(ACTION):
            self.change(**{slot: text})
            return
        name = slot.removeprefix(ACTION)
        rows = [row for row in self.settings["hotkey_actions"] if row["action"] != name]
        self.change(hotkey_actions=[*rows, *([{"action": name, "key": text}] if text else [])])

    def set_hotkey(self, text: str, slot: str = "hotkey") -> str:
        """Try a new hotkey for a slot. Returns an error text or an empty string."""
        if not parse(text):
            return tr("Нужна клавиша F1–F24 или сочетание с Ctrl, Alt или Win")
        if any(parse(self.key(other)) == parse(text) for other in self._slots() if other != slot):
            return tr("{key} уже выбрана для другого действия программы", key=text)
        if slot.startswith(ACTION) and not self.key(slot) and len(self.settings["hotkey_actions"]) >= MOST_ACTIONS:
            return tr("Клавиши можно задать не больше чем {count} действиям меню", count=MOST_ACTIONS)
        if self.hotkey.register(text, slot) or sys.platform != "win32":
            self._keep_key(slot, text)
            return ""
        self.hotkey.register(self.key(slot), slot)
        return tr("{key} уже занята другой программой", key=text)

    def drop_hotkey(self, slot: str) -> None:
        """Turn an additional hotkey off."""
        self.hotkey.unregister(slot)
        self._keep_key(slot, "")

    def register_hotkeys(self) -> list[str]:
        """Take all chosen hotkeys. Returns those that another program holds."""
        busy = []
        self.hotkey.unregister()  # Also those of actions that are not there any more.
        for slot in self._slots():
            text = self.key(slot)
            if not text:
                self.hotkey.unregister(slot)
            elif not self.hotkey.register(text, slot) and sys.platform == "win32":
                busy.append(text)
        return busy

    def _take_hotkeys(self) -> None:
        for key in self.register_hotkeys():
            self.notice.emit(
                tr("Клавиша {key} занята. Выберите другую в «Настройки → Горячие клавиши».", key=key), "error"
            )

    def import_settings(self, path: str) -> None:
        """Load settings from a file. Raises `ValueError`."""
        # A file from somebody else must not decide where the texts are sent.
        # Nor may it turn on a microphone that always listens, or the formatting with its large model.
        keep = {k: v for k, v in self.settings.items() if k.startswith(("ai_", "wake_", "smart_"))}
        keep["wizard_done"] = self.settings["wizard_done"]
        # No key of a stranger may send a text either.
        own_keys = [r for r in self.settings["hotkey_actions"] if _sends(r["action"])]
        formatted = {p["exe"].lower() for p in self.settings["profiles"] if p.get("smart") == "always"}
        self.settings.import_from(path)
        for profile in self.settings["profiles"]:
            if profile["smart"] == "always" and profile["exe"].lower() not in formatted:
                profile["smart"] = ""
        taken = {parse(r["key"]) for r in own_keys}
        others = [
            r for r in self.settings["hotkey_actions"] if not _sends(r["action"]) and parse(r["key"]) not in taken
        ]
        keep["hotkey_actions"] = (own_keys + others)[:MOST_ACTIONS]
        self.settings.change(**keep)
        self._cleaned = None  # The file may bring other limits for the history: they count from the next text on.
        i18n.set_language(self.settings["ui_language"])
        self.engine.set_model(self.settings["model"])
        self.engine.set_device(self.settings["device"])
        self._take_hotkeys()
        self.update_wake()
        self.settings_changed.emit()

    # Start and end -----------------------------------------------------------------------------

    def started(self) -> None:
        """Called once the window exists."""
        connections.move_old_key(self.settings)
        self._take_hotkeys()
        if self.settings["load"] == "start":
            self.load_model()
        if self.settings["wake_enabled"]:
            self.update_wake()
        autostart.refresh()
        self.used()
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
        self.engine.unload(wait=True)  # Its files are replaced.
        self.formatter.unload(wait=True)
        try:
            updater.apply(folder, staging, update)
        except OSError:
            self.notice.emit(tr("Не удалось заменить файлы. Прежняя версия сохранена."), "error")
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
        if self._closed:
            return
        self._closed = True
        self._rest_timer.stop()
        self.works.stop_all()
        self.formatter.close()
        self.wake.stop()
        self.recorder.stop()
        self.ducker.restore()
        self.player.stop()
        self.hotkey.release_escape()
        self.installer.cancel()
        self.updater.cancel()
        self.hotkey.unregister()
        for pending in self._pending.values():  # Those that are being formatted are in the history already.
            if pending.ready and not pending.row:
                self._remember(pending.job, pending.result)
        if self.settings["save_history"]:  # What was said a moment ago can be recognised after the next start.
            for job in self._jobs.values():
                if job.samples and not job.done and not job.commands_only:
                    self._keep_unheard(job)
        self._jobs = {}
        self.engine.unload(wait=True)
        for thread in self._writing:
            thread.join()
        self.history.close()


def _sends(action: str) -> bool:
    """Whether an action of the menu gives a text to a service."""
    return action.startswith(("ai.", tasks.OWN))


def megabytes(size: float) -> str:
    """Format a size."""
    if size >= 1000 * 2**20:
        return f"{size / 2**30:.1f}".replace(".", ",") + " " + tr("ГБ")
    return f"{max(1, math.ceil(size / 2**20))} " + tr("МБ")
