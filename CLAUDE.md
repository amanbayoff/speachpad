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

- Foydalanuvchi tilida (o'zbekcha), qisqa javob ber, avval natijani ayt.
- Token tejash (foydalanuvchi bilan kelishilgan):
  - Katta ish (yangi funksiya, dizayn, yangi kutubxona) oldidan 3 qatorli reja berib, rozilik ol. Xato tuzatish va kichik ishni so'ramay qil, commit va push ham.
  - Kichik noaniqlikni o'zing hal qil va hisobotda ayt. Faqat muhim qaror uchun tavsiya variantli bitta qisqa savol ber.
  - Hisobot: natija, sababi 1-2 gap, nimani sinash kerak.
  - Ekran suratlaridan faqat o'zgargan oynaning 1-2 tasini och.
  - Web qidiruv faqat ishonching komil bo'lmasa, qisqa. Subagent ishlatma.
- Sinalmagan narsani "ishlaydi" dema. Nima sinalgan va nima sinalmaganini ajratib yoz.
- Xato chiqsa: oxirgi ishlagan commit bilan solishtir, sababini aniqla, keyin tuzat. 3 urinishda tuzalmasa, to'xtab ayt. Tarixni o'chirma, kerak bo'lsa `git revert`.
- Model, katta fayllar, token, parol va foydalanuvchining ovoz yozuvlari git'ga qo'shilmaydi. Repo ochiq: shaxsiy ma'lumot yozma.
- Dastur interfeysi rus, o'zbek va qozoq tilida, changelog ruscha, kod va izohlar inglizcha, README o'zbekcha.
- Optimizatsiya muhim: bo'sh turganda CPU 0 %, ortiqcha kutubxona yo'q. PyTorch qo'shilmaydi.
- Uchta installer bor: `-setup` (modelsiz, uni dastur o'zi yuklaydi), `-offline-CPU` va `-offline-NVIDIA` (model ichida, internetsiz kompyuterlar uchun). Hammasi bitta `packaging/setup.iss` dan yig'iladi, dastur bir xil. Yangilanish hammasida delta bo'lib qoladi va modelga tegmaydi.

## Versiya va reliz

- Versiya to'rt joyda: `speechpad/__init__.py`, `pyproject.toml`, `tray/Cargo.toml` (va `cargo check` yangilaydigan `Cargo.lock`), `speechpad/changelog.json` (eng yangisi tepada). Changelog foydalanuvchiga "Что нового" oynasida chiqadi, sodda yoz.
- `packaging/tested.md` reliz sahifasiga qo'shiladi: faqat haqiqatan sinalganini yoz.
- Reliz (ruxsatdan keyin): birinchi qatori `Release v1.2.3` bo'lgan commit'ni push qil. Workflow hamma sinovdan keyin relizni va tegni o'zi yaratadi. `git push` bilan teg yuborish bulut sessiyasida 403 beradi.
- `main` ga `git merge --no-ff` bilan `Merge …` xabarli commit qil. Oxirgi commit `Release v…` bo'lsa, workflow mavjud relizni qayta chiqarmoqchi bo'ladi.
- Relizdan keyin tekshir: `releases/latest/download/manifest.json` yangi versiyani ko'rsatsin va undagi hamma havola ochilsin.
- `models-v1` va `update-files` prerelizlarini o'chirma va oddiy relizga aylantirma: dastur model va yangilanishlarni shu yerdan oladi, "latest" esa doim dastur relizi bo'lishi kerak.
- Faqat `.md` o'zgarsa, workflow ishlamaydi.

## Kod xaritasi

- `speechpad/app.py`: boshqaruvchi (yozish, natija, xotira, sozlamalar). `speechpad/__main__.py`: ishga tushish, bitta nusxa.
- `speechpad/engine/`: model alohida jarayonda (`client.py` dastur tomoni, `worker.py` jarayon ichi, `asr.py`, `vad.py`, `gpu.py`, `media.py`). Bu jarayonga Qt oynalari kirmaydi.
- Fon dasturi `tray/` (Rust, `speechpad-tray.exe`): SpeechPad `unload_minutes` davomida ishlatilmasa butunlay yopiladi, belgi, menyu, tugmalar va mikrofonni shu dastur ushlaydi. Tugma bosilsa darhol yozadi, `SpeechPad.exe --handoff <token>` ni ochadi va davom etayotgan yozuvni pipe orqali beradi. Python tomoni: `win/tray.py` (`Handoff`, `Successor`), `app.take_over`, `app.used`/`may_rest`, `window._rest`. Ikkalasi hech qachon birga belgi yoki tugma ushlamaydi. Fayl yo'q bo'lsa, eski usul (Qt belgisi) ishlaydi. Matn, tugma va standart sozlamalar `tray/data.json` da: `scripts/tray_data.py` yaratadi, qo'lda o'zgartirma.
- `computer.py`: kuchsiz kompyuterni aniqlash va birinchi sozlamalar. `trouble.py`: jarayon nega ishga tushmaganini tushuntirish.
- Uyg'otish so'zi: `wake_words.py` (so'zni tekshirish, model bo'laklari), `engine/wake.py` (dastur tomoni), `engine/listener.py` (tinglash jarayoni: ovoz balandligi → VAD → sherpa-onnx KWS; Qt va ASR modeli yo'q). Model `packs.WAKE`, installerga kirmaydi. Testi: `SPEECHPAD_WAKE_TEST_MODELS`.
- `speechpad/text/`: ovozli buyruqlar, fragmentlar (`snippets.py`), parazit so'zlar (`fillers.py`), lug'at fayli (`wordlist.py`), lotin/kirill. `speechpad/win/`: global tugmalar, matn qo'yish, ovozni pasaytirish (`volume.py`), API kaliti (`secret.py`), Windows bilan birga ishga tushish.
- `speechpad/i18n.py`, `translations.json`: interfeys tillari. Koddagi ruscha matn tarjima kaliti: `tr("… {name}", name=…)`, f-string yozilmaydi. Yangi matnga o'zbek lotin va qozoqcha tarjima qo'sh (kirill o'zi hosil bo'ladi). Yetishmaganini `scripts/interface_texts.py` ko'rsatadi.
- `files.py`: fayllar navbati, `player.py`: ijro, `export.py`: formatlar.
- Aqlli formatlash (oflayn, odatda o'chiq): `speechpad/smart/`: `prompts.py` (ko'rsatma), `plan.py` (matnni o'qish, qaysi so'zni tashlash mumkin), `markup.py` (javobni tekshirish, HTML va oddiy matn), `engine.py` (model jarayoni, qurilma tanlash), `service.py` (navbat, videokartadan protsessorga o'tish). Model jarayoni `formatter/` (C++, llama.cpp, port ochmaydi, stdin/stdout): `guide.h` modelga faqat aytilgan so'zlarni yozdiradi, uning qoidasi `markup.py` tekshiruviga mos bo'lishi shart (`tests/format/walk.cpp`). `format.yml` uni Windows'da yig'adi, commit xabarida `[publish engine]` bo'lsa `models-v1` ga qo'yadi. Chiqqan fayl o'zgarmaydi: yangi yig'ish uchun `NUMBER` ni oshir va `packs.SMART` ni yangila. Modelni `scripts/make_format_model.py` kichraytiradi (keraksiz lug'at). Sifat, tezlik va qo'shilmagan "Qayta yozish" uslubi: `tests/format/README.md`, o'lchash: `scripts/format_bench.py`. Tarjima, tuzatish va uslub ichki modelda sinalgan (`scripts/tasks_bench.py`), talabdan o'tmagan: qayta sinama, model almashsagina.
- Belgilangan matn (1.5.6): `selection.py`: Ctrl+C bilan ol, o'zgartir, qo'y. Qadamlari generator, taymer faqat ish paytida yuradi, oynani kuttirmaydi. Formatlash, alifbo, registr (`text/change.py`) va "formatla" buyrug'i (`commands.COMMANDS_VERSION` eski ro'yxatga bir marta qo'shadi) shundan o'tadi. Tugmalar `win/hotkey.py` dagi `SELECTED` da, fon dasturida `errand()`: mikrofon yoqilmaydi.
- `smart/ready.py`: yozib bo'lingan matn (abzas, ro'yxat, belgilari saqlanadi, chegara `LEAST`/`MOST`). `smart/batch.py`: fonda bo'laklab formatlash (Конвертер, tarix, fayllar), diktovka doim undan oldin. Testlari: `tests/test_selection.py`, `test_ready.py`, `test_batch.py`, Windows'da `selected` va `texts` qadamlari.
- Menyu (1.6.0): `actions.py` (hamma amal, tartibi, yashirish, o'z amallari), `assist.py` (matnni olish, ochish, bajarish), `ui/palette.py` (oyna), `ui/menu_page.py`. Matn menyudan **oldin** olinadi, chunki oyna fokusni oladi. Amal ikki turdan biri: `OFFLINE` (tarmoqqa chiqmaydi, `test_offline_actions_open_no_connection` soketni taqiqlab tekshiradi) yoki `ONLINE`. Biridan ikkinchisiga o'tish yo'q.
- SI (1.6.0): `connections.py` (ulanishlar, kalit, eskisini ko'chirish), `win/secret.py` (har ulanishga alohida kalit, manzil bilan birga), `tasks.py` (topshiriqlar, tillar, chegaralar), `long_text.py` (bo'laklash), `ai.py` (bitta so'rov, bekor qilish), `works.py` (ketma-ket so'rovlar, diktovka oldin), `talk.py` va `ui/answer.py` (javob oynasi), `ui/ai_page.py` (ikki qismli sahifa). Fayllar va Tarix ham shu oynadan foydalanadi (`assist.read`). Diktovkaga SI faqat "Сказать и перевести" yoki `ai_auto` bilan tegadi (`app.start_recording(task=…)`). Testlari: `tests/test_menu.py`, `test_ai.py`, `test_attacks.py`, Windows'da `menu` qadami (ichida soxta servis).
- `text/learn.py`: qo'lda tuzatilgan so'zni lug'atga taklif qilish (`app.learn`, `answer_lesson`, `LessonBar`).
- `speechpad/ui/`: oynalar (`window.py`, `pages.py`, `files_page.py`, `settings_pages.py`, `list_pages.py` (ro'yxatli sozlamalar), `dialogs.py`, `widgets.py`, `theme.py`). `frame.py`: o'z title bar'imiz (Windows ramkasi ostida qoladi).
- `watch.py`: oyna qotsa yoki kutubxona yiqilsa, joyini `crash.log` ga yozadi. Oyna oqimida boshqa dastur, drayver yoki diskni cheksiz kutadigan ish qilma.
- Yengil model (`packs.LITE`, sozlama `model`): `scripts/make_lite_model.py` fp16 modeldan yasaydi, `models.yml` uni `models-v1` ga qo'yadi. Vaznlari alohida `.data` faylda (mmap), `packs.py` dagi sha256 o'zgarsa, eski dasturlar uchun nomi ham o'zgarsin.
- `engine/mapped.py`: model yonida `.mapped` fayl yasaydi, vaznlar asl `.onnx` faylning ichidan mmap bilan o'qiladi (o'z xotirasi ≈1160 o'rniga ≈220 MB). Yasalmasa, eski usulda yuklanadi.
- `preview.py`: gapirayotganda ko'rinadigan matn. Natijaga, tarixga va qo'yishga aloqasi yo'q. O'lchash: `scripts/preview_bench.py <audio>`.
- `packs.py` (model va GPU paketlari, sha256), `net.py` (yuklash), `updater.py` (delta), `recovery.py` (uzilgan yangilanishni qaytarish), `history.py`, `config.py`.
- `packaging/`: PyInstaller, Inno Setup. `scripts/windows_test.py`: o'rnatilgan dasturni Windows'da sinaydi.
- Foydalanuvchi ma'lumoti: `%LOCALAPPDATA%\SpeechPad`. Dastur: `%LOCALAPPDATA%\Programs\SpeechPad`.

## Mahalliy sinov (Linux)

Muhitning setup script'i kutubxonalarni `/opt/speechpad-venv` ga o'rnatadi: qayta o'rnatma. Papka yo'q bo'lsagina:

```bash
apt-get install -y libegl1 libgl1 libportaudio2 ffmpeg
python3.12 -m venv /opt/speechpad-venv && /opt/speechpad-venv/bin/pip install -q $(python3.12 -c "import tomllib;print(*[d.split(';')[0] for d in tomllib.load(open('pyproject.toml','rb'))['project']['dependencies'] if 'win32\'' not in d or '!=' in d])") pytest ruff
/opt/speechpad-venv/bin/python scripts/fetch_assets.py
```

Sinov:

```bash
export QT_QPA_PLATFORM=offscreen PYTHONPATH=.
/opt/speechpad-venv/bin/ruff check . && /opt/speechpad-venv/bin/ruff format --check . && /opt/speechpad-venv/bin/python -m pytest -q
# Butun dasturni soxta mikrofon bilan yurgizib, rasmlarini saqlash (model ≈0,8 GB):
export SPEECHPAD_MODELS=/tmp/models SPEECHPAD_DATA=/tmp/data; mkdir -p /tmp/data
/opt/speechpad-venv/bin/python -c "from speechpad import packs; packs.install(packs.BASE)"
ffmpeg -v error -y -i tests/uzbek.ogg -ar 16000 -ac 1 /tmp/mic.wav
SPEECHPAD_FAKE_MIC=/tmp/mic.wav /opt/speechpad-venv/bin/python scripts/screens.py /tmp/shots speechpad/assets/sample.ogg
```

Fon dasturi (`apt-get install -y mingw-w64; rustup target add x86_64-pc-windows-gnu`):

```bash
cd tray && cargo fmt --check && cargo test && cargo clippy --all-targets -- -D warnings && cargo clippy --target x86_64-pc-windows-gnu -- -D warnings
```

Windows natijasi (logni to'liq o'qima, `PICTURE` qatorlari juda katta):

```bash
gh api repos/amanbayoff/speachpad/actions/jobs/<id>/logs | grep -v 'PICTURE ' | grep -E 'PASS|FAIL|##\[error\]|Error|Traceback'
```

Kam bo'lsa, xato atrofini och. `PICTURE <nom> <base64>` qatorlari ekran suratlari (JPEG): faqat interfeys o'zgarganda, kerakli suratni faylga chiqarib ko'r.

## Tuzoqlar (bir marta vaqt ketgan)

- PySide6 `nativeEventFilter` dagi `message` doim `False`: `if message` yozma, `int(message)` ishlat.
- `onnxruntime-gpu` 1.26.0 va CUDA 12 ataylab tanlangan: eski videokartalar uchun. Yangilasang, `packs.py` dagi GPU paketi ham mos bo'lsin.
- Model uchun til tanlovi faqat maslahat, qat'iy filtr emas.
- Modellar mustaqil: faqat GPU paketi bo'lsa ham dastur ishlashi kerak (`engine.model_ready`, `gpu_only`). Kichik fayllar ikkala paketda umumiy, `packs.remove` ularni saqlaydi.
- Dialog (modal) ochiq paytda xabarni asosiy oynada ko'rsatma, orqada qoladi: `app.notice` alohida oynada, ekran pastida chiqadi.
- GitHub relizidagi har bir fayl 2 GiB dan kichik bo'lishi shart, NVIDIA varianti eng kuchli 7z siqishda ham ≈2,5 GB. Shuning uchun u ikki fayl: `.exe` (dastur va CUDA) va `.bin` (fp16 modelning o'zi, `setup.iss` sha256 ni tekshiradi).
- Ovoz fayli matndan ≈0,2 s keyin saqlanadi.
- Interfeys tili o'zgarganda oynalar qayta yaratiladi: `app` signallariga lambda ulama, faqat metod. Aks holda o'chirilgan oyna signal oladi.
- Import qilingan sozlama `ai_*` ni o'zgartirmaydi: begona fayl matn qayerga yuborilishini hal qilmasin.
- Uninstall `{app}` papkasini butunlay o'chirmasin: foydalanuvchi begona fayllari bor papkani tanlagan bo'lishi mumkin.
- `sherpa-onnx` o'z `onnxruntime.dll` ini olib keladi: uni faqat tinglash jarayonida import qil, asosiy dvigatel bilan bir jarayonga qo'shma.
- Import qilingan sozlama `wake_*` va `smart_*` ni ham o'zgartirmaydi: begona fayl mikrofonni yoqmasin, model yuklatmasin.
- Qotishning isbotlangan sababi (1.5.2): `QClipboard` dan o'qish matnni so'ralgandagina beradigan (delayed rendering: Word, Excel, brauzer) va osilib qolgan dasturni cheksiz kutadi. Buferni faqat `desktop.clipboard_text`/`backup` orqali o'qi. Oyna qotganini Windows'da `IsHungAppWindow` bilan tekshir, `SendMessageTimeout` ko'rsatmaydi.
- `crash.log` dagi `Windows fatal exception: code 0x8001010d` yiqilish emas: COM uni o'zi ushlaydi, faulthandler baribir yozadi.
- `QTimer(timeout=signal)` ishlamaydi (signal chaqirilmaydi, xato faqat log'da): `signal.emit` ber.
- Windows quvurida katta xabar o'quvchini kutadi: testda bir oqimda yozib, keyin o'qima.
- Sinovda daqiqalarni soniyaga aylantirish: `SPEECHPAD_TEST_MINUTES_ARE_SECONDS`, fon dasturiga jonli soxta mikrofon: `SPEECHPAD_FAKE_MIC_LIVE`.
- Vulkan yuklovchisi administrator huquqida `VK_DRIVER_FILES` ni ko'rmaydi: CI'da lavapipe reyestrga yoziladi (`scripts/software_card.ps1`). llama.cpp dasturiy videokartani o'zi tashlab ketadi, sinovda `GGML_VK_VISIBLE_DEVICES=0` kerak.
- `windows_test.py` qadamlari bitta sozlama faylida ketma-ket ishlaydi: qadam o'zgartirgan sozlamasini oxirida, dastur yopilgach, qaytarsin. Aks holda keyingi qadam yiqiladi.
- Terminalga yangi qatorli matn qo'yma: har qatorni buyruq deb bajaradi (`app._type`).
- Belgilangan matnni faqat `selection.py` orqali ol: terminalga Ctrl+C yuborilsa, ishlayotgan dastur to'xtaydi, VS Code esa hech narsa belgilanmasa ham butun qatorni nusxalaydi. Nusxa kelganini bufer raqamidan (`desktop.clipboard_number`) bil.
- Ketma-ket qo'yishda foydalanuvchining buferi yo'qolmasin: `desktop.borrow`/`give_back` (`_Loan`) dan foydalan.
- Menyu va javob oynasini oldinga `desktop.bring` chiqaradi. Testda uni almashtirsang, dasturning o'z oynasi uchun chaqiruvini hisobga olma (Windows'da boshqacha ishlaydi).
- Menyu ochilgach ham nusxa kelishi kutiladi (`assist._looked` ikki marta chaqiriladi): yopilgan menyuni ikkinchi chaqiruv qayta ochmasin.
- `Dialog` ichida `self.bar` va `self.result` nomlari band: qayta ishlatilsa, Qt yiqiladi.
- SI kaliti faqat o'z manziliga ketadi: ulanish manzili o'zgarsa, kalit ishlatilmaydi (`connections.key_of`). Belgilangan matn har doim `ai.wrap` bilan ma'lumot sifatida yuboriladi.
- `guess_language` o'zbek kirillini tatarcha deb o'ylaydi: `tasks._spoken` dan foydalan.
- Profilga yangi maydon qo'shsang, `config.clean` da eski qatorlarni to'ldir: aks holda `_rows` butun ro'yxatni rad etadi.
- Yangi xavfsizlik teshigi topilsa, testini `tests/test_attacks.py` ga qo'sh.

## Hali sinalmagan

aqlli formatlash haqiqiy videokartada (faqat dasturiy Vulkan, lavapipe bilan sinalgan; `engine.py` dagi `MODEL_VRAM` taxminiy) va Word'da (HTML buferda tekshirilgan), belgilangan matn haqiqiy Word, brauzer, VS Code va Telegram'da (faqat oddiy matn maydoni va konsol bilan sinalgan), formatlangan DOCX'ni Word'ning o'zida ochish, NVIDIA videokarta (tezlik, VRAM; `gpu.py` dagi `REQUIRED_VRAM` taxminiy), haqiqiy mikrofon (fon dasturining WASAPI yozuvi faqat bir martalik VB-CABLE bilan sinalgan), uyg'otish so'zi haqiqiy ovozda (faqat sintez ovozi bilan sinalgan), haqiqiy ovoz kartasida ovozni pasaytirish va fayl tinglash (CI'da faqat bir martalik VB-CABLE virtual kartasi bilan o'tgan, `tests/test_windows.py`; Scream drayveri osilib qoladi), haqiqiy Ollama va OpenAI (faqat soxta mahalliy servis bilan), menyu haqiqiy Word, brauzer va Telegram ustida (faqat oddiy matn maydoni va konsol bilan), Windows 11 ning o'zi, foydalanuvchining o'z ovozi, haqiqiy 2 GB RAM'li kompyuter va sekin HDD (faqat dvigatelning ish xotirasi 450 MB ga cheklab sinalgan: `windows_test.py soak`, `SOAK_LIMIT_MIB`). Diarizatsiya (kim gapirgani) qo'shilmagan: uz/kk uchun tekshirilgan tayyor ONNX paket yo'q. Sinalgach, shu bo'limni yangila.
