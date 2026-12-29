<p align="center">
  <img src="docs/icon.png" width="96" alt="SpeechPad">
</p>

<h1 align="center">SpeechPad</h1>

<p align="center">
  <a href="README.md">Русский</a> · <b>O'zbekcha</b>
</p>

Windows 11 uchun oflayn diktovka: tugmani bosasiz, gapirasiz, yana bosasiz — matn kursor turgan joyga yoziladi.
Asosiy tillar: **o'zbek, qozoq, rus** (jami 21 ta til). Ovozingiz kompyuterdan tashqariga chiqmaydi.
Interfeys rus, o'zbek (lotin va kirill) va qozoq tillarida.

![SpeechPad bosh oynasi](docs/screenshots/home.png)

## O'rnatish

1. [Oxirgi versiya](https://github.com/amanbayoff/speachpad/releases/latest) sahifasidan bitta variantni yuklab oling va `.exe` ni oching. Administrator huquqi kerak emas.

   | Fayl | Hajmi | Kimga |
   |---|---|---|
   | `SpeechPad-…-setup.exe` | ≈60 MB | internet bor: modelni dastur o'zi yuklaydi |
   | `SpeechPad-…-offline-CPU.exe` | ≈0,9 GB | internetsiz kompyuterga, har qandayiga mos: model ichida |
   | `SpeechPad-…-offline-NVIDIA.exe` **va** `SpeechPad-…-offline-NVIDIA.bin` | birga ≈2,8 GB | internetsiz, NVIDIA videokartali kompyuterga: ikkala fayl ham kerak |

   Uchala variant bir xil yangilanadi, model joyida qoladi.
2. Windows "SmartScreen" ogohlantirsa: **Подробнее → Выполнить в любом случае** (Windows tilidagi shu tugmalar). Dastur pullik sertifikat bilan imzolanmagan, shuning uchun bu oyna chiqadi.
3. Oddiy variantda dastur birinchi ochilishda modelni (≈0,8 GB, NVIDIA modeli ≈3,1 GB) o'zi yuklaydi, bittasi yetarli. Internet faqat shu payt kerak. Yuklash uzilsa, qolgan joyidan davom etadi. Sust kompyuter uchun **yengil model** (≈0,5 GB) ham bor: kam xotira oladi, lekin sekinroq taniydi. Uni birinchi ochilishda yoki **Настройки → Модели и память** bo'limida tanlang.
4. Mikrofon va tugmani tanlang, sinab ko'ring.

**NVIDIA oflayn variantini o'rnatish:**

1. Ikkala faylni ham yuklab oling: `.exe` va `.bin`. Nomini o'zgartirmang.
2. Ikkalasini bitta papkaga qo'ying. Internetsiz kompyuter uchun ikkalasini fleshkaga ko'chiring.
3. `.exe` ni oching. `.bin` ni ochish shart emas, installer uni o'zi topadi va butunligini tekshiradi.
4. O'rnatilgach, ikkala faylni o'chirsangiz bo'ladi.

**Talab:** 64-bitli Windows 10 (2004) yoki 11, 2 GB RAM (yengil model bilan; oddiy model uchun 4 GB va undan ko'p tavsiya etiladi), diskda 1,5 GB joy. Videokarta shart emas.

## Ishlatish

| Nima | Qanday |
|---|---|
| Yozishni boshlash va tugatish | `Ctrl+Alt+Space`. Tugma **Настройки → Горячие клавиши** bo'limida, usul (bosib-bosib yoki bosib turib gapirish) **Настройки → Диктовка** bo'limida o'zgaradi |
| Tugmasiz boshlash | **Настройки → Слово пробуждения**: yoqing va «Hey Speechbot» deng (pastga qarang) |
| Boshqa tilda yozish | **Горячие клавиши → Вторая клавиша записи**: masalan, asosiy tugma o'zbekcha, ikkinchisi ruscha |
| Oxirgi matnni yana qo'yish | **Горячие клавиши → Повторная вставка** ga tugma tanlang |
| Interfeys tili (rus, o'zbek lotin/kirill, qozoq) | **Настройки → Вид и запуск → Язык интерфейса** |
| Har dasturga alohida sozlama | **Настройки → Профили программ**: til, matn turi, o'zbek yozuvi, formatlash va qo'yish usuli (`Ctrl+V` yoki `Ctrl+Shift+V`) |
| Gapirayotganda musiqani pasaytirish | **Настройки → Микрофон и звук → Приглушать звук компьютера** |
| «Eee», «ну», «короче» ni olib tashlash | **Настройки → Языки и текст → Слова-паразиты**. Ro'yxatni o'zgartirsa bo'ladi |
| Yozishni bekor qilish | yozish paytida `Esc`: matn hech qayerga yozilmaydi |
| Gapirayotganda matnni ko'rish | yozish panelida kulrang qoralama chiqadi va o'zgarib turadi. Kursor turgan joyga faqat yakuniy matn yoziladi. **Настройки → Диктовка → Текст во время речи** da o'chiriladi |
| Yangi qator, nuqta, vergul | gap ichida ayting: "yangi qator", "nuqta", "vergul" / «новая строка», «точка» / «жаңа жол», «нүкте» |
| Oxirgi matnni o'chirish | alohida ayting: "o'chir" / «удали» / «өшір», yoki **Отменить последнее** |
| O'zbek yozuvi | eski lotin, yangi lotin (ö ğ ş ç) yoki kirill — **Настройки → Языки и текст** |
| Ism va atamalar | matndagi xato so'zni belgilab, **В словарь…** ni bosing. Hammasi: **Настройки → Команды и словарь** |
| Uzun matnni qisqa so'z bilan yozish | **Настройки → Команды и словарь → Фрагменты** da "manzil" so'ziga to'liq manzilingizni yozib qo'ying. Keyin faqat "manzil" deb ayting. Gap ichida aytilsa, oddiy so'z bo'lib qoladi. **Подставлять дату…** yoqilsa, matndagi `{{sana}}`, `{{vaqt}}` va `{{bufer}}` o'rniga sana, vaqt va nusxalangan matn yoziladi |
| Lug'atni faylga saqlash va yuklash | **Команды и словарь → Личный словарь**: TXT (`qanday taniladi = qanday yoziladi`) yoki CSV |
| Boshqa tilda qayta tanish | **История → Распознать заново** |
| Tarixni saralash va saqlash | **История**: til va sana bo'yicha tanlang, **Сохранить…** TXT yoki CSV qiladi |
| Tarixni tozalash | **История → Очистить историю** |
| Audio yoki videodan matn | **Файлы** bo'limiga bir yoki bir nechta faylni tashlang. So'zni bossangiz, o'sha joydan eshitiladi. TXT (vaqti bilan ham), DOCX, Markdown, SRT yoki VTT qilib saqlang |
| Istalgan dasturdagi tayyor matnni tartiblash | matnni belgilab, tugmangizni bosing: **Горячие клавиши → Выделенный текст → Отформатировать** (pastga qarang). Yoki alohida "formatla" deb ayting |
| Belgilangan matnning alifbosi yoki harf kattaligini almashtirish | o'sha joyda ikkita alohida tugma. Harf kattaligi Word'dagi Shift+F3 kabi aylanadi |
| Matn bilan hamma amal bitta tugmada | **Горячие клавиши → Меню** ga tugma tanlang, istalgan dasturda matnni belgilab bosing (pastga qarang) |
| Dastur ichida matn bilan ishlash | **Конвертер**: o'zbek yozuvlari, formatlash, harf kattaligi, formati bilan nusxalash |
| Oxirgi natijani tuzatish | **Главная** sahifasida matnni bosib tuzating va **Сохранить исправление** ni bosing. So'z tuzatilgan bo'lsa, dastur uni lug'atga qo'shishni taklif qiladi |
| Necha so'z diktovka qilingani | **Статистика** |
| Windows bilan birga ochilishi | **Настройки → Вид и запуск** |
| Xotirani bo'shatish | **Настройки → Модели и память → Освободить**; odatda 15 daqiqadan keyin o'zi bo'shaydi |

Oynani yopsangiz, dastur soat yonidagi trayga tushadi. To'liq yopish: tray belgisi → **Выход**.

![Diktovka sozlamalari](docs/screenshots/dictation.png)

![Buyruqlar va lug'at](docs/screenshots/commands.png)

### Istalgan dasturda menyu

**Настройки → Горячие клавиши → Меню** ga tugma tanlang (boshida bo'sh). Matnni belgilang yoki kursorni qo'ying va tugmani bosing. Kursor yonida ikki qismli menyu ochiladi:

- **SpeechPad · без интернета (internetsiz):** alifbo, harf kattaligi, formatlash, lug'atga qo'shish, diktovka, fragmentlar, oxirgi matnlar, fayldan matn, «Конвертер», «История». Bu amallar hech qachon internetga chiqmaydi.
- **ИИ · через интернет (internet orqali):** tarjima, tuzatish, uslub va boshqalar. Faqat o'zingiz model ulagan bo'lsangiz ishlaydi (pastga qarang).

Sichqoncha, strelkalar va `Enter` bilan tanlang yoki nomini yozib qidiring. `Esc` menyuni yopadi, matn va bufer o'zgarmaydi. **Настройки → Меню** da keraksizini yashirish, tartibni o'zgartirish va alohida amalga tugma berish mumkin. Jadval va terminalga tegilmaydi.

### Uyg'otish so'zi (ixtiyoriy)

Odatda o'chiq. **Настройки → Слово пробуждения** da yoqiladi va modelini (≈17 MB, ingliz tili) bir marta yuklaysiz. Keyin mikrofon doim tinglaydi, lekin hammasi kompyuterning o'zida: internetga hech narsa yuborilmaydi.

- So'z inglizcha bo'lishi kerak: «Hey Speechbot» (odatdagi), «Hey Computer» yoki o'zingizniki. Signaldan keyin gapiring, jim bo'lsangiz yozuv o'zi to'xtaydi.
- Uyg'otgandan keyin: diktovka, faqat ovozli buyruq yoki oynani ochish.
- Yonidagi video yoki odam shu so'zni aytsa ham dastur ishga tushadi.
- Oflayn installerlarda ham bu model yo'q: uni internet bor paytda yuklash kerak.

### Videokarta (ixtiyoriy)

NVIDIA kartasi bo'lsa, birinchi ochilishda yoki **Настройки → Модели и память** bo'limida uning modelini (≈3,1 GB) yuklash mumkin. Protsessor modeli shart emas, bittasi yetarli. Ikkalasi ham bo'lsa, videokarta xato berganda dastur o'zi protsessorga o'tadi. O'lchovda ikki modelning aniqligi bir xil chiqdi.

### Aqlli formatlash (ixtiyoriy)

Kompyuteringizdagi kichik til modeli matnga belgi, abzas, ro'yxat va sarlavha qo'yadi. Odatda o'chiq. Modeli (≈1 GB) **Настройки → ИИ → SpeechPad · без интернета** da bir marta yuklanadi, keyin internet kerak emas. So'zlaringiz o'zgarmaydi: dastur javobni tekshiradi, biror narsa mos kelmasa, matn oddiy holida qoladi.

- **Diktovka:** formatlab yozish tugmasini tanlang yoki «Всегда форматировать» ni yoqing. Har dastur uchun alohida ham tanlasa bo'ladi: **Профили программ**.
- **Istalgan dasturdagi tayyor matn:** 5 dan 3000 so'zgacha matnni belgilab, tugmani bosing. Abzas, ro'yxat va alifbo saqlanadi, sarlavha qo'shilmaydi. `Esc` to'xtatadi, eski matn `Ctrl+Z` bilan qaytadi.
- Shu orada oyna yoki belgilangan joy o'zgarsa, tayyor matn buferda turadi. Jadval va terminalga tegilmaydi. Asl matndagi qalin shrift va ranglar saqlanmaydi.
- **История → Отформатировать:** oddiy varianti ham qoladi.
- **Файлы → Отформатировать:** yozuv matni sarlavhali abzaslarga bo'linadi va TXT, DOCX, Markdown'ga shunday saqlanadi. Subtitr va so'zlarning vaqti o'zgarmaydi.

### SI internet orqali (ixtiyoriy)

Model ulamaguningizcha dastur hech qayerga matn yubormaydi. Ulanish **Настройки → ИИ → ИИ · через интернет** da qo'shiladi: kompyuteringizdagi [Ollama](https://ollama.com) (bepul, matn kompyuterda qoladi), OpenAI yoki unga mos boshqa xizmat, o'z API kalitingiz bilan (pullik, xizmat matnni ko'radi). Ulanish bir nechta bo'lishi mumkin, har amalga alohidasi tanlanadi.

- **Faqat siz aytganda:** xizmat faqat o'zingiz amal tanlagan matnni oladi. Diktovkaga SI o'zicha tegmaydi.
- **Amallar:** tarjima, xatolarni tuzatish, rasmiy uslub, soddaroq, qisqaroq, batafsil, qisqacha mazmun, vazifalar ro'yxati. «Своё задание…» istalgan topshiriqni bajaradi, uni aytib yozsa ham bo'ladi. Yoqqan topshiriqni nom berib menyuga saqlaysiz.
- **Javob** alohida oynada chiqadi: tuzatish, belgilangan matn o'rniga qo'yish, nusxalash yoki qayta so'rash mumkin. `Esc` so'rovni bekor qiladi.
- **Сказать и перевести:** o'z tilingizda gapirasiz, tarjimasi qo'yiladi. Xizmat javob bermasa, aytganingiz qo'yiladi. **История** da ikkala variant ko'rinadi.
- **Файлы va История → ИИ:** butun yozuvning qisqacha mazmuni, vazifalari yoki savolga javob. Uzun matn bo'laklab yuboriladi; bitta bo'lak chiqmasa, chala javob ko'rsatilmaydi. Yozuv matni va subtitr o'zgarmaydi.
- **Обрабатывать каждую диктовку:** o'chiq. Yoqsangiz, matnlarni qaysi xizmat olishini dastur aytadi.
- **Kalit** Windows'ning hisob ma'lumotlari menejerida saqlanadi va faqat o'zi kiritilgan manzilga yuboriladi. Sozlamalar fayliga tushmaydi.

SI xato qilishi mumkin: raqam, ism va ma'noni tekshiring. Internetsiz tarjima uchun ichki model kichik, o'lchov natijasi [`tests/format/README.md`](tests/format/README.md) da.

### Yangilanish

Dastur kuniga bir marta yangi versiyani tekshiradi (**Настройки → О программе** bo'limida o'chiriladi) va faqat o'zgargan fayllarni yuklaydi. Model qayta yuklanmaydi. Keyin nima yangilangani haqida oyna chiqadi.

## Bilib qo'ying

- Til tanlovi model uchun ko'rsatma, qat'iy filtr emas: belgilanmagan tilda gapirsangiz ham, u matn yozishi mumkin.
- Administrator nomidan ochilgan dasturlarga Windows matn qo'yishga ruxsat bermaydi. Matnni SpeechPad oynasidan nusxalang.
- **Отменить последнее** oxirgi matn uzunligicha Backspace bosadi. Diktovkadan keyin o'zingiz yozgan bo'lsangiz, o'sha harflar o'chadi.
- Fragmentlar matni `%LOCALAPPDATA%\SpeechPad\settings.json` faylida shifrlanmagan holda turadi va **Экспорт** qilingan sozlamalar fayliga ham kiradi. Parol yozmang.
- Ovoz va matn tarixi `%LOCALAPPDATA%\SpeechPad` papkasida shifrlanmagan holda 30 kun saqlanadi. Muddat **Настройки → Хранение данных** bo'limida o'zgaradi.
- Dastur osilib qolsa yoki yiqilsa, sababi kompyuteringizdagi `crash.log` fayliga yoziladi. U internetga yuborilmaydi.
- Nima sinalgani va nima sinalmagani [`packaging/tested.md`](packaging/tested.md) da yozilgan.

## O'lchovlar

| | Natija |
|---|---|
| Xato so'zlar (FLEURS, har tilda 12 ta raqamsiz namuna) | uz 6,4 %, kk 1,4 %, ru 1,5 % |
| Tezlik, 4 yadroli server CPU | 10 s nutq ≈ 0,35 s |
| Modelni xotiraga yuklash | ≈ 2,6 s |
| Windows'da birinchi diktovka, model yuklanishi bilan birga | 2,7–5 s |
| Windows'da keyingi diktovkalar (≈6 s nutq) | 0,3–1,3 s |
| Windows'da xotira | dastur 141 MB, model yuklanganda yana ≈ 910 MB |
| Gapirayotgandagi matn, 4 yadroli server CPU | har yangilanish ≈ 0,4 s (ko'pi bilan 0,6 s), yozish paytida CPU ≈ 27 % (bir yadroning 107 % i) |
| Yakuniy matn, tugatish yangilanish paytiga to'g'ri kelsa | 10 s nutqda 0,5 s o'rniga 1,1 s |
| Trayda bo'sh turganda CPU | 0 % |
| Model RAM'i, 24 s nutqdan keyin | sozlashdan oldin 1367 MB, keyin ≈ 1110 MB |
| Yengil model, xato so'zlar (FLEURS, har tilda 14 ta namuna; qavsda oddiy model) | uz 6,0 % (7,0), kk 3,7 % (3,3), ru 1,5 % (1,9) |
| Oddiy model, vaznlar fayldan o'qilganda (Linux) | o'z xotirasi ≈ 220 MB (avval ≈ 1160 MB), 12 s nutq 0,41 s (avval 0,31 s) |
| 6,6 s nutq, Windows Server 2025, 4 yadro | oddiy model 0,3–0,9 s, yengil model 2,9–4,9 s |
| Yengil model, 24 s nutqdan keyin (Linux) | o'z xotirasi ≈ 270 MB, qolgani diskdagi faylning bo'shatsa bo'ladigan nusxasi |

Namunalar kam, shuning uchun foizlar taxminiy. GPU tezligi va VRAM o'lchanmagan.

## Dasturchilar uchun

```
pip install -r <(python scripts/requirements.py) pytest ruff
python scripts/fetch_assets.py
python -m speechpad
pytest
```

Setup GitHub Actions'da yig'iladi (`.github/workflows/build.yml`) va haqiqiy o'rnatilgan dastur ustida sinaladi. Yangi versiya: `speechpad/__init__.py`, `pyproject.toml` va `speechpad/changelog.json`ni yangilang va `Release v1.2.3` deb boshlanadigan commit yuboring: hamma sinov o'tsa, reliz va teg o'zi chiqadi.

Foydalanilgan: [GigaAM Multilingual v2](https://huggingface.co/ai-sage/GigaAM-Multilingual-v2) (MIT), uning [ONNX versiyasi](https://huggingface.co/istupakov/gigaam-multilingual-v2-onnx) (MIT), onnx-asr (MIT), Silero VAD (MIT), ONNX Runtime (MIT), Qt/PySide6 (LGPL), FFmpeg/PyAV (LGPL/BSD). Sinov audiolari: Google FLEURS (CC BY 4.0).
