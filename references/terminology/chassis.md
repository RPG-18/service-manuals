# Bear 650: шасси, тормоза, топливо и EVAP — локальный справочник кандидатов

Дата исследования: 2026-11-14. Это **предложения, не утверждённый глоссарий и не готовая ремонтная инструкция**. PDF, raw, EN/RU и `translate.md` не изменялись.

## Границы и способ работы

- Прочитаны все причины и поля `source-questions.json` для физических страниц **350 ≤ p < 640**: **Q0102–Q0254, 153 группы, 374 поля**. Числа страниц физические, 1-based. Адреса и точные source-строки находятся в `chassis.json`; раздел coverage содержит каждую назначенную группу ровно один раз, все её указатели и оставшееся основание review.
- Утверждённые `bearing → подшипник`, `throttle body → дроссельный узел`, `brake caliper → тормозной суппорт`, `brake bleeding → прокачка тормозной системы` не переутверждаются и не заменяются.
- Нового извлечения, OCR или визуальной сверки PDF не выполнялось. Сведения о рисунках взяты из прежних причин review, не выданы за новые наблюдения. Все источники используются для смысла слов, не для переноса конструкции, значений или ремонтных процедур на Bear650.
- `supported_candidate` означает достаточную опору для предлагаемого значения термина, **не** отсутствие исходного конфликта; `context_dependent` требует локальной идентификации; `unresolved` запрещает догадку; `protected_identifier` задаёт сохранение, но не удостоверяет правильность OCR.
- Английский технический источник часто подтверждает только понятие. Русский вариант в таких случаях — вывод переводчика, а не якобы найденная цитата. Отдельно отмечены явно русские свидетельства ГОСТ, JONNESWAY, СЧЕТМАШ и гидравлического справочника.

## Главные решения

1. **Рулевая труба рамы ≠ шток ≠ траверса.** MotoSPEC прямо сопоставляет headstock со steering head of frame, а yoke с triple clamp. Для съёмной детали `outer race` предпочтительно «наружное кольцо»; «дорожка качения» — его поверхность. Это не снимает ball/roller на p499, cups/узел подшипника на p507 или ошибочный объект установки на p512.
2. **C spanner и preload переводимы независимо от конфликта инструмента.** WP подтверждает назначение крючкового ключа. Запрет и указание `5mm allen key` на p517 остаются: справочник не выбирает победителя.
3. **NRB оставлено NRB.** Общепринятое понятие needle roller bearing подтверждается SKF/ГОСТ, но именно расшифровка NRB и назначение `ST31895/A` в спорном названии не установлены. «Съёмник подшипника NRB маятника» не превращается в калибр вилки.
4. **Brake fluid — тормозная жидкость; oil — не её утверждённый синоним.** Пять групп Q0231/Q0245/Q0247/Q0249/Q0253 сохраняют проблему source oil/used oil. Части бачка, штуцер прокачки и его колпачок различаются; источник не разрешено молча «улучшать».
5. **Барабан ручки газа не сектор дроссельного узла.** Motion Pro подтверждает функциональное различие housing/tube/reel/grip, но не каталожную идентичность Bear650. Исторические C0290–C0296 разделены по месту установки.
6. **EVAP: адсорбер и клапан продувки**, не «абсорбер». Для canister rubber boot «резиновая обойма крепления» остаётся условным вариантом: пылезащитная функция не доказана. Определение продувки не разрешает конфликт точки подачи давления p564 и `inlet valve` p567.
7. **Empty не равно Reserve.** Можно перевести состояния поплавкового датчика, но нельзя заполнить отсутствующую норму Empty или взять значения из чужого датчика KUS.
8. **drive shaft push, cub washers, Plain color bush не исправлены догадкой.** Последние два находятся за пределами этой части (p345 и p277) и сохранены как исторические исключения с пустыми occurrences, а не как новые адресные находки шасси. Точные поиски не дали релевантного подтверждения: это ограничение поиска, не доказательство отсутствия термина во всех справочниках.

## Безопасные частичные примеры

Это только иллюстрации лексической работы, не замена EN/RU и не допуск к ремонту.

- Q0103, p353, `/tables/0/data/table_cells/17/text`: «Снимите, осмотрите и замените **drive shaft push**». Спорное имя сохранено дословно, а не подменено bush.
- Q0194, p527, `/tables/0/data/table_cells/2/text`: «Наименование: съёмник подшипника **NRB** маятника». Конфликт назначения инструмента остаётся.
- Q0191, p516, `/texts/11/text`: «Установите верхнюю траверсу. (**Refer-----------**)». Незаполненный токен ссылки здесь намеренно оставлен точно исходным.
- Q0199, p550, `/texts/4/text`: смысл условий `Empty, Reserve, Half & Full` — «пустой бак, резерв, половина и полный бак»; **сопротивление Empty не добавляется**.
- Полностью читаемое `USE ONLY DOT 4 BRAKE FLUID FROM A SEALED CONTAINER` допускает перевод «Используйте только тормозную жидкость DOT 4 из герметично закрытой ёмкости». Это **не** восстанавливает обрезанное `… ONLY DOT … / BRAKE FLUID FR… / A SEALED CONTA…` или скрытые верхние строки.
- Q0119/Q0120: названия тросов, рычагов и дисков можно перевести, но `Check and` не превращается в «проверьте и замените» — второе действие не дано.

## Термины и границы применения

### CHS-T01 — drive shaft push

**Кандидат:** не установлен. **Статус:** `unresolved`.

Q0103,p353; omitted I057,p344/glossary-candidates.md:10.

Причина/диагностика называют bush, но команда замены содержит push. Поиск точной фразы не дал релевантного специализированного определения.

**Ограничение:** Не превращать push в bush; не переводить весь оборот как втулку и не выводить из drive shaft наличие карданного привода.

**Страницы назначенных полей:** 353. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S03](../../artifacts/bear650-full-20261113-010323/glossary-coverage.json).

### CHS-T02 — cub washers / mounting cub washers

**Кандидат:** не установлен. **Статус:** `unresolved`.

Исторический omitted I057,page-0344/glossary-candidates.md:10 указывает p345; вне диапазона этой части.

Предыдущий кандидат прямо отказывается от догадки. Поиск mounting cub washers вернул нерелевантные mounting/cup washers, не подтверждение cub.

**Ограничение:** occurrences[] намеренно: здесь нет назначенного native-поля. Не исправлять cub на cup/crush; монтажная функция не устанавливает профиль шайбы.

**Страницы назначенных полей:** нет; только историческая запись вне диапазона. **Основания:** [CHS-S03](../../artifacts/bear650-full-20261113-010323/glossary-coverage.json).

### CHS-T03 — Plain color bush

**Кандидат:** не установлен. **Статус:** `unresolved`.

Исторический omitted I049,page-0273/glossary-candidates.md:6 указывает p277; не относится к назначенным страницам шасси.

Запись прямо запрещает подмену color на collar. Точный поисковый запрос не дал релевантного технического определения.

**Ограничение:** occurrences[]: исторический контроль исключения, не новая идентификация детали. Нельзя предлагать «цветная втулка» или «втулка с буртиком» по сходству слов.

**Страницы назначенных полей:** нет; только историческая запись вне диапазона. **Основания:** [CHS-S03](../../artifacts/bear650-full-20261113-010323/glossary-coverage.json).

### CHS-T04 — headstock / frame head tube

**Кандидат:** рулевая труба рамы. **Статус:** `supported_candidate`.

Различать неподвижную часть рамы и проходящий через неё шток. Исторические C0321/C0329 — варианты, не утверждённые пары.

MotoSPEC прямо связывает headstock со steering head of frame; Mojo описывает запрессованные в раму наружные кольца. RU — контекстный технический перевод.

**Ограничение:** Не подменять этим термином steering stem; Q0172 и Q0188 сохраняют конфликт объекта снятия/установки.

