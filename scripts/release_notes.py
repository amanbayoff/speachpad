"""Print the text of the release page."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]

if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    from speechpad import VERSION

    notes = json.loads((ROOT / "speechpad/changelog.json").read_text(encoding="utf-8"))[VERSION]
    print(
        f"""**Какой файл скачать**

| Файл | Размер | Для кого |
|---|---|---|
| `SpeechPad-{VERSION}-setup.exe` | ≈60 МБ | Обычный вариант: модель загрузится из интернета при первом запуске |
| `SpeechPad-{VERSION}-offline-CPU.exe` | ≈0,9 ГБ | Для компьютера без интернета, подходит любому. Модель внутри |
| `SpeechPad-{VERSION}-offline-NVIDIA.exe` **и** `SpeechPad-{VERSION}-offline-NVIDIA.bin` | ≈2,8 ГБ вместе | Для компьютера без интернета с видеокартой NVIDIA. Нужны оба файла |

**Как установить вариант NVIDIA**

1. Скачайте оба файла: `.exe` и `.bin`. Не переименовывайте их.
2. Положите их в одну папку. Для компьютера без интернета скопируйте оба файла на флешку.
3. Запустите `.exe`. Файл `.bin` открывать не нужно: установщик сам найдёт и проверит его.
4. Если появится окно SmartScreen, нажмите «Подробнее → Выполнить в любом случае».
5. После установки оба файла можно удалить.

Остальные варианты — это один файл: скачайте и запустите его. Обновления одинаковы для всех вариантов.
"""
    )
    print("\n".join(f"- {item}" for item in notes))
    print((ROOT / "packaging/tested.md").read_text(encoding="utf-8"))
