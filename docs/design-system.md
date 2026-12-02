# Design System & UX Specification

**Version:** 1.0  
**Status:** Approved design direction; concrete visual token values are finalized in task 71 with the frontend skeleton.  
**Scope:** Stock Pre-breakout Screener, Candidate Details, Backtesting, Optimization and Data Health UI.  
**Audience:** Frontend coding agent, UX/UI implementation agent and QA.  
**Language:** English for code-facing labels and this specification unless product copy is explicitly localized later.

This document expands the original minimal design-system notes into the product's UI, interaction, accessibility and acceptance specification. It does not replace API contracts or the screener methodology specification.

## 0. Normative language and implementation constraints

The terms **MUST**, **MUST NOT**, **SHOULD**, **SHOULD NOT** and **MAY** are requirements, not stylistic suggestions.

- The UI MUST display canonical values and statuses returned by the API. It MUST NOT recompute financial, screening, ranking, signal, backtest or optimization logic in the browser (tasks 72 and 73).
- The UI MAY format, sort presentation-only labels, group fields for display and calculate purely visual layout dimensions. Any sorting/filtering that changes the result set MUST use the server/API as the source of truth for large datasets.
- The frontend MUST NOT invent missing values, fill missing market data, silently substitute mock data or imply that unavailable checks passed.
- The frontend MUST NOT present a screener status or quality score as a recommendation to buy or as a probability of success.
- The frontend MUST use the existing approved stack: React, TypeScript, Vite and Vitest.
- Charts MUST use `lightweight-charts` (TradingView, Apache 2.0), which is approved for rendering the application's own API data. TradingView embeds/widgets MUST NOT be used.
- Any additional library, including table, component, chart-accessibility, state-management or icon packages, MUST be reviewed and approved first under `AGENTS.md`. Do not add a dependency merely to avoid implementing a small interaction.
- Data and methodology requirements take precedence over visual convenience. If a desired visual treatment could hide uncertainty, provenance or a methodology limitation, show the limitation.

## 1. Product UX goals

The interface is an analytical workstation for discovering, inspecting and validating pre-breakout candidates. It is not intended to imitate a general-purpose trading terminal.

The primary user workflow has three stages:

1. **Discover** — find relevant candidates across a large universe and narrow the list with transparent filters.
2. **Analyze** — inspect the base, resistance, swing structure, relative strength, volume and volatility evidence for an individual stock.
3. **Verify** — understand the data provenance, point-in-time limitations and historical test results behind a candidate or strategy version.

### 1.1 Core UX principles

- **Evidence before decoration.** Data, labels and explanations must be more prominent than ornamental graphics.
- **Progressive disclosure.** Show the most useful information first; expose detailed metrics and methodology evidence when requested.
- **High information density without clutter.** Optimize desktop workflows for comparing many stocks, while keeping labels, alignment and spacing readable.
- **Explainable results.** A user must be able to understand why a stock passed mandatory filters and how optional features affected its quality rating.
- **Trustworthy uncertainty.** Missing, stale, synthetic, partial and non-point-in-time data must remain visible and distinguishable.
- **Stable interaction.** Refreshing data must not unexpectedly reset the user's selected ticker, filters, sort order, column configuration or scroll position.
- **Consistent language.** The same status, field and action must use the same label throughout the application.
- **Accessible by default.** Accessibility must be built into components and workflows, not added as a final visual audit.

### 1.2 Non-goals

Unless introduced by a separate approved product requirement, the UI MUST NOT:

- place, route or manage live brokerage orders;
- imply that `Pre-breakout`, `Breakout watch` or `Confirmed breakout` is a buy instruction;
- calculate its own alternative score or probability;
- create a visual backtest that differs from the engine's actual bars, fills or exits;
- silently mix adjustment modes, data snapshots or universes;
- use embedded third-party chart widgets as a substitute for application data.

## 2. Information architecture

The navigation MUST reflect the application's main jobs, not internal backend modules.

### 2.1 Primary navigation

1. **Screener** — default entry point; current candidate universe, filters, views and candidate list.
2. **Backtests** — historical runs, run details, performance summaries and individual simulated trades.
3. **Optimization** — parameter experiments, comparisons and walk-forward results.
4. **Data Health** — provider state, data freshness, coverage, quality issues, snapshots and point-in-time limitations.
5. **Settings** — theme and user display preferences, when supported by the application.

`Candidate Details` is a contextual detail route or workspace opened from the Screener. It does not need to be a primary navigation item.

### 2.2 Page responsibilities

