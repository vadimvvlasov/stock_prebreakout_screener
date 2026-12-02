# Stock Pre-Breakout Screener — Data Strategy & Point-in-Time Requirements

**Версия:** 1.0  
**Дата:** 2026-12-02  
**Назначение:** отдельное задание для data engineer / coding agent  
**Принцип:** бесплатные источники, честная маркировка ограничений, отсутствие look-ahead и скрытого survivorship bias.

---

## 1. Краткое решение

Для первого этапа использовать:

1. **yfinance / Yahoo Finance** — бесплатная загрузка исторических Daily OHLCV и доступной информации о дивидендах и сплитах.
2. **Nasdaq Trader Symbol Directory** — бесплатный текущий каталог инструментов Nasdaq и других бирж, включая NYSE.
3. **Собственные ежедневные snapshots** — сохранять текущий каталог, provider data и provenance начиная с запуска проекта.
4. **Parquet + manifest + SHA-256** — immutable data snapshots.

Это достаточно для разработки и первичной проверки алгоритма на доступных данных, но **не гарантирует полноценный survivorship-free исторический backtest**.

### Явное ограничение

Требование исходной стратегии — использовать на каждой исторической дате все подходящие NYSE/NASDAQ акции, включая впоследствии делистингованные. Бесплатная комбинация yfinance + текущий Nasdaq Trader Symbol Directory автоматически это требование не выполняет.

До получения и проверки полноценной исторической вселенной результаты должны быть маркированы как ограниченные / survivorship-biased.

---

## 2. Что использует Apex Investment Hub App

Проверенный репозиторий: https://github.com/vadimvvlasov/apex-investment-hub-app

### 2.1 Реализация загрузки

`research/src/apexres/fetch.py`:

- импортирует `yfinance`;
- запрашивает `Ticker(symbol).history(period="max", interval="1d", auto_adjust=False, actions=True, raise_errors=True)`;
- ожидает `Open`, `High`, `Low`, `Close`, `Adj Close`, `Volume`, `Dividends`, `Stock Splits`;
- записывает котировки по отдельным инструментам в Parquet;
- поддерживает retry, паузу между запросами и возобновление незаконченной загрузки;
- записывает `fetch_log.jsonl`;
- останавливает пакет при серии rate-limit ошибок;
- не подменяет отсутствующие котировки mock-данными.

### 2.2 Universe

`research/src/apexres/universe.py`:

- загружает текущие constituent tables S&P 500 и S&P MidCap 400 из Wikipedia;
- запрашивает revision ID и timestamp страницы Wikipedia;
- объединяет тикеры;
- в коде явно указывает, что universe survivorship-biased по конструкции.

Для нового screener это не может быть единственным universe source, поскольку спецификация требует NYSE/NASDAQ individual stocks, а не только текущие S&P 500/400 constituents.

### 2.3 Quality checks

`research/src/apexres/quality.py`:

- проверяет дубликаты и out-of-order bars;
- проверяет off-calendar observations;
- выявляет missing, stale и invalid bars;
- проверяет подозрительные ценовые скачки и объяснение сплитами;
- сохраняет статусы для каждого бара;
- не должна заменять пропущенные значения интерполяцией.

### 2.4 Immutable snapshots

`research/src/apexres/snapshot.py`:

- freeze build в отдельный snapshot;
- записывает manifest и quality report;
- рассчитывает SHA-256 по файлам;
- фиксирует provider, provider version, adjustment modes и coverage;
- запрещает перезаписывать существующий snapshot;
- предоставляет verify по сохранённым hashes.

### 2.5 Data panel

`research/src/apexres/data.py`:

- загружает snapshot;
- строит массивы `ticker × date`;
- неизвестные/невалидные значения представляет как NaN;
- не смешивает adjustment modes;
- строит weekly/monthly bars из daily;
- оставляет только завершённые бары;
- не использует unfinished bars для confirmed signals.

### 2.6 Что переиспользовать

Переиспользовать архитектурные идеи и отдельные универсальные реализации после ревью:

- resumable fetch;
- fail-closed processing;
- per-ticker fetch logs;
- snapshot freeze;
- manifests и hashes;
- data quality report;
- adjustment mode separation;
- NaN = unknown;
- completed-bar-only resampling.

Не копировать без изменений:

- current S&P 500 + S&P 400 universe;
- утверждение, что такой universe удовлетворяет PIT;
- любые предположения о полном покрытии delisted stocks.

---

## 3. Источники данных

### 3.1 yfinance / Yahoo Finance

Ссылка: https://github.com/ranaroussi/yfinance

Роль: стартовый бесплатный provider для дневных котировок и доступной информации о corporate actions.

Ожидаемые данные:

