# Stock Pre-Breakout Screener — Architecture Handoff

**Тип документа:** технический handoff для coding agent  
**Версия:** 1.0  
**Дата:** 2026-12-02  
**Бюджет:** zero-budget first — только open-source ПО, бесплатные тарифы/сервисы и уже имеющийся локальный сервер  
**Исходная стратегия:** `03_ORIGINAL_SCREENER_SPEC.md` (концепция v0.1)

---

## 1. Цель проекта

Создать исследовательскую систему, которая находит американские акции, формирующие качественную базу продолжения восходящего тренда до подтверждённого пробоя, а затем проверяет предсказательную способность такого отбора на исторических данных.

Система должна развиваться в следующем порядке:

1. Бесплатная и воспроизводимая Data Foundation.
2. Исследовательское вычислительное ядро: features, screener и backtesting.
3. Массовое исследование параметров и оптимизация стратегий.
4. Локальный backend в Docker.
5. React-приложение на Cloudflare, подключённое к локальному backend.
6. Автоматизированные тесты, сборка образов и deploy через GitHub Actions и private GHCR.

**Ключевая архитектурная идея:** research engine и production screener должны использовать одно и то же независимое от веб-фреймворков Python-ядро. React, FastAPI и Cloudflare не должны содержать реализацию торговых правил.

## 2. Жёсткие ограничения и принципы

### 2.1 Zero Budget First

Не использовать платные сервисы, поставщиков данных, облачные базы, hosted runners или платные API. Допускаются бесплатные тарифы, но только в рамках их действующих условий и лимитов.

Целевой набор:

- Open-source Python-библиотеки.
- Бесплатный доступ к рыночным данным с явной фиксацией ограничений.
- Локальное хранение на имеющемся сервере.
- Бесплатный Cloudflare Free для статического frontend и Tunnel/Access в пределах действующих ограничений.
- GitHub Actions self-hosted runner.
- Private GitHub Container Registry (GHCR), при условии проверки действующей политики бесплатного использования.

Вне расчёта стоимости: электричество, интернет, уже имеющийся сервер, диски и возможная покупка домена.

### 2.2 Корректность важнее красивых результатов

- Никакого look-ahead bias.
- Никакого скрытого survivorship bias.
- Никакой подмены пропущенных котировок интерполяцией.
- Никакого смешивания split-adjusted и dividend-adjusted цен в одном расчёте.
- Не считать текущую классификацию GICS исторической.
- Ошибка или отсутствие данных не должны превращаться в успешное прохождение фильтра.
- Любой backtest должен хранить provenance и версию входных данных.

### 2.3 Модульный монолит

Начать с одного Python-проекта и чётких модулей. Не внедрять микросервисы, Kubernetes или сложную распределённую инфраструктуру без измеримой необходимости.

### 2.4 Никакой преждевременной UI-разработки

На первых фазах запускать всё через CLI и локальные отчёты. React, FastAPI, PostgreSQL, Redis и Cloudflare не являются prerequisites для исследования стратегии.

---

## 3. Варианты вычислительного стека

### Вариант A — Python + Pandas + NumPy + Numba + PyArrow + DuckDB

**Рекомендация: выбрать для первого этапа.**

Состав:

- Python 3.12.
- Pandas для первичной загрузки, очистки и DataFrame-операций.
- NumPy для плотных массивов и вычислений по множеству тикеров.
- Numba для ускорения циклов, условной и последовательной логики.
- PyArrow / Parquet для хранения и обмена columnar-данными.
- DuckDB для аналитического SQL по Parquet и больших выборок.
- Optuna для оптимизации параметров.

Преимущества:

- Этот стек близок к уже использованному в `vadimvvlasov/apex-investment-hub-app`.
- Можно переиспользовать проверенный подход загрузки, snapshot, manifest, data quality и NumPy panels.
- Нет необходимости сразу переписывать существующие DataFrame pipelines.
- NumPy + Numba позволяют ускорить массовые расчёты и симуляцию.
- DuckDB читает Parquet напрямую и позволяет выполнять аналитические SQL-запросы без отдельного серверного хранилища.
- Один Python-код можно использовать для CLI, backtest, worker и FastAPI.

