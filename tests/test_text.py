import pytest

from speechpad.languages import LANGUAGES, guess_language
from speechpad.text.commands import DEFAULT_COMMANDS, apply_commands, apply_dictionary
from speechpad.text.translit import cyrillic_to_latin, latin_to_cyrillic, new_to_old, old_to_new

ALL = ["uz", "ru", "kk"]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("O'zbekiston, g'alaba, shahar, choy", "Özbekiston, ğalaba, şahar, çoy"),
        ("SHAHAR Shahar Oʻgʻil", "ŞAHAR Şahar Öğil"),
        ("Is'hoq ma'no san'at", "Ishoq ma'no san'at"),
    ],
)
def test_old_new(old, new):
    assert old_to_new(old) == new
    assert old_to_new(new_to_old(new)) == new


@pytest.mark.parametrize(
    ("latin", "cyrillic"),
    [
        ("O'zbekiston", "Ўзбекистон"), ("yo'l", "йўл"), ("yaxshi", "яхши"), ("Yevropa", "Европа"),
        ("ekin", "экин"), ("ma'no", "маъно"), ("SHAHAR", "ШАҲАР"), ("choy", "чой"), ("yil", "йил"),
        ("she'r", "шеър"), ("yulduz", "юлдуз"), ("poeziya", "поэзия"), ("kecha", "кеча"),
    ],
)  # fmt: skip
def test_cyrillic_round_trip(latin, cyrillic):
    assert latin_to_cyrillic(latin) == cyrillic
    assert cyrillic_to_latin(cyrillic) == latin


def test_cyrillic_details():
    assert latin_to_cyrillic("sentabrda oktabr") == "сентябрьда октябрь"
    assert latin_to_cyrillic("Özbekça şahar") == "Ўзбекча шаҳар"
    assert latin_to_cyrillic("Is'hoq") == "Исҳоқ"
    assert cyrillic_to_latin("Исҳоқ объект") == "Is'hoq obyekt"


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("Salom. Yangi qator. Qalaysiz?", "Salom.\nQalaysiz?"),
        ("Salom dunyo, nuqta, yaxshimisiz", "Salom dunyo. Yaxshimisiz"),
        ("Ro'yxat ikki nuqta olma vergul nok", "Ro'yxat: olma, nok"),
        ("Привет, новая строка, как дела вопросительный знак", "Привет\nКак дела?"),
        ("Сәлем нүкте жаңа жол қалайсың", "Сәлем.\nҚалайсың"),
        ("Моя точка зрения такая точка", "Моя точка зрения такая."),
        ("Точка", "."),
        ("Yangi qator.", "\n"),
        ("Bu nuqtai nazar", "Bu nuqtai nazar"),
    ],
)
def test_insert_commands(said, expected):
    assert apply_commands(said, DEFAULT_COMMANDS, ALL, True) == (expected, None)


def test_standalone_commands():
    assert apply_commands("O‘chir.", DEFAULT_COMMANDS, ALL, True) == ("", "undo")
    assert apply_commands("Көшіру", DEFAULT_COMMANDS, ALL, True) == ("", "copy")
    assert apply_commands("Chiroqni o'chir", DEFAULT_COMMANDS, ALL, True) == ("Chiroqni o'chir", None)
    assert apply_commands("удали", DEFAULT_COMMANDS, ["uz"], False) == ("удали", None)


def test_dictionary():
    entries = [{"heard": "speech pad", "write": "SpeechPad"}, {"heard": "ali", "write": "Ali"}]
    assert apply_dictionary("speech pad va ali, alisher", entries) == "SpeechPad va Ali, alisher"


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("Bugun yangi vazifalarni bajarishni boshlaymiz.", "uz"),
        ("Бүгін ауа райы өте жақсы. Жұмысымызды бастайық.", "kk"),
        ("Добрый день. Это тест распознавания речи.", "ru"),
        ("The weather is very good today.", "en"),
        ("Бүгүн аба ырайы жакшы болду, бирок кечинде муздак.", "ky"),
        ("Das ist nicht mein Haus, aber es ist schön.", "de"),
        ("Bu gün hava çox yaxşıdır və mən evdəyəm.", "az"),
        ("Сёння вельмі добрае надвор'е, і мы ідзём у парк.", "be"),
        ("Имрӯз ҳаво хеле хуб аст.", "tg"),
        ("დღეს კარგი ამინდია", "ka"),
    ],
)
def test_guess_language(text, lang):
    assert guess_language(text, list(LANGUAGES)) == lang


def test_short_text_prefers_enabled():
    assert guess_language("Salom", ["uz", "ru"]) == "uz"
    assert guess_language("Да", ["uz", "kk", "ru"]) in ("ru", "kk")
