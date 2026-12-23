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
        f"**Скачайте `SpeechPad-{VERSION}-setup.exe`.** Модель (≈0,8 ГБ) программа загрузит сама при первом запуске.\n"
    )
    print("\n".join(f"- {item}" for item in notes))
    print((ROOT / "packaging/tested.md").read_text(encoding="utf-8"))
