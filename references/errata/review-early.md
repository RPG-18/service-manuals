# Independent early-candidate review

## Scope and verdict

Reviewed exactly 19 candidates: B650-C001, B650-C010, B650-C013, B650-C014, B650-C015, B650-C016, B650-C017, B650-C018, B650-C019, B650-C020, B650-C021, B650-C022, B650-C023, B650-C024, B650-C025, B650-C026, B650-C027, B650-C028, B650-C029. All remain scoped_editorial_candidate. All 19 exact editorial changes are recommended; no new blocking conflict found. This is not approval of other candidates, the six existing applications, engineering data, source blockers, or an unreviewed final derivative.

All selected defects are visibly present in the original PDF (including spacing). None is classified as an OCR-only correction. Existing RU should remain unchanged except C019: the proposed has to requires необходимо, not следует.

## Input binding

- references/errata/bear650.json: SHA-256 0837e05830ae788548d23dcec9dd379cb6b2eaeadf9e69bd556b30eacbbbe24b
- references/errata/applications.json: SHA-256 bc9289e77d0839a8b2da0a632378865ae03de3354e65b68c2c53f382a81adf7c
- Navigable PDF SHA-256 recomputed: 299112315ec37163cb1bb9e4dd6589b49058b82ead16438554326c26dd02f914; 757 pages observed.
- All 19 exact native EN/RU before-fields matched the candidate registry; per-file hashes and exact before/after strings are in review-early.json.

## Visual evidence

Contact sheets 01–04 were located using manifest records, not assumed ordering. Individual C016/C017 crops were too small and C022 cut the word bottom; fresh selected-page renders resolved these limitations. C014 spacing was also enlarged. No whole-manual processing or OCR rerun was performed.

- Physical page 18: artifacts/bear650-errata-evidence-20261115-130723-310777/review-details/page-18-detail.webp; top-left PDF-point crop [45, 638, 240, 700], scale 12, SHA-256 edc3876020228e1c56fe2f15f334b91e5e542ee648cf2a65af3e9269566db70b.
- Physical page 85: artifacts/bear650-errata-evidence-20261115-130723-310777/review-details/page-85-detail.webp; top-left PDF-point crop [125, 355, 310, 400], scale 5, SHA-256 47e57b2f5e91dacc624d8450273069c67ea8a7c0296a11e2fb7c1621cc144ef2.
- Physical page 11: artifacts/bear650-errata-evidence-20261115-130723-310777/review-details/page-11-detail.webp; top-left PDF-point crop [60, 200, 575, 250], scale 4, SHA-256 8c60706b0209e358344786e78d43f88319621fdfc1bb324b28f3cdf4038e4a90.

## Per-candidate conclusions

