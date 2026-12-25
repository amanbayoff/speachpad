"""The personal dictionary as a file: CSV for Excel, or TXT with one `heard = write` in a line."""

import csv
import io
import re
from pathlib import Path

from speechpad.export import csv_text
from speechpad.i18n import tr
from speechpad.text.snippets import clean

MAX_BYTES = 2 << 20
MAX_WORDS = 2000
MAX_WORD = 200
_TITLES = ["heard", "write"]
_PAIR = re.compile(r"\t|\s*(?:=>|->|→|=)\s*")


def _decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1251")  # Older versions of Excel and the Notepad.


def _pairs(text: str, table: bool) -> list[list[str]]:
    if not table:
        return [_PAIR.split(line.strip(), maxsplit=1) for line in text.splitlines()]
    first = text.partition("\n")[0]
    delimiter = max(";,\t", key=first.count)
    return list(csv.reader(io.StringIO(text), delimiter=delimiter))


def read(path: str) -> list[dict]:
    """Return the words of a file. A line with one word means: always write it exactly so. Raises `ValueError`."""
    file = Path(path)
    try:
        with file.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Too large")
        if b"\0" in data and data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
            raise ValueError("Not a text")
        rows = _pairs(clean(_decode(data)), file.suffix.lower() == ".csv")
    except (OSError, ValueError, csv.Error) as error:
        raise ValueError(tr("Файл не удалось прочитать как список слов")) from error
    result: dict[str, dict] = {}
    for row in rows:
        cells = [re.sub(r"^'(?=[=+\-@])", "", " ".join(cell.split())) for cell in row[:2]]
        heard, write = cells[0] if cells else "", (cells + cells)[1] if cells else ""
        if [heard.lower(), write.lower()] == _TITLES or not re.search(r"\w", heard) or not write:
            continue
        if len(heard) <= MAX_WORD and len(write) <= MAX_WORD:
            result[heard.lower()] = {"heard": heard, "write": write}
    if not result:
        raise ValueError(tr("В файле не найдено ни одного слова"))
    return list(result.values())


def merge(old: list[dict], new: list[dict]) -> tuple[list[dict], int]:
    """Add words to a dictionary; a new spelling replaces the old one. Returns the list and what did not fit."""
    fresh = {row["heard"].lower() for row in new}
    rows = [row for row in old if row["heard"].lower() not in fresh] + new
    return rows[:MAX_WORDS], max(0, len(rows) - MAX_WORDS)


def write(path: str, rows: list[dict]) -> None:
    """Save the dictionary, by the extension of the file as CSV or TXT. Raises `OSError`."""
    if Path(path).suffix.lower() == ".csv":
        text = csv_text([_TITLES, *([row["heard"], row["write"]] for row in rows)])
        Path(path).write_text(text, encoding="utf-8-sig", newline="")
    else:
        text = "".join(f"{row['heard']} = {row['write']}\n" for row in rows)
        Path(path).write_text(text, encoding="utf-8-sig")
