# Независимая рецензия: B650-C030–C053

Exactly B650-C030 through B650-C053 inclusive, 24 scoped_editorial_candidate fields. Independent visual and bilingual proposal review, not application verification, whole-page approval or full-manual audit.

## Результат

Проверены все 24 полных поля EN/RU в обоих направлениях. Замечаний к предложенным заменам не найдено. Разрешены 24 адресные редакторские правки в отдельной производной; hold: 0. Во всех 24 случаях дефект виден в оригинале: это **original_error**, не **extraction_error**. Технические данные и блокировки источника этим не утверждаются и не снимаются.

## Версии

- `references/errata/bear650.json` — SHA-256 `0837e05830ae788548d23dcec9dd379cb6b2eaeadf9e69bd556b30eacbbbe24b`
- `references/errata/applications.json` — SHA-256 `bc9289e77d0839a8b2da0a632378865ae03de3354e65b68c2c53f382a81adf7c`
- `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/manifest.json` — SHA-256 `f6f647ac4ebf50ae2da3e0f8d22b83e7cde1d3d8e6560e30e4410f025b5e2676`

PDF: `manuals/INT Bear 650 Service manual- EURO V,ROW & USA - navigable.pdf`, SHA-256 `299112315ec37163cb1bb9e4dd6589b49058b82ead16438554326c26dd02f914` (идентичность предоставлена родительским процессом; повторного хеширования PDF здесь не было).

## Особые наблюдения

- SROYAL leading S is printed on all six selected footer crops. Do not label these OCR errors. Printed page numbers 509, 517, 519, 521, 523, 525 are retained.
- C037 SPINCLE is printed in the diagram label; current native address is physical 516 /texts/30/text. Keep manual adjustment, LHS and before insertion.
- No numbers, unit strings, identifiers, directions or market associations are changed; lexical acceptability is not engineering-data approval.
- RU is retained for 18 fields; only the printed extraneous S is removed in both languages for the six footer fields.

C037 was located by a later targeted manifest read and directly viewed in the existing additional/B650-C037.webp original-PDF crop. The earlier ranged manifest display did not establish absence. No evidence-generation timing or manifest modification is inferred: the manifest SHA-256 recorded at initial reading and report creation is identical. Its mapping is physical page 516 /texts/30/text, not historical /texts/39/text. The separately viewed historical page-0516/source.png supplies full-page context and the printed footer 499, not a newly generated crop. This reviewer changed no evidence files, manifest, native EN/RU, PDF or raw source; only review-late.json and review-late.md were created and this provenance statement corrected.

## Адресная двусторонняя сверка

