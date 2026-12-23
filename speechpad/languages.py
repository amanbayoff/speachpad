"""The 21 languages of the model and a small guesser for already recognised text.

The model does not report which language it heard, so the language is guessed from
the letters and a few very common words. The guess is only used for the label in the
history and to decide whether the Uzbek alphabet setting applies.
"""

import re

LANGUAGES = {
    "uz": "Узбекский", "kk": "Казахский", "ru": "Русский", "en": "Английский",
    "az": "Азербайджанский", "hy": "Армянский", "ba": "Башкирский", "be": "Белорусский",
    "ka": "Грузинский", "es": "Испанский", "it": "Итальянский", "ky": "Киргизский",
    "de": "Немецкий", "nl": "Нидерландский", "pl": "Польский", "pt": "Португальский",
    "ro": "Румынский", "tg": "Таджикский", "tt": "Татарский", "tk": "Туркменский",
    "fr": "Французский",
}  # fmt: skip

_LATIN = {"uz", "en", "az", "es", "it", "de", "nl", "pl", "pt", "ro", "tk", "fr"}
_SCRIPT = {"hy": "\u0530-\u058f", "ka": "\u10a0-\u10ff\u2d00-\u2d2f"}

# Letters that point to a language, and letters it never uses.
_LETTERS = {
    "kk": ("әғқңұһ", ""), "ky": ("ңөү", "әғқұһҙҫҡҗ"), "ba": ("ҙҫҡғәһ", "құҗ"), "tt": ("җәңһ", "ғқұҙҫҡ"),
    "tg": ("ӣӯҷҳқғ", "ыщңөү"), "be": ("ў", "ищъ"), "ru": ("ыэщъ", "әғқңөұүһіўҙҫҡҗӣӯҷҳ"),
    "az": ("ə", "w"), "tk": ("ňýžä", "vqx"), "pl": ("łąęśźżćń", "qvx"), "ro": ("ășțâî", "qw"),
    "de": ("ßäöü", ""), "es": ("ñ¿¡", "w"), "pt": ("ãõç", "w"), "fr": ("çèêàùœ", ""),
    "it": ("òìù", "jkwxy"), "nl": ("", ""), "en": ("", "äöüßñçşğ"), "uz": ("", "wäößñ"),
}  # fmt: skip

_WORDS = {
    "uz": "va bu uchun bilan ham bir men siz biz edi emas kerak qilish deb shu ular lekin bor yo'q bo'lgan uni hozir",
    "en": "the and is of to in that it for you with are this was have not what we i a",
    "de": "der die das und ist nicht ich ein eine mit zu den von wir es sie auf für",
    "fr": "le la les et est de des un une que je vous nous pas dans pour il elle",
    "es": "el la los y es de que un una en no por con para se lo como está",
    "pt": "o a os e é de que um uma em não por com para se como está você",
    "it": "il la le e è di che un una in non per con si sono come questo",
    "nl": "de het een en is van dat niet ik je wij met voor op zijn te",
    "pl": "i w na z do nie to się jest że jak ale o po dla",
    "ro": "și în la de este nu o un să cu pe care din pentru",
    "az": "və bu bir üçün ilə də deyil mən siz biz var olan",
    "tk": "we bu bir üçin bilen hem däl men siz biz bar",
    "kk": "және бұл бір үшін мен бен да де емес біз сіз керек бар деп ол",
    "ky": "жана бул бир үчүн менен да эмес биз сиз керек бар деп ал",
    "ru": "и в не на что я с это как по но мы вы он она для",
    "tt": "һәм бу бер өчен белән да түгел без сез кирәк бар дип ул",
    "ba": "һәм был бер өсөн менән да түгел беҙ һеҙ кәрәк бар тип ул",
    "tg": "ва ин як барои бо ҳам нест мо шумо ман аст ки дар",
    "be": "і у не на што я з гэта як па але мы вы ён яна для",
}  # fmt: skip
_WORDS = {code: set(words.split()) for code, words in _WORDS.items()}
_APOSTROPHES = re.compile("[ʻʼ‘’`´]")


def guess_language(text: str, enabled: list[str]) -> str:
    """Return the most likely language of `text`, preferring the enabled ones on a tie."""
    low = _APOSTROPHES.sub("'", text.lower())
    letters = [c for c in low if c.isalpha()]
    if not letters:
        return enabled[0] if enabled else "ru"
    for code, block in _SCRIPT.items():
        if len(re.findall(f"[{block}]", low)) * 2 > len(letters):
            return code
    cyrillic = sum("\u0400" <= c <= "\u04ff" for c in letters) * 2 > len(letters)
    words = re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)*'?", low)

    def score(code: str) -> float:
        good, bad = _LETTERS[code]
        value = 2.0 * sum(w in _WORDS[code] for w in words)
        value += 1.5 * sum(low.count(c) for c in good) - 3.0 * sum(low.count(c) for c in bad)
        if code == "uz":
            value += 3.0 * len(re.findall("[og]'", low)) + 0.5 * len(re.findall("q(?!u)|lar|ning|ga ", low))
        return value + (1.0 if code in enabled else 0.0) - 0.01 * (enabled.index(code) if code in enabled else 30)

    pool = [c for c in LANGUAGES if c not in _SCRIPT and (c in _LATIN) != cyrillic]
    return max(pool, key=score)