| Page | Primary purpose | Main content |
|---|---|---|
| Screener | Discover candidates | Search, filters, saved views, sortable candidate table, data/as-of context |
| Candidate Details | Inspect one candidate | Overview, price chart, base structure, relative strength, volume/volatility, signal evidence, provenance |
| Backtests | Review historical strategy runs | Run list, configuration summary, performance metrics, equity/return views, trade list |
| Backtest Details | Audit a particular run | Exact run/data/config identity, metrics, trade outcomes, time exits, data-quality warnings |
| Optimization | Compare experiments | Search-space summary, run status, parameter comparisons, validation split and stability results |
| Data Health | Assess data reliability | Provider status, universe coverage, missing/stale/revised bars, corporate-action and benchmark checks, snapshots |
| Settings | Personalize presentation | Theme, table density, default columns and other supported UI preferences |

A page MUST NOT display controls for capabilities that the backend does not support. A planned feature may be shown as unavailable only when that state is explicit and useful; do not create decorative or inert controls.

## 3. Core user flows

### 3.1 Daily candidate review

1. Open Screener and see the latest completed market session and data status.
2. Inspect the active universe, scan/snapshot identity and any coverage or PIT warning.
3. Search by ticker/company or apply filters.
4. Choose a table preset and sort by a relevant metric.
5. Open a candidate without losing the current table context.
6. Inspect chart and evidence; distinguish mandatory filters from ranking bonuses.
7. Return to the Screener with the prior filters, sort, visible columns and scroll position preserved.

### 3.2 Candidate analysis

1. Show symbol, company, exchange, current candidate state and quality rating.
2. Show the data timestamp, adjustment mode, snapshot and PIT/data-quality labels.
3. Allow inspection of Daily and Weekly chart views.
4. Display base boundaries, resistance, swing points and trade levels only when supplied by the API.
5. Show which required conditions passed, failed or could not be evaluated.
6. Show rating components and the reason for any missing or redistributed component, as supplied by the API.

### 3.3 Backtest review

1. Select an existing run or start a run only if the API exposes that operation.
2. Before execution, show the strategy/rule version, universe, period, data snapshot, adjustment mode and validation status.
3. While running, show a truthful job state. Show numeric progress only if the backend supplies meaningful progress information.
4. On completion, show summary metrics and separate `Target`, `Stop` and `Time Exit` outcomes.
5. Allow a user to open a trade and inspect the same Daily bars, entry, stop, target and exit data used by the engine.
6. Clearly identify limitations such as survivorship bias, missing history or incomplete coverage.

### 3.4 Optimization review

1. Show the experiment definition and parameter search space before it is launched.
2. Show in-sample, validation, walk-forward and out-of-sample periods as distinct ranges when available.
3. Keep the final holdout status explicit; do not visually encourage repeated tuning against an out-of-sample period.
4. Compare experiments using the same metrics and definitions.
5. Show parameter stability and sample size alongside headline performance.
6. Do not label the numerically best run as the best strategy without showing validation and stability evidence.

### 3.5 Data-health investigation

1. Identify the selected provider and the most recent successful ingestion.
2. Show current-universe coverage and the scope/date range of the snapshot.
3. Show failed symbols, stale/missing/revised bars and benchmark availability.
4. Show the PIT classification and known limitations of the universe and sector/industry mapping.
5. Link a candidate or backtest result to its source snapshot and quality report.

## 4. Application shell and layout

### 4.1 Global shell

The application SHOULD use a consistent shell containing:

- primary navigation;
- page title and concise context;
- current market/data as-of information where relevant;
- a compact data-health indicator;
- page-specific actions in the content toolbar.

Navigation and global controls MUST remain visually and semantically distinct from page content. The content area MUST use a predictable alignment grid and consistent spacing.

### 4.2 Desktop-first layout

Desktop is the primary workflow because users compare many securities, columns and chart overlays. The layout MUST support dense analytical work without requiring page-wide horizontal scrolling.

- Keep global navigation and page-level actions consistent across pages.
- Use a dedicated scroll container for wide tables; do not make the entire page wider than the viewport.
- Use sticky table headers when the table scrolls vertically.
- Avoid excessive nested cards. Use grouping and hierarchy instead of placing every metric in an individual bordered box.
- Avoid fixed heights that clip user content or enlarged text.

### 4.3 Responsive behavior

Breakpoints and exact dimensions are chosen with the frontend skeleton in task 71. The following behaviors are mandatory:

