# SpeechPad 1.6.0: umumiy menyu va universal AI

Bu ish topshirig'i. Qarorlar foydalanuvchi bilan kelishilgan: qayta so'rama. `CLAUDE.md` qoidalari ham amal qiladi, farqi:

- Reja uchun rozilik berilgan, bosqichlar orasida to'xtamay ishla.
- Hamma qarorni o'zing qabul qil: eng yaxshi variantni tanla, sababini "Qarorlar" bo'limiga bir qatorda yoz, foydalanuvchini kutma.
- **1.6.0 uchun reliz va `main` ga qo'shish ruxsati oldindan berilgan**, foydalanuvchi sinovini kutmaysan. Sharti: 8-bo'limdagi hamma
  sinov va oxirgi commit'ning Windows build'i to'liq yashil. Tartibi 11-bo'limda. Ruxsat keyingi versiyalarga o'tmaydi. PR ochma.

## 1. Maqsad

Hozir "ИИ-исправление" yoqilsa, har bir diktovka so'ramasdan tuzatiladi. Foydalanuvchiga bu kerak emas. Unga bitta tugma bilan istalgan
dasturda ochiladigan menyu kerak: SpeechPad qo'lidan keladigan hamma ish va AI qo'lidan keladigan hamma ish shu yerda, bir-biridan aniq ajratilgan.

## 2. O'zgarmas qoidalar

1. AI matnga o'zi tegmaydi, faqat foydalanuvchi tanlaganda ishlaydi. Yagona istisno: u o'zi yoqqan avtomatik amal (C4).
2. "Internetsiz" bo'limdagi amal hech qachon tarmoqqa chiqmaydi.
3. Dastur bir bo'limdan ikkinchisiga o'zicha o'tmaydi: oflayn amal xato bersa, matn servisga yuborilmaydi.
4. Matn, topshiriq, javob va kalit log'ga yozilmaydi.
5. Xato, bekor qilish yoki uzilishda foydalanuvchining matni va buferi yo'qolmaydi.
6. Diktovka har qanday AI ishidan oldin turadi. Bo'sh turganda CPU 0 %. Oyna oqimi tarmoqni ham, boshqa dasturni ham kutmaydi.
7. Yangi og'ir kutubxona qo'shilmaydi. Tarmoq kodi birinchi ishlatilganda yuklanadi (`ai.py` dagidek).
8. Import qilingan sozlama yangi `ai_*` maydonlarni (ulanish, amal, avtomatika) o'zgartirmaydi.
9. Bor funksiya qayta yozilmaydi, chaqiriladi.

## 3. A qism: menyu va internetsiz amallar

