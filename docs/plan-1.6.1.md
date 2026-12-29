# SpeechPad 1.6.1: Word, qotish, F8 menyusi, SI va internet nazorati

Qarorlar foydalanuvchi bilan kelishilgan, qayta so'rama. CLAUDE.md qoidalari amal qiladi, farqi:
- Reja uchun rozilik berilgan. Bosqichlar orasida to'xtama, foydalanuvchini kutma.
- Mayda noaniqlikni o'zing hal qil va "Qarorlar" bo'limiba bir qatorda sababini yoz.
- Faqat 1.6.1 uchun reliz chiqarish va main ga qo'shish ruxsati oldindan berilgan. Sharti 9-bo'limda. PR ochma.

## 1. Maqsad
Foydalanuvchi matnni belgilaydi, F8 ni bosadi va hamma ishni shu menyuning o'zida qiladi. Asosiy oyna ochilmaydi. Dastur qotmaydi. SI va internetni foydalanuvchi o'zi boshqaradi.

## 2. O'zgarmas qoidalar
1. Foydalanuvchining matni, ovozi va buferi hech qanday xatoda yo'qolmaydi.
2. Internetsiz amal tarmoqqa chiqmaydi va SI ga o'tib ketmaydi.
3. SI faqat foydalanuvchi tanlaganda yoki o'zi yoqqan avtomatik amalda ishlaydi.
4. Matn, topshiriq, javob va kalit log'ga yozilmaydi.
5. Bo'sh turganda CPU 0 %. Oyna oqimi tarmoqni, dvigatelni yoki boshqa dasturni kutmaydi. Yangi og'ir kutubxona yo'q.
6. Bor funksiyani qayta yozma, chaqir. Eski sozlama, tugma va ulanishlar yangilanishdan keyin ishlayveradi.
7. Import qilingan sozlama SI ni yoqmaydi va internet taqiqini o'chirmaydi.

## 3. A qism: xatolar (avval shular)

### A1. Word matni "jadval" deb rad etiladi
- Belgisi: Word'da oddiy matn belgilanib F8 bosilsa, menyuda "Это таблица" chiqadi va matn amallari yashirinadi.
- Kuchli taxmin: selection.py dagi _TABLE qoidasida "Link Source Descriptor" bor, Word esa oddiy matn nusxasiga ham shu formatni qo'shadi. Avval buni takrorlaydigan yiqiladigan test yoz, keyin tuzat.
- Jadval faqat haqiqiy belgilar bilan aniqlansin (Excel Biff, XML Spreadsheet, Google Sheets, HTML ichidagi katakli jadval).
- Haqiqiy jadvalda (Excel, Word jadvali) amallar ishlaydi, lekin natija faqat oynada chiqadi va nusxalanadi. Jadvalning o'zi o'zgartirilmaydi.
- Shu yo'lni ishlatadigan alohida tugmalar (alifbo, registr, formatlash) ham tuzalsin.

### A2. "Распознавание" da qotish
- Belgisi: "Сказать и перевести" yoki "Своё задание" bir marta ishlaydi. Keyin gapirilsa, "Распознавание" turib qoladi, oddiy diktovka ham to'xtaydi, faqat dasturni qayta ochish yordam beradi. SI: internetdagi OpenAI uslubidagi servis.
- Ma'lum fakt: bu yozuv app._jobs bo'sh bo'lmaganda chiqadi, ya'ni dvigateldan javob kelmagan yoki qabul qilinmagan. SI ni kutish paytida boshqa holat (correcting) bo'ladi.
- Tekshir: dvigatel jarayoni va client.py navbati, javob raqami va avlodi (generation), jonli matn (preview) bilan to'qnashuv, xotiradan tushirish va qayta yuklash, topshiriq oynasidagi mikrofon (assist.hears, job.done), Esc, oynani yozuv paytida yopish, fon dasturidan yozuvni qabul qilish (take_over).
- Sababini isbotla: takrorlaydigan test yoz, keyin tuzat. Ikkala amalni ketma-ket 20 marta, orasiga oddiy diktovka qo'yib sina: tez, sekin, xato beradigan va javob bermaydigan soxta servis bilan.
- 3 xil jiddiy urinishda takrorlanmasa, sababi topilmaganini hisobotda ochiq yoz. A3 baribir to'liq ishlashi shart.