**Страницы назначенных полей:** 499, 502. **Основания:** [CHS-S06](https://motorcyclemojo.com/2016/08/steering-head-bearing-service/), [CHS-S07](https://www.gov.uk/guidance/mot-inspection-manual-for-motorcycles/2-steering), [CHS-S22](https://www.motospec.ca/knowledge-base/steering-head-inserts).

### CHS-T05 — upper/lower yoke / yoke top / top yoke

**Кандидат:** верхняя/нижняя траверса. **Статус:** `supported_candidate`.

Траверса соединяет перья вилки; не верхний/нижний подшипник и не рулевая труба.

MotoSPEC прямо: yoke (triple clamp); DVSA отдельно forks and yokes. RU предложен переводчиком, не процитирован из англоязычного источника.

**Ограничение:** Q0125: yoke top/raiser не исправлять на brace; Q0188: обе fork assembly не заменять рамой. «ower yoke» — отдельный нерешённый термин.

**Страницы назначенных полей:** 390, 512, 515, 516. **Основания:** [CHS-S07](https://www.gov.uk/guidance/mot-inspection-manual-for-motorcycles/2-steering), [CHS-S22](https://www.motospec.ca/knowledge-base/steering-head-inserts).

### CHS-T06 — steering stem / stem / T-stem

**Кандидат:** шток рулевой колонки; шток траверсы. **Статус:** `context_dependent`.

Шток в нижней траверсе; НЕ rear view mirror stem (стойка зеркала).

Mojo различает frame, triple clamp и triple clamp shaft. Функциональная основа русского кандидата; буквальная RU-пара не дана.

**Ограничение:** Не переносить на шток амортизатора или стойку зеркала. Q0190: не добавлять единицу516.5±1.

**Страницы назначенных полей:** 512, 516. **Основания:** [CHS-S06](https://motorcyclemojo.com/2016/08/steering-head-bearing-service/), [CHS-S22](https://www.motospec.ca/knowledge-base/steering-head-inserts).

### CHS-T07 — outer race / bearing race / bearing cups

**Кандидат:** наружное кольцо подшипника; кольцо/дорожка качения — по контексту; чашка — только после установления конструкции. **Статус:** `context_dependent`.

Q0169,Q0170,Q0178; исторический C0216 «обойма» требует уточнения.

ГОСТ различает наружное кольцо как деталь и дорожку качения как поверхность; Mojo употребляет outer races для запрессованных в раму деталей и race surface для поверхности.

**Ограничение:** В разборке outer race — наружное кольцо, не дорожка. Cups на p507 не доказаны рисунком по прежнему review; не заменять их узлом роликового подшипника.

**Страницы назначенных полей:** 499, 507. **Основания:** [CHS-S05](https://rost-holding.ru/info/gosty-na-produkcziyu/gost-24955-81/), [CHS-S06](https://motorcyclemojo.com/2016/08/steering-head-bearing-service/).

### CHS-T08 — ball bearing / tapper roller bearing

**Кандидат:** шариковый подшипник / конический роликовый подшипник (tapper — дефект исходного написания). **Статус:** `context_dependent`.

p499: явное расхождение типа подшипника текста и рисунка по review.

bearing → подшипник уже утверждено. ГОСТ подтверждает различие шариковых и конических роликовых подшипников.

**Ограничение:** Не объявлять ball ошибочно распознанным и не исправлять на roller; значение tapper предложено условно по сочетанию, оригинальное написание сохраняется.

**Страницы назначенных полей:** 499. **Основания:** [CHS-S01](../../translate.md), [CHS-S05](https://rost-holding.ru/info/gosty-na-produkcziyu/gost-24955-81/), [CHS-S06](https://motorcyclemojo.com/2016/08/steering-head-bearing-service/).

### CHS-T09 — tommy bar

**Кандидат:** стержневой вороток. **Статус:** `supported_candidate`.

Удержание оси колеса; исторический C0205 «вороток».

GEDORE показывает класс rotating pin/tommy bar; KS Tools подтверждает русский термин «вороток», но для другого изделия. Уточнение «стержневой» дано переводчиком.

**Ограничение:** Не путать с динамометрическим ключом/трещоткой; не выбирать LH/RH по инструменту. Размеры каталогов не применимы к Bear650.

**Страницы назначенных полей:** 470, 487, 488, 489. **Основания:** [CHS-S08](https://shop.gedore.com/en-de/6209040/), [CHS-S09](https://www.kstools.com/ru/produkciya/specialnye-instrumenty-dlya-gruzovyh-avtomobiley/dvigatel-golovka-bloka-cilindrov-blok-dvigatelya/detali/13799/vorotok).

### CHS-T10 — C spanner / rear suspension adjuster spanner

**Кандидат:** крючковый ключ для регулировки предварительного сжатия пружины задней подвески. **Статус:** `supported_candidate`.

Q0192,p517: процедура и таблицы противоречат запрету в CAUTION.

WP прямо связывает C spanner с preload shock absorber; GEDORE каталогизирует hook wrench. RU — технический перевод этого назначения.

**Ограничение:** Не разрешает конфликт с5mm allen key; не подменять текст предупреждения даже если каталог подтверждает C spanner.

**Страницы назначенных полей:** 517. **Основания:** [CHS-S04](https://www.wp-suspension.com/accessories/c-spanner/), [CHS-S19](https://www.gedore.com/en-de/products/assembly-tools-for-screws-,-a-,-nuts/spanners/hook-wrench/40-hook-wrench-with-nose/40-45-50---6334450).

### CHS-T11 — shock preload / spring preload

**Кандидат:** предварительное сжатие пружины амортизатора. **Статус:** `supported_candidate`.

Исторический C0335; регулировка ступенчатым регулятором p517.

WP и Honda используют preload именно в регулировке подвески. RU кандидат описывает предварительное сжатие; не новая утверждённая пара.

**Ограничение:** Не переводить как изменение жёсткости материала пружины; не добавлять величину или направление, которых нет в исходном поле.

**Страницы назначенных полей:** 517. **Основания:** [CHS-S04](https://www.wp-suspension.com/accessories/c-spanner/), [CHS-S21](https://hondanews.eu/eu/en/motorcycles/media/pressreleases/83093/17ym-honda-cbr500r).

### CHS-T12 — Allen key / Allen socket / Hex socket bolt

**Кандидат:** шестигранный ключ / торцевая насадка с наружным шестигранником / болт с внутренним шестигранником. **Статус:** `supported_candidate`.

Различать профиль инструмента, размер резьбы и размер под ключ.

Wera подтверждает работу шестигранного инструмента с hexagon socket screws. Русская передача профиля — технический перевод.

**Ограничение:** Не выводить3/5mm по M6. Q0144/Q0147:3mm↔5mm; Q0192: C spanner↔5mm Allen; Q0229:Hex socket↔10mm socket остаются открыты.

**Страницы назначенных полей:** 439, 451, 505, 509, 517, 582. **Основания:** [CHS-S18](https://www.wera.de/en/tools/highlights-great-tools/hex-plus).

### CHS-T13 — Swing Arm NRB Bearing Remover Tool

**Кандидат:** съёмник подшипника NRB маятника. **Статус:** `context_dependent`.

Q0194/Q0195,p527/532; специнструмент ST31895/A из причин вопросов.

Swing arm и remover допускают независимый перевод. Needle roller bearing — игольчатый роликовый подшипник по EN SKF/RU ГОСТ, но именно NRB в этом названии ими не расшифрован.

**Ограничение:** NRB и ST31895/A сохраняются. Не выдавать возможную расшифровку NRB за установленную; названный съёмник противоречит операции с калибром вилки; точный поиск артикула не дал релевантного подтверждения.

**Страницы назначенных полей:** 527, 532. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S05](https://rost-holding.ru/info/gosty-na-produkcziyu/gost-24955-81/), [CHS-S20](https://cdn.skfmediahub.skf.com/api/public/0901d196803e7d9e/pdf_preview_medium/Catalogue_-_Needle_roller_bearings_06003_EN_pdf_preview_medium.pdf), [CHS-S21](https://hondanews.eu/eu/en/motorcycles/media/pressreleases/83093/17ym-honda-cbr500r).

### CHS-T14 — swingarm / swing arm

**Кандидат:** маятник задней подвески. **Статус:** `supported_candidate`.

Исторический C0322; отделять от рамы, chain guard и shock absorber.

Honda описывает заднюю подвеску, работающую через swingarm, и его pivot; MotoSPEC использует swingarm pivot как отдельную точку шасси. RU — предложенный технический эквивалент.

**Ограничение:** Не разрешает противоречия LHS/RHS, креплений амортизатора или точки опоры below swing arm frame p579.

**Страницы назначенных полей:** 504, 505, 509, 510, 527, 532, 579. **Основания:** [CHS-S21](https://hondanews.eu/eu/en/motorcycles/media/pressreleases/83093/17ym-honda-cbr500r), [CHS-S22](https://www.motospec.ca/knowledge-base/steering-head-inserts).

### CHS-T15 — brake fluid / oil / used oil

**Кандидат:** тормозная жидкость / масло / отработанное масло — слова не взаимозаменять. **Статус:** `context_dependent`.

p594/630/633/635/636: oil в тормозной системе — конфликт исходника, не вариант глоссария.

Brembo различает brake fluid и lubricants; JONNESWAY употребляет «тормозная жидкость», «отработанная тормозная жидкость». Это подтверждает термин brake fluid, но не позволяет исправить source oil.

**Ограничение:** При faithful переводе oil оставляется «масло» с адресным замечанием; такой шаг не объявляется инструкцией, пригодной к выполнению. Фрагменты предупреждений не восстанавливаются.

**Страницы назначенных полей:** 369, 370, 371, 372, 374, 384, 385, 394, 395, 396, 594, 630, 633, 635, 636. **Основания:** [CHS-S10](https://www.jonnesway.ru/public/files/jonnesway/instructions/4631.pdf), [CHS-S11](https://www.bremboparts.com/america/en/support/bike/bike-fitting/instructions-for-the-replacement-of-the-brake-caliper-motorcycle-fixed-caliper-290965).

### CHS-T16 — bleeder nipple / bleeder valve / bleed screw

**Кандидат:** штуцер прокачки / клапан прокачки. **Статус:** `supported_candidate`.

Q0243,Q0245,Q0249,Q0252; исторический C0178.

Brembo: трубка на bleed screw после снятия protective cap, открытие и закрытие; JONNESWAY: тот же функциональный узел «штуцер прокачки».

**Ограничение:** Для nipple предпочтителен «штуцер прокачки»; valve можно передать «клапан прокачки», не утверждая иной узел. Не переставлять (a)/(b), не заменять lever на pedal или front на rear.

**Страницы назначенных полей:** 627, 630, 635, 636. **Основания:** [CHS-S10](https://www.jonnesway.ru/public/files/jonnesway/instructions/4631.pdf), [CHS-S11](https://www.bremboparts.com/america/en/support/bike/bike-fitting/instructions-for-the-replacement-of-the-brake-caliper-motorcycle-fixed-caliper-290965).

### CHS-T17 — banjo bolt

**Кандидат:** полый болт штуцерного соединения типа «банджо». **Статус:** `supported_candidate`.

Q0247/Q0253; согласование исторических C0077,C0095,C0177.

Леотек явно связывает banjo/hollow screw с полым болтом и кольцевым фитингом. Полный вариант снимает ложную конкуренцию «полый болт» и «болт штуцера».

**Ограничение:** Не любой полый болт — banjo. Не переносить размеры/моменты/материал шайб из общего гидравлического справочника. Source oil сохраняется как конфликт.

**Страницы назначенных полей:** 633, 636. **Основания:** [CHS-S17](https://leotec-msk.ru/bandzho-bolt-fitingi-banjo-razmery/).

### CHS-T18 — ABS modulator / modulator

**Кандидат:** модулятор ABS; гидравлический модулятор. **Статус:** `supported_candidate`.

Q0236/Q0238; исторический C0393.

Bosch описывает регулирование тормозного давления по сигналам wheel-speed sensors. Функциональный русский перевод, не явно аттестованная RU-пара в Bosch.

**Ограничение:** Не подменять модулятор ECU; behind battery↔below fuel tank и пропуск which effectively from locking не исправляются по общему описанию ABS.

**Страницы назначенных полей:** 601, 603. **Основания:** [CHS-S12](https://www.bosch-mobility.com/en/solutions/braking-systems/antilock-braking-system-2w/).

### CHS-T19 — wheel speed sensor

**Кандидат:** датчик частоты вращения колеса. **Статус:** `supported_candidate`.

Подпись/процедуры ABS, не датчик линейной скорости мотоцикла.

Bosch прямо: sensors detect rotational speed of wheels. RU точнее буквального «датчик скорости колеса»; это предложение, не утверждённый термин.

**Ограничение:** Не подменять front/rear, upper/lower bracket; не заполнять5 Kmph (MPH) или отсутствующую ссылку.

**Страницы назначенных полей:** 516, 601, 603, 612. **Основания:** [CHS-S12](https://www.bosch-mobility.com/en/solutions/braking-systems/antilock-braking-system-2w/).

### CHS-T20 — throttle rotor / rotor housing

**Кандидат:** барабан ручки газа / корпус механизма ручки газа. **Статус:** `context_dependent`.

На руле Q0113/Q0120; исторические C0290,C0291,C0295. Не переносить C0292/C0296 с дроссельного узла.

Motion Pro различает tube, reels, housing, grips и cables; это функциональная аналогия. «Барабан» предложен для тросового механизма на руле, не доказано совпадение деталей по каталогу.

**Ограничение:** Не путать со статором/ротором электромашины или сектором throttle body. M5↔M8 и Check and остаются вопросами к источнику.

**Страницы назначенных полей:** 373, 381. **Основания:** [CHS-S01](../../translate.md), [CHS-S16](https://www.motionpro.com/c/rev3-throttle).

### CHS-T21 — canister rubber boot

**Кандидат:** резиновая обойма крепления адсорбера (rubber boot). **Статус:** `context_dependent`.

Q0216/Q0220; исторический C0171.

Bosch устанавливает смысл canister; местные причины вопросов описывают отдельную резиновую деталь на canister. «Обойма крепления» — контекстное предложение, независимого каталожного подтверждения геометрии Bear650 не найдено.

**Ограничение:** Boot не переводить автоматически «пыльник»: здесь не доказана пылезащитная функция. Не исправлять описание снятия/установки с bracket по рисунку.

**Страницы назначенных полей:** 562, 566. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S03](../../artifacts/bear650-full-20261113-010323/glossary-coverage.json), [CHS-S13](https://www.boschautoparts.com/g/canister-purge-valves).

### CHS-T22 — canister / purge valve / purge / atmosphere breather

**Кандидат:** адсорбер / клапан продувки адсорбера / продувка / атмосферный вентиляционный патрубок. **Статус:** `supported_candidate`.

EVAP,p562–567; исторические C0105/C0170.

Bosch объясняет угольный адсорбер и продувку паров; СЧЕТМАШ явно использует RU «клапаны продувки адсорберов». «Атмосферный вентиляционный патрубок» — контекстный перевод breather, не термин из RU-каталога.

**Ограничение:** Не использовать «абсорбер». Не выбирать точку подачи давления Q0217; не заменять inlet valve на inlet hose Q0223. EVAP сохранять.

**Страницы назначенных полей:** 562, 564, 566, 567. **Основания:** [CHS-S13](https://www.boschautoparts.com/g/canister-purge-valves), [CHS-S14](https://schetmash.com/catalog/avtokomponenty/klapanyproduvkiadsorberov/215191).

### CHS-T23 — float unit resistance; Empty / Reserve / Half / Full

**Кандидат:** сопротивление поплавкового датчика уровня топлива; пустой бак / резерв / половина / полный бак. **Статус:** `supported_candidate`.

Q0199,p550: требование проверки и неполная таблица.

KUS связывает поплавок с сопротивлением и отдельно проверяет Empty/Full; Honda отличает reserve от полного объёма. Русские подписи — перевод состояний уровня.

**Ограничение:** Empty не равен Reserve; отсутствующее сопротивление не вычислять и не брать из KUS. Числа иных датчиков и типы характеристики не переносить.

**Страницы назначенных полей:** 550. **Основания:** [CHS-S15](https://kus-usa.com/resources/troubleshoot-fuel-level-sender/), [CHS-S21](https://hondanews.eu/eu/en/motorcycles/media/pressreleases/83093/17ym-honda-cbr500r).

### CHS-T24 — brake reservoir / reservoir cap / diaphragm / rubber cap

**Кандидат:** бачок тормозной жидкости / крышка бачка / диафрагма / резиновый защитный колпачок. **Статус:** `context_dependent`.

Q0231,Q0246,Q0248,Q0251,Q0252,Q0254; части бачка не взаимозаменяемы.

Brembo отдельно называет reservoir, membrane/diaphragm и protective cap bleed screw. JONNESWAY подтверждает «бачок» и «тормозная жидкость».

**Ограничение:** Название компонента не устанавливает стрелку (a): крышка↔корпус бачка и диафрагма↔пластина остаются открытыми. Не приравнивать все cap к крышке бачка.

**Страницы назначенных полей:** 582, 594, 632, 634, 635, 636, 637. **Основания:** [CHS-S10](https://www.jonnesway.ru/public/files/jonnesway/instructions/4631.pdf), [CHS-S11](https://www.bremboparts.com/america/en/support/bike/bike-fitting/instructions-for-the-replacement-of-the-brake-caliper-motorcycle-fixed-caliper-290965).

### CHS-T25 — brake lever / brake pedal / lateral play

**Кандидат:** рычаг тормоза / педаль тормоза / боковой люфт. **Статус:** `supported_candidate`.

Рычаг и педаль — разные органы управления; Q0232,Q0234,Q0241–Q0244,Q0250.

Brembo различает pull/depress lever/pedal; JONNESWAY явно использует педаль в автомобильной процедуре. RU — функциональные эквиваленты, не доказательство выбора органа для шага Bear650.

**Ограничение:** Не исправлять lever↔pedal в исходнике; не усреднять4 to 6 mm и5-6mm. Brake bleeding уже утверждено: «прокачка тормозной системы».

**Страницы назначенных полей:** 595, 599, 624, 626, 627, 635. **Основания:** [CHS-S10](https://www.jonnesway.ru/public/files/jonnesway/instructions/4631.pdf), [CHS-S11](https://www.bremboparts.com/america/en/support/bike/bike-fitting/instructions-for-the-replacement-of-the-brake-caliper-motorcycle-fixed-caliper-290965).

### CHS-T26 — Torx screws / Phillips screw driver

**Кандидат:** винты Torx / отвёртка Phillips (крестообразный профиль PH). **Статус:** `context_dependent`.

Q0127,p393: два несовместимых указания.

Brembo отдельно выделяет Torx socket и hexagonal socket. Само противоречие Torx/Phillips зафиксировано local review; RU наименование Phillips — технический перевод, независимая модель винта не установлена.

**Ограничение:** Сохранить названия профилей, не выбирать подходящий инструмент по общему каталогу. Номер/размер Phillips не угадывать.

**Страницы назначенных полей:** 393. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S11](https://www.bremboparts.com/america/en/support/bike/bike-fitting/instructions-for-the-replacement-of-the-brake-caliper-motorcycle-fixed-caliper-290965).

### CHS-T27 — RHS ower yoke

**Кандидат:** не установлен. **Статус:** `unresolved`.

Q0189,p515: дефектное название с отсутствующим начальным символом.

Нормальный термин lower yoke известен, но это не доказывает восстановление конкретного повреждённого ower.

**Ограничение:** Не дописывать l и не объявлять «нижняя траверса RHS» установленным чтением. RHS сохраняется.

**Страницы назначенных полей:** 515. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S07](https://www.gov.uk/guidance/mot-inspection-manual-for-motorcycles/2-steering), [CHS-S22](https://www.motospec.ca/knowledge-base/steering-head-inserts).

### CHS-T28 — Check and [component]

**Кандидат:** «Проверьте и …»; второе действие отсутствует. **Статус:** `unresolved`.

Q0119/Q0120: диагностические ячейки.

Ясные названия можно переводить: clutch cable — трос сцепления; clutch lever bracket assembly — кронштейн рычага сцепления в сборе; throttle cables — тросы газа; clutch plates — диски сцепления. Это композиционный перевод, не закрытие отсутствующего действия.

**Ограничение:** Не дописывать lubricate/adjust/replace. Clutch shaft/cover RH — вал сцепления/крышка RH; идентичность конкретного вала требует контекста, не карданный вал.

**Страницы назначенных полей:** 373, 380, 381. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json).

### CHS-T29 — RE 57…26 / moulded codes / unclear tiny markings

**Кандидат:** без перевода, сохранить ровно наблюдаемую запись. **Статус:** `protected_identifier`.

Неразборчивые коды и фрагменты маркировки; словарь не восстанавливает знаки.

Правила проекта требуют сохранять идентификаторы. Этот статус означает режим обработки, а не подтверждённую правильность OCR.

**Ограничение:** O/0,I/1,PH/RH и скрытые префиксы не нормализовать.

**Страницы назначенных полей:** 356, 360, 362, 425, 456, 457, 459, 460, 462, 463, 488, 560, 561, 567, 582. **Основания:** [CHS-S01](../../translate.md), [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json).

### CHS-T30 — Refer----------- / contents page numbers / figure identifiers

**Кандидат:** см.----------- / номера страниц и рисунков сохраняются. **Статус:** `protected_identifier`.

Отсутствующие или противоречивые ссылки; отдельные номера не являются непереведённой лексикой.

translate.md запрещает дополнять ссылки и менять нумерацию. Fig. переводится «Рис.», сам номер неизменяем.

**Ограничение:** Не репагинировать и не выбирать правильную из повторяющихся Fig.8.1.1.

**Страницы назначенных полей:** 365, 383, 399, 415, 436, 496, 516, 524, 544, 558, 566, 567, 568. **Основания:** [CHS-S01](../../translate.md), [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json).

### CHS-T31 — DOT / MIN / LH / RH / LHS / RHS / DOL

**Кандидат:** сохранять исходное обозначение. **Статус:** `protected_identifier`.

Коды/стороны/маркировки в назначенных полях.

DOT и стороны сохраняются по правилам; MIN — маркировка бачка, DOL — идентификатор ПО в конкретном шаге без доказанной расшифровки.

**Ограничение:** Этот статус не разрешает считать обрезанную маркировку полной, не выбирает сторону и не восстанавливает DOT4 там, где цифра скрыта.

**Страницы назначенных полей:** 369, 370, 371, 372, 374, 384, 385, 394, 395, 396, 561, 567, 575, 588, 598, 627, 633, 636. **Основания:** [CHS-S01](../../translate.md), [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json).

### CHS-T32 — WARNING CLEAN FILLER CAP BEFORE REMOVING

**Кандидат:** ПРЕДУПРЕЖДЕНИЕ: очистите крышку заливного отверстия перед снятием. **Статус:** `supported_candidate`.

Читаемые префиксы предупреждений p574/575/598/599.

WARNING уже утверждено. Остальные слова дают законченный перевод читаемого префикса; Brembo подтверждает раздельность крышки/мембраны бачка, не полный текст этой крышки.

**Ограничение:** Не считать это полным предупреждением; скрытое продолжение не заимствовать из соседних рисунков.

**Страницы назначенных полей:** 574, 575, 598, 599. **Основания:** [CHS-S01](../../translate.md), [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S11](https://www.bremboparts.com/america/en/support/bike/bike-fitting/instructions-for-the-replacement-of-the-brake-caliper-motorcycle-fixed-caliper-290965).

### CHS-T33 — USE ONLY DOT 4 BRAKE FLUID FROM A SEALED CONTAINER

**Кандидат:** используйте только тормозную жидкость DOT 4 из герметично закрытой ёмкости. **Статус:** `supported_candidate`.

Только полностью читаемая нижняя фраза p371/384/385/394/395/396; соседние предупреждения могут отсутствовать.

Brake fluid подтверждается EN/RU специализированными инструкциями; остальная фраза — прямой перевод source.

**Ограничение:** Не распространять DOT 4 на обрезанные ONLY DOT…; не превращать A SEALED CONTA… в полное CONTAINER.

**Страницы назначенных полей:** 371, 384, 385, 394, 395, 396. **Основания:** [CHS-S01](../../translate.md), [CHS-S10](https://www.jonnesway.ru/public/files/jonnesway/instructions/4631.pdf), [CHS-S11](https://www.bremboparts.com/america/en/support/bike/bike-fitting/instructions-for-the-replacement-of-the-brake-caliper-motorcycle-fixed-caliper-290965).

### CHS-T34 — grease seal / sprocket carrier / wheel hub

**Кандидат:** уплотнение для удержания консистентной смазки / держатель звёздочки / ступица колеса. **Статус:** `context_dependent`.

Q0157,p474: слово carrier не подтверждается объектом рисунка по review.

EN carrier и hub — разные компоненты по локальному review; русские варианты — композиционный технический перевод, отдельного каталожного соответствия Bear650 нет.

**Ограничение:** Не заменять sprocket carrier на wheel hub и не решать по словарю, из какой детали извлекается уплотнение.

**Страницы назначенных полей:** 474. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S06](https://motorcyclemojo.com/2016/08/steering-head-bearing-service/).

### CHS-T35 — pointed punch / spacer / bearing

**Кандидат:** заострённый выколоток / распорная втулка / подшипник. **Статус:** `context_dependent`.

Q0158,p475: удаление подшипника после шага снятия spacer.

Mojo подтверждает применение drift punch для снятия колец. Bearing уже утверждено; «распорная втулка» — контекстный кандидат для spacer, не доказательство его наличия после снятия.

**Ограничение:** Не переставлять шаги и не предполагать вторую втулку; соблюдать RH/LH.

**Страницы назначенных полей:** 475. **Основания:** [CHS-S01](../../translate.md), [CHS-S06](https://motorcyclemojo.com/2016/08/steering-head-bearing-service/).

### CHS-T36 — disc run-out / dial gauge / wheel balance frame

**Кандидат:** биение диска / индикатор часового типа / стенд для балансировки колеса. **Статус:** `context_dependent`.

Q0159,p480: front wheel в разделе заднего колеса.

Контекст source прямо описывает вращение обода и проверку диска индикатором. Русские варианты — технический перевод; специализированный источник DVSA подтверждает различие wheel alignment/eccentricity, но не даёт эти RU-пары.

**Ограничение:** Не заменять front на rear. Не добавлять осевое/радиальное направление биения, если его не устанавливает исходник.

**Страницы назначенных полей:** 480. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S07](https://www.gov.uk/guidance/mot-inspection-manual-for-motorcycles/2-steering).

### CHS-T37 — lock nut / adjuster nut / threaded strut

**Кандидат:** контргайка / регулировочная гайка / резьбовая стяжка (threaded strut). **Статус:** `context_dependent`.

Q0160/Q0164/Q0171: имена крепежа и направления.

Прямые технические эквиваленты; strut здесь часть съёмника, поэтому «резьбовая стяжка» условно, не стойка подвески. Независимая идентификация инструмента не установлена.

**Ограничение:** Не подменять гайку болтом по рисунку и не переставлять (a)/(b). Для mirror lock nut тот же перевод не выбирает направление резьбы.

**Страницы назначенных полей:** 396, 488, 500, 599. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json).

### CHS-T38 — shock absorber top / bottom / fork assembly

**Кандидат:** верхнее/нижнее крепление амортизатора / перо вилки в сборе. **Статус:** `context_dependent`.

Q0173,Q0175,Q0182–Q0188: названия переводимы, действие/место остаются спорными.

Honda раздельно описывает telescopic front fork/fork legs и rear monoshock suspension. RU — контекстный перевод, не технические данные Bear650.

**Ограничение:** Не переставлять top/bottom,remove/install,M8/M10 или моменты. Fork assembly не превращать в frame head tube.

**Страницы назначенных полей:** 503, 504, 511, 512. **Основания:** [CHS-S21](https://hondanews.eu/eu/en/motorcycles/media/pressreleases/83093/17ym-honda-cbr500r).

### CHS-T39 — fuel hose / quick connector / inlet / outlet / O-ring

**Кандидат:** топливный шланг / быстроразъёмный соединитель / вход / выход / уплотнительное кольцо круглого сечения. **Статус:** `context_dependent`.

Q0197–Q0205: топливная арматура и крепления.

Bosch объясняет паровую часть системы; конкретные fuel line/quick connector здесь определяются только локальным текстовым контекстом. RU названия — прямой технический перевод, не найденные заводские пары Bear650.

**Ограничение:** Не угадывать направление фильтра, второе кольцо после and, обозначение (a)/(b); connector fuel pump может быть электрическим — не автоматически топливный быстросъём.

**Страницы назначенных полей:** 547, 552, 553, 554. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S13](https://www.boschautoparts.com/g/canister-purge-valves).

### CHS-T40 — shifter fork stopper / shifter fork

**Кандидат:** ограничитель вилки переключения передач / вилка переключения передач. **Статус:** `context_dependent`.

Q0102,p351: причина gear shift stopper отличается от диагностики/remedy.

Названия переводимы по составу, но локальное review устанавливает несогласованность идентичности детали. Независимого каталожного подтверждения конкретной детали нет.

**Ограничение:** Не унифицировать gear shift stopper,shifter fork stopper и shifter fork как один компонент и не переносить действие на иной узел.

**Страницы назначенных полей:** 351. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json).

### CHS-T41 — footrest / mounting bracket / stopper plate / circlip

**Кандидат:** подножка / кронштейн крепления / стопорная пластина / стопорное кольцо. **Статус:** `context_dependent`.

Q0137–Q0141: механические детали; именование не исправляет буквы и сторону.

Honda использует footpeg и footpeg hanger для опоры ноги и её крепления, но не даёт RU-пар. Приведён прямой технический перевод локального footrest/stopper plate; не новая идентификация деталей.

**Ограничение:** Rubber — резиновая накладка в контексте подножки; не менять rubber(a)/footrest(b). Plate(b) и LH/RH остаются как написано.

**Страницы назначенных полей:** 416, 418, 420, 429. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S21](https://hondanews.eu/eu/en/motorcycles/media/pressreleases/83093/17ym-honda-cbr500r).

### CHS-T42 — handlebar riser / raiser handlebar / handlebar brace / switch module

**Кандидат:** стойка крепления руля / поперечина руля / блок переключателей. **Статус:** `context_dependent`.

Q0124–Q0126: yoke,riser и brace — не синонимы; исторический C0301.

DVSA различает handlebar,fork yokes,clamps; Motion Pro отдельно handlebar switch. RU «стойка/поперечина» — контекстные кандидаты по local review, не найденная пара в каталоге Bear650.

**Ограничение:** Не переназначать M6/8–12Nm на M10 стоек; не менять top(a)/bottom(b) по рисунку.

**Страницы назначенных полей:** 387, 390, 392. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S07](https://www.gov.uk/guidance/mot-inspection-manual-for-motorcycles/2-steering), [CHS-S16](https://www.motionpro.com/c/rev3-throttle).

### CHS-T43 — Hex flange head bolt / button head bolt / cap bolt

**Кандидат:** болт с шестигранной головкой с фланцем / болт с полукруглой головкой / болт с цилиндрической головкой (тип гнезда уточнять). **Статус:** `context_dependent`.

Крепёж: название головки не определяет резьбу, профиль или момент.

Wera подтверждает отдельный признак hexagon socket; остальная номенклатура — композиционные технические кандидаты, не модельный каталог.

**Ограничение:** M6/M8,M8/M10,3/5mm и socket/external hex сохраняются; cap bolt без указания профиля не даёт права дописывать Allen.

**Страницы назначенных полей:** 390, 438, 451, 505, 509, 515, 545, 555, 613. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S18](https://www.wera.de/en/tools/highlights-great-tools/hex-plus).

### CHS-T44 — mudflap / front mudguard / side panel / seat locking tab

**Кандидат:** брызговик / переднее крыло / боковая панель / передний фиксирующий выступ седла. **Статус:** `context_dependent`.

Q0143–Q0147,Q0152,Q0153: кузовные и облицовочные детали.

Honda отдельно использует front mudguard,side cowls,seat; RU предложен по техническому контексту, не подтверждён двуязычным каталогом Bear650.

**Ограничение:** Не исправлять Remove на Install, RH на LH и неоднозначное bracket and frame in the fuel tank.

**Страницы назначенных полей:** 438, 450, 451, 460, 462, 516. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S21](https://hondanews.eu/eu/en/motorcycles/media/pressreleases/83093/17ym-honda-cbr500r).

### CHS-T45 — rear view mirror stem / master cylinder bracket

**Кандидат:** стойка зеркала заднего вида / кронштейн главного тормозного цилиндра. **Статус:** `context_dependent`.

Q0131/Q0132,p396: stem зеркала не рулевой шток.

JONNESWAY подтверждает название «главный тормозной цилиндр»; остальные слова — прямой контекстный перевод, не найденная модельная пара.

**Ограничение:** Не исправлять master cylinder bracket на кронштейн рычага сцепления и не выбирать clockwise/anti clockwise при противоречии резьбы.

**Страницы назначенных полей:** 396. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S10](https://www.jonnesway.ru/public/files/jonnesway/instructions/4631.pdf).

### CHS-T46 — Overall free length / FREE LENGTH LHS

**Кандидат:** общая длина в свободном состоянии / ДЛИНА В СВОБОДНОМ СОСТОЯНИИ LHS. **Статус:** `context_dependent`.

Q0190,p516: размер от T-stem до wheel spindle.

Прямой перевод размерной подписи; это не обычный свободный ход управления и не автоматически длина отдельной пружины.

**Ограничение:** 516.5 ± 1 и516.5±1 сохраняются с исходными пробелами. Единица отсутствует; mm из соседнего размера не добавляется.

**Страницы назначенных полей:** 516. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json).

### CHS-T47 — chain guard / drive chain free play

**Кандидат:** кожух цепи / свободный ход приводной цепи. **Статус:** `context_dependent`.

Q0161,Q0163–Q0165,Q0176,Q0177,Q0179,Q0180.

Honda подтверждает цепной final drive как отдельный от swingarm компонент. Русские «кожух/свободный ход» — технический перевод локальных слов; не новая регулировочная спецификация.

**Ограничение:** Не исправлять LHS/RHS, незавершённое and, lock nut↔socket bolt или20 mm to30 mm.

**Страницы назначенных полей:** 487, 488, 489, 505, 509. **Основания:** [CHS-S02](../../artifacts/bear650-full-20261113-010323/source-questions.json), [CHS-S21](https://hondanews.eu/eu/en/motorcycles/media/pressreleases/83093/17ym-honda-cbr500r).

## Адресное покрытие нерешённых вопросов

Каждая строка относится ко **всем полям** группы. Полные причины review и список указателей сохранены в JSON; значение «терминология» не означает снятия остальных блокировок.

| Вопрос | Физ. стр. | Полей | Категории | Разбор / остаток |
|---|---:|---:|---|---|
| Q0102 | 351 | 2 | source_conflict, terminology | Различать ограничитель переключения, ограничитель вилки и вилку. Названия можно перевести; заменяемая деталь не установлена. |
| Q0103 | 353 | 1 | source_wording, source_conflict, terminology | Безопасный частичный вариант: «Снимите, осмотрите и замените drive shaft push». Спорное имя оставлено дословно, не подменено втулкой. |
| Q0104 | 356 | 1 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0105 | 360 | 1 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0106 | 362 | 1 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0107 | 365 | 11 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0108 | 369 | 1 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0109 | 370 | 1 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0110 | 371 | 2 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0111 | 372 | 1 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0112 | 372 | 2 | source_conflict | Long/short head screw: длинный/короткий винт; bottom housing: нижняя часть корпуса. Все M5 и (a) сохранить; M8 соседней страницы не исправлять. |
| Q0113 | 373 | 1 | source_conflict, terminology | Throttle rotor на руле — кандидат «барабан ручки газа». Сохранить M8, обоим винтам не назначать M5 из соседнего шага. |
| Q0114 | 374 | 1 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0115 | 378 | 2 | ambiguous_marking, missing_data | Число или видимый фрагмент шкалы не является непереведённым термином. Скрытую единицу/отсчёт не восстанавливать. |
| Q0116 | 378 | 1 | ambiguous_marking, missing_data | Число или видимый фрагмент шкалы не является непереведённым термином. Скрытую единицу/отсчёт не восстанавливать. |
| Q0117 | 379 | 2 | ambiguous_marking, missing_data | Число или видимый фрагмент шкалы не является непереведённым термином. Скрытую единицу/отсчёт не восстанавливать. |
| Q0118 | 379 | 1 | ambiguous_marking, missing_data | Число или видимый фрагмент шкалы не является непереведённым термином. Скрытую единицу/отсчёт не восстанавливать. |
| Q0119 | 380 | 9 | source_wording, source_conflict, terminology | Ясные названия деталей сцепления переводимы, но Check and не содержит второго действия. Не дополнять «замените/отрегулируйте». |
| Q0120 | 381 | 2 | source_wording, source_conflict, terminology | «Тросы газа / барабан ручки газа» переводимы; после Check and отсутствует операция. |
| Q0121 | 383 | 11 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0122 | 384 | 2 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0123 | 385 | 2 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0124 | 387 | 1 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0125 | 390 | 1 | scope_or_layout, source_conflict, terminology | Верхняя траверса, стойка руля и поперечина различаются. Не переносить момент M6 на M10 и не менять объект затяжки. |
| Q0126 | 392 | 1 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0127 | 393 | 2 | source_conflict, terminology | Torx и Phillips — разные профили. Сохранить оба указания; каталог инструмента не выбирает верное. |
| Q0128 | 394 | 3 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0129 | 394 | 2 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0130 | 395 | 1 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0131 | 396 | 2 | source_conflict, terminology | Stem здесь стойка зеркала. Направление вращения и левую резьбу по словарю не согласовать. |
| Q0132 | 396 | 1 | source_conflict, terminology | Кронштейн главного тормозного цилиндра переводим; не заменять его кронштейном рычага сцепления. |
| Q0133 | 396 | 1 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0134 | 397 | 1 | source_conflict | Момент затяжки уже утверждён; 23 - 27 Nm / 3.8 - 4.2 kgf-m сохранять. Не пересчитывать единицы. |
| Q0135 | 399 | 19 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0136 | 415 | 20 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0137 | 416 | 1 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0138 | 418 | 1 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0139 | 420 | 1 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0140 | 425 | 1 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0141 | 429 | 1 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0142 | 436 | 20 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0143 | 438 | 1 | source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0144 | 439 | 1 | source_conflict, terminology | Allen socket: торцевая насадка с наружным шестигранником; with Ratchet: с трещоткой.3 mm сохранить. |
| Q0145 | 450 | 1 | source_wording, source_conflict, terminology | Mudflap: брызговик. Сохранить «Снимите», хотя это раздел сборки. |
| Q0146 | 451 | 1 | source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0147 | 451 | 1 | source_conflict, terminology | Allen socket: торцевая насадка с наружным шестигранником; with Ratchet: с трещоткой.5 mm сохранить. |
| Q0148 | 456 | 3 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0149 | 457 | 2 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0150 | 459 | 4 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0151 | 460 | 4 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0152 | 460 | 1 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0153 | 462 | 1 | source_wording, source_conflict, terminology | «Передний фиксирующий выступ седла» переводим; место зацепления bracket and frame in the fuel tank не уточнять догадкой. |
| Q0154 | 462 | 3 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0155 | 463 | 2 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0156 | 470 | 3 | scope_or_layout, source_conflict, terminology | Tommy bar: стержневой вороток. Удержание LH/гайка RH и противоречащие подписи остаются без перестановки. |
| Q0157 | 474 | 1 | scope_or_layout, source_conflict, terminology | Grease seal: уплотнение для удержания консистентной смазки. Не заменять держатель звёздочки ступицей. |
| Q0158 | 475 | 1 | source_conflict, terminology | Выколоток, распорная втулка, подшипник переводимы; наличие втулки после снятия и последовательность не подтверждены. |
| Q0159 | 480 | 1 | source_conflict, terminology | Биение диска и индикатор переводимы; переднее колесо не заменять задним. |
| Q0160 | 481 | 3 | scope_or_layout, source_conflict | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0161 | 487 | 3 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0162 | 488 | 1 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0163 | 488 | 3 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0164 | 488 | 1 | scope_or_layout, source_conflict, terminology | Контргайка/регулировочная гайка переводятся как написано. Не заменять болтом по рисунку. |
| Q0165 | 489 | 3 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0166 | 489 | 2 | scope_or_layout, source_conflict | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0167 | 493 | 2 | source_conflict | Solo — без пассажира; With Pillion — с пассажиром. Не исправлять36 psi/2.2 kg/cm² и не заимствовать эквивалент из32 psi. |
| Q0168 | 496 | 20 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0169 | 499 | 1 | scope_or_layout, source_conflict, terminology | Outer race: наружное кольцо. Сохранить ball bearing, не менять на роликовый подшипник по рисунку. |
| Q0170 | 499 | 1 | scope_or_layout, source_conflict, terminology | Названия двух типов не унифицировать; tapper сохранять как спорное исходное написание. |
| Q0171 | 500 | 1 | scope_or_layout, source_conflict, terminology | Lock nut: контргайка; threaded strut: резьбовая стяжка — условный кандидат. Не менять детали(a)/(b). |
| Q0172 | 502 | 1 | scope_or_layout, source_conflict, terminology | Frame head tube: рулевая труба рамы. Не подменять на шток снятой траверсы. |
| Q0173 | 503 | 1 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0174 | 504 | 1 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0175 | 504 | 1 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0176 | 505 | 1 | source_wording, source_conflict, terminology | Болты/кожух цепи/маятник переводимы; после and отсутствует продолжение. LHS не выбирать вместо RHS. |
| Q0177 | 505 | 1 | source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0178 | 507 | 1 | scope_or_layout, source_conflict, terminology | Cups как кольца/чашки не дают оснований заменить объект осмотра на весь роликовый подшипник. |
| Q0179 | 509 | 1 | source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0180 | 509 | 1 | source_wording, source_conflict, terminology | Место крепления LHS и незавершённое and сохранены; не добавлять отсутствующий крепёж. |
| Q0181 | 510 | 1 | scope_or_layout, source_conflict, terminology | Названия деталей и действий допускают буквальный перевод; противоречие стороны, объекта, выноски или крепежа не устраняется словарём. Все числа, направления и обозначения сохраняются. |
| Q0182 | 511 | 1 | scope_or_layout, source_conflict, terminology | Сохранить действие снятия и top; не назначать этому шагу нижнее крепление по рисунку. |
| Q0183 | 511 | 1 | source_conflict, terminology | Верхнее крепление переводимо. Не выбирать14-22Nm вместо40-50Nm или наоборот. |
| Q0184 | 511 | 1 | source_conflict | Чистый конфликт привязки момента, не термин.40 - 50 Nm / 4.0 - 5.0 kgf-m сохранить. |
| Q0185 | 511 | 1 | source_conflict | Чистый конфликт привязки момента, не термин.14- 22 Nm / 1.4 - 2.2 kgf-m сохранить. |
| Q0186 | 511 | 2 | scope_or_layout, source_conflict, terminology | Bottom не менять на top; M8 и34 Nm / 3.4 kgf-m не переносить к соседнему креплению. |
| Q0187 | 512 | 1 | source_wording, source_conflict, terminology | Сохранить remove: «Повторите описанную выше процедуру для снятия заднего амортизатора RHS». Не исправлять на установку. |
| Q0188 | 512 | 1 | scope_or_layout, source_conflict, terminology | Нижняя траверса со штоком переводима; both fork assembly не подменять рулевой трубой рамы. |
| Q0189 | 515 | 1 | source_wording, source_conflict, terminology | Не восстанавливать ower до lower. Название остаётся нерешённым. |
| Q0190 | 516 | 2 | missing_data, terminology | Free length: длина в свободном состоянии; не добавлять единицу516.5±1. |
| Q0191 | 516 | 15 | missing_reference, terminology | Завершённые названия операций переводимы; Refer----------- остаётся незаполненной ссылкой. Не исправлять Release/Install и calipersuitably по догадке. |
| Q0192 | 517 | 5 | source_conflict, terminology | Переводимы C spanner и preload; CAUTION о5mm allen key сохраняется. Противоречие инструмента не разрешено. |
| Q0193 | 524 | 9 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0194 | 527 | 1 | scope_or_layout, source_conflict, terminology | Частичный вариант: «Наименование: съёмник подшипника NRB маятника». Не переименовывать инструмент в калибр вилки. |
| Q0195 | 532 | 1 | scope_or_layout, source_conflict, terminology | Назначение инструмента остаётся конфликтным. NRB и ST31895/A не расшифровывать и не перенумеровывать. |
| Q0196 | 544 | 23 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0197 | 545 | 1 | scope_or_layout, source_conflict, terminology | Втулки и задняя часть топливного бака переводимы; (b) не перемещать с бака на втулку. |
| Q0198 | 547 | 1 | scope_or_layout, source_conflict, terminology | Quick connector: быстроразъёмный соединитель; filter inlet: вход фильтра. (a)/(b) не менять. |
| Q0199 | 550 | 1 | missing_data, source_conflict, terminology | Условия проверки: пустой бак, резерв, половина, полный бак. Значение Empty отсутствует; Reserve не подставлять. |
| Q0200 | 552 | 1 | source_wording, scope_or_layout, source_conflict, terminology | O-ring: уплотнительное кольцо круглого сечения. После and отсутствует элемент фразы; (b) неоднозначно. Не добавлять кольцо. |
| Q0201 | 553 | 1 | source_conflict, terminology | Inlet pipe: входной патрубок, но чей вход — не установлено. Не исправлять направление стрелки фильтра. |
| Q0202 | 553 | 1 | scope_or_layout, source_conflict, terminology | Outlet hose: выходной шланг. Не заменять hose словом pipe по рисунку. |
| Q0203 | 554 | 1 | scope_or_layout, source_conflict, terminology | Fuel hose/quick fix connector переводимы; противоположные буквенные выноски двух рисунков не унифицировать. |
| Q0204 | 554 | 1 | scope_or_layout, source_conflict, terminology | Fuel pump connector здесь разъём топливного насоса; (a)/(b) не переносить между баком/разъёмом/насосом. |
| Q0205 | 555 | 1 | scope_or_layout, source_conflict, terminology | Втулки и бак переводимы, но дублированный (b) сохраняется. |
| Q0206 | 558 | 2 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0207 | 558 | 3 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0208 | 558 | 1 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0209 | 558 | 3 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0210 | 558 | 6 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0211 | 558 | 1 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0212 | 558 | 1 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0213 | 558 | 1 | missing_reference, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0214 | 560 | 1 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0215 | 561 | 1 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0216 | 562 | 1 | scope_or_layout, source_conflict, terminology | Boot условно «резиновая обойма крепления», не установленный пыльник. Не менять операцию снятия с bracket. |
| Q0217 | 564 | 1 | source_wording, source_conflict, terminology | Адсорбер, атмосферный патрубок, шланг продувки переводимы. Заблокированный путь подачи давления не открывать/переназначать по общей схеме Bosch. |
| Q0218 | 566 | 4 | missing_reference, scope_or_layout, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0219 | 566 | 1 | ambiguous_marking, missing_data, scope_or_layout | Large: «большой» — только видимое слово; продолжение и определяемый предмет не восстанавливать. |
| Q0220 | 566 | 1 | scope_or_layout, source_conflict, terminology | «Адсорбер с резиновой обоймой» условно переводим; вставку в кронштейн не заменять надеванием обоймы. |
| Q0221 | 567 | 6 | missing_reference, scope_or_layout, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0222 | 567 | 1 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0223 | 567 | 1 | source_wording, scope_or_layout, source_conflict, terminology | Purge valve: клапан продувки адсорбера. Inlet valve не исправлять на inlet hose и не объявлять отдельным установленным клапаном. |
| Q0224 | 568 | 5 | missing_reference, scope_or_layout, source_conflict | Ссылочные числа/идентификаторы сохранить точно. Словарь не устанавливает отсутствующую или правильную страницу/номер рисунка. |
| Q0225 | 574 | 1 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0226 | 575 | 2 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0227 | 579 | 1 | scope_or_layout, source_conflict, terminology | Swing arm: маятник; место опоры below swing arm frame остаётся неоднозначным, не переносить под двигатель. |
| Q0228 | 582 | 2 | ambiguous_marking | Нелексическая маркировка. Сохранить каждый исходный фрагмент; не угадывать глифы/префикс и не объявлять OCR сертифицированным обозначением. |
| Q0229 | 582 | 2 | scope_or_layout, source_conflict, terminology | Hex socket bolt и10 mm socket противоречат друг другу; M6 не определяет профиль головки. |
| Q0230 | 588 | 1 | ambiguous_marking, missing_data | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0231 | 594 | 1 | source_conflict, terminology | Oil: масло — не допустимый синоним brake fluid. Сохранить лексическое противоречие в замечании, не выдавать шаг за безопасную рекомендацию. |
| Q0232 | 595 | 2 | source_conflict, terminology | Lateral play: боковой люфт.4 to 6 mm и5-6mm сохранить раздельно. |
| Q0233 | 598 | 2 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0234 | 599 | 4 | scope_or_layout, source_conflict, terminology | Рычаг, осевой винт, контргайка переводимы. Буквы(a)/(b) и отдельные a,b не переставлять. |
| Q0235 | 599 | 1 | ambiguous_marking, missing_data, terminology | Читаемые слова/предупреждение можно переводить; скрытые части, DOT-спецификацию и верхние строки не восстанавливать. Наличие целой нижней фразы не означает полноту надписи. |
| Q0236 | 601 | 1 | source_wording, source_conflict, terminology | ABS/modulator переводимы. Пропуск which effectively from locking не дописывать по объяснению Bosch. |
| Q0237 | 602 | 1 | missing_data, source_conflict | Сигнализатор ABS переводим;5 Kmph (MPH) не пересчитывать и не заполнять отсутствующую mph-величину. |
| Q0238 | 603 | 2 | source_conflict, terminology | ECU и гидравлический модулятор не синонимы. Не выбирать behind battery вместо below fuel tank. |
| Q0239 | 612 | 1 | scope_or_layout, source_conflict, terminology | Датчик частоты вращения колеса с регулировочной прокладкой(shim) переводим; front/rear сохраняются. |
| Q0240 | 613 | 1 | scope_or_layout, source_conflict, terminology | Кронштейн тормозного суппорта уже согласуется с утверждённым caliper; top не менять на bottom. |
| Q0241 | 624 | 1 | scope_or_layout, source_conflict, terminology | Brake pedal: педаль тормоза. Не исправлять на рычаг ради соответствия переднему контуру; важность требования не ослаблять. |
| Q0242 | 626 | 1 | scope_or_layout, source_conflict, terminology | Сохранить «Задействуйте рычаг тормоза»; задний раздел не даёт права заменить рычаг педалью. |
| Q0243 | 627 | 1 | scope_or_layout, source_conflict, terminology | Штуцер прокачки переводим; Brake lever in released condition сохранить как условие отпущенного рычага, не педали. |
| Q0244 | 627 | 1 | scope_or_layout, source_conflict, terminology | Brake lever: рычаг тормоза; DOL сохранить. Не заменять орган управления. |
| Q0245 | 630 | 1 | source_conflict, terminology | Bleeder valve: клапан/штуцер прокачки; used oil сохранять как исходное противоречие, не заменять тормозной жидкостью. |
| Q0246 | 632 | 1 | scope_or_layout, source_conflict, terminology | Диафрагма и крышка бачка разные детали; не переименовывать по рисунку. |
| Q0247 | 633 | 1 | source_conflict, terminology | Banjo bolt: полый болт соединения типа «банджо». Oil level сохраняет исходный конфликт жидкости, MIN — маркировка. |
| Q0248 | 634 | 1 | scope_or_layout, source_conflict, terminology | Не убирать повтор и не менять первую diaphragm на cap по рисунку. |
| Q0249 | 635 | 1 | scope_or_layout, source_conflict, terminology | Одновременно сохранить front caliper и used oil, несмотря на задний раздел. Два конфликта, не один. |
| Q0250 | 635 | 1 | source_conflict, terminology | Efficiency: эффективность; brake lever не подменять педалью. |
| Q0251 | 635 | 1 | scope_or_layout, source_conflict, terminology | Reservoir cap: крышка бачка. Не менять на корпус и не передвигать(a). |
| Q0252 | 636 | 1 | scope_or_layout, source_conflict, terminology | Rubber cap: резиновый защитный колпачок; valve — штуцер/клапан прокачки. Выноски(a)/(b) не переставлять. |
| Q0253 | 636 | 1 | source_conflict, terminology | Banjo bolt переводим; oil level и MIN сохранить, не исправлять среду. |
| Q0254 | 637 | 1 | scope_or_layout, source_conflict, terminology | Reservoir cap: крышка бачка. Не менять на корпус и не передвигать(a). |

## Источники и степень доступа

- **[CHS-S01 — Правила и утверждённый глоссарий проекта](../../translate.md)** (`project_authority`, `full_text`). bearing → подшипник; throttle body → дроссельный узел; brake caliper → тормозной суппорт; brake bleeding → прокачка тормозной системы. LH/RH, коды, числа и единицы неизменяемы.
- **[CHS-S02 — Bear650: адресные вопросы к источнику](../../artifacts/bear650-full-20261113-010323/source-questions.json)** (`local_review`, `full_text`). Прочитаны причины и все поля вопросов Q0102–Q0254: 153 группы, 374 поля, физические страницы350≤p<640. Это прежние наблюдения review, а не новая визуальная проверка PDF.
- **[CHS-S03 — Bear650: исторические кандидаты и исключения](../../artifacts/bear650-full-20261113-010323/glossary-coverage.json)** (`historical_candidates`, `full_text`). Кандидаты C0077/C0095/C0177 (banjo), C0171 (boot), C0205 (tommy), C0290–C0296 (rotor), C0321/C0329 (headstock), C0335 (preload) не утверждены. omitted_entries содержит Plain color bush (I049,p277), cub washers (I057,p345), drive shaft push (I057,p353).
- **[CHS-S04 — WP: C-SPANNER 77719910100](https://www.wp-suspension.com/accessories/c-spanner/)** (`manufacturer_catalog`, `full_text`). EN: Practical tool for setting preload on the shock absorber without having to remove it. Подтверждает назначение C spanner, не русский эквивалент и не выбор инструмента Bear650.
- **[CHS-S05 — ГОСТ24955-81: подшипники качения, термины и определения (зеркало РОСТ)](https://rost-holding.ru/info/gosty-na-produkcziyu/gost-24955-81/)** (`standard_mirror`, `full_text`). RU: п.1.3 шариковый,1.4 роликовый,2.20 игольчатый роликовый,2.23 конический роликовый подшипник;3.1 наружное кольцо,3.2 внутреннее кольцо,3.11 дорожка качения. Кольцо — деталь, дорожка — поверхность кольца; это разные понятия. Актуальность редакции как обязательного стандарта здесь не устанавливается.
- **[CHS-S06 — Motorcycle Mojo: Steering Head Bearing Service](https://motorcyclemojo.com/2016/08/steering-head-bearing-service/)** (`specialist_workshop_reference`, `full_text`). EN: описаны ball bearings, tapered roller bearings, pressed lower bearing on triple clamp и outer races pressed into frame; отдельно race surface. Подтверждает различие узлов, не русские названия и не конкретный подшипник Bear650.
- **[CHS-S07 — DVSA: Motorcycle MOT, Steering](https://www.gov.uk/guidance/mot-inspection-manual-for-motorcycles/2-steering)** (`official_inspection_reference`, `full_text`). EN: отдельные разделы handlebar, forks and yokes; steering head bearings upper/lower; excessive free play. Не является спецификацией Bear650.
- **[CHS-S08 — GEDORE26D14: Tommy bar / rotating pin](https://shop.gedore.com/en-de/6209040/)** (`manufacturer_catalog`, `full_text`). EN: товар/alt-текст Tommy bar, rotating pin, DIN900 Form A. Подтверждает стержневой инструмент; размеры товара не назначаются для Bear650.
- **[CHS-S09 — KS Tools460.1006: Вороток](https://www.kstools.com/ru/produkciya/specialnye-instrumenty-dlya-gruzovyh-avtomobiley/dvigatel-golovka-bloka-cilindrov-blok-dvigatelya/detali/13799/vorotok)** (`manufacturer_catalog`, `full_text`). RU: название «Вороток». Только свидетельство русского названия класса инструмента, не доказательство взаимозаменяемости этого изделия с tommy bar для оси колеса.
- **[CHS-S10 — JONNESWAY AN010022: паспорт приспособления для прокачки тормозов](https://www.jonnesway.ru/public/files/jonnesway/instructions/4631.pdf)** (`manufacturer_service_instruction`, `full_text`). RU: штуцер прокачки расположен на тормозном суппорте; шланг соединяется со штуцером; открытие/перекрытие штуцера; тормозная жидкость и бачок главного тормозного цилиндра. Инструкция автомобильная, порядок работ не переносится на Bear650.
- **[CHS-S11 — Brembo: replacement of motorcycle fixed brake caliper](https://www.bremboparts.com/america/en/support/bike/bike-fitting/instructions-for-the-replacement-of-the-brake-caliper-motorcycle-fixed-caliper-290965)** (`manufacturer_service_instruction`, `full_text`). EN: protective cap снимают с bleed screw, к нему подключают transparent tube; отдельно brake fluid reservoir, membrane/diaphragm, brake lever/pedal. Требуется жидкость по спецификации изготовителя. Это терминологическое, а не процедурное основание для Bear650; моменты из статьи не используются.
- **[CHS-S12 — Bosch Mobility: Motorcycle ABS](https://www.bosch-mobility.com/en/solutions/braking-systems/antilock-braking-system-2w/)** (`manufacturer_technical_reference`, `full_text`). EN: wheel-speed sensors бесконтактно измеряют rotational speed; ABS unit reduces braking pressure при угрозе wheel lockup. Русский вариант «модулятор ABS» — перевод функции, не цитата Bosch; место установки Bear650 не задано.
- **[CHS-S13 — Bosch Auto Parts: Canister Purge Valves](https://www.boschautoparts.com/g/canister-purge-valves)** (`manufacturer_technical_reference`, `full_text`). EN: пары топлива захватываются activated charcoal filter; purge valve между intake manifold и charcoal canister пропускает свежий воздух для продувки накопленных паров. Не определяет конкретные штуцеры испытания Bear650.
- **[CHS-S14 — СЧЕТМАШ: клапан продувки11184-1164042-00](https://schetmash.com/catalog/avtokomponenty/klapanyproduvkiadsorberov/215191)** (`manufacturer_catalog`, `full_text`). RU: изделие «Клапан продувки», линейка «Клапаны продувки адсорберов». Лексическое подтверждение, не совместимость с Bear650.
- **[CHS-S15 — KUS: Troubleshooting Your Boat’s Fuel Level Sender](https://kus-usa.com/resources/troubleshoot-fuel-level-sender/)** (`manufacturer_technical_reference`, `full_text`). EN: float moves with fuel level; sender changes resistance measured in ohms. Empty и Full проверяются отдельно; даже направление характеристики различается между стандартами. Морские датчики: никакие значения сопротивления из статьи не переносятся в Bear650.
- **[CHS-S16 — Motion Pro: REV3 throttle](https://www.motionpro.com/c/rev3-throttle)** (`manufacturer_technical_reference`, `full_text`). EN: отдельно throttle housing, throttle tube, interchangeable reels, cam reel, cables, grips; reel определяет угол поворота ручки до полного открытия. Аналогия функции, не идентификация детали Bear650; русские «барабан/сектор» предложены переводчиком.
- **[CHS-S17 — Леотек: устройство соединения banjo](https://leotec-msk.ru/bandzho-bolt-fitingi-banjo-razmery/)** (`specialist_hydraulic_reference`, `full_text`). RU/EN: «банджо-болт (полый болт, hollow screw)», осевой канал и поперечные отверстия, кольцевой фитинг и уплотнительные шайбы. Используется только для названия/устройства; таблицы размеров, моментов и общие рекомендации не переносятся на Bear650.
- **[CHS-S18 — Wera: Hex-Plus](https://www.wera.de/en/tools/highlights-great-tools/hex-plus)** (`manufacturer_catalog`, `search_excerpt`). В поисковом фрагменте EN: Hex-Plus — lets hexagon socket screws last longer; larger contact zones inside hexagon socket screws. Подтверждает внутренний шестигранник, не Torx/Phillips и не размер ключа Bear650.
- **[CHS-S19 — GEDORE: hook wrench DIN1810 Form A](https://www.gedore.com/en-de/products/assembly-tools-for-screws-,-a-,-nuts/spanners/hook-wrench/40-hook-wrench-with-nose/40-45-50---6334450)** (`manufacturer_catalog`, `search_excerpt`). Поисковая карточка EN: Hook wrench, DIN1810 Form A,45–50mm; категория hook wrench with nose. Русский «крючковый ключ» — перевод описания, не явно данная RU-пара.
- **[CHS-S20 — SKF: Needle roller bearings catalogue](https://cdn.skfmediahub.skf.com/api/public/0901d196803e7d9e/pdf_preview_medium/Catalogue_-_Needle_roller_bearings_06003_EN_pdf_preview_medium.pdf)** (`manufacturer_catalog`, `search_excerpt`). Поисковый фрагмент и название каталога подтверждают EN needle roller bearings. Не подтверждают расшифровку NRB в артикуле ST31895/A; такой вывод остаётся условным.
- **[CHS-S21 — Honda:17YM CBR500R,3.3 Chassis](https://hondanews.eu/eu/en/motorcycles/media/pressreleases/83093/17ym-honda-cbr500r)** (`manufacturer_technical_reference`, `full_text`). EN: rear suspension works through a rigid box-section steel swingarm; swingarm pivot, telescopic front fork, spring preload adjustment; отдельно reserve в объёме fuel tank. Английский смысл, не русский термин и не конструкция Bear650.
- **[CHS-S22 — MotoSPEC: Steering Head Inserts](https://www.motospec.ca/knowledge-base/steering-head-inserts)** (`specialist_chassis_reference`, `full_text`). EN: steering head or headstock of the frame; отдельно steering axis и fork axis; yoke (triple clamp). Прямо подтверждает английские синонимы и отличие корпуса рамы от траверсы, но не русские эквиваленты.

## Ограничения веб-проверки

- Louis steering-head guide и отдельная карточка SKF вернули403; OTC swing-arm tool —404; allgosts показал CAPTCHA. Их закрытое содержимое не использовано как прочитанное доказательство. Термины подшипников проверены по доступному зеркалу ГОСТ и специализированным текстам Mojo/MotoSPEC.
- Для Wera, GEDORE hook wrench и SKF needle-roller catalogue использованы только явно обозначенные поисковые выдержки; нельзя считать прочитанным весь каталог.
- Поиск иногда возвращал результаты вне заданного `site:` или не содержащие точную фразу. Нерелевантные совпадения не приняты за терминологическое подтверждение; несоответствие инструмента поиска зарегистрировано.
- Приведённые ссылки не лицензируют перенос размеров, моментов, сопротивлений, типов жидкости или последовательностей ремонта с другого изделия. Не закрыты противоречия LH/RH, front/rear, top/bottom, буквенных выносок, M5/M8, M6/M8, M8/M10,3/5mm и единиц давления/момента/скорости.

## Идентичность прочитанных локальных входов

- `translate.md` — SHA-256 `9cdc09e045bf611680bc48731bedb38ac111d06fc61257f09741278be2579911`.
- `artifacts/bear650-full-20261113-010323/source-questions.json` — SHA-256 `da9cb59f9da63901f54084d56bb0440d4d6643bb642a81234a5ce5f774c6251f`.
- `artifacts/bear650-full-20261113-010323/glossary-coverage.json` — SHA-256 `fed83ae4bded3b4b83c5bb1037c31a0793540840dd879f55f038aed34f5d2d1a`.
