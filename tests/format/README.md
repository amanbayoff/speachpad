# Aqlli formatlash: sifat holati (1.5.5, reliz qilinmagan)

Tanlangan model: Qwen3.5-2B Q4_K_M (1,28 GB). O'lchash: `scripts/format_bench.py`, `final` qismi (har tilda 8 matn), protsessor, 4 yadro.

| | o'zbekcha | qozoqcha | ruscha | talab |
|---|---|---|---|---|
| "Tartiblash": raqam, ism, inkor saqlangan | 8/8 | 8/8 | 8/8 | hammasi |
| "Tartiblash": asl so'zlar tartibi bilan | 100 % | 100 % | 100 % | 98 % |
| Oddiy matnga qaytgan | 0 | 0 | 0 | ko'pi bilan 15 % |
| 100 so'zga (qisqa matnlar) | 21-24 s | 23 s | 17 s | 40 s |
| "Qayta yozish": qo'shilgan fakt | 0 | 0 | 0 | 0 |
| "Qayta yozish": yaxshilangan (qat'iy baho) | **6/8 = 75 %** | 7/8 | 7/8 | **80 %** |

Qat'iy baho: yangi xato chiqqan yoki faqat sarlavha qo'shilgan matn yaxshilangan hisoblanmaydi. Mezonni natijaga moslab yumshatma.

To'siq: tinish belgisiz aytilgan matnda gap chegarasi ba'zan xato qo'yiladi ("…вечером вернёмся на берегу озера. Пробудем 5 часов").
Uch xil urinish bo'ldi:

1. Ko'rsatmaga har tilda yana bitta misol: qisman yordam berdi, kodda qoldi.
2. Shubhali joyda ikkala variantni 8 so'z oldinga yozib solishtirish: natija o'zgarmadi, 100 so'zga 3 s qo'shdi, olib tashlandi.
3. Asl matnni ko'rsatmasdan baholatish: ancha yomon, olib tashlandi.

Dvigatel va model `models-v1` ga hali qo'yilmagan: `packs.SMART` dagi zip hajmi va sha256 vaqtincha, shuning uchun `build` ning
"Test the offline formatting without internet" qadami yiqiladi. Qo'yish: commit xabariga `[publish engine]`.
