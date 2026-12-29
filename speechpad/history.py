"""History of dictations and word statistics in SQLite."""

import json
import logging
import sqlite3
import threading
import wave
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path

from speechpad.paths import data_dir
from speechpad.smart import markup

log = logging.getLogger(__name__)


class History:
    """Texts with their audio files. Statistics are kept apart, so clean-up does not change them."""

    def __init__(self, folder: Path | None = None):
        folder = folder or data_dir()
        self.audio_dir = folder / "audio"
        self.audio_dir.mkdir(exist_ok=True)
        path = folder / "history.db"
        try:
            self._open(path)
        except sqlite3.DatabaseError as error:
            if isinstance(error, sqlite3.OperationalError):  # Locked or unreadable, but not damaged.
                raise
            log.error("The history is damaged and starts anew, the old file is kept: %s", error)
            self._db.close()
            for end in ("-wal", "-shm"):
                path.with_name(path.name + end).unlink(missing_ok=True)
            path.replace(folder / "history.damaged.db")
            self._open(path)

    def _open(self, path: Path) -> None:
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA secure_delete=ON")  # Deleted texts are overwritten, not only unlinked.
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS history"
            "(id INTEGER PRIMARY KEY, at TEXT NOT NULL, lang TEXT NOT NULL, text TEXT NOT NULL, audio TEXT, low TEXT)"
        )
        known = {row["name"] for row in self._db.execute("PRAGMA table_info(history)")}
        for column in ("plain", "blocks"):  # Since 1.5.5: a formatted text also as it was dictated. Older versions
            if column not in known:  # name their columns, so they can still use the file.
                self._db.execute(f"ALTER TABLE history ADD COLUMN {column} TEXT")
        self._db.execute("CREATE INDEX IF NOT EXISTS history_at ON history(at)")
        self._db.execute("CREATE TABLE IF NOT EXISTS stats(day TEXT PRIMARY KEY, words INTEGER NOT NULL)")

    def new_audio_path(self) -> Path:
        """Return a free path for the next recording."""
        return self.audio_dir / f"{datetime.now():%Y%m%d-%H%M%S-%f}.ogg"

    def count(self, words: int) -> None:
        """Count words for the statistics."""
        self._db.execute(
            "INSERT INTO stats VALUES(?, ?) ON CONFLICT(day) DO UPDATE SET words = words + excluded.words",
            (date.today().isoformat(), words),
        )

    def add(self, text: str, lang: str, words: int, audio: Path | None) -> int:
        """Save one dictation and count its words."""
        now = datetime.now()
        self.count(words)
        # SQLite lowers only ASCII, so the search column is prepared here.
        row = (now.isoformat(timespec="seconds"), lang, text, audio.name if audio else None, text.lower())
        return self._db.execute("INSERT INTO history(at, lang, text, audio, low) VALUES(?,?,?,?,?)", row).lastrowid

    def add_unheard(self, samples: bytes) -> tuple[int, threading.Thread]:
        """Keep a recording that has no text yet. The file appears when it is complete; the thread writes it."""
        target = self.new_audio_path().with_suffix(".wav")  # The program itself cannot write Opus.
        now = datetime.now().isoformat(timespec="seconds")
        values = (now, "", "", target.name, "")
        row = self._db.execute("INSERT INTO history(at, lang, text, audio, low) VALUES(?,?,?,?,?)", values).lastrowid
        thread = threading.Thread(target=self._write, args=(target, samples), name="unheard")
        thread.start()
        return row, thread

    @staticmethod
    def _write(target: Path, samples: bytes) -> None:
        part = target.with_suffix(".part")
        try:
            with wave.open(str(part), "wb") as file:
                file.setparams((1, 2, 16_000, 0, "NONE", ""))
                file.writeframes(samples)
            part.replace(target)
        except OSError:
            log.exception("The recording was not kept")
            part.unlink(missing_ok=True)

    def set_audio(self, row_id: int, path: Path) -> None:
        """The engine has written a recording after all: it is smaller than ours. Without a row nobody needs it."""
        row = self.get(row_id)
        if row is None or not path.exists():
            path.unlink(missing_ok=True)
            return
        old = self.audio_path(row)
        self._db.execute("UPDATE history SET audio = ? WHERE id = ?", (path.name, row_id))
        if old and old != path:
            old.unlink(missing_ok=True)

    def _recordings(self) -> Iterator[Path]:
        return (path for path in self.audio_dir.iterdir() if path.suffix in (".ogg", ".wav", ".part"))

    def search(
        self,
        query: str = "",
        since: date | None = None,
        limit: int = 100,
        until: date | None = None,
        lang: str = "",
        filled: bool = False,
    ) -> list[sqlite3.Row]:
        """Return the newest matching rows; the day `until` belongs to them. A negative limit means all.

        `filled` leaves out the recordings that have no text yet.
        """
        pattern = "%" + query.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        end = (until + timedelta(days=1)).isoformat() if until else "9999"
        return self._db.execute(
            "SELECT * FROM history WHERE low LIKE ? ESCAPE '\\' AND at >= ? AND at < ? AND (? = '' OR lang = ?)"
            " AND (? = 0 OR text != '') ORDER BY id DESC LIMIT ?",
            (pattern, since.isoformat() if since else "", end, lang, lang, filled, limit),
        ).fetchall()

    def languages(self) -> list[str]:
        """Return the languages that occur, the most frequent first."""
        rows = self._db.execute(
            "SELECT lang FROM history WHERE lang != '' GROUP BY lang ORDER BY COUNT(*) DESC"
        ).fetchall()
        return [row["lang"] for row in rows]

    def audio_path(self, row: sqlite3.Row) -> Path | None:
        """Return the recording of a row if it still exists."""
        path = self.audio_dir / row["audio"] if row["audio"] else None
        return path if path and path.exists() else None

    def delete(self, row_id: int) -> None:
        """Delete one row and its recording."""
        row = self._db.execute("SELECT * FROM history WHERE id = ?", (row_id,)).fetchone()
        if row:
            if path := self.audio_path(row):
                path.unlink(missing_ok=True)
            self._db.execute("DELETE FROM history WHERE id = ?", (row_id,))

    def change(self, row_id: int, text: str, lang: str | None = None) -> None:
        """Replace the text of a row, for example after it was recognised again."""
        self._db.execute(
            "UPDATE history SET text = ?, low = ?, lang = COALESCE(?, lang), plain = NULL, blocks = NULL WHERE id = ?",
            (text, text.lower(), lang, row_id),
        )

    def set_formatted(self, row_id: int, blocks: list, plain: str) -> None:
        """Replace the text of a row by a formatted one and remember what was dictated."""
        text = markup.to_plain(blocks)
        self._db.execute(
            "UPDATE history SET text = ?, low = ?, plain = ?, blocks = ? WHERE id = ?",
            (text, text.lower(), plain, json.dumps(markup.pack(blocks), ensure_ascii=False), row_id),
        )

    def get(self, row_id: int) -> sqlite3.Row | None:
        """Return one row."""
        return self._db.execute("SELECT * FROM history WHERE id = ?", (row_id,)).fetchone()

    def size(self) -> tuple[int, int, int]:
        """Return the number of texts, the number of recordings and the bytes of the recordings."""
        files = [p.stat().st_size for p in self._recordings()]
        return self._db.execute("SELECT COUNT(*) FROM history").fetchone()[0], len(files), sum(files)

    def empty(self) -> bool:
        """Whether there is nothing to delete. Unlike `size` it does not look at every file."""
        text = self._db.execute("SELECT 1 FROM history LIMIT 1").fetchone()
        return text is None and next(self._recordings(), None) is None

    def clear(self) -> int:
        """Delete all texts and recordings; the word statistics stay. Returns how many files could not be deleted."""
        self._db.execute("DELETE FROM history")
        self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # The journal must not keep the deleted texts.
        left = 0
        for path in list(self._recordings()):
            try:
                path.unlink()
            except OSError:
                left += 1
        return left

    def clean_up(self, audio_days: int, text_days: int) -> None:
        """Delete what is older than the chosen number of days; 0 keeps everything."""
        now = datetime.now()
        for days, whole in ((audio_days, False), (text_days, True)):
            if not days:
                continue
            limit = (now - timedelta(days=days)).isoformat()
            rows = self._db.execute("SELECT * FROM history WHERE at < ?", (limit,)).fetchall()
            for row in rows:
                if path := self.audio_path(row):
                    path.unlink(missing_ok=True)
            if whole:
                self._db.execute("DELETE FROM history WHERE at < ?", (limit,))
            else:
                self._db.execute("UPDATE history SET audio = NULL WHERE at < ?", (limit,))

    def words_by_day(self, days: int) -> list[tuple[date, int]]:
        """Return the word count for each of the last `days` days, oldest first."""
        counts = {r["day"]: r["words"] for r in self._db.execute("SELECT * FROM stats")}
        first = date.today() - timedelta(days=days - 1)
        every = [first + timedelta(days=i) for i in range(days)]
        return [(day, counts.get(day.isoformat(), 0)) for day in every]

    def total_words(self) -> int:
        """Return all words ever dictated."""
        return self._db.execute("SELECT COALESCE(SUM(words), 0) FROM stats").fetchone()[0]

    def close(self) -> None:
        """Close the database."""
        self._db.close()


def blocks_of(row: sqlite3.Row) -> list:
    """Return the formatted text of a row; an empty list when it is an ordinary one."""
    if not row["blocks"]:
        return []
    try:
        return markup.unpack(json.loads(row["blocks"]))
    except (ValueError, RecursionError):
        log.warning("The formatting of a row is damaged")
        return []
