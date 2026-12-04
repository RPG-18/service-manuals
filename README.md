# Перевод технических руководств EN→RU

Docling извлекает выбранный PDF, Yandex Translate готовит черновик, агенты визуально сверяют EN, редактируют RU и проводят независимую двустороннюю рецензию. Результат — постраничные native EN/RU JSON, изображения и отчёты.

[Публикация PDF](doc/publication.md) — отдельная задача.

## Конвейер

```mermaid
flowchart TD
    source["Выбранный PDF"] --> pilot["Preflight и пилот"]
    pilot --> raw["Docling: raw и изображения"]
    raw --> en["Визуальная сверка EN"]
    en --> draft["Черновик Yandex Translate"]
    draft --> postedit["Постредактура"]
    postedit --> apply["Приёмка и применение RU"]
    apply --> review["Независимая рецензия EN → RU и RU → EN"]
    review -->|"Есть critical / major"| repair["Исправление всего пакета"]
    repair --> apply
    review -->|"Нет critical / major"| verify["Итоговые проверки всего RUN"]
    verify --> result["EN/RU, отчёты и нерешённые вопросы"]
    result -.->|"Отдельный заказ"| pdf["Публикация PDF"]
```

Готовые EN-пакеты не ждут всего документа: оркестратор передаёт их на перевод по мере готовности. Итоговые проверки он выполняет после всех пакетов. Исходные блокировки не снимаются после перевода и не позволяют поставить `verified`: даже без замечаний critical/major результат может остаться `blocked/incomplete`. [Этапы, роли и диспетчер](doc/pipeline.md).

## Как выполнить перевод

### 1. Подготовить окружение

Нужны OMP, существующая `.venv` с зависимостями из [requirements-docling.txt](requirements-docling.txt), выбранный PDF и место для результатов. Передайте процессу `YANDEX_TRANSLATE_API_KEY` через менеджер секретов или скрытый ввод; ключ не пишите в чат или репозиторий. [Подготовка и требования](doc/translation.md#что-требуется).

Запустите из корня проекта:

```sh
omp
```

Вводите slash-команды ниже **в чат OMP, не в shell**. Замените пути PDF и RUN своими.

### 2. Проверить план

```text
/translate-manual "manuals/Selected manual.pdf" plan
```

`plan` не запускает OCR/API и не создаёт RUN. Агент проверит источник и совместимость, предложит пилот.

### 3. Начать перевод

```text
/translate-manual "manuals/Selected manual.pdf" new "artifacts/selected-manual-run"
```

Каталог RUN ещё не должен существовать. `new` разрешает полный перевод с платным Yandex API: сервис получает целевые тексты, **не PDF и изображения**. [Синтаксис и ограничения](doc/translation.md#полный-синтаксис).

### 4. Следить за прогрессом и продолжать

```text
/translation-progress "artifacts/selected-manual-run"
```

Панель показывает прогресс из manifest и активные задания из `pipeline/state.json`: занятые слоты, исполнителей, страницы и этапы. Для RUN без диспетчера читает `work-queue.json`. [Подробности прогресса](doc/translation.md#прогресс).

```text
/translate-manual "manuals/Selected manual.pdf" resume "artifacts/selected-manual-run"
```

`resume` использует прежние PDF и RUN. Если неизвестно, завершился ли запрос к API, агент не повторяет его автоматически. [Восстановление](doc/pipeline.md#возобновление-и-повтор).

### 5. Получить результат

Начните с `RUN/manifest.json` и `RUN/pages/page-NNNN/`. Наличие файлов не заменяет полную независимую рецензию и обе итоговые проверки RUN. [Файлы результата](doc/translation.md#где-искать-результат) и [условия выдачи](doc/verification.md).

## Подробная документация

- [Запуск и продолжение перевода](doc/translation.md)
- [Конвейер и диспетчер перевода](doc/pipeline.md)
- [Извлечение PDF и проверка EN](doc/extraction.md)
- [Ручной перевод и рецензия](doc/translation-cli.md)
- [Проверка результатов и выдача](doc/verification.md)
- [Отдельная публикация PDF](doc/publication.md)