Недостатки:

- Нужно самостоятельно разработать screener и execution engine.
- Производительность зависит от того, как организованы массивы и циклы; её нужно измерить на реальном объёме.
- Pandas может стать узким местом на широких преобразованиях очень больших таблиц.

**Решение:** использовать как baseline. Не добавлять Polars заранее только ради потенциальной скорости. Сделать benchmark после получения репрезентативного датасета.

### Вариант B — Python + Polars + DuckDB + NumPy/Numba

**Статус: возможное последующее расширение.**

Polars подходит для больших табличных преобразований, lazy query plans, группировок и rolling calculations. Он может быть быстрее/экономнее Pandas для некоторых задач.

Преимущества:

- Хорошая производительность на больших DataFrame.
- Lazy execution и оптимизация запросов.
- Подходит для подготовки массивов и feature tables.

Недостатки:

- Появляется дополнительная библиотека и второй стиль DataFrame API.
- Миграция без benchmark может быть преждевременной.
- Последовательная логика сделок всё равно лучше остаётся в специализированном execution engine.

**Решение:** добавить, если benchmark на фактической вселенной покажет существенное улучшение относительно Pandas. Не переписывать всё ядро заранее.

### Вариант C — VectorBT-centric

**Статус: не выбирать как фундамент проекта.**

VectorBT полезен для быстрого исследования большого числа комбинаций параметров и векторизованных стратегий. Но правила текущего скринера включают необычную геометрию оснований, подтверждения swing points с задержкой, выбор лучшего окна, индивидуальные проверки RS и точные правила гэпов/исполнения.

Преимущества:

- Быстрые эксперименты с параметрами.
- Инструменты анализа и визуализации результатов.
- Удобен для типовых векторизованных торговых правил.

Недостатки:

- Не заменяет domain-specific алгоритм поиска баз.
- Исполнение и учёт корпоративных действий всё равно нужно независимо проверять.
- Возникает зависимость от конкретного framework.

**Решение:** не делать VectorBT обязательной зависимостью. При необходимости использовать как исследовательский инструмент для независимого сравнения отдельных результатов.

### Вариант D — Event-driven framework (например, Zipline Reloaded)

**Статус: не выбирать для первой версии.**

Преимущества:

- Подходит для последовательного replay событий и моделирования ордеров.
- Даёт готовую event-driven абстракцию.

Недостатки:

- Избыточная сложность для первой версии.
- Поиск базы и ranking всё равно потребуют собственного движка.
- Сторонний framework не гарантирует корректность специфических правил и point-in-time data.

**Решение:** создать небольшой собственный execution engine, а не подстраивать весь проект под готовую платформу.

### Сводное сравнение

| Критерий | A: Pandas/NumPy/Numba | B: Polars hybrid | C: VectorBT | D: Event-driven |
|---|---|---|---|---|
| Соответствие Apex codebase | Высокое | Среднее | Низкое | Низкое |
| Массовые вычисления | Высокое | Высокое | Высокое | Среднее |
| Сложная геометрия баз | Высокое | Высокое | Среднее | Среднее |
| Контроль PIT | Полный при своей реализации | Полный при своей реализации | Требует своей реализации | Зависит от адаптеров |
| Контроль исполнения | Полный | Полный | Требует проверки | Хорошая основа |
| Сложность старта | Низкая/средняя | Средняя | Средняя | Высокая |
| Решение | **Выбрать** | Добавить по benchmark | Не как ядро | Не на старте |

---

## 4. Рекомендуемый технологический стек