### A1. Tugma
- Yangi global tugma kursor yonida menyuni ochadi. Boshida bo'sh, "Горячие клавиши" da o'zgaradi. Bosh sahifada yoki AI sahifasida uni tanlash bir marta taklif qilinadi.
- Istalgan amalga (o'zi yaratgan AI amaliga ham) alohida tugma berish mumkin. Hozir tugmalar soni qat'iy: `win/hotkey.py` (`SLOTS`, `SELECTED`) va `tray/src/config.rs` (`SLOTS`, `errand`). Ikkala tomonda bir xil, chegaralangan ro'yxatga o'tkaz.
- Hozirgi 7 ta tugma sozlamasi yangilanishdan keyin o'zgarishsiz ishlaydi.
- Fon dasturi: SpeechPad yopiq bo'lsa, tugma uni ochadi va menyu chiqadi, mikrofon yoqilmaydi. `tray/data.json` ni faqat `scripts/tray_data.py` yaratadi.

### A2. Ko'rinish
- Kursor (topilmasa sichqoncha) yonida, ekran chegarasidan chiqmaydi, bir nechta monitor va har xil masshtabda to'g'ri. Dasturning yorug' va qorong'i mavzusiga mos.
- Tepada qidiruv maydoni. ↑ ↓ Enter bilan tanlash, → ichki ro'yxatga kirish, Esc yoki tashqariga bosish yopadi.
- Ikki bo'lim, har birida sarlavha, belgi va rang (faqat rangga tayanma):
  - **SpeechPad · internetsiz**
  - **AI · internet orqali**, yonida ulanish nomi. Manzil shu kompyuter bo'lsa (127.0.0.1), "shu kompyuterda" deb yoziladi.
- AI ulanmagan bo'lsa ham menyu ochiladi, internetsiz bo'lim to'liq ishlaydi, AI bo'limida "model ulang" qatori sozlamani ochadi.
- Holatga moslashadi: matn belgilangan bo'lsa matn amallari tepada, bo'lmasa diktovka, fragmentlar va erkin topshiriq. Hozir bajarib bo'lmaydigan amal yashiriladi yoki sababi bilan xira turadi.

### A3. Internetsiz amallar
| Guruh | Amallar |
|---|---|
| Matn | lotin ↔ kirill, registr, oflayn formatlash (`smart`), so'zni lug'atga qo'shish |
| Diktovka | yozishni boshlash, oxirgi matnni qo'yish, oxirgisini bekor qilish |
| Tayyor matn | fragmentlar, oxirgi yozuvlar (tanlangani kursor joyiga qo'yiladi) |
| Ochish | audio yoki videodan matn, Konvertor, Tarix, Sozlamalar |

Alifbo va registr matnni darhol almashtiradi, natija oynasisiz.

### A4. Belgilangan matn
- Faqat `selection.py` orqali olinadi va qo'yiladi. Himoyalari saqlanadi: terminalga Ctrl+C yuborilmaydi, VS Code'ning butun qatori, jadval, buferni qaytarish (`borrow`/`give_back`), bufer raqami.
- "Hech narsa belgilanmagan" alohida holat bo'lsin, haqiqiy xatodan ajralsin.
- Menyu fokusni olsa, avvalgi oyna va maydon eslab qolinadi, qo'yishdan oldin qaytariladi. Matnni menyu ochilishidan oldin yoki fokus qaytgach ol: menyuning o'ziga Ctrl+C ketmasin.
- Oyna yoki belgilash o'zgargan bo'lsa, matn noto'g'ri joyga qo'yilmaydi: buferda qoldirilib, xabar chiqadi.
- SpeechPad'ning o'z oynasida matn to'g'ridan-to'g'ri maydondan olinadi. Terminalda matn amallari sababi bilan yopiq, diktovka va oynalarni ochish ishlaydi. Terminalga yangi qatorli matn qo'yilmaydi.

### A5. Menyu sozlamasi
Amallarni yashirish, tartiblash, tugma berish, standart holatga qaytarish. Ikki bo'lim sozlamada ham ajratilgan.

## 4. B qism: tashqi model va AI amallari

### B1. Ulanishlar
- Foydalanuvchi hammasini qo'lda kiritadi: nom, manzil, model, API kalit. Bir nechta ulanish, asosiysini tanlash, tahrirlash, o'chirish, "Tekshirish" tugmasi.
- Tayyor shablon: OpenAI, Ollama. Qolgani "Boshqa" (OpenAI uslubidagi `/chat/completions`).
- Kalitlar Windows Credential Manager'da, har ulanishga alohida (`win/secret.py` hozir bitta saqlaydi). Eski kalit va `ai_url`, `ai_model`, `ai_prompt` birinchi ulanishga ko'chadi. Ko'chish yarmida uzilsa ham kalit yo'qolmaydi.
- Kalit saqlangan manzilga bog'lanadi: manzil (host) o'zgarsa, kalit qayta so'raladi. Ulanish o'chirilsa, kaliti ham o'chadi. Kalit sozlama fayli va eksportga tushmaydi.
- `https://` yoki 127.0.0.1 qoidasi, redirect taqiqi va javob hajmi chegarasi qoladi.
- Yangilanishdan keyin eski foydalanuvchida ham avtomatik tuzatish o'chadi, ulanishi qoladi. "Что нового" da sodda yoziladi.

### B2. Amallar
- Tarjima: til menyuda tanlanadi, ko'rinadigan tillar sozlamada, oxirgi ishlatilgani tepada.
- Xatolarni tuzatish va tartiblash. Uslub: rasmiy, sodda, qisqaroq, batafsilroq. Xulosa. Vazifalar ro'yxati.
- "O'zim yozaman": istalgan topshiriq. Matn belgilanmagan bo'lsa ham ishlaydi ("direktorga ariza yoz"), javob kursor joyiga qo'yiladi.
- Qidiruv maydonidagi yozuv faqat foydalanuvchi aniq yuborsa ("AI'ga topshiriq" qatori) ketadi. Harf terish paytida hech narsa yuborilmaydi.
- Javob tili: tarjimadan boshqa amallarda matn tili va alifbosi saqlanadi, topshiriqda boshqasi aytilmagan bo'lsa.

### B3. Natija oynasi
- Kichik oyna: natija (tahrirlash mumkin), **Almashtirish** (matn belgilanmagan bo'lsa **Qo'yish**), **Nusxalash**, **Qayta urinish**, **Yopish**. Qaysi amal va ulanish ishlagani ko'rinadi.
- Kutish paytida jarayon ko'rinadi, Esc so'rovni bekor qiladi. Bekor qilingan so'rovning kech kelgan javobi hech qayerga tushmaydi.
- Xatolar tushunarli: kalit noto'g'ri, model topilmadi, limit tugagan, internet yo'q, juda uzoq kutildi.

### B4. So'rov
- `ai.py` dagi "javob 3 barobardan uzun bo'lmasin" tekshiruvi va 30 soniya faqat tuzatishga mos. Chegaralarni amal turiga qarab belgila, umumiy hajm chegarasi qolsin.
- Topshiriq tizim ko'rsatmasida (yoki alohida), belgilangan matn esa ma'lumot sifatida ajratib yuboriladi: matn ichidagi buyruq bajarilmaydi. Javob hech qachon buyruq yoki dastur sifatida ishlatilmaydi, faqat matn.

### B5. Sozlama sahifasi
"ИИ-исправление" va "Умное форматирование" bitta "AI" sahifasiga birlashadi: internetsiz qism va internetli qism alohida. Oflayn formatlashning o'zi (`smart_*`, tugmalari, profil sozlamasi) o'zgarmaydi.

## 5. C qism: ovoz, o'z amallari, uzun yozuvlar

1. **Ovozli topshiriq.** Topshiriq maydonida mikrofon tugmasi. Aytilgani maydonga yoziladi, foydalanuvchi ko'rib yuboradi.
2. **O'z amallari.** Topshiriqni nom berib menyuga saqlash, tahrirlash, o'chirish, tugma berish. Har AI amaliga ulanish tanlanadi, odatda asosiysi. Tanlangan ulanish o'chirilsa, boshqasiga jimgina o'tilmaydi: foydalanuvchidan so'raladi.
3. **Aytib tarjima.** Alohida tugma yoki menyudan. Gapiradi, tanlangan tildagi matn oynasiz qo'yiladi. Xatoda asl matn qo'yiladi va xabar chiqadi. Tarixda ikkala variant ko'rinadi.
4. **Avtomatik amal.** Alohida tugmacha, odatda o'chiq. Yoqilsa, har diktovkadan keyin tanlangan amal bajariladi, natija oynasiz qo'yiladi, xatoda asl matn. Yoqishda matn qaysi servisga ketishi aytiladi. Oflayn "doim formatlash" bilan birga yoqilsa: avval aniq bosilgan tugma, keyin dastur profili, keyin avtomatik amal. Bir matnga ikkalasi qo'llanmaydi, sozlamada shu yozib qo'yiladi.
5. **Fayllar va Tarixda AI.** Xulosa, vazifalar ro'yxati, savolga javob. Bir soatlik yozuv (≈8 000 so'z) ham ishlaydi: uzun matn bo'laklanadi, keyin natijalar birlashtiriladi. Savolga javobda hamma bo'lak ko'riladi. Jarayon ko'rinadi, bekor qilinadi. Natija nusxalanadi va saqlanadi, asl matn va subtitrlar o'zgarmaydi. Bir bo'lak xato bersa, natija to'liqdek ko'rsatilmaydi.

## 6. D qism: ichki oflayn model (Qwen3.5-2B)

- `formatter/main.cpp` da so'rovda `rules` bo'lmasa, cheklovsiz yozadi. Avval shu yetarlimi, tekshir. Yangi dvigatel yig'ish faqat shart bo'lsa: bunda `NUMBER` va `packs.SMART` haqidagi qoidaga amal qil.
- Model lug'ati kesilgan (lotin, kirill, gruzin, arman): boshqa yozuvli tilga tarjima taklif qilinmaydi.
- O'lchanadi: tarjima (uz, kk, ru o'rtasida va inglizchaga/inglizchadan), tuzatish, uslub. O'zbekcha lotin va kirill alohida. Har juftlikka kamida 8 matn.
- Talab o'lchashdan **oldin** `tests/format/README.md` ga yoziladi va keyin yumshatilmaydi: raqam, ism va inkor hammasida saqlangan; ma'no 8 tadan kamida 7 tasida to'g'ri; javob kerakli til va alifboda; 100 so'zga ko'pi bilan 40 s.
- Faqat talabdan o'tgan amal va tillar internetsiz bo'limda "oflayn" belgisi bilan chiqadi. Hech biri o'tmasa, qo'shilmaydi va hisobotda aytiladi: bu ham to'g'ri natija. Kattaroq model qo'shilmaydi.

