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
| `SpeechPad-{VERSION}-offline-NVIDIA.exe` и все `.bin` рядом с ним | ≈3 ГБ | Для компьютера без интернета с видеокартой NVIDIA. Скачайте все файлы в одну папку и запустите `.exe` |

Обновления одинаковы для всех вариантов.
"""
    )
    print("\n".join(f"- {item}" for item in notes))
    print((ROOT / "packaging/tested.md").read_text(encoding="utf-8"))