| Слой | Выбранная технология | Комментарий |
|---|---|---|
| Runtime | Python 3.12 | Совместимость с исследовательским кодом Apex |
| Dependency management | uv | Lockfile и воспроизводимые окружения |
| Табличные данные | Pandas | Стартовый вариант, знакомый по Apex |
| Вычисления | NumPy | Плотные массивы `ticker × date` |
| Ускорение | Numba | Только для измеренно горячих участков |
| Файловое хранение | Parquet | История, features, outputs |
| Columnar IO | PyArrow | Parquet и interchange |
| Аналитический SQL | DuckDB | SQL по Parquet без отдельного сервера |
| Optimization | Optuna | Локальные исследования параметров |
| Testing | pytest | Unit, golden fixtures, integration |
| Lint | Ruff | Стиль и статический lint |
| CLI | argparse или Typer | Исследовательские команды |
| API (позже) | FastAPI | REST API поверх application services |
| DB (позже) | PostgreSQL | Метаданные, пользователи, jobs, результаты |
| Queue (по необходимости) | Dramatiq + Redis | Добавить, когда появится web-triggered long jobs |
| Frontend | React + TypeScript + Vite | Независимый SPA |
| Hosting frontend | Cloudflare Workers Static Assets | Статическая доставка UI |
| Network | Cloudflare Tunnel + Access | Доступ к локальному API |
| Containers | Docker Compose | Локальное production окружение |
| CI/CD | GitHub Actions | Self-hosted runner на локальном сервере |
| Registry | Private GHCR | Хранение Docker/OCI images |

### Почему на старте не использовать Polars

В Apex уже применяются Pandas, NumPy, Numba и PyArrow. Для первой версии важнее корректность и воспроизводимость, чем добавление ещё одного DataFrame framework. После реализации baseline провести benchmark на репрезентативном объёме данных. Если Polars существенно ускоряет ingestion/features без усложнения архитектуры — добавить его в конкретные участки.

### Почему не нужен Redis в первой фазе

Для research CLI и локальных batch jobs Redis не нужен. Когда появится API и несколько независимых долгих заданий, можно добавить worker + очередь. До этого можно запускать отдельный worker-процесс и хранить состояние исследовательских запусков в локальной SQLite или файлах/manifest. PostgreSQL тоже относится к фазе приложения, а не к исследовательскому MVP.

---

## 5. Архитектура вычислительного ядра

Вычислительное ядро должно быть независимо от FastAPI, React, PostgreSQL и Cloudflare.

### 5.1 Логические слои

1. **Market Data Layer** — raw vendor data, security master, calendars, corporate actions, source metadata.
2. **Data Processing Layer** — очистка, нормализация, проверка качества, построение дневных/недельных баров.
3. **Feature Engine** — ATR, swing points, moving averages, RS, volume/volatility measures.
4. **Screener Engine** — prior impulse, поиск баз, обязательные фильтры, scoring, статусы.
5. **Execution Engine** — signal, next-session open, Stop, Target, gap handling, Time Exit, corporate actions.
6. **Research/Optimization Layer** — batch runs, experiment tracking, walk-forward и отчёты.
7. **Production Scanner Adapter** — ежедневный запуск того же screener engine на актуальном снимке данных.

### 5.2 Взаимодействия

```text
Market Data Providers
        |
        v
Provider Adapters -> Raw Store -> Quality/Normalization
                                      |
                                      v
                              Canonical Parquet
                                      |
                                      v
                                Feature Engine
                                      |
                         +------------+------------+
                         |                         |
                         v                         v
                  Screener Engine            Execution Engine
                         |                         |
                         +------------+------------+
                                      |
                                      v
                         Research / Backtest Results
                                      |
                         +------------+------------+
                         |                         |
                         v                         v
                    Optuna runs             Daily Scanner
                         |                         |
                         +------------+------------+
                                      |
                                      v
                             Application Services
                                      |
                                   FastAPI
                                      |
                             React Web Application
```

### 5.3 Ключевые правила границ

