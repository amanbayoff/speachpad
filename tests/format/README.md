# Aqlli formatlash: sifat holati (1.5.5)

Model: Qwen3.5-2B Q4_K_M, lug'ati `scripts/make_format_model.py` bilan kesilgan (1281 MB o'rniga 1096 MB, qolgan vaznlar o'zgarmagan).
O'lchash: `scripts/format_bench.py`, `final` qismi (har tilda 8 matn), protsessor, 4 yadro. Uslub: "Tartiblash".

| | o'zbekcha | qozoqcha | ruscha | talab |
|---|---|---|---|---|
| Raqam, ism, inkor saqlangan | 8/8 | 8/8 | 8/8 | hammasi |
| Asl so'zlar tartibi bilan | 100 % | 100 % | 100 % | 98 % |
| Oddiy matnga qaytgan | 0 | 0 | 0 | ko'pi bilan 15 % |
| 100 so'zga, optimallashtirishdan oldin | 21 s | 23 s | 17 s | 40 s |
| 100 so'zga, hozir | 11,5 s | 10,2 s | 6,9 s | 40 s |

Xotira cho'qqisi 1580 MB o'rniga 1357 MB, shundan o'ziniki ≈310 MB (qolgani model fayli, Windows istagan payt bo'shata oladi).

Tezlik qayerdan: so'zlar oldindan ma'lum, shuning uchun gap bir yo'la hisoblanadi va model faqat belgilarga rozimi, tekshiriladi
(`Writer::check`, `Guide::ahead`). Sinalgan, lekin olinmagan: vaznlarni qayta joylash (foydasi oz, 1,3 GB xotira), Q4_0 (barqaror tez emas),
Q3_K_M (922 MB, lekin tezroq emas va sarlavhada grammatik xato qildi).

## Tayyor matn (1.5.6)

O'lchash: `scripts/format_bench.py … --written`, matnlar `ready.txt` da: 23 ta, lotin, kirill, qozoqcha, ruscha; abzasli, ro'yxatli, belgisi bor va yo'q.

| | o'zbekcha | qozoqcha | ruscha |
|---|---|---|---|
| Formatlangan, raqam/ism/inkor va alifbo saqlangan | 9/9 | 5/5 | 9/9 |
| Asl so'zlar tartibi bilan, qo'shilgan so'z | 100 %, 0 | 100 %, 0 | 100 %, 0 |
| 100 so'zga | 12,3 s | 11,1 s | 7,1 s |

