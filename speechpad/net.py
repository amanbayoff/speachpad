"""Verified downloads that continue after an interruption."""

import errno
import hashlib
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from speechpad import APP_NAME, VERSION
from speechpad.i18n import tr

log = logging.getLogger(__name__)
_BLOCK = 1 << 18


class Cancelled(Exception):
    """The user stopped the download."""


class DownloadError(Exception):
    """All addresses failed or the data is damaged."""


def request(url: str, start: int = 0):
    """Create a request that tells the server only the app name."""
    import urllib.request  # Loaded at the first use: it is large and most starts of the program never need it.

    headers = {"User-Agent": f"{APP_NAME}/{VERSION}"}
    if start:
        headers["Range"] = f"bytes={start}-"
    return urllib.request.Request(url, headers=headers)


def allowed(url: str) -> bool:
    """Whether an address is encrypted or belongs to this computer."""
    parts = urlsplit(url)
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname == "127.0.0.1")


def _only_https():
    """Return a handler that follows redirects only to safe addresses."""
    import urllib.error
    import urllib.request

    class OnlyHttps(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not allowed(newurl):
                raise urllib.error.URLError("Redirect to an insecure address")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    return OnlyHttps()


def open_url(url: str, start: int = 0):
    """Open an address. Only HTTPS is accepted, also after redirects (plain HTTP: this computer, for tests)."""
    import urllib.error
    import urllib.request

    if not allowed(url):
        raise urllib.error.URLError("Insecure address")
    return urllib.request.build_opener(_only_https()).open(request(url, start), timeout=20)


def sha256(path: Path) -> str:
    """Return the checksum of a file."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def fetch(
    urls: list[str],
    target: Path,
    checksum: str,
    size: int,
    progress: Callable[[int], None] = lambda _: None,
    stop: threading.Event | None = None,
    attempts: int = 6,
) -> None:
    """Download one file. An unfinished file stays as `.part` and is continued next time."""
    if target.exists() and target.stat().st_size == size and sha256(target) == checksum:
        progress(size)
        return
    import urllib.error

    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    error: Exception | None = None
    for attempt in range(attempts):
        url = urls[attempt % len(urls)]
        try:
            _receive(url, part, size, progress, stop)
            if part.stat().st_size == size and sha256(part) == checksum:
                part.replace(target)
                return
            part.unlink()
            error = DownloadError(tr("Файл повреждён при загрузке"))
        except Cancelled:
            raise
        except OSError as problem:  # Includes URLError, HTTPError and timeouts.
            if isinstance(problem, urllib.error.HTTPError) and problem.code == 416:
                part.unlink(missing_ok=True)
            if problem.errno == errno.ENOSPC:
                raise DownloadError(tr("На диске закончилось место")) from problem
            error = problem
        log.warning("Download of %s failed, attempt %d: %s", url, attempt + 1, error)
        if stop is not None and stop.wait(min(8, attempt)):
            raise Cancelled
        if stop is None:
            time.sleep(min(8, attempt))
    raise DownloadError(tr("Не удалось загрузить {name}. Проверьте интернет и повторите.", name=target.name)) from error


def _receive(url: str, part: Path, size: int, progress, stop) -> None:
    done = part.stat().st_size if part.exists() else 0
    if done >= size:
        return
    with open_url(url, done) as answer:
        if done and answer.status != 206:  # The server ignored the range and sends everything.
            done = 0
        with part.open("ab" if done else "wb") as file:
            while block := answer.read(_BLOCK):
                if stop is not None and stop.is_set():
                    raise Cancelled
                file.write(block)
                done += len(block)
                progress(done)
    if done < size:
        raise OSError("Connection closed early")
