"""The text shown while the person is still speaking. It is only a picture: nothing here is typed or saved."""

from collections.abc import Callable

from speechpad.audio import RATE

MAX_SECONDS = 10.0  # Never recognise more than this at once.
SETTLE_SECONDS = 8.0  # From this length on the older words are final and are not recognised again.
OPEN_SECONDS = 4.0  # The newest words stay open: the model may still change its mind about them.
MIN_SECONDS = 0.5
MAX_CHARS = 1200


class Preview:
    """Follows one recording: remembers the words that are settled and what to recognise next."""

    def __init__(self, finish: Callable[[str], str]):
        self._finish = finish
        self._begin = 0  # The first sample that is still open.
        self._asked = 0
        self._settled = ""
        self._small = False  # The first open word is in the middle of a sentence.
        self.text = ""

    def next_samples(self, recorder) -> bytes:
        """Return the open end of the recording, or nothing when it is too short."""
        samples, first = recorder.tail(self._begin, int(MAX_SECONDS * RATE))
        if len(samples) < MIN_SECONDS * RATE:
            return b""
        self._begin, self._asked = first, len(samples)
        return samples.tobytes()

    def update(self, words: list[tuple[str, float, float]]) -> None:
        """Take the `(text, start, end)` words of the samples that were asked last."""
        if words and self._small:  # The model cannot know that and starts with a capital letter.
            words = [(words[0][0][:1].lower() + words[0][0][1:], *words[0][1:]), *words[1:]]
        length = self._asked / RATE
        if length >= SETTLE_SECONDS:
            limit = length - OPEN_SECONDS
            count = sum(end <= limit for _, _, end in words)
            old, words = words[:count], words[count:]
            # Cut in the gap between two words, never inside one.
            cut = min(limit, (old[-1][2] + words[0][1]) / 2 if old else words[0][1]) if words else limit
            self._begin += int(max(0.0, cut) * RATE)
            self._settled = self._join(self._settled, old)
            self._small = bool(words) and words[0][0][:1].islower()
            if len(self._settled) > MAX_CHARS:
                self._settled = "…" + self._settled[-MAX_CHARS // 2 :].partition(" ")[2]
        self.text = self._join(self._settled, words)

    def _join(self, before: str, words: list[tuple[str, float, float]]) -> str:
        after = self._finish(" ".join(word[0] for word in words)) if words else ""
        return f"{before} {after}".strip()
