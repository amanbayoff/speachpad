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