- **Desktop:** full candidate table, filter toolbar/panel, column presets and full chart workspace.
- **Tablet:** filters may collapse into a panel; lower-priority table columns may be hidden by the active preset; candidate details stack into fewer columns.
- **Mobile:** show a focused candidate list/card representation with the highest-priority fields; put advanced filters in a separate panel; use stacked candidate-detail sections. Do not attempt to squeeze the full desktop table into a phone viewport.
- Wide tables MAY scroll horizontally inside their own labeled region. The page itself MUST NOT acquire accidental horizontal overflow.
- Controls MUST remain operable by touch and keyboard at all supported sizes.
- Content MUST remain usable when browser zoom and text scaling are increased.

## 5. Design tokens and themes

All visual tokens MUST be defined centrally as CSS custom properties. Components MUST NOT introduce arbitrary one-off colors, spacing values or typography styles when an existing token applies.

Concrete values (including colors, spacing, font sizes, radii, shadows and breakpoints) are selected in task 71 with the frontend skeleton. This file defines the required token categories, not a final palette.

### 5.1 Required token groups

- **Color:** page background, surface/layer levels, primary/secondary/muted text, border/divider, interactive accent, focus, selection, overlay/backdrop.
- **Semantic state:** `pre_breakout`, `breakout_watch`, `confirmed_breakout`, `ok`, `warning`, `error`, `unknown`, `stale`, `missing`, `synthetic`, `partial` and `PIT limited`.
- **Financial visualization:** positive/negative/neutral price movement, candle bodies/wicks, volume, benchmark lines and chart overlays. These tokens MUST remain distinguishable in both themes and must not be reused to imply candidate quality.
- **Typography:** family, size scale, weight scale, line-height and letter-spacing.
- **Spacing:** a consistent spacing scale for layout, component internals and dense data views.
- **Shape:** radius, border width and focus-ring geometry.
- **Elevation:** a restrained shadow/elevation scale for menus, popovers and overlays.
- **Density:** compact and comfortable table/control variants.
- **Motion:** duration/easing tokens, with reduced-motion behavior.

### 5.2 Light and dark themes

- Both themes MUST provide equivalent information hierarchy, contrast and status differentiation.
- Switching themes MUST NOT change the meaning of any color or status.
- Theme selection SHOULD respect the system preference on first visit and then preserve an explicit user choice when preference persistence is supported.
- Chart series, overlays, crosshair, grid and labels MUST use theme-aware tokens.

### 5.3 Status is never color-only

Every status MUST include visible text, an accessible name or both. Icons may reinforce a status but MUST NOT replace its text label. Do not rely on red/green alone to distinguish states.

## 6. Typography, numbers and density

- Use a readable system/local font stack; do not introduce a remote font dependency without approval.
- Use tabular numerals for prices, percentages, volumes, scores, dates and other aligned numeric values.
- Use a consistent type scale and heading hierarchy. Avoid using large display typography for dense analytical content.
- Numeric table columns MUST be right-aligned; text columns MUST be left-aligned.
- Keep precision consistent within a column. Do not change precision between rows to imply different accuracy.
- A compact density mode MUST be available for the Screener. A comfortable mode SHOULD be available for users who prefer larger rows and controls.
- Table header and body row heights MUST match the selected density. Do not mix row heights inside one table.
- Truncated text MUST remain available through an accessible full label or a clear details affordance; important evidence MUST NOT exist only in a hover tooltip.

## 7. Shared components

Build shared components for recurring patterns. Reuse must not force unrelated interactions into the same component API.

### 7.1 Required components

- Application shell and primary navigation.
- Page header and action toolbar.
- Buttons: primary, secondary, quiet/tertiary, destructive and icon-only with accessible labels.
- Text input, search input, select, multi-select, date/range selector and numeric range controls.
- Status badge and data-quality/PIT badge.
- Tooltip/popover with keyboard and focus support.
- Filter chip and active-filter summary.
- Sortable data table with toolbar, column settings, pagination and optional row expansion.
- Loading skeleton, inline loading state, empty state, error state and partial-data warning.
- Progress/status display for long-running jobs.
- Confirmation dialog for destructive or difficult-to-reverse actions.
- Notification/announcement pattern for action results and background job updates.
- Chart container, chart legend and chart data/provenance header.
- Evidence/checklist row with `pass`, `fail`, `unknown` and `not applicable` states.

### 7.2 Component behavior

- Icon-only controls MUST have an accessible name and a tooltip where the icon meaning is not obvious.
- Tooltips MUST be available on keyboard focus as well as pointer hover.
- Popovers/dialogs MUST manage focus correctly and return focus to the invoking control when closed.
- Disabled controls MUST explain why they are disabled when that reason is not self-evident.
- Do not use a badge for ordinary metadata that applies to every row. Reserve strong semantic styling for meaningful states and warnings.
- Do not place primary actions inside a dense table cell if a toolbar or row action menu is clearer.

