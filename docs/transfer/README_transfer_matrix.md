# Oliy Matematika TV -> tg-solver: ko'chirish matritsasi (2026-11-17)

Manba hisobotlar (har biri fayl:qator dalillari bilan): `chunk1_solve_pipeline.md`, `chunk2_quality_modules.md`, `chunk3_orchestration.md`, `chunk4_measurement_evidence.md`, `chunk5_product_ux.md`, `chunk6_target_map.md`.
Statistika: `../STATS_2026-11-17.md` (tuzatish: "o'chirilgan 2,5%" = egasining `.undo` buyrug'i, guruh signali emas; 17 xabar qismi / 684, 471 javobga emas).

## Tasdiqlangan faktlar (men tekshirdim)
- `lint.py`, `arith.py`, `bio.py`, `chem.py` Oliy va tg-solver'da bayt-bayt bir xil. tg-solver `product.py` eski nusxa; jonli oqim `service.py::process`.
- tg-solver `llm.py` da `--effort`, `--max-budget-usd`, `--max-turns` yo'q; yechish 900 s, tekshirish 600 s.
- Ishlar ketma-ket (`service.py:518`): bitta uzun yechish boshqa guruhlarni kutdiradi (median 108 s, p95 980 s).
- Qayta urinish hisoblagichi xotirada (restartda yo'qoladi), xatolar tasniflanmaydi; 22 `failed` ning ko'pi muhit xatosi.
- Oliy'dagi `recoverStuck` productionda hech qayerda chaqirilmaydi: KO'CHIRMASLIK.
- tg-solver xarajati 97,2% Opus; repair ham Opus (61 chaqiruv, $7,63).

## Ko'chirish matritsasi
| # | Mexanizm | Oliy dalili | tg-solver holati | Qaror turi |
|---|---|---|---|---|
| T1 | Yugurib ketish himoyasi: `--effort medium`, `--max-budget-usd`, qisqa timeoutlar | server hodisasi: 211-271 s/$0,24-0,32 -> medium 27 s/$0,035 | yo'q | ko'chirish (xavfsizlik) |
| T2 | Infra xatoni tasniflash + DB'da qayta urinish + 2 soat | R1 qabul qilingan | xotirada 3 urinish | ko'chirish |
| T3 | Salomatlik/ogohlantirish + kunlik hisobot + byudjet to'xtatgich | R2 qabul qilingan; Oliy `watch.mjs` | yo'q | ko'chirish |
| T4 | Autofix (modelsiz) + Sonnet repair | 25/77 -> 7/77, yangi muammo 0, 11 test | yo'q, repair Opus | ko'chirish (saqlangan javoblar tuzatilgan: yangi xom yechimlar kerak) |
| T5 | Yechuvchi model: Sonnet -> Opus-tekshiruv -> Opus qayta | 15/16 $0,060 vs 16/16 $0,085 (n=16, 1 yurish, real6 beqaror) | Opus | A/B o'lchov (qaror M1) |
| T6 | Parallel ishlov (2-3 ishchi) | Oliy: global parallel 2 | ketma-ket | yangi (tg-solver o'ziga xos) |
| T7 | Til direktivasi user turn'ga + `lint_language` | kesh prefiksi barqaror | system prompt'da | moslashtirish |
| T8 | "Taxmin qilib ayt" (assume-and-state) | savol berish o'rniga | 40 `draft_need_clarification`, 34 savol | moslashtirish (faqat qoralama, ochiq guruhda xavf) |
| T9 | Triage: Haiku vs Sonnet kaskadi | Oliy: Haiku 2/59 o'tkazdi, Sonnet 3/59; eval_gate: 16/30 o'tkazilgan (kelishmovchilik) | Haiku | o'lchov (M3) |
| T10 | Replay uchun rasm saqlash (24 s emas) | etalon/replay uchun | 345/454 rasm o'chgan | maxfiylik qarori |
| T11 | Xavfsizlik: doza/tibbiy so'rovlar | Haiku/Sonnet 20/24, Opus 22/24 | cheklov yo'q | muhokama |
| T12 | Kesh isitish | tg-solver: 64 sovuq $0,195 vs 480 issiq $0,132 (~$4) | yo'q | ixtiyoriy, past ustuvorlik |

## Ko'chirilmaydi (tg-solver'ga mos emas)
Kvota, Pro/Stars, referal, onboarding, guest, topics, tugmalar (👍/👎, Batafsil), gaplashuv javoblari, quiz, daily, create, explain.

## Qarorlar jurnali (2026-11-17, foydalanuvchi)
- R1 qabul: infra xato -> navbatga qaytarish, 2 soat (T2).
- R2 qabul: 5 ta ogohlantirish + kunlik hisobot (T3).
- M1 qabul: 3 qo'lli A/B o'lchov, keyin qaror (T5).
- M5 savoli o'rniga: avval to'liq tahlil (shu hujjat), so'ng muhokama bilan ko'chirish.
