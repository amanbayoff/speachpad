"""Delta updates: only files whose checksum changed are downloaded.

Every release has a `manifest.json` with the checksum of each program file and the address of its
compressed copy. A file that did not change keeps the address from the older release, so a step
from any version to the newest one downloads just the difference.
"""

import json
import logging
import lzma
import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from speechpad import VERSION, net
from speechpad.i18n import tr
from speechpad.paths import data_dir
from speechpad.recovery import JOURNAL, OLD

log = logging.getLogger(__name__)
MANIFEST_URL = "https://github.com/amanbayoff/speachpad/releases/latest/download/manifest.json"
MAX_MANIFEST = 5 << 20
MAX_FILE = 500 << 20
_VERSION = re.compile(r"\d{1,5}(\.\d{1,5}){1,3}")
_HASH = re.compile(r"[0-9a-f]{64}")
_PART = re.compile(r"[^\\/:*?\"<>|\x00-\x1f]+")
_DEVICE = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.IGNORECASE)


def version_key(version: str) -> tuple[int, ...]:
    """Make versions comparable."""
    return tuple(int(part) for part in version.split("."))


def program_folder() -> Path | None:
    """Folder of the installed program, `None` when it runs from source."""
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else None


def changelog() -> dict[str, list[str]]:
    """Changes of every version, newest first. The file ships with the program."""
    try:
        return json.loads((Path(__file__).parent / "changelog.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.exception("Changelog is missing")
        return {}


def changes_since(notes: dict[str, list[str]], old: str) -> dict[str, list[str]]:
    """Return the changes newer than `old`."""
    return {v: items for v, items in notes.items() if version_key(v) > version_key(old)}


@dataclass
class Update:
    """A newer version and the files that differ from the installed ones."""

    version: str
    notes: dict[str, list[str]]
    changed: dict[str, dict]
    removed: list[str]

    @property
    def size(self) -> int:
        """Bytes to download."""
        return sum(f["packed"] for f in self.changed.values())


def _safe(name: str) -> bool:
    """Accept only plain relative paths that mean the same thing to Windows."""
    parts = name.split("/")
    return all(_PART.fullmatch(p) and p[-1] not in ". " and not _DEVICE.fullmatch(p) for p in parts)


def _read_manifest(data: bytes) -> dict:
    """Parse and check everything the updater relies on. Raises `ValueError`."""
    try:
        manifest = json.loads(data)
        if not _VERSION.fullmatch(manifest["version"]) or not all(map(_VERSION.fullmatch, manifest["notes"])):
            raise ValueError("Bad version")
        for name, info in manifest["files"].items():
            hashes = info["sha256"], info["packed_sha256"]
            sizes = info["size"], info["packed"]
            if not (_safe(name) and all(map(_HASH.fullmatch, hashes)) and all(0 <= s <= MAX_FILE for s in sizes)):
                raise ValueError(f"Bad entry {name!r}")
    except (KeyError, TypeError, AttributeError, RecursionError) as error:
        raise ValueError("Bad manifest") from error
    return manifest


def _unpack(data: bytes, size: int) -> bytes:
    """Decompress, but never produce more than the announced size."""
    result = lzma.LZMADecompressor(memlimit=256 << 20).decompress(data, max_length=size + 1)
    if len(result) != size:
        raise net.DownloadError(tr("Файл обновления повреждён"))
    return result


def check(folder: Path, url: str | None = None, current: str = VERSION) -> Update | None:
    """Compare the newest manifest with the installed files. Returns `None` when up to date."""
    if url is None:
        url = os.environ.get("SPEECHPAD_UPDATE_URL", "")
        if not url.startswith("http://127.0.0.1:"):  # The variable exists for tests on this computer only.
            url = MANIFEST_URL
    with net.open_url(url) as answer:
        manifest = _read_manifest(answer.read(MAX_MANIFEST))
    if version_key(manifest["version"]) <= version_key(current):
        return None
    files = manifest["files"]
    changed = {}
    for name, info in files.items():
        path = folder / name
        if not path.exists() or path.stat().st_size != info["size"] or net.sha256(path) != info["sha256"]:
            changed[name] = info
    try:
        before = json.loads((folder / "files.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        before = []
    removed = [n for n in before if isinstance(n, str) and n not in files and _safe(n) and n != "files.json"]
    return Update(manifest["version"], changes_since(manifest["notes"], current), changed, removed)


def download(update: Update, progress=lambda done, total: None, stop: threading.Event | None = None) -> Path:
    """Download and unpack the changed files into a staging folder. The program is not touched."""
    staging = data_dir() / "update" / update.version
    packed_folder = staging / "packed"
    before = 0
    for name, info in update.changed.items():
        ready = staging / "new" / name
        if not (ready.exists() and net.sha256(ready) == info["sha256"]):
            packed = packed_folder / info["packed_sha256"]
            report = lambda n, b=before: progress(b + n, update.size)  # noqa: E731
            net.fetch([info["url"]], packed, info["packed_sha256"], info["packed"], report, stop)
            ready.parent.mkdir(parents=True, exist_ok=True)
            try:
                ready.write_bytes(_unpack(packed.read_bytes(), info["size"]))
            except lzma.LZMAError as error:
                raise net.DownloadError(tr("Файл обновления повреждён")) from error
            if net.sha256(ready) != info["sha256"]:
                ready.unlink()
                raise net.DownloadError(tr("Файл обновления повреждён"))
            packed.unlink()
        before += info["packed"]
        progress(before, update.size)
    return staging / "new"


def apply(folder: Path, staging: Path, update: Update) -> None:
    """Swap the files. Windows lets a running program be renamed, so no helper is needed.

    If anything fails, every finished step is undone and the old version stays complete. When the power goes off
    in the middle, the journal lets the next start undo it (`speechpad.recovery`).
    """
    names = [*(n for n in update.changed if not n.endswith(".exe")), *update.removed]
    names += [n for n in update.changed if n.endswith(".exe")]  # Last: until then the old program can start.
    for name in names:
        (folder / (name + OLD)).unlink(missing_ok=True)
    journal = folder / JOURNAL
    with journal.open("w", encoding="utf-8") as file:
        json.dump(names, file)
        file.flush()
        os.fsync(file.fileno())
    done: list[tuple[Path, Path]] = []
    try:
        for name in names:
            target, old = folder / name, folder / (name + OLD)
            if target.exists():
                os.replace(target, old)
                done.append((old, target))
            if name in update.changed:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staging / name, target)
                done.append((target, staging / name))
    except OSError:
        log.exception("Update failed, going back to the old version")
        for current, origin in reversed(done):
            os.replace(current, origin)
        journal.unlink(missing_ok=True)
        raise
    journal.unlink(missing_ok=True)


def clean_up(folder: Path) -> None:
    """Delete what is left of the previous version. Files still in use are deleted next time."""
    import shutil

    for path in folder.rglob("*" + OLD):
        try:
            path.unlink()
        except OSError:
            log.info("%s is still in use", path.name)
    shutil.rmtree(data_dir() / "update", ignore_errors=True)


def clean_environment() -> dict[str, str]:
    """The environment for another program: the variables of PyInstaller belong to this process alone."""
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
    environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return environment


def restart(folder: Path, arguments: list[str] | tuple = ()) -> None:
    """Start the new version; it waits until this one has closed."""
    command = [str(folder / Path(sys.executable).name), "--updated", *arguments]
    subprocess.Popen(command, cwd=folder, env=clean_environment())


def register_version(folder: Path) -> None:
    """Show the new version in the list of installed programs."""
    if sys.platform != "win32":
        return
    import winreg

    key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{7B0F2C5E-5B1B-4B52-9F0B-6D2C8C2F9A11}_is1"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as entry:
            winreg.SetValueEx(entry, "DisplayVersion", 0, winreg.REG_SZ, VERSION)
    except OSError:
        log.info("The program was not installed by the setup")


class Updater(QObject):
    """Checks and downloads in the background."""

    found = Signal(object)
    up_to_date = Signal()
    progress = Signal(float, float)
    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, folder: Path | None):
        super().__init__()
        self.folder = folder
        self.update: Update | None = None
        self.staging: Path | None = None
        self.running = False
        self._stop = threading.Event()

    def _start(self, work, error_text: str) -> None:
        if self.running:
            return
        self.running = True
        self._stop.clear()

        def run() -> None:
            signal, args = self.failed, ("",)
            try:
                signal, *args = work()
            except net.Cancelled:
                pass
            except Exception as error:
                log.warning("Update: %s", error, exc_info=True)
                args = (str(error) if isinstance(error, net.DownloadError) else error_text,)
            self.running = False
            signal.emit(*args)

        threading.Thread(target=run, daemon=True).start()

    def check(self) -> None:
        """Look for a new version."""

        def work():
            self.update = check(self.folder) if self.folder else None
            return (self.found, self.update) if self.update else (self.up_to_date,)

        self._start(work, tr("Не удалось проверить обновления. Проверьте интернет."))

    def download(self) -> None:
        """Download the version that was found."""

        def work():
            report = lambda done, total: self.progress.emit(float(done), float(total))  # noqa: E731
            self.staging = download(self.update, report, self._stop)
            return self.ready, self.update

        self._start(work, tr("Не удалось загрузить обновление."))

    def cancel(self) -> None:
        """Stop the download."""
        self._stop.set()
