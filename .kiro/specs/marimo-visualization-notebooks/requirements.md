# Requirements Document

## Introduction

This document specifies requirements for implementing marimo interactive notebooks that visualize the stock pre-breakout screener system. The notebooks provide read-only visualization and exploration of implemented features (Phases 0-2, tasks #1-44) including data quality, technical features, filters, and scoring. The notebooks SHALL NOT modify existing production code in `src/screener/` and SHALL operate as standalone exploration tools.

## Glossary

- **Notebook_System**: The collection of marimo notebooks in the `notebooks/` directory
- **Screener_Codebase**: The existing production code in `src/screener/` (data, features, filters, universe modules)
- **Data_Quality_Module**: The existing data quality checking components (`src/screener/data/quality.py`)
- **Technical_Features**: ATR, swing points, 30-week MA, resistance clustering, base windows
- **Filter_Modules**: Price/liquidity, prior impulse, rising lows, benchmark outperformance, RS line filters
- **Scoring_System**: The 6 feature group scoring with weights (30/25/15/15/10/5 points)
- **Interactive_Widget**: marimo UI components for user input (sliders, dropdowns, text inputs)
- **Synthetic_Data_Generator**: The existing test helper from task #5 that creates deterministic OHLCV series
- **Visualization_Output**: Charts, plots, tables produced by matplotlib or plotly
- **NYSE_Calendar**: The existing trading calendar module from task #8
- **Snapshot**: Parquet-stored data structures containing OHLCV and quality metadata

## Requirements

### Requirement 1: Notebook Directory Structure

**User Story:** As a developer, I want notebooks organized in a dedicated directory, so that visualization code is separated from production code

#### Acceptance Criteria

1. THE Notebook_System SHALL create a `notebooks/` directory at the workspace root
2. THE Notebook_System SHALL store all eight notebooks with names `01_data_quality_explorer.py` through `08_multi_stock_comparison.py`
3. THE Notebook_System SHALL maintain notebook independence (each notebook SHALL execute without requiring other notebooks)
4. WHERE the `notebooks/` directory exists, THE Notebook_System SHALL NOT modify files in `src/screener/`

### Requirement 2: Dependency Management

**User Story:** As a developer, I want marimo added as a development dependency, so that it does not affect production dependencies

#### Acceptance Criteria

1. THE Notebook_System SHALL add marimo to the `[dependency-groups]` dev section of `pyproject.toml`
2. THE Notebook_System SHALL NOT add marimo to the `[project]` dependencies array
3. WHEN `uv sync` is executed, THE Notebook_System SHALL install marimo in the development environment
4. THE Notebook_System SHALL support execution via `uv run marimo edit notebooks/<notebook_name>.py`

### Requirement 3: Read-Only Production Code Access

**User Story:** As a developer, I want notebooks to import existing modules without modification, so that production code remains unchanged

#### Acceptance Criteria

1. THE Notebook_System SHALL import modules from `src/screener/` using standard Python import statements
2. THE Notebook_System SHALL NOT modify any files in `src/screener/`
3. THE Notebook_System SHALL NOT copy or duplicate code from `src/screener/`
4. WHEN a notebook imports a screener module, THE Notebook_System SHALL use the module's existing public interface

### Requirement 4: Data Quality Explorer Notebook

**User Story:** As a user, I want to visualize data quality metrics for selected tickers, so that I can assess data completeness and bar quality

#### Acceptance Criteria

1. THE Data_Quality_Explorer_Notebook SHALL provide an Interactive_Widget for ticker symbol selection
2. WHEN a ticker is selected, THE Data_Quality_Explorer_Notebook SHALL display coverage metrics (first date, last date, expected vs present sessions)
3. WHEN a ticker is selected, THE Data_Quality_Explorer_Notebook SHALL display bar quality status counts (valid, provisional, stale, missing, revised, invalid)
4. WHEN a ticker is selected, THE Data_Quality_Explorer_Notebook SHALL display corporate action events (splits, dividends) on a timeline
5. THE Data_Quality_Explorer_Notebook SHALL import quality checking logic from Data_Quality_Module
6. WHERE real data is unavailable, THE Data_Quality_Explorer_Notebook SHALL use Synthetic_Data_Generator with `synthetic=True` marker visible

### Requirement 5: Swing Points Demonstration Notebook

**User Story:** As a user, I want to visualize swing high and swing low detection on weekly charts, so that I can verify the swing point algorithm

#### Acceptance Criteria

1. THE Swing_Points_Notebook SHALL provide Interactive_Widgets for ticker selection and lookback parameter adjustment
2. WHEN parameters are set, THE Swing_Points_Notebook SHALL display a weekly candlestick chart with detected swing highs marked
3. WHEN parameters are set, THE Swing_Points_Notebook SHALL display a weekly candlestick chart with detected swing lows marked
4. THE Swing_Points_Notebook SHALL import swing point detection from Technical_Features modules
5. THE Swing_Points_Notebook SHALL annotate each swing point with its confirmation bar number

### Requirement 6: Resistance Clustering Visualization Notebook

**User Story:** As a user, I want to visualize resistance level clustering with ATR-based grouping, so that I can understand how resistance zones are identified

#### Acceptance Criteria

1. THE Resistance_Clustering_Notebook SHALL provide Interactive_Widgets for ticker selection and ATR multiplier adjustment
2. WHEN parameters are set, THE Resistance_Clustering_Notebook SHALL display swing highs on a price chart
3. WHEN parameters are set, THE Resistance_Clustering_Notebook SHALL display clustered resistance zones as horizontal bands
4. WHEN parameters are set, THE Resistance_Clustering_Notebook SHALL display the ATR value used for clustering
5. THE Resistance_Clustering_Notebook SHALL import resistance clustering logic from Technical_Features modules
6. THE Resistance_Clustering_Notebook SHALL show cluster membership (which swing highs belong to which cluster)

### Requirement 7: Base Detection Visualization Notebook

**User Story:** As a user, I want to visualize 13-52 week base windows with depth metrics, so that I can verify base detection logic

#### Acceptance Criteria

1. THE Base_Detection_Notebook SHALL provide Interactive_Widgets for ticker selection
2. WHEN a ticker is selected, THE Base_Detection_Notebook SHALL display candidate base windows (13-52 weeks) on a weekly chart
3. WHEN a ticker is selected, THE Base_Detection_Notebook SHALL display depth percentage for each candidate base
4. WHEN a ticker is selected, THE Base_Detection_Notebook SHALL highlight the selected base window (highest base, or shallowest if no high-enough base)
5. THE Base_Detection_Notebook SHALL import base detection logic from Technical_Features modules
6. THE Base_Detection_Notebook SHALL display the 30-week MA line on the chart

### Requirement 8: Prior Impulse Analysis Notebook

**User Story:** As a user, I want to visualize prior impulse analysis in the 13-26 week window before base, so that I can verify the impulse calculation

#### Acceptance Criteria

1. THE Prior_Impulse_Notebook SHALL provide Interactive_Widgets for ticker selection
2. WHEN a ticker with a detected base is selected, THE Prior_Impulse_Notebook SHALL display the 13-26 week prior impulse window on a chart
3. WHEN a ticker with a detected base is selected, THE Prior_Impulse_Notebook SHALL display the percentage gain during the prior impulse window
4. WHEN a ticker with a detected base is selected, THE Prior_Impulse_Notebook SHALL display whether the prior impulse filter passes (≥30% gain)
5. THE Prior_Impulse_Notebook SHALL import prior impulse logic from Filter_Modules
6. WHERE no base is detected, THE Prior_Impulse_Notebook SHALL display a message stating "No base detected for prior impulse analysis"

### Requirement 9: Relative Strength Line Analysis Notebook

**User Story:** As a user, I want to visualize RS line versus benchmarks with slope and distance metrics, so that I can verify RS calculations

#### Acceptance Criteria

1. THE RS_Line_Notebook SHALL provide Interactive_Widgets for ticker and benchmark selection (SPY or sector ETF)
2. WHEN selections are made, THE RS_Line_Notebook SHALL display the ticker price chart
3. WHEN selections are made, THE RS_Line_Notebook SHALL display the RS line (ticker divided by benchmark) on a separate subplot
4. WHEN selections are made, THE RS_Line_Notebook SHALL display the RS line 10-week MA on the RS line subplot
5. WHEN selections are made, THE RS_Line_Notebook SHALL display RS slope (degrees) and distance from 52-week high as text metrics
6. THE RS_Line_Notebook SHALL import RS calculation logic from Filter_Modules
7. THE RS_Line_Notebook SHALL display whether RS filter criteria pass (slope, distance, MA position)

### Requirement 10: Full Screener Demonstration Notebook

**User Story:** As a user, I want to run complete screener analysis on a single ticker with filter results and score breakdown, so that I can understand the full screening process

#### Acceptance Criteria

1. THE Full_Screener_Notebook SHALL provide an Interactive_Widget for ticker selection
2. WHEN a ticker is selected, THE Full_Screener_Notebook SHALL display results for all five filters (price/liquidity, prior impulse, rising lows, benchmark outperformance, RS line)
3. WHEN a ticker is selected, THE Full_Screener_Notebook SHALL display pass/fail status for each filter with reason text
4. WHEN a ticker is selected, THE Full_Screener_Notebook SHALL display the six feature group scores with individual points and total score
5. WHEN a ticker is selected, THE Full_Screener_Notebook SHALL display a weekly chart annotated with key features (base, resistance, swing lows, RS)
6. THE Full_Screener_Notebook SHALL import all filter logic from Filter_Modules and scoring logic from Scoring_System
7. WHERE a filter fails, THE Full_Screener_Notebook SHALL explain which criterion failed

### Requirement 11: Multi-Stock Comparison Notebook

**User Story:** As a user, I want to compare multiple tickers side-by-side with a scores table, so that I can rank candidates visually

#### Acceptance Criteria

1. THE Multi_Stock_Notebook SHALL provide an Interactive_Widget for entering multiple ticker symbols (comma-separated list)
2. WHEN ticker symbols are entered, THE Multi_Stock_Notebook SHALL display a comparison table with columns for each feature group score and total score
3. WHEN ticker symbols are entered, THE Multi_Stock_Notebook SHALL sort the table by total score descending
4. WHEN ticker symbols are entered, THE Multi_Stock_Notebook SHALL display a small multiple chart grid (one weekly chart per ticker)
5. THE Multi_Stock_Notebook SHALL import all scoring logic from Scoring_System
6. WHERE a ticker fails mandatory filters, THE Multi_Stock_Notebook SHALL display a score of zero with a "Failed" status indicator

### Requirement 12: Synthetic Data Usage

**User Story:** As a developer, I want notebooks to use synthetic data for demos when real data is unavailable, so that notebooks run without network access

#### Acceptance Criteria

1. WHERE real Snapshot data is not available, THE Notebook_System SHALL use Synthetic_Data_Generator
2. WHEN synthetic data is used, THE Notebook_System SHALL display a prominent marker text "Synthetic Data" on visualizations
3. THE Notebook_System SHALL import Synthetic_Data_Generator from existing test support modules
4. THE Notebook_System SHALL pass deterministic seeds to Synthetic_Data_Generator for reproducible demos
5. WHERE real data exists in `data/` directory, THE Notebook_System SHALL prefer real data over synthetic data

### Requirement 13: Demo Tickers with Real Market Data

**User Story:** As a user, I want notebooks to have pre-loaded real market data for key tech stocks, so that I can explore real-world examples without manual setup

#### Acceptance Criteria

1. THE Notebook_System SHALL provide a default list of demo tickers: NVDA, AAPL, MSFT, TSLA, GOOGL
2. THE Notebook_System SHALL provide benchmark tickers: SPY (market), XLK (technology sector ETF)
3. WHEN a notebook is first run, THE Notebook_System SHALL check if data exists for demo tickers in `data/` directory
4. WHERE data does not exist for demo tickers, THE Notebook_System SHALL fetch it using the existing yfinance adapter from `src/screener/data/`
5. THE Notebook_System SHALL fetch at least 3 years of daily history for demo tickers
6. THE Notebook_System SHALL display loading progress when fetching demo ticker data
7. WHERE a demo ticker fails to load, THE Notebook_System SHALL log the error and continue with available tickers
8. THE Notebook_System SHALL use real demo ticker data as the default selection in ticker input widgets
9. WHERE synthetic data is used (for testing or offline mode), THE Notebook_System SHALL display "Synthetic Data" watermark prominently

### Requirement 14: Visualization Libraries

**User Story:** As a user, I want clear visualizations using matplotlib or plotly, so that I can interpret charts easily

#### Acceptance Criteria

1. THE Notebook_System SHALL use matplotlib or plotly for all Visualization_Output
2. THE Notebook_System SHALL add matplotlib and plotly to dev dependencies in `pyproject.toml`
3. WHEN a chart is rendered, THE Notebook_System SHALL include axis labels, title, and legend where applicable
4. WHEN a weekly chart is rendered, THE Notebook_System SHALL respect NYSE_Calendar trading sessions
5. THE Notebook_System SHALL use consistent color schemes across notebooks (e.g., green for swing lows, red for swing highs)

### Requirement 15: Independent Notebook Execution

**User Story:** As a developer, I want each notebook to run independently, so that I can explore specific features without running all notebooks

#### Acceptance Criteria

1. THE Notebook_System SHALL ensure each notebook imports its own required modules
2. THE Notebook_System SHALL ensure each notebook defines its own Interactive_Widgets
3. WHEN `uv run marimo edit notebooks/03_resistance_clustering.py` is executed, THE notebook SHALL run without requiring prior execution of notebooks 01 or 02
4. THE Notebook_System SHALL NOT use shared state files between notebooks

### Requirement 16: Error Handling and User Feedback

**User Story:** As a user, I want clear error messages when inputs are invalid, so that I can correct mistakes

#### Acceptance Criteria

1. WHEN an invalid ticker symbol is entered, THE Notebook_System SHALL display an error message "Ticker not found in data"
2. WHEN parameters are out of valid range, THE Notebook_System SHALL display an error message describing the valid range
3. WHEN required data is missing for a calculation, THE Notebook_System SHALL display a message explaining what data is missing
4. THE Notebook_System SHALL NOT crash or display Python stack traces for expected user input errors

### Requirement 17: GitIgnore Configuration

**User Story:** As a developer, I want notebooks excluded from git commits, so that experimental work does not pollute version control

#### Acceptance Criteria

1. THE Notebook_System SHALL add `notebooks/` to `.gitignore`
2. THE Notebook_System SHALL NOT commit any notebook files to the repository
3. THE Notebook_System SHALL NOT commit any visualization outputs (PNG, SVG files) generated by notebooks
4. WHERE a notebook needs example data, THE Notebook_System SHALL reference fixture files in `tests/fixtures/` rather than committing new data

### Requirement 18: SOLID Principles for Helper Code

**User Story:** As a developer, I want any helper code to follow SOLID principles, so that code quality remains consistent

#### Acceptance Criteria

1. WHERE a notebook requires utility functions, THE Notebook_System SHALL define them within the notebook file
2. WHERE utility functions are shared across multiple notebooks, THE Notebook_System SHALL create a `notebooks/helpers.py` module
3. THE Notebook_System SHALL ensure helper functions have single responsibility (each function does one thing)
4. THE Notebook_System SHALL ensure helper functions are testable (pure functions with explicit inputs and outputs)
5. THE Notebook_System SHALL NOT violate dependency inversion principle (do not import notebook code into Screener_Codebase)

### Requirement 19: Documentation and Comments

**User Story:** As a user, I want notebooks with clear explanations, so that I understand what each visualization shows

#### Acceptance Criteria

1. THE Notebook_System SHALL include a markdown cell at the top of each notebook explaining its purpose
2. THE Notebook_System SHALL include comments explaining non-obvious parameter choices
3. WHERE a calculation uses domain logic from Screener_Codebase, THE Notebook_System SHALL include a comment referencing the source module
4. THE Notebook_System SHALL include brief descriptions above each major visualization section

### Requirement 20: Python Version and Tool Compatibility

**User Story:** As a developer, I want notebooks compatible with the project's Python version and tools, so that setup is consistent

#### Acceptance Criteria

1. THE Notebook_System SHALL require Python 3.12 (same as main project)
2. THE Notebook_System SHALL execute using `uv run` commands
3. WHEN `uv sync` is executed, THE Notebook_System SHALL install all required dependencies
4. THE Notebook_System SHALL pass `uv run ruff check notebooks/` linting checks
5. WHERE marimo has specific Python version requirements, THE Notebook_System SHALL document any conflicts

### Requirement 21: Performance Considerations

**User Story:** As a user, I want notebooks to load and render visualizations within reasonable time, so that exploration is interactive

#### Acceptance Criteria

1. WHEN a notebook is opened with `marimo edit`, THE Notebook_System SHALL complete initial load within 10 seconds on typical hardware
2. WHEN Interactive_Widget values change, THE Notebook_System SHALL update Visualization_Output within 3 seconds
3. WHERE calculations take longer than 3 seconds, THE Notebook_System SHALL display a "Calculating..." progress indicator
4. THE Notebook_System SHALL cache expensive computations where marimo caching mechanisms are available
5. WHERE data loading is slow, THE Notebook_System SHALL load only the required date range (not full history)