## 8. Screener data table

The candidate table is the primary working surface. It MUST support high information density without becoming an unstructured spreadsheet.

### 8.1 Default overview columns

The default view SHOULD prioritize:

1. Ticker and company name.
2. Exchange.
3. Price.
4. 20-day average Dollar Volume.
5. GICS sector/industry when available.
6. Quality rating.
7. Candidate status.
8. Selected base duration.
9. Price position within the base.
10. Distance to resistance.

The exact default column set is finalized with the frontend skeleton, based on the actual API response. Never show a placeholder column for a field that the API does not provide.

### 8.2 Column presets

Provide these presets when corresponding API fields exist:

- **Overview:** ticker, company, exchange, price, Dollar Volume, rating, status, base duration, position and distance to resistance.
- **Base Structure:** resistance, base low/high, depth, resistance touches, confirmed Swing Lows, percentage of rising lows, slope/structure evidence and pullback characteristics.
- **Relative Strength:** 6M and 12M excess return and RS trend/slope for SPY, sector ETF and industry ETF where available; show unavailable benchmarks explicitly.
- **Volume & Volatility:** volume behavior, pullback volume, breakout-volume context, ATR%, first/last-third ATR compression and other server-provided volatility fields.
- **Data Quality:** history coverage, PIT/universe status, stale/missing/revised status and benchmark availability, where exposed by the API.

### 8.3 Table interactions

The table MUST support:

- sorting by supported columns, with a visible sort direction;
- ticker/company search;
- server-driven filters and result counts;
- column visibility and ordering where feasible;
- pinned ticker/identity column when horizontal scrolling is used;
- sticky header during table scrolling;
- compact and comfortable density;
- pagination or another explicit bounded rendering strategy for large result sets;
- row hover/focus state;
- candidate opening without losing the list context;
- optional row expansion for secondary evidence that does not justify a full navigation.

Sorting and filtering MUST be deterministic and reflect the server's canonical values. The UI MUST show the active sort and all active filters. A sort change or filter change MUST reset pagination appropriately.

### 8.4 Table toolbar and filters

The toolbar SHOULD contain a small number of frequent actions: ticker search, quick filters, advanced filters, column/preset settings and refresh/run status where supported. Keep the primary toolbar focused; move infrequent actions into an overflow menu rather than crowding it.

Supported filter categories SHOULD include API-backed fields such as:

- candidate status;
- minimum price;
- minimum Dollar Volume;
- minimum quality rating;
- sector and industry;
- base duration and depth;
- position in base range;
- distance to resistance;
- Relative Strength horizons/benchmarks;
- data-quality/PIT status.

Filter behavior:

- Show active filters as removable chips or an equivalent visible summary.
- Provide `Clear all`.
- Use immediate application for cheap, simple filters and an explicit `Apply filters` action for complex/expensive filter combinations.
- Debounce text search; do not issue a request for every keystroke.
- Preserve filter state when opening and closing Candidate Details.
- Persist views only through an approved persistence mechanism. Do not add a new backend feature solely to support saved views without approval.
- If a filter is not supported by the API, do not fake it with a browser-side calculation.

### 8.5 Table performance and semantics

- Do not render an unbounded market universe into the DOM at once.
- Prefer server-side pagination/filter/sort for large datasets.
- Keep header and row geometry stable while data refreshes.
- Use semantic table markup for tabular data. Use an ARIA grid only when spreadsheet-like cell navigation is genuinely required and fully implemented.
- Sorting controls MUST communicate the active sort state to assistive technology.
- Batch selection and row actions are optional; add them only when a real user workflow requires them.

## 9. Candidate Details workspace

Candidate Details must answer two questions: **What is the setup?** and **Why did it qualify?**

### 9.1 Header / overview

Show:

- ticker and company name;
- exchange;
- latest completed daily price and its as-of date;
- Dollar Volume/liquidity measure when available;
- candidate state: `Pre-breakout`, `Breakout watch` or `Confirmed breakout`;
- quality rating and group breakdown;
- compact data/PIT status;
- link back to the Screener preserving its context.

A rating is a quality ranking produced by the versioned screener rules. It MUST NOT be displayed as a probability of breakout success, expected return or buy recommendation.

### 9.2 Evidence sections

Organize evidence into clear groups:

- **Trend before base:** prior impulse, swing structure and 30-week moving average evidence.
- **Base structure:** duration, depth, resistance, touches, Swing Highs/Lows, higher-low behavior and pullbacks.
- **Relative Strength:** comparison with SPY, sector and industry benchmarks; explain unavailable industry ETF data without penalizing or implying failure when the methodology says it should not be penalized.
- **Price position:** position in range and distance from resistance.
- **Volume and volatility:** volume behavior, ATR compression and pullback behavior.
- **Market corrections:** result of resilience tests or explicit `not evaluated` reason.
- **Data quality:** history coverage, adjustment mode, snapshot and PIT limitations.

