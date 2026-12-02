# Design system

Status: minimal. Concrete token values are chosen in task 71 with the frontend skeleton.

## Principles

- The UI shows data from the API and recomputes nothing (tasks 72, 73)
- Every page has loading, error, empty and success states
- An unknown value is shown as "—", never as 0 and never as a blank
- State is never conveyed by colour alone

## Stack

- React, TypeScript, Vite, Vitest
- Charts: `lightweight-charts` (TradingView, open source, Apache 2.0), approved by the user for the chart view. It draws our own data, not TradingView embeds or widgets
- Any other new library needs approval first (see `AGENTS.md`)

## Tokens

- Colours, spacing and fonts are CSS variables defined in one place
- Light and dark theme
- Semantic colours: `pre_breakout`, `breakout_watch`, `confirmed_breakout`, plus ok, warning, error

## Components

- Sortable table (candidates, trades)
- State badge and PIT label badge
- Loading, error and empty indicators
- Price chart (see Charts)

## Charts

- A chart draws only data from the API. Overlays (base window, resistance, swing points, entry, stop, target) also come from the API, the UI does not compute them
- The chart header shows the ticker, the adjustment mode, the snapshot id, the `synthetic` marker where it applies, and the PIT labels
- Purpose is visual verification of signals, so the chart must show exactly the bars the backtest used
- A link "open on TradingView" is allowed, an embedded TradingView widget is not (it shows different data)

## Data display

- Percentages, prices and dates use one formatter each
- Numbers in tables are right-aligned with tabular digits
- PIT labels are always visible next to a result

## Accessibility

- Text contrast at least WCAG AA
- Interactive elements are reachable by keyboard