### A3. O'zi tiklanish va Esc
- Dvigatel ovoz uzunligi va qurilmaga mos vaqtda javob bermasa, u qayta ishga tushadi va o'sha ovoz bir marta qayta tanib olinadi. Model yuklanishi, navbatdagi fayl va sekin kompyuter qotish deb hisoblanmaydi.
- Ikkinchi marta ham bo'lmasa: tushunarli xabar chiqadi, dastur keyingi diktovkaga tayyor bo'ladi. Ovoz saqlanadi va uni qayta tanib olish mumkin.
- "Распознавание" paytida Esc kutishni to'xtatadi. Kech kelgan natija hech qayerga qo'yilmaydi. Tarix yoqilgan bo'lsa, ovoz u yerda qoladi va "Распознать заново" ishlaydi.
- Tarixni saqlash o'chirilgan bo'lsa, ovoz diskka yozilmaydi: faqat xotirada, qayta urinish uchun turadi.

### A4. SI kechiksa
- Keyingi diktovka SI javobini kutmaydi, darhol qo'yiladi.
- Javob kelguncha yangi diktovka boshlangan yoki oyna almashgan bo'lsa, javob kursor joyiga qo'yilmaydi, alohida oynada chiqadi. Aks holda avvalgidek o'z joyiga qo'yiladi.
- Xatoda aytilgan asl matn yo'qolmaydi.

## 4. B qism: F8 menyusi

### B1. Konverter menyuning ichida
"Конвертер" ichki ro'yxat ochadi, asosiy oyna ochilmaydi:
- lotin → kirill, kirill → lotin;
- eski → yangi lotin, yangi → eski lotin;
- KATTA HARFLAR, kichik harflar, Gapdagidek;
- formatlash (internetsiz model).
Natija belgilangan matn o'rniga darhol qo'yiladi. To'liq Konverter sahifasi ro'yxatning oxirgi qatoridan ochiladi. Formatlash modeli yo'q bo'lsa, qatorda sababi yoziladi.

### B2. Yangi internetsiz amallar
- Matnni tozalash: ortiqcha bo'shliq va bo'sh qatorlar, PDF'dan qolgan uzilgan qatorlar va bo'g'in ko'chirish. So'zlar o'zgarmaydi, ro'yxat va abzas saqlanadi, shubhali joyga tegilmaydi.
- O'zbek belgilarini tuzatish: o', g' va tutuq belgisining har xil ko'rinishlari dasturda qabul qilingan bitta to'g'ri belgiga keltiriladi. Inglizcha, ruscha so'z va qo'shtirnoqlar buzilmaydi.
- Hisoblash: so'z, belgi (bo'shliq bilan va bo'shliqsiz), gap va abzas soni. Matn o'zgarmaydi, natija menyuda ko'rinadi.

### B3. Matn manbai
- Menyu tepasida qaysi matn olingani ko'rinadi: "Выделено" yoki "Последняя диктовка", matn boshidan bir qator va so'zlar soni.
- Hech narsa belgilanmagan bo'lsa, matn amallari yashirinmaydi: oxirgi diktovka matni bilan ishlaydi. Natija kursor joyiga qo'yiladi, eski matn o'chirilmaydi. Oxirgi diktovka ham bo'lmasa, amallar xira turadi va sababi yoziladi.
- Matn belgilangan, lekin olinmagan bo'lsa (jadval, rasm, band bufer, juda uzun), jimgina oxirgi diktovkaga o'tilmaydi: natija begona belgilangan joyni bosib ketmasin. Sababi ko'rsatiladi.
- Matn kech kelsa, menyu yangilanadi. Tanlash paytida manba almashib qolmaydi.
- Terminal himoyasi saqlanadi: Ctrl+C yuborilmaydi, yangi qatorli matn qo'yilmaydi.