- Feature Engine не знает о параметрах конкретного эксперимента, если эти параметры не относятся к самой формуле feature.
- Screener Engine не выполняет торговое исполнение.
- Execution Engine не ищет базы и не рассчитывает screener ranking.
- Research orchestration управляет экспериментами, но не содержит математические формулы.
- API вызывает application services, а не реализует торговую логику.
- UI отображает серверные результаты и не пересчитывает сигналы.
- Один и тот же алгоритм скринера используется в backtest и production.

### 5.4 Структура репозитория — ориентир

Это логическая рекомендация, не обязательная финальная структура. Coding agent должен предложить фактическую структуру с учётом выбранного монорепозитория.

```text
stock-prebreakout-screener/
  docs/
    architecture/
    decisions/
    data/
    validation/
  research/
    src/
      market_data/
      instruments/
      features/
      screener/
      execution/
      backtest/
      optimization/
      reporting/
      cli/
    tests/
      unit/
      golden/
      integration/
  backend/                 # добавляется на Phase 4
  frontend/                # добавляется на Phase 5
  infra/
    docker/
    compose/
    cloudflare/
    github-actions/
  data/                    # вне git; persistent volume
    raw/
    builds/
    snapshots/
    canonical/
    features/
    experiments/
  .github/workflows/
```

Не коммитить рыночные данные, API secrets, raw dumps и крупные experiment artefacts в Git. В репозитории хранить только код, tests, manifests, отчёты небольшого объёма и документацию.

---

## 6. Data storage и воспроизводимость

### 6.1 Разделение хранения

**Parquet** — основное хранилище объёмной временной истории:

- raw extracts;
- canonical bars;
- corporate actions;
- historical universe snapshots;
- feature tables;
- trades и experiment outputs.

**DuckDB** — аналитический SQL по Parquet, joins, агрегации и подготовка отчётов.

**SQLite** — допустимая бесплатная локальная база для Optuna study и начального experiment index.

**PostgreSQL** — только на стадии web application: пользователи, настройки, jobs, screener runs, strategy profile versions, ссылки на результаты и audit metadata.

Не помещать всю историческую историю OHLCV в PostgreSQL без измеримой причины.

### 6.2 Snapshot lifecycle

Повторно использовать концептуальный подход Apex:

1. Загрузка в отдельную build directory.
2. Resumable fetching.
3. Fail-closed: каждый тикер имеет `ok` или `failed` и причину.
4. Data quality report.
5. Freeze в новый immutable snapshot.
6. Manifest со всеми файлами и SHA-256.
7. Проверка snapshot hash перед использованием.
8. Изменённые данные создают новый snapshot, существующий snapshot не перезаписывается.

### 6.3 Метаданные источника

Для каждой записи или набора данных сохранять:

- provider ID и provider version, если применимо;
- instrument ID и ticker на дату;
- source timestamp / bar end;
- ingestion timestamp;
- timeframe;
- adjustment mode;
- quality status: `valid`, `provisional`, `stale`, `missing`, `revised`, `invalid`;
- исходную ссылку/record provenance или файл;
- snapshot ID/hash;
- версию нормализации.

### 6.4 Adjustment modes

Нельзя смешивать в одном расчёте:

- split-adjusted price series;
- split + dividend-adjusted / total-return series;
- raw/unadjusted values.

Для технического анализа исходная спецификация требует split-adjusted OHLC без dividend adjustment. Дивиденды следует учитывать отдельно в денежном результате сделки. Сплиты и другие корпоративные действия должны корректно отражаться при исполнении.

Любой backtest run должен явно фиксировать adjustment mode.

---

## 7. Backtesting и execution engine

### 7.1 Собственный engine

Сделать два взаимодополняющих подхода:

- векторизованные вычисления признаков по массивам NumPy;
- последовательную симуляцию событий и сделок отдельным execution engine.

Не пытаться реализовать весь процесс в одной giant DataFrame expression.