Each criterion MUST use a clear state: `Pass`, `Fail`, `Bonus`, `Unknown` or `Not applicable` where supported by the API. Explain the reason in plain language. The frontend MUST NOT infer pass/fail from a null value.

### 9.3 Rating transparency

- Show total quality score and score by group when returned by the API.
- Show which optional features contributed to the score.
- Show when a component was unavailable and how the server handled its weight, if supplied.
- Clearly separate mandatory eligibility filters from optional ranking bonuses.
- Do not introduce a confidence score, probability or visual gauge unless the API and product methodology explicitly define it.

## 10. Charts and market-data visualization

### 10.1 Source of truth

- A chart MUST draw only market bars and overlays supplied by the API.
- The UI MUST NOT calculate base boundaries, resistance, support, swing points, breakout confirmation, entries, stops, targets or backtest fills.
- The chart MUST display exactly the bars used by the related screener result or backtest run.
- Daily and Weekly views MUST use the API's canonical completed bars. Do not build a second, subtly different weekly aggregation in the browser.
- The chart MUST NOT display future bars or overlays when the user is inspecting a historical as-of date.
- The chart must preserve the distinction between the date of a swing extreme and the later date when that swing point became confirmed/available to the algorithm.

### 10.2 Chart header and provenance

The chart header MUST show:

- ticker;
- timeframe;
- adjustment mode;
- data snapshot ID;
- as-of/last completed bar date;
- `synthetic` marker when applicable;
- PIT/universe limitation labels;
- provider/source name when supplied.

Do not hide this context in a tooltip only. Compact labels may link to a detailed provenance panel.

### 10.3 Required chart behavior

- Daily / Weekly timeframe switching.
- Crosshair with date and OHLCV values.
- Zoom, pan and reset-to-default-range controls.
- Visible legend with the ability to show/hide optional overlays.
- Volume displayed in a clearly separated pane/area.
- API-provided overlays for base window, resistance/support, swing points, breakout, entry, stop and target where applicable.
- Distinct styling for historical pivot date and confirmation/availability date.
- Consistent chart theme in light and dark modes.
- Tooltips/legends that remain readable and do not obscure important candles or levels unnecessarily.
- Empty/insufficient-history/error states consistent with the rest of the application.

### 10.4 External chart links

A link such as `Open on TradingView` MAY be provided. It MUST be clearly labeled as an external reference. It MUST NOT be presented as the authoritative chart for this application's backtest, because external services may use different data, adjustments or timestamps.

### 10.5 Chart accessibility

Canvas-based charts need an accessible alternative. Evaluate the official TradingView Lightweight Charts Accessibility Plugin for the installed chart version. It is a candidate dependency and still requires approval under `AGENTS.md` before installation.

If the plugin is not approved or is unsuitable:

- provide keyboard-accessible chart controls;
- provide an accessible textual summary;
- provide a table view of the visible or selected chart series and relevant OHLC values;
- ensure all overlays and key levels are described in text;
- test with keyboard and real assistive technology.

The plugin does not by itself prove full WCAG 2.2 AA conformance; the application remains responsible for chart contrast, text scaling and end-to-end testing.

## 11. Data display and formatting

### 11.1 Unknown and non-applicable values

The existing rule remains mandatory: an unknown value is shown as `—`, never as `0` and never as an empty cell.

Where useful, distinguish:

- `—` — value is unknown/unavailable and no more specific state is known;
- `N/A` — the metric is not applicable;
- `Insufficient history` — the required lookback is unavailable;
- `Missing` — the source bar/value is missing;
- `Stale` — the value is outside the freshness policy;
- `Not evaluated` — a conditional test could not be run;
- `Partial` — the overall result exists but is incomplete.

The API should provide a reason/status when a value is unavailable. The UI must not guess the reason.

### 11.2 Formatting rules

- Use one shared formatter for prices, percentages, volumes, ratios, dates and timestamps.
- Use exchange/market timezone context where a date/time depends on a trading session. Do not silently convert a market-local session date into a misleading browser-local date.
- Use consistent precision within a metric column.
- Use tabular digits and right alignment for numeric values.
- If a large value is abbreviated (for example, `$12.4M`), provide the exact value in an accessible detail/tooltip.
- Preserve negative signs and distinguish positive, negative and neutral values with more than color alone.
- Do not round a value before business logic; formatting is presentation-only.
- Label return types and adjustment modes clearly (price return vs total return; split-adjusted vs split+dividend adjusted) wherever relevant.