### B4. Oxirgi amal
- Oxirgi ishlatilgan matn amali (tarjima bo'lsa, tili bilan) eng tepada turadi: F8 va Enter uni takrorlaydi.
- U SI amali bo'lsa, internet belgisi ko'rinadi. SI o'chiq yoki amal o'chirilgan bo'lsa, ko'rinmaydi.

### B5. Universallik
Menyu Word, brauzer, Telegram va SpeechPad'ning o'z maydonlarida bir xil ishlaydi. Yangi amallar "Настройки → Меню" da ham chiqadi: yashirish, tartiblash, tugma berish.

## 5. C qism: SI va internet

### C1. Ikkita o'chirgich
- "ИИ": o'chirilsa, hech qanday SI so'rovi ketmaydi, davom etayotganlari bekor bo'ladi, avtomatik amal ishlamaydi. Ulanish va kalitlar saqlanadi. Menyuda faqat "Включить ИИ" qatori qoladi. SI tugmasi bosilsa, mikrofon yoqilmaydi, sababi aytiladi.
- "Запретить интернет": dasturning hamma tashqi ulanishini to'xtatadi: SI servislari, yangilanish, model va paket yuklash. Davom etayotganlari ham to'xtaydi. Taqiq bitta umumiy joyda tekshirilsin, fon dasturi ham unutilmasin.
- Taqiq paytida shu kompyuterdagi SI (127.0.0.1) ishlayveradi.
- Yangilanishdan keyin: ulanishi bor foydalanuvchida SI hozirgidek yoqilgan, internet taqiqi o'chiq.
- Ikkala o'chirgich topilishi oson joyda tursin. Taqiq yoqilgani asosiy oynada va menyuda ko'rinsin.

### C2. Internet belgisi
Matn internetdagi servisga ketayotganda indikatorda yoki kichik belgida servis nomi ko'rinadi, so'rov tugashi bilan yo'qoladi. Shu kompyuterdagi model uchun internet belgisi chiqmaydi.

### C3. Ovoz bilan topshiriq
- Yangi SI amali: menyuda va alohida tugma bilan. Avval belgilangan matn olinadi, keyin mikrofon yoqiladi. Foydalanuvchi "rus tiliga tarjima qil" deydi, bu topshiriq bo'ladi, matn esa ai.wrap bilan ma'lumot sifatida ketadi.
- Natija oynada chiqadi. Aytilgan topshiriq ham ko'rinadi, tuzatib qayta yuborish mumkin.
- Hech narsa belgilanmagan bo'lsa, oxirgi diktovka olinadi, u ham bo'lmasa, erkin topshiriq bo'ladi.
- Fon dasturidan bosilganda ham to'g'ri ishlaydi. toggle va hold rejimlari, Esc ishlaydi.
- "Сказать и перевести" qoladi. Izohida u aytilgan gapni tarjima qilishi, belgilangan matn uchun "Ovoz bilan topshiriq" borligi yozilsin.

### C4. Natija oynasi
- Belgilangan matn uchun natija avval oynada, Enter bilan almashtiriladi. Matn tahrirlanayotganda Enter yangi qator qo'yadi, almashtirish Ctrl+Enter.
- O'zgargan so'zlar rang va yana bir belgi bilan ajratiladi (faqat rangga tayanma), yashirsa bo'ladi. Tarjima, xulosa va erkin javobda farq ko'rsatilmaydi. Uzun matnda oyna qotmaydi. Belgilar qo'yiladigan matnga tushmaydi.
- Davom ettirish: "qisqaroq qil" deb yoziladi yoki aytiladi, shu paytdagi natija o'zgaradi. Oldingi natijaga qaytish mumkin.

## 6. D qism: tashxis fayli
- Bitta tugma faylni foydalanuvchi tanlagan joyga saqlaydi. Dastur uni hech qayerga yubormaydi.
- Ichida: versiya, Windows, qurilma, dvigatel holati, oxirgi xatolar, ruxsat etilgan sozlamalar ro'yxati.
- Ichida bo'lmaydi: diktovka va belgilangan matn, topshiriqlar, lug'at, fragmentlar, kalit, servis manzili, foydalanuvchi nomi va papkasi. Buni test tekshirsin.

## 7. Kirmaydi
Raqam bilan tanlash, sevimlilar, sonni so'z bilan yozish, xatga javob, zaxira servis, Zoom yoki kompyuter ovozi, matnni o'qib berish, kim gapirgani.

## 8. Sinov
- pytest: har band uchun, avval yiqiladigan test. Soxta servis: tez, sekin, xato, javobsiz. Eski sozlamadan ko'chish.
- tests/test_attacks.py: SI o'chiq va internet taqiqlangan paytda hech bir yo'l tashqariga ulanmasligi, import himoyasi, tashxis faylida sir yo'qligi, belgilangan matndagi buyruq bajarilmasligi.
- Windows (scripts/windows_test.py): soxta dastur buferga Word kabi formatlarni qo'yadi (RTF, HTML, Object Descriptor, Link Source, Link Source Descriptor, matn), F8 → amal → matn almashadi. Haqiqiy jadval holati. Belgilanmagan holat. Konverterning ichki ro'yxati. Ovozli topshiriq. Ketma-ket SI va diktovka. Dvigatel ataylab qotirilganda tiklanish. Esc. Ikkala o'chirgich. Bufer saqlanishi. Bo'sh turganda CPU.
- Imkoni bo'lsa, CI'da haqiqiy matn muharriri (WordPad yoki LibreOffice Writer) bilan ham sina. Bu Word o'rnini bosmaydi, hisobotda shunday yoz.
- Interfeys o'zgargan oynalar suratini yorug' va qorong'i mavzuda ko'r.
- Rust o'zgarsa: fmt, test, ikkala clippy. ruff va format har doim.
- Testni o'chirma, o'tkazib yuborma, talabini yumshatma.

## 9. Ish tartibi va reliz
1. Tartib: A → B → C → D. Har qismdan keyin mahalliy test, commit, push, Windows build natijasi. Yiqilgan build ustiga keyingi qismni qurma. "Holat" ni belgilab commit qil: sessiya uzilsa, shu yerdan davom etadi.
2. Versiya 1.6.1: CLAUDE.md dagi to'rt joy. changelog ruscha va sodda. Matnlar rus, o'zbek, qozoq tilida, interface_texts.py kamchilik ko'rsatmasin. README'lar, CLAUDE.md va packaging/tested.md yangilansin (faqat haqiqatan sinalgani).
3. Relizdan oldin git diff origin/main ni tanqidiy o'qi: matn yo'qolishi, sir chiqib ketishi, eski sozlama buzilishi, poyga holatlari. Topilganini tuzatib, qayta sina.
4. Reliz sharti: hamma band bajarilgan, oxirgi kod commit'ining Windows build'i to'liq yashil. Keyin birinchi qatori "Release v1.6.1" bo'lgan commit'ni push qil. Relizni qo'lda yaratma.
5. Tekshir: releases/latest 1.6.1, manifest.json da 1.6.1, hamma havola ochiladi, uchta installer joyida, models-v1 va update-files prerelizligicha.
6. git merge --no-ff bilan "Merge v1.6.1: …" commit'ini main ga push qil, build'i yashil bo'lsin. Force-push qilma.
7. Bitta xato 3 urinishda tuzalmasa, sababini yoz, qolgan qismlarni davom ettir, lekin reliz chiqarma. Yagona istisno: A2 ning asl sababi topilmasa ham, A3 ataylab qotirilgan dvigatelda isbotlangan bo'lsa, reliz mumkin.
8. API kalit so'rama. Haqiqiy Word va haqiqiy SI servisida sinalmaganini ochiq yoz.

### Holat
- [ ] A. Xatolar
- [ ] B. F8 menyusi
- [ ] C. SI va internet
- [ ] D. Tashxis fayli
- [ ] Hujjat, tarjima, versiya
- [ ] Tanqidiy ko'rib chiqish
- [ ] Windows build to'liq yashil
- [ ] Reliz chiqdi va tekshirildi
- [ ] main ga qo'shildi

### Qarorlar
- A2 sababi topildi: "Своё задание" oynasi yopilgach ham diktovkani o'ziga olib qolardi (Windows fokus xabarini oyna berkitilganda yuboradi). Keyingi har bir gap o'chirilgan oynaga ketib yo'qolardi, "Распознавание" esa ekranda qolardi. Haqiqiy Windows'da ko'rildi (sinov yig'ishi 52499611975). `_jobs` haqidagi taxmin to'g'ri chiqmadi: navbat bo'sh, faqat ko'rsatkich eskirgan edi.
- A1: bitta katakli HTML jadval (matn atrofidagi ramka) jadval emas. "Csv" belgisi olib tashlandi: uni oddiy matn dasturlari ham qo'yishi mumkin.
- A3: qotish belgisi: kimdir matn kutib turganda dvigatel 20 s davomida protsessorni ham, diskni ham ishlatmasa. Yuklanishda 180 s, fayl o'qishda 90 s. Yana bitta bo'lak uchun yuqori chegara: 60 s + kompyuter tezligiga mos vaqt.
- A3: matnsiz qolgan ovoz tarixda WAV bo'lib turadi (Opus'ni faqat dvigatel yoza oladi). Tarix o'chiq bo'lsa, oxirgi 3 tasi xotirada, dastur ularni deb yopilmaydi.
- A3: qayta tanilgan matn kursorga qo'yilmaydi, bosh sahifada va tarixda chiqadi.
- A4: kech kelgan javob oynasi klaviaturani olmaydi: odam boshqa joyda yozayotgan bo'lishi mumkin.
- A4 sababli eski test talabi o'zgardi: ilgari ikkinchi diktovka SI javobini kutardi, endi darhol qo'yiladi.

## 10. Yakuniy hisobot
O'zbekcha, qisqa: reliz havolasi, qotishning asl sababi, nima o'zgardi, nima sinaldi, nima sinalmadi, foydalanuvchi Word'da tekshiradigan 5 ta qadam.