### 7.2 Требования к исполнению из исходной спецификации

- Сигнал подтверждён на недельном закрытии.
- Вход — Open следующей торговой сессии.
- Цена сигнального close сохраняется отдельно.
- Если Open следующей сессии хуже Stop или на/за Stop, применять заранее утверждённые правила отказа/исполнения; этот edge case помечен как нерешённый в исходной спецификации.
- Stop = Resistance − Weekly ATR(14), зафиксированные на момент сигнала.
- Target = Entry + 2R.
- Stop не передвигается задним числом.
- Для проверки Stop/Target использовать daily OHLC после входа.
- Если Stop и Target касаются в одной дневной свече, консервативно считать Stop первым.
- При гэпе через Stop/Target использовать фактический Open, а не выгодную цену уровня.
- Максимальный горизонт — 12 недель.
- Time Exit хранить отдельно; точную цену выхода требуется утвердить.
- Комиссии, проскальзывание, дивиденды, сплиты, делистинги и прочие корпоративные действия должны иметь явные правила и версии.

### 7.3 Неизвестные правила нельзя изобретать молча

Исходная спецификация оставляет ряд технических вопросов открытыми. До реализации соответствующей логики coding agent должен:

1. Выделить решения, влияющие на статистический результат.
2. Предложить детерминированные варианты.
3. Показать влияние каждого варианта на тесты.
4. Сохранить выбор в Decision Record.
5. Не считать гипотезу уже согласованным правилом.

Список нерешённых пунктов см. в разделе 18 исходной спецификации.

---

## 8. Массовые исследования и оптимизация

### 8.1 Расчёт признаков один раз

Не пересчитывать все features при каждом запуске Optuna, если используемые параметры не меняют определение самих features.

Рекомендуемый поток:

1. Загружаем immutable snapshot.
2. Строим canonical daily и completed weekly bars.
3. Рассчитываем и сохраняем независимые features.
4. Для каждого trial меняем только параметры скринера/рейтинга.
5. Формируем candidate events.
6. Запускаем execution simulation.
7. Сохраняем metrics, trades, config и manifest.

### 8.2 Optuna

Использовать Optuna для локального параметрического поиска. На первом этапе — SQLite storage, локальные CPU workers и ограниченный экспериментальный budget.

Не запускать неограниченный поиск всех параметров одновременно. Использовать блоки:

1. Проверка baseline.
2. Проверка отдельных feature groups.
3. Чувствительность отдельных порогов.
4. Ограниченная совместная оптимизация.
5. Walk-forward validation.
6. Final untouched out-of-sample.

### 8.3 Защита от overfitting

Обязательно:

- заранее определять train/validation/OOS интервалы;
- применять walk-forward;
- не оптимизировать на финальном holdout;
- проверять стабильность соседних параметров;
- отдельно показывать результаты по годам и режимам рынка;
- показывать концентрацию результата по тикерам и периодам;
- сохранять все попытки, а не только лучший результат;
- фиксировать число проведённых trials и search space;
- разделять исследовательские метрики и реально исполнимый P&L.

Предпочитать устойчивую область параметров одиночному экстремальному optimum.

### 8.4 Метрики

Как минимум хранить и анализировать:

- количество сигналов;
- количество исполненных сделок;
- долю `+2R before Stop`;
- Stop rate;
- Time Exit rate;
- средний/медианный R;
- средний/медианный holding period;
- фактический P&L после costs;
- max drawdown;
- exposure;
- результаты по годам, месяцам и рыночным режимам;
- MFE/MAE;
- концентрацию прибыли по акциям;
- coverage и долю исключённых/недоступных тикеров.

Не использовать модельные субъективные оценки confidence или score вместо наблюдаемых метрик. Score скринера — формула стратегии, а не субъективная оценка качества исследования.

---

## 9. Backend и web application (поздняя фаза)

### 9.1 Общая схема