- Daily OHLCV;
- split/dividend action fields;
- доступная история по тикерам;
- ETF и benchmark history, если provider возвращает требуемые ряды.

Ограничения:

- yfinance — сторонняя Python-библиотека, а не официальный Yahoo Finance API;
- нет SLA;
- могут применяться rate limits и временные блокировки;
- coverage и доступная глубина истории зависят от инструмента;
- delisted ticker coverage не гарантируется;
- исправления исторических данных могут менять результаты повторных загрузок;
- текущие metadata не гарантируют историческую GICS classification;
- условия использования данных Yahoo необходимо проверить отдельно перед коммерческим или публичным использованием.

Требования к адаптеру:

- весь provider-specific код находится в одном адаптере;
- raw response сохраняется до нормализации;
- `auto_adjust` не должен неявно менять ценовой ряд;
- явно запрашивать/сохранять adjustment inputs;
- любой rate-limit — явная ошибка/пауза/resume, не fallback;
- каждый ticker заканчивает fetch со статусом `ok` или `failed`;
- указывать provider и время получения;
- повторная загрузка может создать новый snapshot, но не перезаписывать старый;
- сохранять differences между повторными fetch, если требуется анализ revisions.

### 3.2 Nasdaq Trader Symbol Directory

Ссылка: https://www.nasdaqtrader.com/Trader.aspx?id=SymbolDirDefs

Роль: текущий каталог инструментов, а не price data provider.

Файлы, которые следует исследовать:

- `nasdaqlisted.txt`;
- `otherlisted.txt`.

Использовать их для:

- построения текущего списка символов Nasdaq;
- получения списка других листингов, в том числе NYSE;
- первоначальной классификации listing venue;
- фильтрации очевидных не-common-stock инструментов согласно утверждённой политике universe.

Ограничения:

- актуальный файл не восстанавливает membership на прошлые даты;
- изменения символа и статуса требуют сопоставления;
- поля directory не являются полной историей GICS;
- состав и формат файлов следует проверять при каждом импорте.

Требования:

- сохранять оригинальный файл без изменений;
- сохранять downloaded_at, URL, HTTP metadata и hash;
- сохранять распарсенную версию отдельно;
- сохранять diff с предыдущим snapshot;
- неизвестные типы инструмента помечать для review, не включать автоматически.

### 3.3 Alpha Vantage

Ссылка: https://www.alphavantage.co/

Не использовать как основной массовый provider для тысяч тикеров на бесплатном тарифе из-за низкой квоты запросов. Можно оставить как потенциальный вторичный spot-check provider, только если его актуальные бесплатные условия подходят. Не включать в обязательную зависимость.

### 3.4 Источники, которые пока не входят в zero-budget baseline

Коммерческие источники с более подходящими историческими universe/corporate actions могут быть полезны при изменении бюджета, но не должны появляться в реализации без отдельного решения пользователя.

Никакой платный provider не подключать «временно» или как обязательный production dependency.

---

## 4. Universe: текущая и историческая вселенная — разные объекты

### 4.1 Текущий universe

Можно формировать из Nasdaq Trader и фильтровать по утверждённым критериям:

- NYSE/NASDAQ;
- individual common stocks;
- исключение ETF;
- цена > $5;
- 20-day average dollar volume >= $10m.

Фильтры цены и ликвидности должны рассчитываться на соответствующую дату, а не только сегодня.

### 4.2 Historical universe

В идеале на каждую дату `t` иметь множество всех инструментов, которые были eligible и торговались в эту дату, включая впоследствии делистингованные бумаги.

Для каждого инструмента нужен устойчивый внутренний ID, поскольку ticker может измениться или использоваться повторно.

Нужно различать:

- instrument identity;
- ticker symbol и его valid time interval;
- exchange/listing venue interval;
- listing/delisting dates;
- security type;
- corporate actions;
- membership in selected universe;
- timestamp, когда запись стала доступна системе.

### 4.3 Что реально возможно бесплатно

Начать собирать собственную историческую membership базу с текущего дня:

- ежедневно загружать Nasdaq Trader files;
- сохранять immutable snapshots;
- строить membership history по ежедневным diffs;
- фиксировать ticker changes и статус, если они обнаруживаются;
- сверять это с yfinance coverage.

Для более ранних лет отдельно исследовать бесплатные архивы и общедоступные исторические наборы. Любой восстановленный ряд должен иметь provenance, оценку полноты и источник. Нельзя считать его полным только потому, что удалось найти часть delisted tickers.

### 4.4 PIT coverage labels

Каждый backtest run обязан иметь явную метку, например:

- `PIT_COMPLETE` — только если исторический universe и необходимые metadata действительно полны и подтверждены;
- `PIT_PARTIAL` — если часть исторических membership/identifiers восстановлена;
- `SURVIVORSHIP_BIASED` — если использован current universe;
- `DATA_COVERAGE_INCOMPLETE` — если не все нужные цены доступны;
- `GICS_HISTORICAL_UNAVAILABLE` — если используется текущая классификация вместо исторической или industry history отсутствует.

Конкретные допустимые комбинации и схема статусов должны быть утверждены в data model.

---

## 5. GICS и benchmark mapping

Исходная спецификация использует:

- SPY;
- Sector ETF по GICS;
- Industry ETF по GICS, если существует подходящий инструмент;
- фиксированную mapping table;
- отсутствие industry ETF не должно исключать акцию и не должно само по себе снижать рейтинг.

Критические ограничения бесплатного baseline:

1. Наличие текущего sector/industry label не означает наличие исторического GICS.
2. Нельзя сегодня узнать сектор компании и ретроспективно считать его сектором на всех прошлых датах.
3. ETF mapping также может меняться; mapping должна иметь version/effective dates.
4. Нельзя автоматически подбирать ETF по недавней корреляции — это противоречит исходной спецификации.

Рекомендуемый подход:

- завести отдельные таблицы `company_classification` и `gics_etf_mapping`;
- хранить `valid_from`, `valid_to`, `known_from`/`ingested_at`, source и version;
- current classification маркировать как current-only;
- если historical classification отсутствует, не притворяться, что industry comparison проведено;
- применять правила missing industry ETF из исходной спецификации;
- добавить `classification_quality` в run metadata.

### Возможный interim режим

Для первой исследовательской версии можно:

- обязательно использовать SPY;
- использовать sector ETF только для компаний, где достоверно известен sector mapping;
- industry ETF считать optional;
- явно указывать отсутствие исторической классификации;
- отдельно запускать результаты с benchmark subset, чтобы понять, насколько это влияет на coverage.

Но такой режим не должен называться полным PIT GICS validation.

---

## 6. Corporate actions и корректировка цен

Исходная спецификация требует split-adjusted OHLC для технического анализа, без dividend adjustment; дивиденды учитывать отдельно в денежном результате сделки.

Требования:

- raw prices сохраняются;
- split-adjusted prices сохраняются/восстанавливаются детерминированно;
- dividend events сохраняются как отдельные cash flows;
- volume adjustment должен соответствовать split treatment;
- split, reverse split, cash merger, stock merger, ticker change, delisting и missing bars рассматриваются явно;
- при отсутствии достоверных данных событие не угадывается;
- data quality report показывает неразрешённые corporate actions.

Важно проверить, как именно provider корректирует старые цены и объём при повторной загрузке. Снимки данных должны сохранять версию исходных значений и adjustment mode.

---

## 7. Data quality rules

Минимальные правила:

- duplicate timestamps;
- out-of-order bars;
- off-calendar bars;
- missing sessions;
- stale prices;
- invalid OHLC geometry;
- zero/negative volume where inappropriate;
- suspect jumps;
- jumps explained by split event;
- unexpected revisions between fetches;
- partial daily bar;
- incomplete weekly bar;
- missing benchmark bars;
- incomplete history for indicators.

Не подставлять предыдущую цену, не интерполировать OHLCV и не считать неизвестный бар нулевым движением.

Для расчёта weekly bars использовать правильный торговый календарь и только завершённые недели. Пропущенная сессия не должна превращаться автоматически в полноценную weekly candle.

Quality status должен влиять на расчёты: неизвестный или невалидный input не может давать pass по обязательному фильтру.

---

## 8. Data snapshots и provenance

Рекомендованная логическая организация:

```text
data/                              # вне Git
  raw/
    yfinance/
    nasdaq_trader/
  builds/
    <build_id>/
  snapshots/
    <snapshot_id>/
      bars/
      benchmarks/
      universe/
      corporate_actions/
      classification/
      manifest.json
      quality_report.json
  canonical/
    daily_bars/
    weekly_bars/
    instruments/
  features/
    daily/
    weekly/
  experiments/
    <experiment_id>/
      config.json
      manifest.json
      trades.parquet
      metrics.json
      report.md
```

Файлы можно разделять по году/месяцу/provider/asset class, но не создавать чрезмерно много маленьких файлов по одному на каждую дату.

### Manifest минимум

- `snapshot_id`;
- `snapshot_hash`;
- `created_at_utc`;
- `source_provider`;
- `provider_version` (если есть);
- `source_file_urls`;
- `source_retrieved_at`;
- `universe_snapshot_id`;
- `coverage`;
- `failed_symbols`;
- `adjustment_modes`;
- `calendar_source`;
- `quality_report_path`;
- per-file checksums;
- `normalization_version`.