### B650-C001 — physical page 285, /texts/11/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: positoned.
- Only positoned → positioned. Both shaft names and the rotate-to-align instruction are preserved; RU intentionally retains mainshaft/countershaft without assigning primary/secondary roles. Q0080 remains unresolved.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C001.webp; bbox {"l": 31.6063, "t": 321.9295000000001, "r": 264.07330000000024, "b": 267.74132129277575, "coord_origin": "BOTTOMLEFT"}.
- EN before: The gear shifter forks are positoned in the respective grooves in the gears on mainshaft and countershaft (Rotate gear shifter drum to align the forks against the gears).
- EN after: The gear shifter forks are positioned in the respective grooves in the gears on mainshaft and countershaft (Rotate gear shifter drum to align the forks against the gears).
- RU before: Вилки переключения передач расположены в соответствующих канавках шестерён на валах коробки передач (mainshaft) и (countershaft) (поверните барабан переключения передач, чтобы совместить вилки с шестернями).
- RU after: Вилки переключения передач расположены в соответствующих канавках шестерён на валах коробки передач (mainshaft) и (countershaft) (поверните барабан переключения передач, чтобы совместить вилки с шестернями).
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C010 — physical page 516, /texts/22/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: calipersuit- / ably.(Refer-----------).
- The PDF itself joins caliper and suitably before the line-end hyphen; this is not an OCR-created missing space. Insert only the word boundary. Preserve RH, the incomplete first sentence, and the blank reference; do not invent a remove/install action.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C010.webp; bbox {"l": 331.6535, "t": 522.481, "r": 564.0945, "b": 498.29292129277565, "coord_origin": "BOTTOMLEFT"}.
- EN before: Wheel caliper on fork end RH. Support calipersuitably.(Refer-----------)
- EN after: Wheel caliper on fork end RH. Support caliper suitably.(Refer-----------)
- RU before: Тормозной суппорт колеса на нижней части вилки RH. Обеспечьте подходящую опору для суппорта.(См.-----------)
- RU after: Тормозной суппорт колеса на нижней части вилки RH. Обеспечьте подходящую опору для суппорта.(См.-----------)
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C013 — physical page 3, /texts/5/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: permision; written form the.
- The printed typo permision is real. Correct only permission, not written form the. RU already expresses written permission from the named owner; copyright year, Royal Enfield and Eicher Motors Ltd. remain unchanged.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C013.webp; bbox {"l": 68.0315, "t": 75.25369999999998, "r": 564.0197000000009, "b": 56.93609923954375, "coord_origin": "BOTTOMLEFT"}.
- EN before: "© Copyright 2024 Royal Enfield (A unit of Eicher Motors Ltd.). All rights reserved. No part of this service manual shall be copied, distributed or otherwise dealt without the express permision in written form the Royal Enfield who remains the sole owner of this manual."
- EN after: "© Copyright 2024 Royal Enfield (A unit of Eicher Motors Ltd.). All rights reserved. No part of this service manual shall be copied, distributed or otherwise dealt without the express permission in written form the Royal Enfield who remains the sole owner of this manual."
- RU before: «© Авторское право 2024 Royal Enfield (подразделение Eicher Motors Ltd.). Все права защищены. Никакая часть этого сервисного руководства не может копироваться, распространяться или использоваться иным образом без прямо выраженного письменного разрешения Royal Enfield, которая остаётся единственным владельцем этого руководства».
- RU after: «© Авторское право 2024 Royal Enfield (подразделение Eicher Motors Ltd.). Все права защищены. Никакая часть этого сервисного руководства не может копироваться, распространяться или использоваться иным образом без прямо выраженного письменного разрешения Royal Enfield, которая остаётся единственным владельцем этого руководства».
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C014 — physical page 11, /texts/5/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: thismanual; o f.
- Enlarged fresh PDF rendering confirms both missing boundary in thismanual and visible internal space in o f are present in the original. Classify as original typography, not OCR spacing. RU already preserves the competence assumption without turning it into an added service instruction.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C014.webp; bbox {"l": 68.0315, "t": 635.0782, "r": 564.4780000000001, "b": 599.4900212927756, "coord_origin": "BOTTOMLEFT"}.
- EN before: While it is not possible to comprehensively capture all the service practices in thismanual, it is expected that the technically competent person would have a basic knowledge and understanding o f carrying out systematic service and overhauling procedures.
- EN after: While it is not possible to comprehensively capture all the service practices in this manual, it is expected that the technically competent person would have a basic knowledge and understanding of carrying out systematic service and overhauling procedures.
- RU before: Хотя в этом руководстве невозможно исчерпывающе описать все приёмы обслуживания, предполагается, что технически компетентный специалист обладает базовыми знаниями и пониманием последовательного выполнения процедур обслуживания и капитального ремонта.
- RU after: Хотя в этом руководстве невозможно исчерпывающе описать все приёмы обслуживания, предполагается, что технически компетентный специалист обладает базовыми знаниями и пониманием последовательного выполнения процедур обслуживания и капитального ремонта.
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C015 — physical page 18, /texts/17/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: Dissassembly.
- Printed doubled s is confirmed. Disassembly / Разборка are equivalent; no RU change needed.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C015.webp; bbox {"l": 38.9975, "t": 101.35429999999997, "r": 105.9215, "b": 91.1423504201681, "coord_origin": "BOTTOMLEFT"}.
- EN before: Dissassembly
- EN after: Disassembly
- RU before: Разборка
- RU after: Разборка
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C016 — physical page 18, /texts/19/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: Rechrge if Open Circuit Voltage.
- Initial supplied crop was insufficient for a defensible spelling read. Fresh physical-page-18 enlarged rendering confirms Rechrge on the right-hand battery. Recharge is allowed; preserve the separate continuation /texts/20/text (is less than 12.4V) and matching RU. No threshold or condition reconstruction.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C016.webp; bbox {"l": 196.3016771999998, "t": 169.29401308442334, "r": 219.37995588787894, "b": 160.4491713373949, "coord_origin": "BOTTOMLEFT"}.
- EN before: Rechrge if Open Circuit Voltage
- EN after: Recharge if Open Circuit Voltage
- RU before: Зарядите, если напряжение разомкнутой цепи
- RU after: Зарядите, если напряжение разомкнутой цепи
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C017 — physical page 18, /texts/22/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: Rechrge if Open Circuit Voltage.
- Initial supplied crop was insufficient for a defensible spelling read. Fresh physical-page-18 enlarged rendering confirms Rechrge on the left-hand battery. Recharge is allowed; preserve the separate continuation /texts/23/text (is less than 12.4V) and matching RU. No threshold or condition reconstruction.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C017.webp; bbox {"l": 66.86971919999995, "t": 183.68480622530376, "r": 89.70182976727278, "b": 173.95000969651448, "coord_origin": "BOTTOMLEFT"}.
- EN before: Rechrge if Open Circuit Voltage
- EN after: Recharge if Open Circuit Voltage
- RU before: Зарядите, если напряжение разомкнутой цепи
- RU after: Зарядите, если напряжение разомкнутой цепи
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C018 — physical page 33, /texts/19/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: Passange.
- The original label visibly reads Passange. Passage is an ordinary descriptive noun; RU already says Масляный канал. Retain Transmission and Crank Case Lower, without inferring oil-flow topology.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C018.webp; bbox {"l": 252.4219, "t": 146.7953404, "r": 461.1556502799998, "b": 137.52744291536283, "coord_origin": "BOTTOMLEFT"}.
- EN before: Oil Passange Transmission (Crank Case Lower)
- EN after: Oil Passage Transmission (Crank Case Lower)
- RU before: Масляный канал трансмиссии (нижняя часть картера двигателя)
- RU after: Масляный канал трансмиссии (нижняя часть картера двигателя)
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C019 — physical page 73, /texts/23/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: hence as to be replaced only as a complete assembly.
- Original visibly says as to, not has to: this is a declared editorial grammar interpretation, not source-faithful OCR recovery. The proposed has to construction expresses obligation, so RU необходимо is required with this EN change; do not retain the weaker следует. No serviceable parts and only as a complete assembly are retained. Leading U+0007 is left untouched. Manufacturer confirmation is not claimed.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C019.webp; bbox {"l": 342.5394, "t": 321.2432, "r": 550.9528999999999, "b": 284.0550212927757, "coord_origin": "BOTTOMLEFT"}.
- EN before: [U+0007]The oil pump does not have any serviceable parts, hence as to be replaced only as a complete assembly.
- EN after: [U+0007]The oil pump does not have any serviceable parts, hence has to be replaced only as a complete assembly.
- RU before: Масляный насос не содержит обслуживаемых деталей, поэтому его следует заменять только целиком в сборе.
- RU after: Масляный насос не содержит обслуживаемых деталей, поэтому его необходимо заменять только целиком в сборе.
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C020 — physical page 84, /texts/1/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: scrap.
- Original warning visibly uses scrap. Scrape is the local verb correction; prohibition on sharp tools and gasket/joint-face objects are unchanged. RU already accurately says соскабливания.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C020.webp; bbox {"l": 41.6811, "t": 746.7777000000001, "r": 252.7260000000003, "b": 724.5823685082873, "coord_origin": "BOTTOMLEFT"}.
- EN before: Do not use a sharp tool to scrap the gasket material from the joint faces.
- EN after: Do not use a sharp tool to scrape the gasket material from the joint faces.
- RU before: Не используйте острый инструмент для соскабливания материала прокладки с сопрягаемых поверхностей.
- RU after: Не используйте острый инструмент для соскабливания материала прокладки с сопрягаемых поверхностей.
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C021 — physical page 84, /texts/2/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: scrap.
- Original warning visibly uses scrap. Scrape retains If required, only, soft AND blunt. RU already preserves these constraints. Review together with C020; neither warning is weakened.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C021.webp; bbox {"l": 41.6811, "t": 715.1084000000001, "r": 252.7370000000003, "b": 692.9130685082873, "coord_origin": "BOTTOMLEFT"}.
- EN before: If required scrap only with a soft and blunt tool.
- EN after: If required scrape only with a soft and blunt tool.
- RU before: При необходимости соскабливайте только мягким и тупым инструментом.
- RU after: При необходимости соскабливайте только мягким и тупым инструментом.
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C022 — physical page 85, /texts/7/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: Tooll.
- Supplied crop cut the lower edge of Tooll; fresh physical-page-85 rendering confirms the complete doubled-l spelling. This is descriptive Part Name, not the protected adjacent Part No ST-27533-2. Correct only Tooll; retain the identifier and existing RU.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C022.webp; bbox {"l": 134.9606, "t": 474.80219999999997, "r": 295.52869999999984, "b": 465.61402129277565, "coord_origin": "BOTTOMLEFT"}.
- EN before: Part Name: Crank Gears Locking Tooll
- EN after: Part Name: Crank Gears Locking Tool
- RU before: Наименование: инструмент для фиксации шестерён коленчатого вала
- RU after: Наименование: инструмент для фиксации шестерён коленчатого вала
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C023 — physical page 88, /texts/11/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: form.
- The PDF visibly prints form. The local from correction preserves retainer, valve spring (a), top, and valve spring (b). RU already describes removing the retainer from the top; do not turn the noun inversion retainer, valve spring into a separate removal of two parts.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C023.webp; bbox {"l": 31.1811, "t": 344.304, "r": 263.62720000000013, "b": 320.1086685082872, "coord_origin": "BOTTOMLEFT"}.
- EN before: Remove the retainer, valve spring (a) form the top of the valve spring (b).
- EN after: Remove the retainer, valve spring (a) from the top of the valve spring (b).
- RU before: Снимите тарелку пружины клапана (a) с верхней части пружины клапана (b).
- RU after: Снимите тарелку пружины клапана (a) с верхней части пружины клапана (b).
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C024 — physical page 133, /texts/1/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: gromet assemby.
- Both printed misspellings are visible. Correct only grommet assembly; Loctite 5910, (c), application target and before-installation timing remain unchanged. RU already conveys this action.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C024.webp; bbox {"l": 78.1115, "t": 743.2722, "r": 287.0957999999999, "b": 720.0840212927756, "coord_origin": "BOTTOMLEFT"}.
- EN before: Apply Loctite 5910 on the gromet assemby (c) before installation
- EN after: Apply Loctite 5910 on the grommet assembly (c) before installation
- RU before: Перед установкой нанесите Loctite 5910 на уплотнительную втулку в сборе (c)
- RU after: Перед установкой нанесите Loctite 5910 на уплотнительную втулку в сборе (c)
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C025 — physical page 137, /texts/9/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: engine oil has it will lead.
- The PDF visibly says has. Local as restores the causal conjunction and does not alter the prohibition, possible smoke, or AND/OR leakage. RU already preserves this causal warning; leave it unchanged.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C025.webp; bbox {"l": 78.5315, "t": 387.6245, "r": 290.7545000000006, "b": 339.4291685082873, "coord_origin": "BOTTOMLEFT"}.
- EN before: Do not over fill engine oil has it will lead to oil coming into breather box, possible smoke through exhaust AND/OR oil leaks from joint faces.
- EN after: Do not over fill engine oil as it will lead to oil coming into breather box, possible smoke through exhaust AND/OR oil leaks from joint faces.
- RU before: Не заливайте моторное масло выше требуемого уровня: это приведёт к попаданию масла в корпус сапуна, возможному появлению дыма из выхлопной системы И/ИЛИ утечкам масла через стыки.
- RU after: Не заливайте моторное масло выше требуемого уровня: это приведёт к попаданию масла в корпус сапуна, возможному появлению дыма из выхлопной системы И/ИЛИ утечкам масла через стыки.
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C026 — physical page 162, /texts/0/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: stater motor.
- The PDF visibly prints stater motor, not starter or stator. Starter is the local editorial reading; the selected-page illustration shows the removed motor and existing RU says стартер. Retain gently/remove/(a)/motorcycle; no global stater substitution.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C026.webp; bbox {"l": 31.1811, "t": 769.7698, "r": 262.77169999999995, "b": 745.5816212927756, "coord_origin": "BOTTOMLEFT"}.
- EN before: Gently remove the stater motor (a) from the motorcycle.
- EN after: Gently remove the starter motor (a) from the motorcycle.
- RU before: Осторожно снимите стартер (a) с мотоцикла.
- RU after: Осторожно снимите стартер (a) с мотоцикла.
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C027 — physical page 265, /texts/5/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: connecting rod cup (twice).
- Both cup occurrences are printed in the original. Cap is a local editorial component-name interpretation in the rod-bearing seating warning, not an OCR error or manufacturer erratum. Existing RU already says крышка шатуна. Change both exact occurrences only; retain clean AND dry, alignment and before-installation requirement; do not approve bearing selection codes or adjacent engineering data.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C027.webp; bbox {"l": 41.6811, "t": 266.616, "r": 516.8162000000009, "b": 225.75136850828733, "coord_origin": "BOTTOMLEFT"}.
- EN before: Ensure the journal bearing seating areas in the connecting rod and connecting rod cup are clean and dry. Ensure the bearings are correctly positioned and aligned before they are fixed into the connecting rod and connecting rod cup.
- EN after: Ensure the journal bearing seating areas in the connecting rod and connecting rod cap are clean and dry. Ensure the bearings are correctly positioned and aligned before they are fixed into the connecting rod and connecting rod cap.
- RU before: Убедитесь, что посадочные поверхности вкладышей в шатуне и крышке шатуна чистые и сухие. Перед установкой вкладышей в шатун и крышку шатуна убедитесь в правильности их положения и совмещения.
- RU after: Убедитесь, что посадочные поверхности вкладышей в шатуне и крышке шатуна чистые и сухие. Перед установкой вкладышей в шатун и крышку шатуна убедитесь в правильности их положения и совмещения.
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C028 — physical page 265, /texts/7/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: connecting rod cups.
- Printed cups confirmed. Apply only connecting rod cups → connecting rod caps in this warning, not a global cup replacement. Existing RU крышки шатунов and prohibition on tools are accurate; may damage remains possibility, not certainty.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C028.webp; bbox {"l": 41.6811, "t": 197.60810000000004, "r": 516.7601000000008, "b": 175.4127685082873, "coord_origin": "BOTTOMLEFT"}.
- EN before: Do not use any tools to install the bearings in the connecting rods/connecting rod cups as it may damage the bearings.
- EN after: Do not use any tools to install the bearings in the connecting rods/connecting rod caps as it may damage the bearings.
- RU before: Не используйте инструменты для установки вкладышей в шатуны/крышки шатунов, так как это может привести к повреждению вкладышей.
- RU after: Не используйте инструменты для установки вкладышей в шатуны/крышки шатунов, так как это может привести к повреждению вкладышей.
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