```text
Browser
  |
  v
Cloudflare Workers Static Assets
  |
  v
React + TypeScript + Vite
  |
  | HTTPS API calls
  v
Cloudflare Tunnel + Access
  |
  v
Local Server / Docker Compose
  |             |              |
  v             v              v
FastAPI       Worker        PostgreSQL
                 |
                 v
          Research Engine
                 |
                 v
        Parquet / DuckDB store
```

### 9.2 Frontend

- React + TypeScript + Vite.
- Cloudflare Workers Static Assets для статической доставки.
- TanStack Query можно использовать для server state.
- UI не содержит торговые формулы и не является источником истины для сигналов.
- Долгие jobs запускаются через API и возвращают `job_id`; UI отдельно опрашивает статус и загружает результат.

### 9.3 Backend

FastAPI предоставляет прикладной API и вызывает application services. Не импортировать функции из API-слоя внутрь domain/research ядра.

Предварительные группы API:

- `market-data`: качество, дата обновления, coverage;
- `screener`: запуск и получение ежедневного списка кандидатов;
- `backtests`: создание run, статусы, сделки, метрики, отчёты;
- `optimization`: создание study, прогресс, trials, best parameters;
- `experiments`: история, manifests, сравнение запусков.

Долгие вычисления не выполнять синхронно внутри HTTP request. Использовать отдельный worker-процесс.

### 9.4 PostgreSQL и Redis

PostgreSQL использовать для прикладной транзакционной информации:

- users/access metadata, если понадобится;
- strategy profile и версии параметров;
- jobs и статусы;
- screener runs;
- ссылки на Parquet/report artefacts;
- audit events.

Большие исторические таблицы и feature arrays хранить в Parquet.

Redis + Dramatiq подключить, только когда появятся несколько одновременных фоновых jobs или необходимость в устойчивой очереди. До этого не добавлять ради архитектурной красоты.

### 9.5 Безопасность

- PostgreSQL и Redis не публиковать наружу.
- FastAPI доступен через Cloudflare Tunnel, без открытого входящего порта.
- Настроить Cloudflare Access и серверную проверку соответствующей авторизации/JWT.
- Не считать сам факт наличия Tunnel достаточной авторизацией приложения.
- Секреты хранить в GitHub Secrets и на сервере, не в репозитории и не в Docker image.
- Не запускать недоверенные pull request workflows на self-hosted runner с production secrets.

---

## 10. Docker, CI/CD и Private GHCR

### 10.1 Контейнеры

На production-фазе:

| Контейнер | Назначение |
|---|---|
| `api` | FastAPI |
| `worker` | Screener/backtest/optimization tasks |
| `postgres` | Application DB |
| `redis` | Опциональная очередь |
| `cloudflared` | Cloudflare Tunnel |

Данные Parquet и snapshots хранить вне образов в persistent host directories / Docker volumes. Не помещать market data в GHCR.

### 10.2 CI/CD pipeline

1. Push / Pull Request.
2. Unit, golden, integration и smoke tests.
3. Lint и type/static checks.
4. Build Docker images.
5. Tag images по commit SHA и release version.
6. Push в private GHCR.
7. Self-hosted GitHub Actions runner на локальном сервере получает образы.
8. Deploy через Docker Compose.
9. Health checks.
10. При неуспехе — rollback к предыдущим зафиксированным image tags.

Использовать минимальные permissions GitHub Actions. Для публикации образов — `GITHUB_TOKEN` с необходимыми package permissions. Для pull на сервер — отдельный токен с минимальным read access к packages.

### 10.3 Бесплатные тарифы и лимиты

Проверить действующие условия GitHub, GHCR и Cloudflare перед включением production deploy. Бесплатные планы могут менять лимиты и правила. Не закладывать в архитектуру неподтверждённые квоты как постоянную гарантию.

Self-hosted runner использовать для экономии GitHub-hosted minutes. Не запускать self-hosted runner на недоверенном коде/форках без изоляции.