### B650-C030 — физическая 286, `/tables/0/data/table_cells/2/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: underhead are
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C030.webp`; SHA-256 `74436f51120caa0b12e1acd55173663ea1234ae092611650310c2eec904741a0`.
- Координаты: `{"l": 186.8154, "t": 154.6950999999999, "r": 292.8822, "b": 193.51856768060838, "coord_origin": "TOPLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Apply Engine Oil to bolt threads and underhead are of the bolts
- EN после: Apply Engine Oil to bolt threads and underhead area of the bolts
- RU до: Нанесите моторное масло на резьбу болтов и опорную поверхность под их головками
- RU после: Нанесите моторное масло на резьбу болтов и опорную поверхность под их головками
- Проверка EN→RU / RU→EN: area restores the noun; application remains engine oil on bolt threads and the underside bearing surface of the heads. RU already expresses both surfaces.

### B650-C031 — физическая 286, `/tables/2/data/table_cells/2/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: underhead are
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C031.webp`; SHA-256 `ca701051e71fdab2a6042ca04ce94f69e1366d580799162381165b4b2a25d1e4`.
- Координаты: `{"l": 450.5573, "t": 514.7211, "r": 556.6241, "b": 553.5445676806083, "coord_origin": "TOPLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Apply Engine Oil to bolt threads and underhead are of the bolts
- EN после: Apply Engine Oil to bolt threads and underhead area of the bolts
- RU до: Нанесите моторное масло на резьбу болтов и опорную поверхность под их головками
- RU после: Нанесите моторное масло на резьбу болтов и опорную поверхность под их головками
- Проверка EN→RU / RU→EN: Same wording in the separate table 2 cell; no transfer of torque values or lubrication scope between tables. RU already expresses both surfaces.

### B650-C032 — физическая 301, `/texts/18/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: one time ise only. Do not reuse.
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C032.webp`; SHA-256 `4bddd5751dcfb8412971e52bb66808782d16dd5431d2cd18139337cef4eaf89b`.
- Координаты: `{"l": 304.5157, "t": 85.29079999999999, "r": 515.9907000000003, "b": 63.09546850828724, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Cylinders bolts and washers are one time ise only. Do not reuse.
- EN после: Cylinders bolts and washers are one time use only. Do not reuse.
- RU до: Болты цилиндров и шайбы предназначены только для однократного использования. Не используйте повторно.
- RU после: Болты цилиндров и шайбы предназначены только для однократного использования. Не используйте повторно.
- Проверка EN→RU / RU→EN: use repairs the typo; both one-time-only and the independent prohibition on reuse remain in EN and RU. CAUTION is the adjacent native block and is not changed.

### B650-C033 — физическая 315, `/texts/22/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: Loacte
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C033.webp`; SHA-256 `7463f3d865bf50580a1536738e960fc93698241f780b120b37556ca359c42c2e`.
- Координаты: `{"l": 294.8031, "t": 612.6605000000001, "r": 527.2333000000003, "b": 588.4723212927756, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Loacte reed valves LH & RH (a) in the housings duly ensuring it is seated properly and correctly.
- EN после: Locate reed valves LH & RH (a) in the housings duly ensuring it is seated properly and correctly.
- RU до: Установите лепестковые клапаны LH и RH (a) в корпуса, убедившись, что они правильно установлены на свои места.
- RU после: Установите лепестковые клапаны LH и RH (a) в корпуса, убедившись, что они правильно установлены на свои места.
- Проверка EN→RU / RU→EN: Locate means install/position in the housings here, not merely find; RU Установите preserves the action, LH/RH, (a), and correct seating condition.

### B650-C034 — физическая 329, `/texts/8/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: gromet assemby
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C034.webp`; SHA-256 `4b0211db734a4f3c005bee0d62ca63f5d26ab0f26579b87f2a6310288551fad6`.
- Координаты: `{"l": 41.3504, "t": 362.6671, "r": 250.33470000000003, "b": 339.4789212927757, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Apply Loctite 5910 on the gromet assemby (c) before installation
- EN после: Apply Loctite 5910 on the grommet assembly (c) before installation
- RU до: Перед установкой нанесите Loctite 5910 на уплотнительную втулку в сборе (c)
- RU после: Перед установкой нанесите Loctite 5910 на уплотнительную втулку в сборе (c)
- Проверка EN→RU / RU→EN: Both misspellings are printed; grommet assembly is a lexical repair only. Loctite 5910, (c), and before installation remain. RU already preserves assembly and timing.

### B650-C035 — физическая 334, `/tables/0/data/table_cells/14/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: Inlet: 0.08mm Exaust: 0.18mm
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C035.webp`; SHA-256 `8fffcf975a347cacf135cfa11167b89d350801c435655fef93a787b6347b735e`.
- Координаты: `{"l": 477.1181, "t": 341.4981, "r": 543.7890999999998, "b": 364.68627870722435, "coord_origin": "TOPLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Inlet: 0.08mm Exaust: 0.18mm
- EN после: Inlet: 0.08mm Exhaust: 0.18mm
- RU до: Впуск: 0.08mm Выпуск: 0.18mm
- RU после: Впуск: 0.08mm Выпуск: 0.18mm
- Проверка EN→RU / RU→EN: Only Exaust changes; the visible original assigns 0.08mm to inlet and 0.18mm to exhaust, with unchanged spelling, unit and local association in EN/RU. No specification approval is implied.

### B650-C036 — физическая 352, `/tables/0/data/table_cells/14/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: stopper id necessary
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C036.webp`; SHA-256 `76a6e488cd7a139f4fa35b9ac91319e31db0790d11c1afda4446db86b3d098c1`.
- Координаты: `{"l": 350.3607, "t": 247.16289999999992, "r": 442.9147000000004, "b": 284.35107870722436, "coord_origin": "TOPLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Remove, inspect and replace the stopper id necessary.
- EN после: Remove, inspect and replace the stopper if necessary.
- RU до: Снимите, осмотрите и при необходимости замените фиксатор.
- RU после: Снимите, осмотрите и при необходимости замените фиксатор.
- Проверка EN→RU / RU→EN: if restores the printed conditional typo. Removal and inspection remain unconditional; replacement remains conditional. Native row identifies a jammed gear-shift stopper; RU фиксатор is retained, not a new glossary approval.

### B650-C037 — физическая 516, `/texts/30/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: WHEEL SPINCLE
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C037.webp`; SHA-256 `4500bece43ddc33e729db4597615176b746e59a7b98aa76e499355af19055c9b`.
- Координаты: `{"l": 128.28761406672677, "t": 572.8932589285714, "r": 152.44218575293056, "b": 601.3499999999999, "coord_origin": "TOPLEFT"}`.
- Печатный номер, непосредственно просмотренный: 499.
- EN до: MANUALLY ADJUST TO MATCH LHS LENGTH BEFORE INSERTING WHEEL SPINCLE
- EN после: MANUALLY ADJUST TO MATCH LHS LENGTH BEFORE INSERTING WHEEL SPINDLE
- RU до: ВРУЧНУЮ ОТРЕГУЛИРУЙТЕ ДЛИНУ ДО СОВПАДЕНИЯ С LHS ПЕРЕД УСТАНОВКОЙ ОСИ КОЛЕСА
- RU после: ВРУЧНУЮ ОТРЕГУЛИРУЙТЕ ДЛИНУ ДО СОВПАДЕНИЯ С LHS ПЕРЕД УСТАНОВКОЙ ОСИ КОЛЕСА
- Проверка EN→RU / RU→EN: The small original-PDF label visibly reads SPINCLE, including C rather than D; classify as original spelling, not OCR. Native current pointer is /texts/30/text (not historical /texts/39/text). Manual adjustment, LHS comparison and before inserting the axle remain in RU. Neighbor 516.5±1 is outside the edit.

### B650-C038 — физическая 526, `/texts/16/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: SROYAL ENFIELD - INTERCEPTOR BEAR 650 | SERVICE MANUAL | 509
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C038.webp`; SHA-256 `709f2b436866043416a66b21078386cecf4d75aaa7aba0fd28b78369d156bf59`.
- Координаты: `{"l": 331.8439, "t": 38.08929999999998, "r": 562.8897000000002, "b": 28.06583231939169, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: 509.
- EN до: SROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL 509
- EN после: ROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL 509
- RU до: SROYAL ENFIELD - INTERCEPTOR BEAR 650 РУКОВОДСТВО ПО ТЕХНИЧЕСКОМУ ОБСЛУЖИВАНИЮ 509
- RU после: ROYAL ENFIELD - INTERCEPTOR BEAR 650 РУКОВОДСТВО ПО ТЕХНИЧЕСКОМУ ОБСЛУЖИВАНИЮ 509
- Проверка EN→RU / RU→EN: The leading S is visibly printed, not extraneous OCR. Remove only that S in EN/RU; preserve model wording, 650 and printed page 509. Red separators are layout marks, not inserted text.

### B650-C039 — физическая 526, `/tables/0/data/table_cells/1/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: Small flate screw driver
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C039.webp`; SHA-256 `13987cf298f0ee65f0313c7e944acda66b142506837c347be1967e10e3a8ea9a`.
- Координаты: `{"l": 130.43468710550044, "t": 258.2583482142857, "r": 300.5902254283138, "b": 291.0104464285714, "coord_origin": "TOPLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Small flate screw driver
- EN после: Small flat screw driver
- RU до: Малая отвёртка с плоским жалом
- RU после: Малая отвёртка с плоским жалом
- Проверка EN→RU / RU→EN: flate to flat preserves a small flat-bladed screwdriver; RU already gives that tool without changing size or inventing a dimension.

### B650-C040 — физическая 533, `/texts/1/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: adptor
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C040.webp`; SHA-256 `f68085b874bb78c37799597738ef55fb795c456e0eb6a24149e099ffe94863de`.
- Координаты: `{"l": 31.1811, "t": 745.8937000000001, "r": 263.62620000000004, "b": 721.7055212927756, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Install the adptor on the piston rod (b) and tighten the nut.
- EN после: Install the adaptor on the piston rod (b) and tighten the nut.
- RU до: Установите переходник на шток поршня (b) и затяните гайку.
- RU после: Установите переходник на шток поршня (b) и затяните гайку.
- Проверка EN→RU / RU→EN: adaptor restores spelling only; installation on piston rod (b) and tightening the nut remain separate actions in EN/RU.

### B650-C041 — физическая 533, `/texts/17/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: scratches are bend
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C041.webp`; SHA-256 `6e3b2c10a1e9efbe4bce67cf86f040d05ddbef9faeb1474fa77944271ee19b4c`.
- Координаты: `{"l": 294.8031, "t": 302.54280000000006, "r": 527.2261000000003, "b": 278.35462129277573, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Inspect main tube for any scratches are bend if found replace the main tube.
- EN после: Inspect main tube for any scratches or bends if found replace the main tube.
- RU до: Проверьте основную трубу на наличие царапин или изгиба; при обнаружении замените основную трубу.
- RU после: Проверьте основную трубу на наличие царапин или изгиба; при обнаружении замените основную трубу.
- Проверка EN→RU / RU→EN: or bends is a disclosed editorial grammatical interpretation, not a literal PDF reading. It preserves inspection for either defect and replacement if found. RU already states this; no tolerance or new criterion is introduced.

### B650-C042 — физическая 534, `/texts/23/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: SROYAL ENFIELD - INTERCEPTOR BEAR 650 | SERVICE MANUAL | 517
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C042.webp`; SHA-256 `82f9b8d37f4e6ceb25cfc015699988db282777621f80f3b84c1d60554cace6d0`.
- Координаты: `{"l": 331.8439, "t": 38.08929999999998, "r": 562.8899, "b": 28.06583231939169, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: 517.
- EN до: SROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL 517
- EN после: ROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL 517
- RU до: SROYAL ENFIELD - INTERCEPTOR BEAR 650 РУКОВОДСТВО ПО ТЕХНИЧЕСКОМУ ОБСЛУЖИВАНИЮ 517
- RU после: ROYAL ENFIELD - INTERCEPTOR BEAR 650 РУКОВОДСТВО ПО ТЕХНИЧЕСКОМУ ОБСЛУЖИВАНИЮ 517
- Проверка EN→RU / RU→EN: Leading S is printed. Its editorial deletion in both languages preserves all brand/model text and printed page 517.

### B650-C043 — физическая 536, `/texts/15/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: SROYAL ENFIELD - INTERCEPTOR BEAR 650 | SERVICE MANUAL | 519
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C043.webp`; SHA-256 `bc79ff2b82b6e2beb64872fc19fed4dc8ef82ed5c954f05e225cff7cab7571c7`.
- Координаты: `{"l": 331.8439, "t": 38.08929999999998, "r": 562.8899, "b": 28.06583231939169, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: 519.
- EN до: SROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL 519
- EN после: ROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL 519
- RU до: SROYAL ENFIELD - INTERCEPTOR BEAR 650 РУКОВОДСТВО ПО ТЕХНИЧЕСКОМУ ОБСЛУЖИВАНИЮ 519
- RU после: ROYAL ENFIELD - INTERCEPTOR BEAR 650 РУКОВОДСТВО ПО ТЕХНИЧЕСКОМУ ОБСЛУЖИВАНИЮ 519
- Проверка EN→RU / RU→EN: Leading S is printed. Its editorial deletion in both languages preserves all brand/model text and printed page 519.

### B650-C044 — физическая 538, `/texts/17/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: SROYAL ENFIELD - INTERCEPTOR BEAR 650 | SERVICE MANUAL | 521
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C044.webp`; SHA-256 `f05db880e48ae47570351e71fe8b099889da18473cf14d8c1997adb60433c1a2`.
- Координаты: `{"l": 331.8439, "t": 38.08929999999998, "r": 562.89, "b": 28.06583231939169, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: 521.
- EN до: SROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL 521
- EN после: ROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL 521
- RU до: SROYAL ENFIELD - INTERCEPTOR BEAR 650 РУКОВОДСТВО ПО ТЕХНИЧЕСКОМУ ОБСЛУЖИВАНИЮ 521
- RU после: ROYAL ENFIELD - INTERCEPTOR BEAR 650 РУКОВОДСТВО ПО ТЕХНИЧЕСКОМУ ОБСЛУЖИВАНИЮ 521
- Проверка EN→RU / RU→EN: Leading S is printed. Its editorial deletion in both languages preserves all brand/model text and printed page 521.

### B650-C045 — физическая 540, `/texts/17/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: SROYAL ENFIELD - INTERCEPTOR BEAR 650 | SERVICE MANUAL | 523
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C045.webp`; SHA-256 `9262b587660297be4a3403b217485f9a60a0caf6b9bf72a568ab9a13485a7074`.
- Координаты: `{"l": 331.8439, "t": 38.08929999999998, "r": 562.8901, "b": 28.06583231939169, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: 523.
- EN до: SROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL 523
- EN после: ROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL 523
- RU до: SROYAL ENFIELD - INTERCEPTOR BEAR 650 РУКОВОДСТВО ПО ТЕХНИЧЕСКОМУ ОБСЛУЖИВАНИЮ 523
- RU после: ROYAL ENFIELD - INTERCEPTOR BEAR 650 РУКОВОДСТВО ПО ТЕХНИЧЕСКОМУ ОБСЛУЖИВАНИЮ 523
- Проверка EN→RU / RU→EN: Leading S is printed. Its editorial deletion in both languages preserves all brand/model text and printed page 523.

### B650-C046 — физическая 542, `/texts/2/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: SROYAL ENFIELD - INTERCEPTOR BEAR 650 | SERVICE MANUAL | 525
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C046.webp`; SHA-256 `477c753db296a492c2595356ef660fd9a618990d7d30c0d1589716eeb6c76371`.
- Координаты: `{"l": 331.8439, "t": 38.08929999999998, "r": 562.8899, "b": 28.06583231939169, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: 525.
- EN до: SROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL 525
- EN после: ROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL 525
- RU до: SROYAL ENFIELD - INTERCEPTOR BEAR 650 РУКОВОДСТВО ПО ТЕХНИЧЕСКОМУ ОБСЛУЖИВАНИЮ 525
- RU после: ROYAL ENFIELD - INTERCEPTOR BEAR 650 РУКОВОДСТВО ПО ТЕХНИЧЕСКОМУ ОБСЛУЖИВАНИЮ 525
- Проверка EN→RU / RU→EN: Leading S is printed. Its editorial deletion in both languages preserves all brand/model text and printed page 525.

### B650-C047 — физическая 550, `/texts/10/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: fuel stainer
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C047.webp`; SHA-256 `0563eec66cacf73650ad814e47f1c664b0a728c2b0e5c412f99467b655341383`.
- Координаты: `{"l": 331.6517, "t": 417.1513, "r": 564.1016999999999, "b": 392.96312129277567, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Replace fuel stainer (a) whenever it is removed / damaged.
- EN после: Replace fuel strainer (a) whenever it is removed / damaged.
- RU до: Заменяйте сетчатый топливный фильтр (a) при каждом снятии / повреждении.
- RU после: Заменяйте сетчатый топливный фильтр (a) при каждом снятии / повреждении.
- Проверка EN→RU / RU→EN: strainer restores the fuel-screen noun; whenever removed / damaged and (a) remain. RU explicitly keeps replacement on every removal, not only when damaged.

### B650-C048 — физическая 642, `/texts/23/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: Throttle Position Senor
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C048.webp`; SHA-256 `cbadc3d83773ccad6e7987e4e650284b166a9374bd971f12d4fe9df091a8a9c6`.
- Координаты: `{"l": 68.0315, "t": 242.33769999999993, "r": 183.8655000000001, "b": 233.1495212927756, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Throttle Position Senor
- EN после: Throttle Position Sensor
- RU до: Датчик положения дроссельной заслонки
- RU после: Датчик положения дроссельной заслонки
- Проверка EN→RU / RU→EN: Sensor repairs printed Senor. RU names a throttle-position sensor already; no new component or operation is added.

### B650-C049 — физическая 661, `/texts/0/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: ignition coi.
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C049.webp`; SHA-256 `44ed499ea7f0a0d1e1aa3672118de49cc82fa8a049a0213f6502a85e06967d8d`.
- Координаты: `{"l": 31.1811, "t": 769.7697000000001, "r": 263.6187, "b": 745.5815212927756, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Loosen and remove. cap bolts 4 Nos (M6) (a) from LHS and RHS ignition coi.
- EN после: Loosen and remove. cap bolts 4 Nos (M6) (a) from LHS and RHS ignition coil.
- RU до: Ослабьте и снимите 4 болта с цилиндрической головкой (M6) (a) с катушек зажигания LHS и RHS.
- RU после: Ослабьте и снимите 4 болта с цилиндрической головкой (M6) (a) с катушек зажигания LHS и RHS.
- Проверка EN→RU / RU→EN: coil repairs the missing final l only. Loosen/remove, total 4, M6, (a), LHS and RHS remain. RU plural катушек expresses the two sides without changing the fastener count.

### B650-C050 — физическая 678, `/texts/9/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: Locket and tighten
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C050.webp`; SHA-256 `0fdc5a1e0c4e4a33dffea47d294e2a90205c1307fbe112016f9480b8d2111e37`.
- Координаты: `{"l": 68.0315, "t": 311.49300000000005, "r": 300.4765000000003, "b": 287.2976685082873, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Locket and tighten 2 Nos Hex socket head screws (M5) (a) into guide plate (b).
- EN после: Locate and tighten 2 Nos Hex socket head screws (M5) (a) into guide plate (b).
- RU до: Установите и затяните 2 винта с внутренним шестигранником (M5) (a) в направляющей пластине (b).
- RU после: Установите и затяните 2 винта с внутренним шестигранником (M5) (a) в направляющей пластине (b).
- Проверка EN→RU / RU→EN: Locate is the editorial reading in an installation instruction; RU Установите и затяните preserves both actions, 2, M5, screw type, (a), guide plate (b). It does not add Loctite or locking compound.

### B650-C051 — физическая 724, `/texts/7/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: cluster connert
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C051.webp`; SHA-256 `cc67c43fe1430492633a466312029a9298742517976c96c4a9977d676bee23ef`.
- Координаты: `{"l": 68.0315, "t": 299.5457, "r": 277.3627000000001, "b": 290.35036850828726, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: 707.
- EN до: Locate the cluster connert (a) into the vehicle
- EN после: Locate the cluster connector (a) into the vehicle
- RU до: Установите разъём комбинации приборов (a) на мотоцикле
- RU после: Установите разъём комбинации приборов (a) на мотоцикле
- Проверка EN→RU / RU→EN: connector is supported by the local instrument-cluster connection context and visible Fig. 11.12.7 connector. This does not change Locate to Connect or merge the subsequent Connect cluster connection step. RU retains position/install and (a).

### B650-C052 — физическая 756, `/tables/0/data/table_cells/31/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: Resistence
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C052.webp`; SHA-256 `18af6b282c1ba55be2c733bdebd1941b3e6e3ac884117a9d5430ba7d85d39411`.
- Координаты: `{"l": 219.6375, "t": 541.4042, "r": 265.1114999999999, "b": 550.5923787072243, "coord_origin": "TOPLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Resistence
- EN после: Resistance
- RU до: Сопротивление
- RU после: Сопротивление
- Проверка EN→RU / RU→EN: Resistance repairs the glossary word; native paired symbol R is unchanged. RU Сопротивление already matches. This is not a measurement or permission to change units.

### B650-C053 — физическая 310, `/texts/17/text`

- Решение: `allow_scoped_editorial_derivative`; исходный дефект: `original_error`.
- На оригинале: rocker carrierrs
- Кроп: `artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C053.webp`; SHA-256 `4e7c47e34af12f90516995a6efc7ee6a199476ca03037c4f7de92dde7c719922`.
- Координаты: `{"l": 331.6535, "t": 497.5969, "r": 557.5460000000004, "b": 473.4015685082873, "coord_origin": "BOTTOMLEFT"}`.
- Печатный номер, непосредственно просмотренный: не виден в выбранном кропе; не вычислялся.
- EN до: Gently depress the spring (a) and install into rocker carrierrs (b).
- EN после: Gently depress the spring (a) and install into rocker carriers (b).
- RU до: Осторожно сожмите пружину (a) и установите её в опоры коромысел (b).
- RU после: Осторожно сожмите пружину (a) и установите её в опоры коромысел (b).
- Проверка EN→RU / RU→EN: carriers repairs spelling only. Gently depress the spring (a) and install it into rocker carriers (b) remain in EN/RU; no force, dimension or new procedure added.

## Границы и повторная проверка

Direct visual inspection of all 23 selected crops on full-pixel contact sheets 05–09 plus individual B650-C037.webp; current native EN/RU exact fields and adjacent EN blocks/table rows read. Historical source.png pages 516 and 724 additionally viewed for context. No extraction/OCR/conversion executed.

Шесть существующих APPLY-001–006 из applications.json исключены из этой рецензии. Полные страницы, инженерная корректность инструкций, скрытые элементы и прочие кандидаты не одобрены. Все снимки native EN/RU с SHA-256 включены в JSON.

После применения родительскому процессу требуется связать итоговые файлы с точными en_before/en_after и ru_before/ru_after, проверить неизменность соседних данных и native export/provenance. Здесь итоговая производная не проверялась. Открытых смысловых замечаний к самим 24 предложениям нет. Tests/build/lint/formatters и повторная конвертация не запускались.
