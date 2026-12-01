# Royal Enfield Bear 650 — история перевода

Архив по состоянию на 20 ноября 2026 года. Читать при возвращении к Bear 650, проверке старых результатов или адаптации связанных инструментов; для нового мотоцикла не загружать целиком. Это сводка существующих отчётов и решений, не новая проверка исходника или независимая рецензия. Прежние PDF, RUN, native EN/RU и отчёты остаются на своих местах.

## Последний результат

[PDF с исправленными нижними колонтитулами](artifacts/bear650-footer-20261120-150943/bear650-ru.pdf) — **793 страницы**.

- SHA-256: `55da4d2af551825a01c7c17e454e1ee4c74907132af5b28d64329d7102d4e419`.
- [Manifest](artifacts/bear650-footer-20261120-150943/layout-manifest.json), [проверки PDF](artifacts/bear650-footer-20261120-150943/checks.json), [проверка колонтитулов](artifacts/bear650-footer-20261120-150943/footer-review.json).
- Проверка PDF прошла: 24 959 native-полей, 3 701 изображение, 702 включённые исходные страницы. Исключены 41 страница исходного оглавления и 14 доказанно пустых страниц; исходные поля учтены в manifest.
- Исходные номера удалены только из представления нижних колонтитулов. Названия руководства, номера новой сборки справа и физические source-маркеры над текстом сохранены. На печатной странице 10 (физическая страница PDF 11) лишний исходный номер `13` отсутствует.
- В последней задаче просмотрены свежие рендеры физических PDF-страниц 10, 11, 12, 40, 41, 771, 772. Автоматический verifier отдельно создал 65 рендеров; это не означает просмотра всех 65 или всего руководства.
- Четыре регрессионных теста колонтитулов прошли. В логе PDF осталось 49 диагностических сообщений; автоматических ошибок проверки нет. На объединённом указателе сохранены две исходные строки названия колонтитула: устранение их дублирования не входило в изменение нумерации.

Успешная проверка публикации **не закрывает исходные технические неопределённости** ниже и не означает безусловной готовности руководства для ремонта.

## Источники и выбранные входы

- Основной PDF: `manuals/INT Bear 650 Service manual- EURO V,ROW & USA - navigable.pdf`, **757 физических страниц**; SHA-256 из исходных отчётов: `299112315ec37163cb1bb9e4dd6589b49058b82ead16438554326c26dd02f914`. При архивировании hash не вычислялся заново.
- Обычный вариант: `manuals/INT Bear 650 Service manual- EURO V,ROW & USA.pdf`. Он не взаимозаменяем с navigable без явного выбора.
- Базовый RUN: [artifacts/bear650-full-20261113-010323](artifacts/bear650-full-20261113-010323/). Точки входа: [manifest](artifacts/bear650-full-20261113-010323/manifest.json), [review](artifacts/bear650-full-20261113-010323/review.md), [сводка проверок](artifacts/bear650-full-20261113-010323/verification-summary.json).
- Проверенная производная опечаток: [artifacts/bear650-errata-reviewed-20261115-01](artifacts/bear650-errata-reviewed-20261115-01/). В публикации её 40 страниц имеют приоритет над базовыми; остальные берутся из базы. [Отчёт](artifacts/bear650-errata-reviewed-20261115-01/review.md), [журнал исправлений](artifacts/bear650-errata-reviewed-20261115-01/corrections.md), [проверка](artifacts/bear650-errata-reviewed-20261115-01/verification.json).
- Legacy-изображения этого RUN — PNG. Они не перекодированы и не мигрированы. Новое извлечение по общим правилам проекта использует новый WebP RUN.

## Ход работы