---

## 11. Этапы реализации

### Phase 0 — Architecture and decisions

- Согласовать architecture baseline.
- Создать decision log.
- Утвердить правила data provenance и adjustment modes.
- Утвердить минимальные тестовые fixtures.

**Выход:** одобренные architecture decisions; никаких UI/production контейнеров пока не требуется.

### Phase 1 — Free Data Foundation

- yfinance provider adapter.
- Nasdaq Trader current symbol directory adapter.
- Universe snapshots с датой получения и source provenance.
- Resumable fetching.
- Fail-closed fetch log.
- Corporate action ingestion.
- Quality validation.
- Immutable Parquet snapshots.
- SHA-256 manifests и verify command.
- Явная маркировка PIT coverage и survivorship bias.

**Выход:** воспроизводимый локальный dataset и quality report.

### Phase 2 — Screener and Backtest Engine

- Daily/weekly completed bars.
- ATR, swing points и другие features.
- Prior impulse.
- Base window search.
- Resistance clustering.
- Rising swing lows.
- Relative Strength.
- Mandatory filters.
- Ranking.
- Candidate state transitions.
- Breakout event.
- Execution simulator.
- Golden fixtures на временных рядах с известным ожидаемым результатом.

**Выход:** baseline backtest с воспроизводимыми результатами и доказательствами отсутствия look-ahead на fixtures.

### Phase 3 — Optimization and Validation

- Optuna studies.
- Trial manifests.
- Feature ablation.
- Parameter sensitivity.
- Walk-forward.
- OOS holdout protection.
- Отчёты по режимам и годам.
- Reproducibility checks.

**Выход:** отчёт по предсказательной способности и стабильности стратегии. Не обязательно «оптимальная стратегия».

### Phase 4 — Backend

- FastAPI.
- Application services.
- Worker process.
- PostgreSQL.
- Redis только при подтверждённой необходимости.
- API contracts и integration tests.

**Выход:** локальный backend, который управляет research jobs и отдаёт результаты.

### Phase 5 — Frontend and deployment

- React UI.
- Cloudflare Workers Static Assets.
- Cloudflare Tunnel + Access.
- Docker Compose.
- GitHub Actions.
- Self-hosted runner.
- Private GHCR.
- Automated deployment, health checks и rollback.

**Выход:** веб-приложение с локальным вычислительным backend.

---

## 12. Критерии приёмки

### Data Foundation

- Каждый загруженный тикер имеет `ok` или `failed` с объяснением.
- Пропуски не заполняются синтетическими значениями.
- Любой snapshot имеет manifest, SHA-256 и проверку целостности.
- Режим корректировки цен зафиксирован и не смешивается.
- Набор инструментов имеет источник и timestamp.
- Все ограничения PIT/universe отражены в report.
- Ошибка provider не приводит к mock fallback.

### Screener/Backtest

- Features используют только информацию, доступную на decision timestamp.
- Swing point доступен только после двух последующих weekly bars.
- Незавершённые weekly bars не создают подтверждённый сигнал.
- Вход происходит на следующем session Open, а не на сигнальном Close.
- Stop/Target same-day collision следует консервативному правилу исходной спецификации.
- Гэпы обрабатываются по фактическому Open.
- Каждая сделка имеет ссылку на входные данные, параметры и rule version.
- Один и тот же snapshot/config даёт воспроизводимый output hash или объяснимое недетерминированное поле.

### Optimization

- Все trials сохраняются.
- Search space и budget записаны.
- OOS не участвует в подборе параметров.
- Есть walk-forward результаты.
- Отчёты показывают распределение по годам и тикерам.
- Data coverage и survivorship limitations видны рядом с performance metrics.

### Application/Deployment

- Domain engine запускается без API и UI.
- API не выполняет долгую задачу синхронно.
- React не рассчитывает торговые сигналы.
- Секреты не входят в Git или Docker images.
- База данных и внутренние порты не доступны из публичного интернета.
- Deployment выполняется по immutable image tag.
- Есть health check и rollback-процедура.

