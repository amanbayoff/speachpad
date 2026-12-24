# SpeechPad: Claude uchun qo'llanma

Windows uchun oflayn diktovka dasturi (o'zbek, qozoq, rus va yana 18 til). Foydalanuvchi dasturchi emas: natijani o'zi o'rnatib sinaydi.
Foydalanish yo'riqnomasi `README.md` da, versiyalar tarixi `speechpad/changelog.json` da.

## Ish tartibi (foydalanuvchi bilan kelishilgan)

1. O'zgarishni ishchi branchda qil. Versiyani va changelog'ni yangila (pastga qarang), testlarni o'tkaz, commit va push qil.
2. Push `build` workflow'ini ishga tushiradi: haqiqiy Windows'da yig'adi, o'rnatadi va sinaydi. **Reliz chiqarmaydi.**
3. Hamma qadam o'tsa, foydalanuvchiga yig'ish sahifasi havolasini ber. U pastdagi `SpeechPad-setup` (yoki `SpeechPad-offline-CPU`, `SpeechPad-offline-NVIDIA`) artifact'ini (30 kun turadi) eskisining ustiga o'rnatib sinaydi. Nima o'zgargani va nimani sinash kerakligini yoz.
4. Foydalanuvchi xato aytsa, 1-qadamga qayt.
5. **Relizni faqat foydalanuvchi sinab ko'rib, shu versiya uchun aniq "relizga chiqar" deganidan keyin chiqar.** Eski ruxsat yangi versiyaga o'tmaydi.
6. Relizdan keyin `main` ga qo'shishni so'ra: yangi sessiya `main` dan boshlanadi. Tugallanmagan ish boshqa branchda qolsa, foydalanuvchiga branch nomini ayt.

## Qoidalar

- Foydalanuvchi tilida (o'zbekcha), qisqa javob ber, avval natijani ayt. Katta ishdan oldin 3 qatorli reja berib, rozilik ol. Muhim narsa noaniq bo'lsa, tavsiya qilingan variantli bitta qisqa savol ber.
- Sinalmagan narsani "ishlaydi" dema. Nima sinalgan va nima sinalmaganini ajratib yoz.
- Xato chiqsa: oxirgi ishlagan commit bilan solishtir, sababini aniqla, keyin tuzat. 3 urinishda tuzalmasa, to'xtab ayt. Tarixni o'chirma, kerak bo'lsa `git revert`.
- Model, katta fayllar, token, parol va foydalanuvchining ovoz yozuvlari git'ga qo'shilmaydi. Repo ochiq: shaxsiy ma'lumot yozma.
- Dastur interfeysi va changelog ruscha, kod va izohlar inglizcha, README o'zbekcha.
- Optimizatsiya muhim: bo'sh turganda CPU 0 %, ortiqcha kutubxona yo'q. PyTorch qo'shilmaydi.
- Uchta installer bor: `-setup` (modelsiz, uni dastur o'zi yuklaydi), `-offline-CPU` va `-offline-NVIDIA` (model ichida, internetsiz kompyuterlar uchun). Hammasi bitta `packaging/setup.iss` dan yig'iladi, dastur bir xil. Yangilanish hammasida delta bo'lib qoladi va modelga tegmaydi.

## Versiya va reliz

- Versiya uch joyda: `speechpad/__init__.py`, `pyproject.toml`, `speechpad/changelog.json` (eng yangisi tepada). Changelog foydalanuvchiga "Что нового" oynasida chiqadi, sodda yoz.
- `packaging/tested.md` reliz sahifasiga qo'shiladi: faqat haqiqatan sinalganini yoz.
- Reliz (ruxsatdan keyin): birinchi qatori `Release v1.2.3` bo'lgan commit'ni push qil. Workflow hamma sinovdan keyin relizni va tegni o'zi yaratadi. `git push` bilan teg yuborish bulut sessiyasida 403 beradi.
- `main` ga `git merge --no-ff` bilan `Merge …` xabarli commit qil. Oxirgi commit `Release v…` bo'lsa, workflow mavjud relizni qayta chiqarmoqchi bo'ladi.
- Relizdan keyin tekshir: `releases/latest/download/manifest.json` yangi versiyani ko'rsatsin va undagi hamma havola ochilsin.
- `models-v1` va `update-files` prerelizlarini o'chirma va oddiy relizga aylantirma: dastur model va yangilanishlarni shu yerdan oladi, "latest" esa doim dastur relizi bo'lishi kerak.
- Faqat `.md` o'zgarsa, workflow ishlamaydi.

## Kod xaritasi

- `speechpad/app.py`: boshqaruvchi (yozish, natija, xotira, sozlamalar). `speechpad/__main__.py`: ishga tushish, bitta nusxa.
- `speechpad/engine/`: model alohida jarayonda (`client.py` dastur tomoni, `worker.py` jarayon ichi, `asr.py`, `vad.py`, `gpu.py`, `media.py`). Bu jarayonga Qt oynalari kirmaydi.
- `speechpad/text/`: ovozli buyruqlar, lotin/kirill. `speechpad/win/`: global tugma, matn qo'yish, Windows bilan birga ishga tushish.
- `speechpad/ui/`: oynalar (`window.py`, `pages.py`, `settings_pages.py`, `dialogs.py`, `widgets.py`, `theme.py`). `frame.py`: o'z title bar'imiz (Windows ramkasi ostida qoladi).
- `packs.py` (model va GPU paketlari, sha256), `net.py` (yuklash), `updater.py` (delta), `recovery.py` (uzilgan yangilanishni qaytarish), `history.py`, `config.py`.
- `packaging/`: PyInstaller, Inno Setup. `scripts/windows_test.py`: o'rnatilgan dasturni Windows'da sinaydi.
- Foydalanuvchi ma'lumoti: `%LOCALAPPDATA%\SpeechPad`. Dastur: `%LOCALAPPDATA%\Programs\SpeechPad`.

## Mahalliy sinov (Linux)

```bash
apt-get install -y libegl1 libgl1 libportaudio2 ffmpeg
python3.12 -m venv /tmp/v && /tmp/v/bin/pip install -q $(/tmp/v/bin/python -c "import tomllib;print(*[d.split(';')[0] for d in tomllib.load(open('pyproject.toml','rb'))['project']['dependencies'] if 'win32\'' not in d or '!=' in d])") pytest ruff
/tmp/v/bin/python scripts/fetch_assets.py
export QT_QPA_PLATFORM=offscreen PYTHONPATH=.
/tmp/v/bin/ruff check . && /tmp/v/bin/ruff format --check . && /tmp/v/bin/python -m pytest -q
# Butun dasturni soxta mikrofon bilan yurgizib, rasmlarini saqlash (model ≈0,8 GB):
export SPEECHPAD_MODELS=/tmp/models SPEECHPAD_DATA=/tmp/data; mkdir -p /tmp/data
/tmp/v/bin/python -c "from speechpad import packs; packs.install(packs.BASE)"
ffmpeg -v error -y -i tests/uzbek.ogg -ar 16000 -ac 1 /tmp/mic.wav
SPEECHPAD_FAKE_MIC=/tmp/mic.wav /tmp/v/bin/python scripts/screens.py /tmp/shots speechpad/assets/sample.ogg
```

Windows natijasi: `gh api repos/amanbayoff/speachpad/actions/jobs/<id>/logs`. `PASS`/`FAIL` qatorlariga qara; `PICTURE <nom> <base64>` qatorlari ekran suratlari (JPEG), interfeys o'zgarsa ularni ochib ko'r.

## Tuzoqlar (bir marta vaqt ketgan)

- PySide6 `nativeEventFilter` dagi `message` doim `False`: `if message` yozma, `int(message)` ishlat.
- `onnxruntime-gpu` 1.26.0 va CUDA 12 ataylab tanlangan: eski videokartalar uchun. Yangilasang, `packs.py` dagi GPU paketi ham mos bo'lsin.
- Model uchun til tanlovi faqat maslahat, qat'iy filtr emas.
- Modellar mustaqil: faqat GPU paketi bo'lsa ham dastur ishlashi kerak (`engine.model_ready`, `gpu_only`). Kichik fayllar ikkala paketda umumiy, `packs.remove` ularni saqlaydi.
- Dialog (modal) ochiq paytda xabarni asosiy oynada ko'rsatma, orqada qoladi: `app.notice` alohida oynada, ekran pastida chiqadi.
- GitHub relizidagi har bir fayl 2 GiB dan kichik bo'lishi shart, NVIDIA varianti eng kuchli 7z siqishda ham ≈2,5 GB. Shuning uchun u ikki fayl: `.exe` (dastur va CUDA) va `.bin` (fp16 modelning o'zi, `setup.iss` sha256 ni tekshiradi).
- Ovoz fayli matndan ≈0,2 s keyin saqlanadi.
- Uninstall `{app}` papkasini butunlay o'chirmasin: foydalanuvchi begona fayllari bor papkani tanlagan bo'lishi mumkin.
- Yangi xavfsizlik teshigi topilsa, testini `tests/test_attacks.py` ga qo'sh.

## Hali sinalmagan

NVIDIA videokarta (tezlik, VRAM; `gpu.py` dagi `REQUIRED_VRAM` taxminiy), haqiqiy mikrofon, Windows 11 ning o'zi, foydalanuvchining o'z ovozi. Sinalgach, shu bo'limni yangila.