| Этап | Результат и доказательство |
| --- | --- |
| Эксперимент 12 ноября | Восемь сложных физических страниц: 30, 36, 37, 52, 251, 260, 730, 731. [Отчёт](artifacts/docling-complex-pages-20261112-234147/report.json): конвертация успешна, но визуальная сверка выявила потери. |
| Полный RUN с 13 ноября | Пилот из 15 страниц, затем извлечение всех 757, source-verified исправления EN, 757 RU и отдельная двусторонняя рецензия. [История этапов](artifacts/bear650-full-20261113-010323/review.md). |
| Терминологические проходы | Четыре уточнения специнструмента; затем 154 поля на 42 страницах по валам и две новые исходные блокировки. После применения справочника переведено ещё 381 поле на 198 страницах, исправлено 21 замечание. [Терминологическая рецензия](artifacts/bear650-full-20261113-010323/terminology-application.md). |
| LuaLaTeX-пилот 14 ноября | [Каталог](artifacts/bear650-lualatex-pilot-20261114-173247/) содержит ранний эксперимент и локальный toolchain. Его рендеры не подтверждают последующие сборки. |
| Производная опечаток 15 ноября | 49 английских полей на 40 страницах; изменены 13 русских полей, в остальных случаях принятое прочтение уже было отражено. 215 изображений скопированы без перекодирования. [Отчёт](artifacts/bear650-errata-reviewed-20261115-01/review.md). |
| Полная публикация 15 ноября | [Каталог ранней полной сборки](artifacts/bear650-ru-full-20261115-134139/). Не подменяет последнюю версию. |
| Исправления представления 19 ноября | [PDF на 802 страницы](artifacts/bear650-ru-review-20261119-082319/bear650-ru.pdf): 39 разделителей 19 pt при основном 9.5 pt, нижние колонтитулы, 119 записей русского указателя, исключение 14 пустых страниц и 5 225 декоративных OCR-меток. [Отчёт](artifacts/bear650-ru-review-20261119-082319/review.md); исходные замечания пользователя сохранены в [review.md](review.md). |
| Приближённый к оригиналу стиль 19 ноября | [PDF](artifacts/bear650-source-style-20261119-161000/bear650-ru.pdf). Тема вынесена в `scripts/manual-style.sty`; это не факсимиле. |
| Авторский блок 19 ноября | [PDF на 793 страницы](artifacts/bear650-author-20261119-163435/bear650-ru.pdf), [отчёт](artifacts/bear650-author-20261119-163435/review.md). Блок из `author.md`, четыре активные ссылки; проверены обложка и сохранение пагинации относительно предыдущего стиля. |
| Нумерация колонтитулов 20 ноября | Последний PDF указан выше. Обновлены сборщик, правила представления, verifier и регрессионные тесты; закреплено правило для будущих мануалов. |

## Ограничения перевода и принятые решения

По сводке базового RUN все 757 страниц извлечены и рецензированы; 509 имеют статус verified, 248 — source-blocked. Остались **764 исходные блокировки**, сгруппированные в 359 записей реестра. После терминологического прохода 381 заблокированное поле содержит перевод понятной формулировки (`translated_blocked`), 383 сохранены без лексического изменения. Неясная лексика/оборванные фразы оставались в 19 полях на 18 страницах. Применение overlay не снимало исходные блокировки.

- [Реестр исходных вопросов](artifacts/bear650-full-20261113-010323/source-questions.json) и [явная приёмка с ограничениями](artifacts/bear650-full-20261113-010323/source-exceptions-acceptance.json).
- Строгая `verify --stage all` до терминологического прохода завершилась с exit 1: 2 012 ожидаемых диагностик исходных ограничений, без непредусмотренных ошибок. Последующая адресная проверка терминологических изменений прошла по целостности, но `strict_translation_passed` осталось false. Приёмка пользователем не означает подтверждения спорных значений.
- [Привязки рецензий](artifacts/bear650-full-20261113-010323/review-validation.json), [терминологическая проверка](artifacts/bear650-full-20261113-010323/verification-terminology.json).
- 431 предложение глоссария собрано отдельно в [glossary-proposals.md](artifacts/bear650-full-20261113-010323/glossary-proposals.md); это не утверждённые термины. [Рабочий терминологический справочник](references/terminology/README.md) и [справочник опечаток](references/errata/README.md) сохраняют свои границы применения.
- `cub washers → cup washers` на физической 345 принято как документированное редакторское прочтение, не подтверждённая заводская номенклатура. Для `tapper` на 499 сохранено предположение о taper без утверждения конструкции подшипника. `ower → lower` на 515 документировано отдельно. По пояснению пользователя значения N-m на 251 относятся к настройке динамометрического ключа; исходные числа и единицы не заменены.
- Неподтверждённые Sprang, frame bed axle, drive shaft push, starter/stator coil, distraction, оборванные предупреждения и другие ограничения не считать исправленными автоматически. Точные состояния — в источниках и overlay, а не в этой краткой сводке.

