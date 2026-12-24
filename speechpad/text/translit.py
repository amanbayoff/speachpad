"""Uzbek alphabets: old Latin (o' g' sh ch), new Latin (ö ğ ş ç) and Cyrillic."""

import re

_APOSTROPHE = "'ʻʼ‘’`´"
_ANY = f"[{_APOSTROPHE}]"
_WORD = re.compile(rf"[^\W\d_]+(?:{_ANY}[^\W\d_]+)*{_ANY}?")

_OLD_NEW = [("o'", "ö"), ("g'", "ğ"), ("sh", "ş"), ("ch", "ç")]

_LAT_CYR = {
    "o'": "ў", "g'": "ғ", "sh": "ш", "ch": "ч", "yo": "ё", "yu": "ю", "ya": "я", "ye": "е",
    "a": "а", "b": "б", "c": "ц", "d": "д", "e": "е", "f": "ф", "g": "г", "h": "ҳ", "i": "и", "j": "ж",
    "k": "к", "l": "л", "m": "м", "n": "н", "o": "о", "p": "п", "q": "қ", "r": "р", "s": "с", "t": "т",
    "u": "у", "v": "в", "w": "в", "x": "х", "y": "й", "z": "з", "'": "ъ",
}  # fmt: skip
_CYR_LAT = {
    "ў": "o'", "ғ": "g'", "ш": "sh", "ч": "ch", "ё": "yo", "ю": "yu", "я": "ya", "щ": "sh", "ъ": "'", "ь": "",
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "j", "з": "z", "и": "i", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "x", "ц": "ts", "қ": "q", "ҳ": "h", "э": "e", "ы": "i",
}  # fmt: skip
# Words where the simple letter rules give the wrong Cyrillic spelling (stems, checked as prefixes).
_CYR_STEMS = {
    "sentabr": "сентябрь", "oktabr": "октябрь", "noyabr": "ноябрь", "dekabr": "декабрь", "yanvar": "январь",
    "fevral": "февраль", "aprel": "апрель", "iyun": "июнь", "iyul": "июль", "sirk": "цирк", "sex": "цех",
}  # fmt: skip
_VOWELS_CYR = "аеёиоуўэюяы"


def _case_like(source: str, target: str, whole_upper: bool) -> str:
    if not source[:1].isupper():
        return target
    return target.upper() if whole_upper else target[:1].upper() + target[1:]


def _by_word(text: str, convert) -> str:
    def replace(match: re.Match) -> str:
        word = match.group()
        return convert(word, len(word) > 1 and word.isupper())

    return _WORD.sub(replace, text)


def old_to_new(text: str) -> str:
    """Convert old Uzbek Latin to new Uzbek Latin."""

    def convert(word: str, upper: bool) -> str:
        # In "Is'hoq" the apostrophe separates s and h, which are two sounds.
        word = re.sub(rf"([sS]){_ANY}([hH])", "\\1\0\\2", word)
        for old, new in _OLD_NEW:
            pattern = old[0] + _ANY if old[1] == "'" else old
            word = re.sub(pattern, lambda m, new=new: new.upper() if m.group()[0].isupper() else new, word, flags=re.I)
        return word.replace("\0", "")

    return _by_word(text, convert)


def new_to_old(text: str) -> str:
    """Convert new Uzbek Latin to old Uzbek Latin."""

    def convert(word: str, upper: bool) -> str:
        word = re.sub("([sS])([hH])", r"\1'\2", word)
        for old, new in _OLD_NEW:
            word = word.replace(new, old).replace(new.upper(), old.upper() if upper else old.capitalize())
        return word

    return _by_word(text, convert)


def latin_to_cyrillic(text: str) -> str:
    """Convert Uzbek Latin (old or new) to Uzbek Cyrillic."""

    def convert(word: str, upper: bool) -> str:
        word = re.sub(_ANY, "'", word)
        low = word.lower()
        for stem, cyrillic in _CYR_STEMS.items():
            if low.startswith(stem) and (stem != "sex" or low in ("sex", "sexi", "sexda", "sexlar")):
                head = _case_like(word, cyrillic, upper)
                rest = word[len(stem) :]
                if rest and head[-1] in "ьЬ" and low[len(stem)] in "aeiou":
                    head = head[:-1]
                return head + (convert(rest, upper) if rest else "")
        out, i = [], 0
        while i < len(word):
            pair, one = low[i : i + 2], low[i]
            if pair == "s'" and low[i + 2 : i + 3] == "h":  # Is'hoq
                out.append(_case_like(word[i], "с", upper))
                i += 2
                continue
            if pair == "yo" and low[i + 2 : i + 3] == "'":  # yo'l is y + o', not yo + '
                pair = ""
            # "Yevropa" keeps е, "yil" is й + и; "e" at the start or after a vowel is э.
            if pair in _LAT_CYR:
                source, target = word[i : i + 2], _LAT_CYR[pair]
                i += 2
            else:
                source, target = word[i], _LAT_CYR.get(one, one)
                if one == "e" and (not out or out[-1].lower() in _VOWELS_CYR):
                    target = "э"
                i += 1
            out.append(_case_like(source, target, upper))
        return "".join(out)

    if re.search("[öğşç]", text, re.I):
        text = new_to_old(text)
    return _by_word(text, convert)


def cyrillic_to_latin(text: str) -> str:
    """Convert Uzbek Cyrillic to old Uzbek Latin."""

    def convert(word: str, upper: bool) -> str:
        low, out = word.lower(), []
        for i, letter in enumerate(low):
            before = low[i - 1] if i else ""
            target = _CYR_LAT.get(letter, letter)
            if letter == "е" and (not before or before in _VOWELS_CYR or before in "ъь"):
                target = "ye"
            elif letter == "ц" and (not before or before not in _VOWELS_CYR):
                target = "s"
            elif letter == "ъ" and low[i + 1 : i + 2] in ("е", "ё", "ю", "я"):
                target = ""
            elif letter == "с" and low[i + 1 : i + 2] == "ҳ":
                target = "s'"
            out.append(_case_like(word[i], target, upper))
        return "".join(out)

    return _by_word(text, convert)