---

## 13. Инструкции coding agent

1. Сначала изучить исходную стратегическую спецификацию и этот handoff.
2. Не писать frontend/backend до завершения исследовательского ядра.
3. Не менять согласованные параметры стратегии без decision record и явного согласования.
4. Открытые математические вопросы из исходной спецификации оформить как список решений, не угадывать ответы.
5. Переиспользовать идеи Apex: resumable fetch, fail-closed logs, quality reports, immutable snapshots, manifests и hashes.
6. Не копировать из Apex его survivorship-biased universe как окончательное решение для этого проекта.
7. Все provider integrations инкапсулировать за adapters; yfinance не должен просачиваться в domain logic.
8. Ввести явные data adjustment modes и source provenance.
9. Synthetic data использовать только в тестах и всегда маркировать `synthetic`; не смешивать с результатами реального рынка.
10. Не добавлять платные зависимости и сервисы.
11. Предлагать Polars только после benchmark.
12. Для каждого phase подготовить tests, documentation и acceptance evidence.
13. Если бесплатный источник не удовлетворяет обязательному критерию, явно сообщить об ограничении; не маскировать его ослаблением теста.

## 14. Внешние ссылки и референсы

### Проект Apex

- Repository: https://github.com/vadimvvlasov/apex-investment-hub-app
- Data architecture: https://github.com/vadimvvlasov/apex-investment-hub-app/blob/main/docs/02-ARCHITECTURE-AND-DATA.md
- Fetch implementation: https://github.com/vadimvvlasov/apex-investment-hub-app/blob/main/research/src/apexres/fetch.py
- Universe implementation: https://github.com/vadimvvlasov/apex-investment-hub-app/blob/main/research/src/apexres/universe.py
- Quality checks: https://github.com/vadimvvlasov/apex-investment-hub-app/blob/main/research/src/apexres/quality.py
- Snapshot implementation: https://github.com/vadimvvlasov/apex-investment-hub-app/blob/main/research/src/apexres/snapshot.py
- Research README: https://github.com/vadimvvlasov/apex-investment-hub-app/blob/main/research/README.md

### Технологии и сервисы

- yfinance: https://github.com/ranaroussi/yfinance
- Nasdaq Trader Symbol Directory: https://www.nasdaqtrader.com/Trader.aspx?id=SymbolDirDefs
- Pandas: https://pandas.pydata.org/
- NumPy: https://numpy.org/
- Numba: https://numba.pydata.org/
- PyArrow: https://arrow.apache.org/docs/python/
- DuckDB: https://duckdb.org/docs/
- Optuna: https://optuna.org/
- FastAPI: https://fastapi.tiangolo.com/
- React: https://react.dev/
- Vite: https://vite.dev/
- Cloudflare Workers Static Assets: https://developers.cloudflare.com/workers/static-assets/
- Cloudflare Tunnel: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/
- GitHub Actions self-hosted runners: https://docs.github.com/en/actions/hosting-your-own-runners
- GitHub Container Registry: https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry

---

## 15. Что этот документ не утверждает

- Он не утверждает, что бесплатные источники обеспечивают полную историческую вселенную NYSE/NASDAQ.
- Он не утверждает, что yfinance имеет SLA или стабильный официальный API.
- Он не утверждает, что текущий список Nasdaq Trader восстанавливает историческое membership.
- Он не утверждает, что текущие sector/industry tags равны historical GICS.
- Он не утверждает, что бесплатные тарифы Cloudflare/GitHub никогда не изменятся.
- Он не утверждает, что результаты на survivorship-biased dataset доказывают историческую эффективность стратегии.

Это handoff целевой архитектуры и порядка разработки в условиях нулевого бюджета. Достоверность тестов зависит от отдельно проверенного качества и правомерности использования данных.