## Модельные карты, код и воспроизводимость

Эти файлы сохранены для Bear 650; не загружать их как историю или готовую конфигурацию нового мотоцикла:

- [Карта вёрстки](references/layout/full-manual-layout.json) и [её описание](references/layout/full-manual-layout.md): выбранные EN/RU, инструменты, рисунки, таблицы, исключения.
- [Карта навигации](references/layout/full-manual-navigation.json) и [правила](references/layout/full-manual-navigation.md): 94 исходно привязанные навигационные записи. Их source IDs не переносить в другой PDF.
- [Карта предупреждений](references/layout/full-manual-warning-layout.json): рамки и привязки только для проверенного источника.
- `scripts/docling_manual.py` и `scripts/manual_translation.py` привязаны к SOURCE, SHA-256/размеру, PAGE_COUNT=757, диапазону схем 730–737 и допустимым страницам. У полного runner нет `--source`; смена RUN не переключает PDF.
- `scripts/build_full_manual_pdf.py` / `verify_full_manual_pdf.py` используют фиксированные Bear-пути и карты. `footer_display_text` в `scripts/manual_presentation.py` узнаёт объединённые заголовки Bear, не произвольные мануалы.
- `scripts/docling_complex_pages.py` — фиксированный восьмистраничный эксперимент; `check_export` привязан к его SAMPLE/TABLE_PAGES, не универсальный валидатор.
- Общие исправления инструментов включали защиту артикулов без запрета перевода `NON-SPILLABLE`, различение `bar` в handle bar и единицы давления, сравнение native-нормализованных OCR options. Исторические проверки описаны в review базового RUN; они не заменяют тестов при следующей адаптации.

### Исторические команды, не запуск для нового мотоцикла

```sh
# Только новый отсутствующий каталог и исходник Bear 650.
RUN="artifacts/bear650-full-$(date +%Y%m%d-%H%M%S)"
.venv/bin/python -B -m scripts.docling_manual extract \
  --output "$RUN" --pages '1,2,30,36-37,52,251,260,730-732,737,740,754,757'
# После визуальной проверки пилота и оценки места, по отдельной задаче:
.venv/bin/python -B -m scripts.docling_manual extract --output "$RUN" --resume

# Отдельный фиксированный эксперимент:
.venv/bin/python -B scripts/docling_complex_pages.py \
  --output "artifacts/docling-complex-pages-$(date +%Y%m%d-%H%M%S)"
```