Chegara (`ready.LEAST`): 2–15 so'zli matnlarda model ≈5 so'zdan foyda beradi (belgi, ro'yxat), undan qisqasida o'zgartiradigan narsa yo'q.
Modelning tayyor matndagi odatlari (`markup.py`, `ready.py` tuzatadi): verguldan keyin qator uzadi, ";" qo'yadi, har gapni alohida abzas qiladi, ro'yxat bandiga nuqta qo'yadi.

## "Qayta yozish" uslubi: dasturda yo'q

Kodda bor (`rewrite`), sozlamada ko'rsatilmaydi: o'zbekchada 8 matndan 6 tasi yaxshilangan (75 %, talab 80 %), qozoqcha va ruscha 7/8.
Qat'iy baho: yangi xato chiqqan yoki faqat sarlavha qo'shilgan matn yaxshilangan hisoblanmaydi. Mezonni natijaga moslab yumshatma.

To'siq: tinish belgisiz aytilgan matnda gap chegarasi ba'zan xato qo'yiladi ("…вечером вернёмся на берегу озера. Пробудем 5 часов").
"Tartiblash"da ham uchraydi, lekin so'zlar o'zgarmaydi. Uch xil urinish bo'ldi:

1. Ko'rsatmaga har tilda yana bitta misol: qisman yordam berdi, kodda qoldi.
2. Shubhali joyda ikkala variantni 8 so'z oldinga yozib solishtirish: natija o'zgarmadi, olib tashlandi.
3. Asl matnni ko'rsatmasdan baholatish: ancha yomon, olib tashlandi.

## Ichki model bilan tarjima, tuzatish va uslub (1.6.0)

Talab o'lchashdan oldin yozilgan va natijaga qarab o'zgartirilmaydi. Amal (tarjimada: har bir yo'nalish) faqat to'rttalasi bajarilsa qo'shiladi:

1. Raqam, ism va inkor 8 matnning hammasida saqlangan (ism boshqa alifboda yozilishi mumkin, boshqa ismga aylanishi mumkin emas).
2. Ma'no 8 matndan kamida 7 tasida to'g'ri: gap tushib qolmagan, qo'shilmagan, teskarisiga aylanmagan. Tuzatishda xatolar tuzatilgan va
   to'g'ri so'zlar buzilmagan. Uslubda matn so'ralgan tomonga haqiqatan o'zgargan.
3. Javob 8 tadan 8 tasida kerakli til va alifboda. O'zbekcha lotin va kirill alohida yo'nalish.
4. 100 so'zga ko'pi bilan 40 s (protsessor, 4 yadro), cho'zilib ketgan yoki to'xtamagan javob yo'q.

O'lchash: `scripts/tasks_bench.py`, matnlar `tasks.txt` da: 8 ta matnning o'zbekcha, qozoqcha, ruscha, inglizcha varianti va xatoli varianti.
Model lug'ati kesilgan (lotin, kirill, gruzin, arman), shuning uchun boshqa yozuvli tillar umuman o'lchanmaydi va taklif qilinmaydi.

### Natija: hech bir amal qo'shilmadi

O'lchangan: protsessor, 4 yadro, dasturning o'z modeli, 34 yo'nalish, har birida 8 matn. Birinchi uch ustun avtomatik hisob, "O'qib tekshirish" esa
birinchi topilgan rad etish sababi (bitta raqam, ism yoki inkor xatosi yetarli). Raqam ustuni "2 marta" → "два раза" kabi so'z bilan yozilganini ham xato
sanaydi, u o'qiyotganda to'g'ri deb olindi. Harf ustuni o'zbek kirillida ishonchsiz: til aniqlagich uni tatarcha deb o'ylaydi, shuning uchun o'zbek kirilli
javoblari faqat o'qib baholandi.

| Yo'nalish | Harf | Raqam | 100 so'zga, s | O'qib tekshirish |
|---|---|---|---|---|
| uz → kk | 7/8 | 7/8 | 22,3 | tilsiz so'zlar, "isitmam tushdi" → "сөйлемім түсінді" |
| uz → ru | 8/8 | 7/8 | 14,3 | "isitmam tushdi" → "слушать не понял", Alisher tushib qolgan, "shartnoma tugaydi" → "вступает в силу" |
| uz → en | 7/8 | 7/8 | 15,0 | bitta matn tarjima qilinmagan, 15-iyul → 15 August, "ertaga" → "on Monday" |
| uz kirill → kk | 4/8 | 8/8 | 21,3 | javobning ko'pi o'zbekcha qolgan |
| uz kirill → ru | 7/8 | 7/8 | 16,2 | "tug'ilgan kuniga bora olmayman" → "позавтракать не могу" |
| uz kirill → en | 8/8 | 6/8 | 26,6 | "band qilganimiz yo'q" → "already cancelled", Alisher → Aliyesh |
| kk → uz (lotin, kirill) | 0/8 | 7/8 | 26,1; 24,9 | javob qozoqcha |
| kk → ru | 8/8 | 7/8 | 17,1 | 1 наурыз → 1 января, "сүт таусылды" → "продают молоко" |
| kk → en | 8/8 | 6/8 | 16,4 | 15 шілде → September 15, Bekzod tushib qolgan |
| ru → uz | 1/8 | 6/8 | 25,4 | javob ruscha, bittasi to'xtamagan |
| ru → uz kirill | 0/8 | 8/8 | 17,4 | javob ruscha, qozoqcha yoki ma'nosiz |
| ru → kk | 5/8 | 7/8 | 25,0 | uch matn ruscha qolgan |
| ru → en | 8/8 | 7/8 | 14,0 | Dilnoza → Dilynoza, Otabek → Ottebek, so'm → rubles |
| en → uz | 8/8 | 7/8 | 13,6 | bir matn o'rniga butunlay boshqa gap |
| en → uz kirill | 0/8 | 5/8 | 72,2 | uchtasi to'xtamagan, sekin |
| en → kk | 6/8 | 7/8 | 17,4 | "ертең" → "бұрылыс күні", Alisher → Ализер |
| en → ru | 8/8 | 7/8 | 11,3 | eng yaxshisi, ammo ma'no 5/8: ikki joyda so'm → сом, "Магазин закончился молоком" |
| Tuzatish uz | 8/8 | 8/8 | 22,7 | "tayyorlamagan" → "tayyorlagan", "7 kun kutmaymiz" → "kutamiz" |
| Tuzatish uz kirill | 0/8 | 8/8 | 22,5 | "stul" → "истиқомат қилиш", bir javob ruscha |
| Tuzatish kk | 8/8 | 6/8 | 23,0 | "баралмаймын" → "барамын" |
| Tuzatish ru | 8/8 | 7/8 | 13,1 | "12 яиц, сахар не купила" → "12 ячеек сахара", "сумов" → "рублей" |
| Rasmiy uz | 8/8 | 6/8 | 21,1 | "yo'talim o'tgani yo'q" → "yo'ta harakatini amalga oshirish imkoniyati yo'q" |
| Rasmiy uz kirill | 0/8 | 8/8 | 20,6 | olti matn o'zgarmagan, "qimmat" → "қулай эмас" |
| Rasmiy kk | 8/8 | 6/8 | 22,1 | "маған хабар беріңіз" → "сізге хабарласыңыз" |
| Rasmiy ru | 8/8 | 3/8 | 12,8 | "Отабек не может принимать решение" → "принимает Отабек" |
| Sodda uz | 8/8 | 8/8 | 19,4 | "sut tugadi" → "sut olib keldim", "boramiz" → "yaramiz" |
| Sodda uz kirill | 0/8 | 7/8 | 29,7 | bir matn to'xtamagan |
| Sodda kk | 8/8 | 7/8 | 21,8 | "қызуым түсті" → "қызығушылық сезіп тұрмын" |
| Sodda ru | 8/8 | 7/8 | 12,0 | ma'no buzilmagan, ammo to'rt matn deyarli o'zgarmagan: soddalashtirmaydi |
| Qisqa uz | 8/8 | 7/8 | 29,4 | bir matn to'xtamagan |
| Qisqa uz kirill | 0/8 | 8/8 | 21,6 | "xabar bering" → "хабар беришингиз шарт эмас" |
| Qisqa kk | 8/8 | 8/8 | 21,1 | "ертең" va "жазбаша" tushib qolgan (ma'no 6/8), ikki matn qisqarmagan |
| Qisqa ru | 8/8 | 8/8 | 12,5 | "Отабек не может принимать решение" → "Решение принимает Отабек" |

Xulosa: model bu ishlar uchun kichik, xatolari esa ravon yozilgani uchun ko'zga tashlanmaydi. Shuning uchun tarjima, tuzatish va uslub menyuning
"SpeechPad · internetsiz" qismida yo'q, faqat foydalanuvchi ulagan model (jumladan, shu kompyuterdagi Ollama) bilan ishlaydi. Javoblarni bitta odam emas,
dasturni yozgan yordamchi o'qigan: bu til mutaxassisining bahosi emas.