### 11.3 Scores and status semantics

- The quality rating is a ranking score, not a probability.
- Candidate state and daily price direction are different concepts and MUST use separate visual semantics.
- `Confirmed breakout` means the screener's defined confirmation criteria were met; it is not an instruction to trade.
- A missing benchmark or unavailable history must not be silently converted into a neutral/zero performance value.

## 12. Data provenance, trust and PIT visibility

Data trust is part of the product UI, not an internal-only diagnostic.

### 12.1 Persistent data status

A compact Data Status indicator SHOULD be available in the global shell or page header. It should summarize, when returned by the API:

- provider;
- latest completed session/as-of date;
- selected snapshot ID;
- universe coverage state;
- data freshness/quality state;
- PIT integrity/limitation;
- adjustment mode where relevant.

### 12.2 Detailed provenance

Every candidate and backtest result MUST expose enough provenance to identify:

- source/provider;
- instrument identity (not ticker alone where a stable ID is available);
- source timestamp/bar end and ingestion timestamp where available;
- snapshot ID/hash;
- adjustment mode;
- universe definition and snapshot/date;
- benchmark mapping and missing benchmark status;
- algorithm/rule version;
- synthetic/mock marker where applicable.

PIT labels MUST remain visible next to a result, as required by the original design notes. Detailed provenance may be expandable, but the existence of a limitation must not be hidden.

### 12.3 Data Health page

The Data Health page SHOULD include:

- latest ingestion run and provider status;
- total universe size, fetched count, failed count and coverage percentage;
- missing, stale, invalid and revised bar counts;
- failed tickers with reasons;
- corporate-action processing status;
- benchmark/ETF availability;
- history start/end coverage;
- current-universe vs historical-universe distinction;
- PIT limitations and historical GICS mapping coverage;
- snapshot list with immutable IDs and verification status.

A partial snapshot must be labeled partial. A current-universe backtest must not be presented as survivorship-free.

## 13. Loading, empty, error and job states

Every data-driven page and component MUST define loading, success, empty and error behavior. The following distinctions are required.

| State | Required presentation |
|---|---|
| Initial loading | Skeleton preserving the final layout; avoid arbitrary spinner-only pages |
| Refreshing | Keep existing data visible, mark it as refreshing and preserve user context |
| Success | Render canonical API data and its as-of/provenance context |
| Empty universe | Explain that no instruments are available in the selected universe/snapshot |
| No matches | Explain that active filters returned no candidates; provide `Clear all` |
| Insufficient history | Explain the missing lookback; do not show zero or a pass state |
| Partial data | Show an explicit warning and identify the affected scope when available |
| Stale data | Show freshness warning and last known timestamp |
| Provider/API error | Explain the failure and offer retry when retry is safe |
| Synthetic data | Persistent visible `Synthetic`/`Demo` marking; never mix silently with real data |
| PIT limited | Explain the limitation and affected history/universe |
| Job queued/running | Show state, start time and truthful progress/status |
| Job completed | Show completion state and link to results |
| Job failed/cancelled | Show reason when available and safe recovery action |

### 13.1 Long-running operations

Backtests, data ingestion and optimization may outlive an HTTP request.

- Show a job state such as `Queued`, `Running`, `Completed`, `Failed` or `Cancelled` only if returned by the backend.
- Show a percentage/progress bar only when the backend provides meaningful progress. Do not animate a fake percentage.
- Where available, show run ID, start time, elapsed time and a link to logs/details.
- Preserve the user's ability to navigate away and return to the job.
- Do not claim that a job completed until the backend confirms it.

### 13.2 Error handling

- Use plain language and identify which operation failed.
- Preserve entered filter/configuration values after a recoverable failure.
- Provide retry only when retry is safe and idempotent.
- Do not replace an error with an empty state; they have different meanings.
- Do not display raw stack traces to ordinary users. Technical details may be available in a diagnostic view.

## 14. Interaction patterns

- Use explicit labels for actions; avoid ambiguous icon-only buttons.
- Search MUST be debounced and must not lose text on refresh.
- Filter changes MUST have a clear application model (immediate or explicit apply) and visible active state.
- Opening/closing Candidate Details MUST preserve Screener context.
- Refresh MUST not silently change a selected candidate or alter the table layout.
- Hover styles SHOULD help scan a row, but keyboard focus must be equally visible.
- Tooltips are supplementary; critical information must also be available without hover.
- Use confirmation for destructive actions (for example, deleting a saved experiment/view) when supported.
- Do not add animations that delay access to data or make a dense workflow feel slow.
- Optional keyboard shortcuts are P1, not a prerequisite. If added, provide a discoverable shortcut list, avoid browser/input conflicts, support non-Latin keyboard layouts where feasible and allow disabling/remapping where practical.