Пилот полного RUN содержал 15 страниц; оставалось 742. Проверенный тогда резерв: `2 × 7 109 804 × 742 + 2 GiB = 12 698 432 784 bytes`. Эти числа исторические: для нового мануала измерить собственный пилот и свободное место. Команды сборки PDF и локальный LuaLaTeX toolchain описаны в архивной [инструкции вёрстки](references/layout/full-manual-layout.md#full-pdf-assembly).

### Наблюдения восьмистраничного эксперимента

Источник — [report.json от 12 ноября](artifacts/docling-complex-pages-20261112-234147/report.json), не новая сверка и не универсальные правила замены:

| Физическая страница | Наблюдение |
| --- | --- |
| 30 | Порядок texts не задаёт движение по стрелкам потока масла. |
| 36–37 | Разделённая общая шапка, потери rowspans/header flags и неоднозначная область сносок. На 36 первое USA R у Fuel filter - External отнесено к 15 вместо 20 тыс. km. |
| 52 | Девять исходных рисунков, семь отдельных pictures; отсутствуют позиции 9 (ST-30265-A) и 10 (ST-30261-A). Наличие в page image не заменяет выделенные изображения. ST-30295-A ↔ Oil Pressure Gauge и ST-30265-A ↔ Clutch Activating Shaft Top Bearing Puller текстово связаны верно. |
| 251 | Inlet/Exhaust 4.960/4.940 mm и Bend 0.010 mm сохранены; есть OCR-шум. |
| 260 | A/A → CODE-1 → Green и B/C → CODE-4 → Yellow сохранены; BAL/CRA стала плоскими строками. O/0 неоднозначно. |
| 730–731 | Lighting System/ABS System не совпали с uppercase-контролем только по регистру; OLUE вместо BLUE и пропуск DIAGNOSTIC — реальные потери по прежнему review. |

В том артефакте `tables[0].data.table_cells[197]` страницы 36: строка `[14,15)`, колонка `[11,12)`, bbox x≈386.84–398.37. Индекс 197 нельзя переносить в новый RUN без адресной идентификации и визуальной сверки. Восемь success не отменяли восемь `review.verdict=losses`.

## Возврат к этой работе

Сначала выбрать конкретный PDF/RUN и прочитать его manifest и адресный отчёт; затем проверить актуальные входы. Не пересобирать и не переписывать старые публикации ради чтения истории. Изменённые позднее общие инструкции и шаблон `translate.md` не считать задним числом правилами старого RUN. При resume нужна проверяемая привязка прежних правил либо явно согласованная повторная проверка.

## Исторический пример извлечения одной страницы Bear 650

Пример перенесён из скилла без запуска. Использует исходник Bear 650 и страницу 36; не является готовым запуском для нового мотоцикла. Выполнять из корня через `.venv/bin/python` только при отдельной задаче извлечения этого источника. Профили и API могут потребовать проверки установленной версии.

```python
import json
from datetime import datetime
from importlib.metadata import version

import pypdfium2 as pdfium
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import OcrMode
from docling.document_converter import DocumentConverter, PdfFormatOption
from scripts.docling_complex_pages import ROOT, SOURCE, pipeline_options
from scripts.manual_images import WEBP_SETTINGS, image_encoding, webp_payload

page_no = 36
mode = OcrMode.PDF_AWARE_LAYOUT_REGIONS
source = ROOT / SOURCE
expected_pages = 757  # Только для текущего Bear PDF.
output = ROOT / "artifacts" / (
    f"docling-page-{page_no:04d}-{datetime.now():%Y%m%d-%H%M%S-%f}"
)

# Все проверки источника выполняются до mkdir.
if not source.is_file():
    raise FileNotFoundError(f"Required source PDF not found: {source}")
with pdfium.PdfDocument(source) as pdf:
    page_count = len(pdf)
if page_count != expected_pages:
    raise ValueError(f"Expected {expected_pages} pages, found {page_count}: {source}")
if not 1 <= page_no <= page_count:
    raise ValueError(f"Physical page {page_no} outside 1..{page_count}")
if output.exists() or output.is_symlink():
    raise FileExistsError(f"Output must not already exist: {output}")

options = pipeline_options(mode)
encoding = {**WEBP_SETTINGS, "libwebp_version": image_encoding()["libwebp_version"]}
report = {
    "source": str(source),
    "page": page_no,
    "versions": {
        name: version(name)
        for name in ("docling", "docling-core", "rapidocr", "torch")
    },
    "options": options.model_dump(mode="json"),
    "image_encoding": encoding,
    "status": "not_started",
    "errors": [],
    "json_file": None,
}
output.mkdir(parents=True, exist_ok=False)
report_path = output / "report.json"
try:
    converter = DocumentConverter(format_options={
        InputFormat.PDF: PdfFormatOption(pipeline_options=options)
    })
    result = converter.convert(
        source, page_range=(page_no, page_no), raises_on_error=False
    )
    report["status"] = result.status.value
    report["errors"] = [error.model_dump(mode="json") for error in result.errors]
    if report["status"] in ("success", "partial_success"):
        filename = f"page-{page_no:04d}.json"
        payload = webp_payload(result.document)  # Embedded WebP; native revalidation.
        with (output / filename).open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
        report["json_file"] = filename
except Exception as exc:
    report["status"] = "exception"
    report["errors"].append({"type": type(exc).__name__, "message": str(exc)})
    raise
finally:
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Report: {report_path}")
    if report["json_file"] is not None:
        print(f"Document: {output / report['json_file']}")

if report["status"] != "success":
    raise SystemExit(f"Conversion requires review: {report['status']}; see {report_path}")
```

Не задавать `max_num_pages=1`, не вырезать страницу в отдельный PDF и не перенумеровывать `prov`: `page_range` сохраняет физические номера оригинала. При `failure` не создавать пустой JSON-документ; при исключении записать точную ошибку и пробросить её. Частичный результат сохраняется для диагностики, но не считается готовым.