### Reproducibility

Любой run фиксирует:

- strategy/rule version;
- Git commit SHA;
- data snapshot ID/hash;
- universe snapshot ID;
- classification mapping version;
- parameter set;
- execution assumptions;
- cost/slippage assumptions;
- software/dependency lock version;
- output hashes.

---

## 9. Проверка provider перед использованием

Coding agent должен выполнить бесплатный data feasibility spike и сформировать report до широкомасштабной загрузки.

Проверить небольшой разнообразный sample:

- действующая крупная NYSE компания;
- действующая NASDAQ компания;
- small/mid cap;
- ETF SPY;
- секторный ETF;
- отраслевой ETF, если выбран;
- известная delisted/bankrupt company;
- тикер с изменением символа;
- акция с split/reverse split;
- акция с дивидендами;
- инструмент с короткой историей.

Для каждого sample проверить:

1. Самая ранняя и последняя даты.
2. Полнота daily OHLCV.
3. Корректность corporate actions.
4. Split-adjustment.
5. Отсутствие ошибочных дубликатов/пропусков.
6. Поведение при повторной загрузке.
7. Доступность делистингованного тикера.
8. Результат при provider failure/rate limit.
9. Использование и ограничения по условиям сервиса.

**Выход:** `data-provider-feasibility-report.md` с sample coverage, конкретными ограничениями и решением, для каких типов исследований данные допустимы.

---

## 10. Запрещённые упрощения

Coding agent не должен:

- использовать сегодняшний список акций для всего исторического периода без метки survivorship bias;
- утверждать, что universe из текущих S&P 500/400 решает исторический universe problem;
- объявлять PIT-complete набор при непроверенных delisted names;
- использовать нынешний GICS industry/sector на все исторические годы;
- молча заполнять пропущенные данные;
- считать неудавшуюся загрузку нулевыми котировками;
- переключаться на mock data при сбое yfinance;
- смешивать split-adjusted и dividend-adjusted bars;
- использовать будущие corporate action сведения для принятия исторического решения, если это нарушает доступность информации на дату;
- удалять failed symbols из отчёта coverage;
- перезаписывать immutable snapshots;
- считать бесплатность библиотеки равной бесплатности/неограниченности доступа к исходным данным.

---

## 11. Data acceptance criteria

Первый Data Foundation release принимается, если:

- provider adapter изолирован от domain logic;
- yfinance ingestion воспроизводим на тестовом sample;
- current Nasdaq Trader files загружаются, сохраняются и версионируются;
- каждый ticker имеет fetch outcome;
- resume работает без повторной порчи уже загруженных данных;
- rate-limit останавливает/замедляет процесс контролируемо;
- raw и normalized data разделены;
- snapshot immutable и проверяется hash;
- quality report показывает coverage, failed tickers и quality statuses;
- weekly bars только completed;
- missing/stale/invalid inputs не производят сигнал;
- run manifest хранит source и adjustment provenance;
- отчёт честно маркирует survivorship/PIT/GICS ограничения.

---

## 12. Ссылки

- Apex repository: https://github.com/vadimvvlasov/apex-investment-hub-app
- Apex fetch: https://github.com/vadimvvlasov/apex-investment-hub-app/blob/main/research/src/apexres/fetch.py
- Apex universe: https://github.com/vadimvvlasov/apex-investment-hub-app/blob/main/research/src/apexres/universe.py
- Apex quality: https://github.com/vadimvvlasov/apex-investment-hub-app/blob/main/research/src/apexres/quality.py
- Apex snapshot: https://github.com/vadimvvlasov/apex-investment-hub-app/blob/main/research/src/apexres/snapshot.py
- Apex panel loader: https://github.com/vadimvvlasov/apex-investment-hub-app/blob/main/research/src/apexres/data.py
- yfinance: https://github.com/ranaroussi/yfinance
- Nasdaq Trader symbol directory: https://www.nasdaqtrader.com/Trader.aspx?id=SymbolDirDefs
- Alpha Vantage: https://www.alphavantage.co/
- DuckDB: https://duckdb.org/docs/
- PyArrow: https://arrow.apache.org/docs/python/

---

## 13. Главный вывод

Бесплатный стек позволяет начать работу с котировками, индикаторами, поиском формаций и исследовательскими бэктестами. Но yfinance + Nasdaq Trader — это стартовая инфраструктура, а не автоматически полноценный исторический point-in-time dataset.

Разработка должна явно разделять:

- корректность математического алгоритма;
- покрытие котировок;
- полноту исторического universe;
- достоверность исторической GICS-классификации;
- корректность corporate actions;
- правомерность использования и отображения исходных данных.

Только при явном учёте этих измерений результаты можно интерпретировать без ложной уверенности.