## 15. Accessibility — WCAG 2.2 AA target

The application MUST target WCAG 2.2 Level AA. Use the normative specification: <https://www.w3.org/TR/WCAG22/>.

At minimum:

- Normal text contrast MUST be at least 4.5:1; large text at least 3:1.
- Meaningful non-text UI components and graphical objects MUST meet the applicable 3:1 contrast requirement against adjacent colors.
- Color MUST NOT be the only way to distinguish a status, chart series or positive/negative state.
- All interactive controls MUST be keyboard operable with a logical focus order and no keyboard traps.
- Focus MUST be visible and MUST NOT be entirely obscured by sticky headers, dialogs or other author-created content.
- Pointer targets MUST meet WCAG 2.2 SC 2.5.8 minimum 24 × 24 CSS pixels or satisfy a documented exception. Prefer approximately 40–44 CSS pixels for frequently used touch controls where layout permits.
- Inputs MUST have persistent accessible labels; placeholders are not labels.
- Errors and asynchronous updates MUST be exposed to assistive technology without excessive announcements.
- Dialogs/popovers MUST manage focus and restore it appropriately.
- Respect `prefers-reduced-motion` and avoid non-essential motion.
- Text must remain usable with zoom and text-spacing overrides; avoid fixed-height clipping.
- Use semantic HTML before ARIA. Do not add ARIA roles that conflict with native semantics.

### 15.1 Tables

- Provide a meaningful caption or accessible name.
- Use proper header cells and relationships.
- Sortable headers MUST expose the current sort direction.
- All row actions MUST be keyboard reachable and named.
- Do not use a visual-only row selection or focus state.

### 15.2 Charts

- Provide a keyboard-accessible path through relevant data points or a usable text/table alternative.
- Expose chart title, pane/series names, units and key overlays to assistive technology.
- Verify with real assistive technology (for example, NVDA and VoiceOver), not only automated scans.

## 16. Motion and feedback

Motion is functional, restrained and optional.

- Use short transitions only to clarify state changes, panel expansion or navigation.
- Do not animate financial data values in a way that suggests precision or urgency.
- Do not use flashing, pulsing or continuously moving visual attention cues.
- Respect `prefers-reduced-motion` by removing or minimizing non-essential animation.
- Loading skeletons must not shimmer continuously for long periods; a static skeleton is acceptable.
- Toasts/notifications must remain long enough to read and must not be the only place where a critical result is recorded.

## 17. Technology and dependency policy

### 17.1 Approved baseline

- React
- TypeScript
- Vite
- Vitest
- `lightweight-charts` for rendering application-owned chart data

### 17.2 Additional dependency approval

Any additional library MUST be proposed with:

1. the specific UX/technical problem it solves;
2. why existing platform/browser capabilities are insufficient;
3. bundle/runtime impact;
4. maintenance and compatibility status;
5. license and security review;
6. fallback behavior if it is not accepted.

The official Lightweight Charts accessibility plugin MAY be evaluated for the installed `lightweight-charts` version, but it is not automatically approved by this document. Verify compatibility, license and behavior, obtain approval under `AGENTS.md`, and retain a text/table alternative regardless.

Do not add a complete design-system framework solely to obtain standard controls unless that dependency is explicitly approved.

## 18. UI testing and acceptance criteria

The frontend is not complete because it looks correct in one screenshot. It must pass behavior, data-integrity, responsive and accessibility checks.

### 18.1 Functional acceptance

- [ ] Every page has loading, refreshing, success, empty and error states appropriate to its data.
- [ ] Unknown values are never rendered as zero or blank.
- [ ] Candidate statuses use the canonical labels and do not rely on color alone.
- [ ] Filters and sorting use API-backed values and preserve their active state.
- [ ] Column presets contain only fields supported by the API.
- [ ] Opening a candidate and returning preserves Screener context.
- [ ] The quality rating is explained as a ranking score, not a probability.
- [ ] Mandatory filters and optional ranking factors are visually distinct.
- [ ] Chart data and overlays match the API/backtest run exactly.
- [ ] Adjustment mode, snapshot ID, as-of date, synthetic marker and PIT labels are visible where required.
- [ ] Historical inspection does not expose future bars or future-confirmed information.
- [ ] Job progress is never fabricated.
- [ ] Data-quality/PIT limitations remain visible for partial or survivorship-biased results.

