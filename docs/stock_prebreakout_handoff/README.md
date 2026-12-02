# Stock Pre-Breakout Screener — Handoff Package

Пакет предназначен для передачи coding agent. Он фиксирует концепцию скринера, выбранную zero-budget архитектуру, подход к данным, ограничения бесплатных источников и порядок реализации.

## Состав пакета

1. **`01_ARCHITECTURE_HANDOFF.md`** — архитектура приложения, варианты технологического стека, рекомендуемые решения, вычислительное ядро, backtesting, optimization, backend, frontend, Docker и CI/CD.
2. **`02_DATA_STRATEGY_AND_PIT.md`** — источники данных, что уже реализовано в `apex-investment-hub-app`, ограничения yfinance/Nasdaq Trader, point-in-time требования и критерии качества данных.
3. **`03_ORIGINAL_SCREENER_SPEC.md`** — исходная концептуальная спецификация Stock Pre-Breakout Screener v0.1 без изменений.

## Рекомендуемый порядок чтения

1. Прочитать исходную спецификацию (`03_ORIGINAL_SCREENER_SPEC.md`).
2. Прочитать архитектурный handoff (`01_ARCHITECTURE_HANDOFF.md`).
3. Прочитать стратегию данных и PIT-ограничения (`02_DATA_STRATEGY_AND_PIT.md`).
4. Начинать реализацию с Phase 1 — Data Foundation, не переходя сразу к React/UI.

## Основное архитектурное решение

**Zero Budget First:** Python 3.12 + Pandas + NumPy + Numba + PyArrow/Parquet + DuckDB + Optuna; yfinance как стартовый источник котировок; Nasdaq Trader как источник текущего каталога инструментов; FastAPI для будущего API; React + TypeScript + Vite на Cloudflare Workers Static Assets; Docker Compose, GitHub Actions self-hosted runner и private GHCR.

Это архитектура с бесплатным программным стеком и бесплатными тарифами сервисов в рамках их действующих лимитов. Она не означает, что весь объём исторических point-in-time данных можно гарантированно получить бесплатно. Сурвиворшип-биас и историческая классификация GICS остаются отдельными задачами качества данных.

## Важное для coding agent

- Не менять правила стратегии из исходной спецификации без отдельного решения пользователя.
- Не подменять отсутствующие данные mock/synthetic данными в реальных исследованиях.
- Не выдавать backtest на сегодняшнем universe за survivorship-free тест.
- Не использовать текущую GICS-классификацию как историческую.
- Не добавлять платные API, подписки или облачные базы данных.
- Сначала реализовать исследовательское ядро и Data Foundation; React и deployment — поздние фазы.
- Все решения, которые могут повлиять на статистическую достоверность результата, должны иметь явную документацию и тесты.