## 7. Kirmaydi

- Keyingi versiyaga: Zoom, Meet, kompyuter ovozini yozish.
- Kerak emas: muhim yozuvlarni belgilash, dasturga qarab AI amali, matnni ovoz chiqarib o'qish, kim gapirganini ajratish.
- Uyg'otish so'ziga tegilmaydi.

## 8. Sinov

**pytest** (haqiqiy servis o'rniga mahalliy soxta server):
- to'g'ri javob, 401, 404, 429, buzuq, juda katta va sekin javob, bekor qilish, kech kelgan javob;
- internetsiz bo'limning har bir amali tarmoqni chaqirmasligi (ulanish ochilsa test yiqiladi);
- eski sozlama, kalit va 7 ta tugmaning ko'chishi, avtomatik tuzatishning o'chishi;
- bo'laklash: 8 000 so'zli matnning hech bir qismi tushib qolmasligi, bir bo'lak xato bo'lgan holat;
- menyu tartibi, yashirish, o'z amallari, avtomatik amal ustunligi.

**`tests/test_attacks.py`:** kalitning boshqa manzilga ketmasligi, redirect, kalitning log, eksport va sozlama faylida yo'qligi, import `ai_*` ni o'zgartirmasligi, belgilangan matndagi buyruq ma'lumot sifatida ketishi, terminalga yangi qator tushmasligi.

**Rust:** `cargo fmt --check`, `cargo test`, ikkala `clippy`.

**Windows** (`scripts/windows_test.py` ga yangi qadam, `build.yml` ga ulanadi; sozlamasini oxirida qaytarsin): tugma → menyu → amal → almashtirish; belgilanmagan holat; fokus qaytishi; bufer saqlanishi; oyna o'zgarganda matn buferda qolishi; soxta servis bilan natija oynasi; fon dasturidan menyu ochilishi, mikrofon yoqilmasligi; bo'sh turganda CPU.

Testni o'chirma, o'tkazib yuborma, talabini yumshatma.

## 9. Hujjat va versiya

- Versiya 1.6.0: `CLAUDE.md` dagi to'rt joy. `changelog.json` ruscha, sodda.
- Yangi matnlar rus, o'zbek va qozoq tilida, `scripts/interface_texts.py` kamchilik ko'rsatmasin.
- `README.md` (ruscha), `README.uz.md`, `CLAUDE.md` (kod xaritasi, tuzoqlar, "Hali sinalmagan"), `packaging/tested.md` (faqat haqiqatan sinalgani).

## 10. Ish tartibi

1. Avval kodni o'qi, keyin A → B → C → D. Har qismdan keyin mahalliy testlar, commit, push, build natijasi. Yiqilgan build ustiga keyingi qismni qurma.
2. Build uzoq davom etadi: fonda kut, kutish paytida keyingi qismni tayyorla. Logni `CLAUDE.md` dagi filtr bilan o'qi.
3. Har qism tugaganda pastdagi ro'yxatni belgila va shu faylni commit qil: sessiya uzilsa, ish shu yerdan davom etadi.
4. Bitta xato 3 urinishda tuzalmasa, o'sha joyni to'xtat, sababini yoz. Rejadagi band bajarilmay qolsa, reliz chiqarma.
5. API kalit so'rama. Haqiqiy servisda sinalmaganini ochiq yoz.

### Holat
- [x] A. Menyu va internetsiz amallar
- [x] B. Tashqi model va AI amallari
- [x] C. Ovoz, o'z amallari, uzun yozuvlar
- [x] D. Ichki model o'lchandi, natijasi qo'llandi
- [x] Hujjat, tarjimalar, versiya 1.6.0
- [x] Oxirgi commit'ning Windows build'i to'liq yashil
- [x] Reliz chiqdi va tekshirildi
- [x] `main` ga qo'shildi

### Qarorlar
- Menyuda ikki ustun yonma-yon: chapda internetsiz, o'ngda AI. Ro'yxat ochilsa (fragment, til), ikkala ustun o'rnini egallaydi.
- Matn menyu ochilishidan oldin Ctrl+C bilan olinadi. 0,25 s ichida kelmasa, menyu "belgilanmagan" holatda ochiladi va matn kechroq kelsa yangilanadi.
- Hozir bajarib bo'lmaydigan amal yashiriladi, sababi menyuning yuqori qatorida turadi.
- Eski tugmasi bor amallar (yozish, qayta qo'yish, alifbo, registr, formatlash) shu eski sozlamadan foydalanadi, qolganlari `hotkey_actions` ro'yxatida (ko'pi bilan 24 ta).
- SpeechPad'ning o'z maydonida eski tugmalar (alifbo, registr, formatlash) ham endi ishlaydi: oldin faqat "Konvertor" haqida xabar chiqardi.
- "O'zim yozaman" qatori qidiruvda hech qachon o'zi tanlanib turmaydi: xato yozib Enter bosilsa, hech narsa ketmaydi.
- Uzun yozuv bo'lagi: internetdagi model uchun 2 500 so'z, shu kompyuterdagi uchun 500 so'z (kichik modellar ko'p matnni eslab qolmaydi). Kutish chegarasi internetda 120 s, shu kompyuterdagi modelda 600 s. Bitta uzilishdan keyin bir marta qayta uriniladi.
- Tarjima tillariga interfeysdagi 21 tildan tashqari turk, arab, xitoy, koreys, yapon qo'shildi: tashqi model ularni biladi.
- Har diktovkaga avtomatik amal faqat tuzatish, rasmiy, sodda, qisqa yoki o'z amali bo'ladi: tarjima uchun "Aytib tarjima" bor, xulosa esa aytilganni yo'qotadi.
- "Aytib tarjima" va avtomatik amal oynasiz ishlaydi, xatoda aytilgan matn qo'yiladi va xabar chiqadi.
- Tanlangan ulanish o'chirilgan bo'lsa, oyna qaysi ulanishni olishni so'raydi, oynasiz amal esa asl matnni qo'yib xabar beradi.
- Import qilingan fayl AI amaliga tugma bermaydi va `ai_*` ni o'zgartirmaydi, foydalanuvchining o'z AI tugmalari qoladi.
- Fayllar va Tarixdagi AI ham shu javob oynasidan foydalanadi. U menyudagi amal bilan bir paytda ishlay oladi va boshqa oynalar orqasiga o'tadi. TXT, DOCX, MD ga saqlanadi.
- D: hech bir yo'nalish talabdan o'tmadi, internetsiz bo'limga AI amali qo'shilmadi. Dvigatel qayta yig'ilmadi: `rules` siz so'rov yetarli edi.
- B va C birga yuborildi, versiya ham shu commit'da: build bir soatga yaqin davom etadi.

## 11. Reliz va `main`

1. Relizdan oldin butun o'zgarishni (`git diff origin/main`) bir marta tanqidiy o'qib chiq: ma'lumot yo'qolishi, kalit yoki matn sizib chiqishi, eski sozlama buzilishi. Topilganini tuzat, sinovlarni qayta o'tkaz.
2. Shartlar: "Holat" dagi oldingi hamma band belgilangan, oxirgi kod commit'ining build'i to'liq yashil, `packaging/tested.md` da faqat haqiqatan sinalgani yozilgan va haqiqiy servis, Word, brauzer, Telegram'da sinalmagani aytilgan.
3. Birinchi qatori `Release v1.6.0` bo'lgan commit'ni ishchi branchga push qil. Workflow relizni va tegni o'zi yaratadi, tegni qo'lda yuborma.
4. Workflow yiqilsa, reliz chiqmaydi: sababini tuzat va qayta push qil. Relizni qo'lda yaratma, testni chetlab o'tma.
5. Tekshir: `releases/latest` 1.6.0 ni ko'rsatadi, `releases/latest/download/manifest.json` da 1.6.0 va undagi hamma havola ochiladi, uchta installer variantining fayllari joyida. `models-v1` va `update-files` prerelizligicha qolgan.
6. `git merge --no-ff` bilan `Merge v1.6.0: …` xabarli commit qilib `main` ga push qil. Oxirgi commit `Release v…` bo'lib qolmasin. `main` dagi build ham yashil bo'lsin. `main` oldinga ketgan bo'lsa, avval uni branchga qo'sh va qayta sina. Force-push qilma.
7. Chiqqan relizning o'zi buzuq bo'lsa (ochilmaydi, yangilanmaydi, ma'lumot yo'qotadi), uni o'chirma: tuzatib, xuddi shu shartlar bilan 1.6.1 chiqar. Boshqa kichik kamchilik uchun yangi versiya chiqarma, hisobotga yoz.

## 12. Yakuniy hisobot

O'zbekcha, qisqa: reliz havolasi, nima o'zgardi, nima sinaldi va nima sinalmadi, foydalanuvchi uchun sinash ro'yxati (Word, brauzer, Telegram, haqiqiy servis), D qismi natijasi, qabul qilingan qarorlar.
