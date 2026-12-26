"""Save a transcript as TXT, MD, DOCX, SRT or VTT, and the history as TXT or CSV."""

import csv
import io
import re
import zipfile
from html import escape as _escape
from pathlib import Path

MAX_CUE_SECONDS = 6.0
MAX_CUE_LETTERS = 84
# The key of a format: its title and the extension of the file.
KINDS = {
    "txt": ("TXT", "txt"),
    "txt_time": ("TXT со временем", "txt"),
    "md": ("Markdown (MD)", "md"),
    "docx": ("Word (DOCX)", "docx"),
    "srt": ("Субтитры SRT", "srt"),
    "vtt": ("Субтитры VTT", "vtt"),
}
Line = list[tuple[str, float, float]]


def _xml(text: str) -> str:
    return _escape(text, quote=False)  # `xml.sax` would load `urllib.request` for this.


def make_cues(words: list[tuple[str, float, float]]) -> list[tuple[float, float, str]]:
    """Group `(word, start, end)` into subtitles of a readable length."""
    cues: list[tuple[float, float, str]] = []
    line: list[tuple[str, float, float]] = []

    def close() -> None:
        if line:
            cues.append((line[0][1], max(line[-1][2], line[0][1] + 0.5), " ".join(w[0] for w in line)))
            line.clear()

    for word in words:
        if line:
            letters = sum(len(w[0]) + 1 for w in line) + len(word[0])
            too_long = word[2] - line[0][1] > MAX_CUE_SECONDS or letters > MAX_CUE_LETTERS
            sentence = line[-1][0][-1] in ".!?…" and letters > MAX_CUE_LETTERS // 3
            if too_long or sentence or word[1] - line[-1][2] > 1.0:
                close()
        line.append(word)
    close()
    # Two subtitles must not be on the screen together.
    return [(s, min(e, cues[i + 1][0]) if i + 1 < len(cues) else e, t) for i, (s, e, t) in enumerate(cues)]


def _clock(seconds: float, point: str = ",") -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}{point}{ms % 1000:03}"


def short_clock(seconds: float) -> str:
    """Return a time as MM:SS, or H:MM:SS from one hour on."""
    whole = int(seconds)
    hours = f"{whole // 3600}:" if whole >= 3600 else ""
    return f"{hours}{whole // 60 % 60:02}:{whole % 60:02}"


def plain_text(lines: list[Line]) -> str:
    """Return the words of the lines."""
    return "\n".join(" ".join(word[0] for word in line) for line in lines)


def to_timed_text(lines: list[Line]) -> str:
    """Return every line with its beginning: `[MM:SS] text`."""
    return "\n".join(f"[{short_clock(line[0][1])}] {plain_text([line])}" for line in lines if line)


def to_markdown(lines: list[Line], title: str) -> str:
    """Return a heading and one paragraph for each line, with its beginning in bold."""
    escaped = lambda text: re.sub(r"([\\`*_\[\]<>#|~])", r"\\\1", text)  # noqa: E731
    parts = [f"**[{short_clock(line[0][1])}]** {escaped(plain_text([line]))}" for line in lines if line]
    return "\n\n".join([f"# {escaped(' '.join(title.split()))}", *parts]) + "\n"


def to_vtt(cues: list[tuple[float, float, str]]) -> str:
    """Return subtitles in WebVTT format."""
    safe = lambda text: text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    return "WEBVTT\n\n" + "\n".join(f"{_clock(s, '.')} --> {_clock(e, '.')}\n{safe(t)}\n" for s, e, t in cues)


def csv_text(rows: list[list[str]]) -> str:
    """Return a table that Excel opens with a double click and that cannot smuggle a formula into it."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerows([[f"'{cell}" if cell[:1] in "=+-@\t\r" and cell else cell for cell in row] for row in rows])
    return out.getvalue()


def save_history(path: str, rows: list[tuple[str, str, str]], titles: list[str]) -> None:
    """Save `(time, language, text)` as CSV or as TXT, by the extension of the file."""
    if Path(path).suffix.lower() == ".csv":
        text = csv_text([titles, *(list(row) for row in rows)])
        Path(path).write_text(text, encoding="utf-8-sig", newline="")
    else:
        text = "\n\n".join(f"{at} · {lang}\n{body}" for at, lang, body in rows)
        Path(path).write_text(text + "\n", encoding="utf-8-sig")


def to_srt(cues: list[tuple[float, float, str]]) -> str:
    """Return subtitles in SRT format."""
    return "\n".join(f"{i}\n{_clock(s)} --> {_clock(e)}\n{t}\n" for i, (s, e, t) in enumerate(cues, 1))


_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType='
    '"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
)
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/></Relationships>'
)


def _docx(path: str, text: str) -> None:
    clean = "".join(c for c in text if c in "\n\t" or ord(c) >= 32)
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{_xml(p)}</w:t></w:r></w:p>' for p in clean.split("\n"))
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _TYPES)
        archive.writestr("_rels/.rels", _RELS)
        archive.writestr("word/document.xml", document)


def save(path: str, kind: str, lines: list[Line], title: str) -> None:
    """Write a transcript in one of the `KINDS`."""
    if kind == "docx":
        _docx(path, plain_text(lines))
        return
    words = [word for line in lines for word in line]
    text = {
        "txt": lambda: plain_text(lines),
        "txt_time": lambda: to_timed_text(lines),
        "md": lambda: to_markdown(lines, title),
        "srt": lambda: to_srt(make_cues(words)),
        "vtt": lambda: to_vtt(make_cues(words)),
    }[kind]()
    # The standard of WebVTT and most readers of Markdown want no mark at the beginning of the file.
    Path(path).write_text(text, encoding="utf-8" if kind in ("md", "vtt") else "utf-8-sig")