### 18.2 Visual and responsive acceptance

- [ ] Light and dark themes both meet contrast requirements.
- [ ] Compact and comfortable density are visually consistent.
- [ ] Table headers and rows use matching heights.
- [ ] No accidental page-wide horizontal overflow at supported viewport sizes.
- [ ] Mobile uses a focused list/card representation rather than a compressed desktop grid.
- [ ] Layout remains usable with browser zoom and increased text spacing.
- [ ] Focus, hover, selected, disabled, warning and error states are visually defined.

### 18.3 Accessibility acceptance

- [ ] Automated accessibility checks run in frontend tests/CI.
- [ ] Keyboard-only review covers navigation, filters, table controls, dialogs and chart alternatives.
- [ ] Screen-reader labels and announcements are reviewed for key workflows.
- [ ] Text and non-text contrast are measured, not estimated by eye.
- [ ] Pointer target size and focus visibility are checked.
- [ ] Reduced-motion preference is tested.
- [ ] Chart text/table alternative is usable without a pointer.

### 18.4 Quality gates

Before a page is considered complete:

1. Its user flow and states are described.
2. It uses shared tokens and components.
3. It displays only API-backed values and states.
4. It has responsive behavior for desktop, tablet and mobile.
5. It passes relevant functional and accessibility tests.
6. It has no unresolved critical keyboard, data-provenance or misleading-visualization issue.

## 19. Implementation priorities

Implement in this order to avoid polishing low-value details before the core workflow is usable.

### P0 — required for the first usable frontend

1. Application shell and navigation.
2. Tokens and light/dark themes.
3. Screener table, sorting, filters, presets and empty/error/partial states.
4. Candidate Details layout and evidence presentation.
5. Chart controls, server-provided overlays and provenance header.
6. Data status/PIT visibility.
7. Responsive behavior and WCAG 2.2 AA baseline.
8. Automated UI tests for critical workflows.

### P1 — add after the core flow is stable

1. Saved views and richer user preferences.
2. Advanced column customization and pinning.
3. Expanded row evidence.
4. Keyboard shortcuts.
5. More advanced chart inspection helpers.
6. Enhanced job monitoring and notifications.

### P2 — only with demonstrated user value

1. Highly customizable dashboards.
2. Complex multi-panel layouts.
3. Additional visualization types.
4. Extensive personalization beyond the core analytical workflow.

Do not introduce P1/P2 features before P0 acceptance criteria are met.

## 20. Design references

These references inform implementation patterns; they do not override the product-specific requirements above.

- [W3C — Web Content Accessibility Guidelines (WCAG) 2.2](https://www.w3.org/TR/WCAG22/)
- [Carbon Design System — Data Table guidelines](https://www.carbondesignsystem.com/building-blocks/core/components/data-table/guidelines)
- [Carbon Design System — Filtering pattern](https://www.carbondesignsystem.com/building-blocks/core/patterns/filtering)
- [TradingView Lightweight Charts — Accessibility plugin](https://tradingview.github.io/lightweight-charts/plugins/accessibility)
- [TradingView Lightweight Charts](https://tradingview.github.io/lightweight-charts/)

---

## Change summary from the original minimal design-system.md

The following original requirements are retained:

- API is the source of displayed data; the UI recomputes no business logic.
- Every page has loading, error, empty and success states.
- Unknown values render as `—`, never as zero or blank.
- State is never conveyed by color alone.
- React, TypeScript, Vite and Vitest remain the baseline stack.
- `lightweight-charts` remains the approved chart library; the application draws its own data and does not embed TradingView widgets.
- Design tokens remain centralized as CSS variables, with light and dark themes.
- Candidate states retain the canonical names `pre_breakout`, `breakout_watch` and `confirmed_breakout` at the token level.
- Charts continue to show the exact bars used by the backtest and API-provided overlays only.
- Chart provenance continues to include ticker, adjustment mode, snapshot ID, synthetic marker and PIT labels.
- Shared formatters, right-aligned tabular numbers and visible PIT labels remain required.
- Additional libraries still require approval under `AGENTS.md`.

The following areas are added or made explicit:

- product UX goals, non-goals and user flows;
- page/navigation information architecture;
- desktop/tablet/mobile responsive behavior;
- table presets, server-driven filtering/sorting and table states;
- Candidate Details evidence and rating explanation;
- expanded chart interactions and accessibility;
- data provenance and a Data Health experience;
- detailed loading, partial, stale, synthetic and PIT-limited states;
- explicit WCAG 2.2 AA target;
- functional, visual, responsive and accessibility acceptance criteria;
- P0/P1/P2 implementation priorities.