### B650-C029 — physical page 268, /tables/0/data/table_cells/2/text
- Status: confirmed original error; allow exact declared editorial correction. Printed target: Woodruf.
- Printed Woodruf is visible. Woodruff is the standard descriptive key type, not a change of brand/model/part identifier; RU сегментная шпонка is already accurate. Preserve section identifier 5.8.25., crankshaft and surrounding table structure; no page-reference transfer.
- Source crop: artifacts/bear650-errata-evidence-20261115-130723-310777/additional/B650-C029.webp; bbox {"l": 79.3701, "t": 101.8839999999999, "r": 533.2814, "b": 111.07217870722434, "coord_origin": "TOPLEFT"}.
- EN before: 5.8.25. Woodruf Key on Crankshaft
- EN after: 5.8.25. Woodruff Key on Crankshaft
- RU before: 5.8.25. Сегментная шпонка на коленчатом валу
- RU after: 5.8.25. Сегментная шпонка на коленчатом валу
- Repeat review: required against final derivative hashes after application; not yet performed. Source blockers remain open.

## Findings and limits

No additional blocking defect in the 19 proposed before/after pairs. Existing incompleteness, shaft-role conflict, malformed copyright wording and engineering restrictions are not resolved by spelling changes. C019 modality synchronization is already present in the reviewed candidate and must not be dropped during application. Parent must review the actual resulting derivative; this report certifies recommendations only.

Original RUN/PDF/raw, parent registries and applications were not modified by the reviewer. Only review-early.json and review-early.md were published by this review. The parent subsequently preserved the three temporary evidence rasters byte-for-byte under review-details and updated the paths above; hashes are unchanged. No tests, builds or linters were run.
