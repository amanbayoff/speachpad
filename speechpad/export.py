"""Save a transcript as TXT, DOCX or SRT."""

import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

MAX_CUE_SECONDS = 6.0
MAX_CUE_LETTERS = 84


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


def _clock(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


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
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{escape(p)}</w:t></w:r></w:p>' for p in clean.split("\n"))
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _TYPES)
        archive.writestr("_rels/.rels", _RELS)
        archive.writestr("word/document.xml", document)


def save(path: str, text: str, cues: list[tuple[float, float, str]]) -> None:
    """Write the file in the format given by its extension."""
    kind = Path(path).suffix.lower()
    if kind == ".docx":
        _docx(path, text)
    elif kind == ".srt":
        Path(path).write_text(to_srt(cues), encoding="utf-8-sig")
    else:
        Path(path).write_text(text, encoding="utf-8-sig")
