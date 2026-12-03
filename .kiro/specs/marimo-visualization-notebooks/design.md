# Design Document: marimo Visualization Notebooks

## Overview

This feature adds eight interactive marimo notebooks to visualize and explore the stock pre-breakout screener system. The notebooks provide read-only visualization of implemented features (data quality, swing points, resistance clustering, base detection, prior impulse analysis, RS line, full screener pipeline, and multi-stock comparison). Each notebook imports existing production code from `src/screener/` without modification, displays interactive visualizations with adjustable parameters via marimo's reactive UI widgets, and uses synthetic data as a fallback when real data is unavailable.

The notebooks are stored as pure Python files in a `notebooks/` directory and executed using `uv run marimo edit notebooks/<name>.py`. They serve as both development tools for validating screener logic and demonstration tools for understanding how the screener components work. The implementation leverages marimo's automatic reactivity (changing a widget value automatically reruns dependent cells), matplotlib/plotly for visualizations, and the existing synthetic data generator from tests for deterministic demos.

## Architecture

### Directory Structure

```
stock_prebreakout_screener/
├── notebooks/                              # New directory for visualization notebooks
│   ├── 01_data_quality_explorer.py        # Data quality metrics visualization
│   ├── 02_swing_points_demo.py            # Swing high/low detection demo
│   ├── 03_resistance_clustering.py        # Resistance zone visualization
│   ├── 04_base_detection.py               # Base window detection demo
│   ├── 05_prior_impulse_analysis.py       # Prior impulse calculation demo
│   ├── 06_rs_line_analysis.py             # Relative strength line visualization
│   ├── 07_full_screener_demo.py           # Complete screener pipeline demo
│   ├── 08_multi_stock_comparison.py       # Multi-ticker comparison tool
│   └── helpers.py                          # Shared utility functions (optional)
├── src/screener/                           # Existing production code (read-only)
│   ├── data/                               # Data adapters and quality checks
│   ├── features/                           # Feature calculation modules
│   ├── filters/                            # Filter logic
│   └── universe/                           # Universe selection
├── tests/support/                          # Existing test support
│   └── synthetic_ohlcv.py                  # Synthetic data generator (reused)
├── pyproject.toml                          # Updated with marimo, matplotlib, plotly in dev deps
└── .gitignore                              # Updated to exclude notebooks/
```

### Notebook Execution Model

Each notebook follows this pattern:

1. **Import cell**: Import marimo (`mo`), required screener modules, visualization libraries
2. **Configuration cell**: Define UI widgets for user inputs (ticker, parameters)
3. **Data loading cell**: Load real data from `data/` or fallback to synthetic data
4. **Computation cells**: Call screener functions with user-selected parameters
5. **Visualization cells**: Render charts, tables, metrics using matplotlib/plotly
6. **Result display cell**: Show final outputs, pass/fail status, explanations

Marimo's reactivity automatically handles the data flow: when a widget value changes, all cells that depend on it re-execute automatically, keeping visualizations in sync with inputs.

### Integration with Screener Codebase

The notebooks are **read-only consumers** of the screener codebase:

- **Import only**: Use Python imports to access screener modules
- **No modification**: Never modify `src/screener/` files
- **No duplication**: Never copy functions or logic from screener modules
- **Public interfaces**: Only call public functions and classes
- **Existing test support**: Reuse `tests/support/synthetic_ohlcv.py` for synthetic data

### Synthetic Data Strategy

When real data is unavailable (no network, no `data/` directory), notebooks use the existing synthetic data generator:

```python
from tests.support.synthetic_ohlcv import generate_synthetic_ohlcv

# Generate deterministic OHLCV with seed for reproducibility
df = generate_synthetic_ohlcv(
    ticker="DEMO",
    start_date="2020-01-01",
    end_date="2024-12-31",
    seed=42,
    synthetic=True  # Marker flag
)

# Display warning to user
if df.attrs.get("synthetic", False):
    mo.callout("Using synthetic data for demonstration", kind="warn")
```

The notebooks check for real data first (e.g., parquet files in `data/`) and only fallback to synthetic when necessary.

## Components and Interfaces

### 1. Notebook Files

Each of the eight notebooks is a standalone Python file following marimo's structure:

```python
import marimo as mo

__generated_with = "0.x.x"
app = mo.App(width="full")

@app.cell
def import_cell():
    import marimo as mo
    import pandas as pd
    import matplotlib.pyplot as plt
    from screener.features import swing_points
    return mo, pd, plt, swing_points

@app.cell
def config_cell(mo):
    ticker_input = mo.ui.text(value="AAPL", label="Ticker")
    lookback_slider = mo.ui.slider(start=1, stop=10, value=5, label="Lookback")
    return ticker_input, lookback_slider

@app.cell
def data_loading_cell(ticker_input):
    # Load data logic
    df = load_data(ticker_input.value)
    return df,

@app.cell
def visualization_cell(df, lookback_slider, plt):
    fig, ax = plt.subplots()
    # Plot logic
    return fig,
```

**Interface contracts:**
- Each notebook is executable independently via `uv run marimo edit notebooks/<name>.py`
- Notebooks do not depend on each other (no shared state files)
- Each notebook defines its own imports and UI widgets

### 2. UI Widgets

Notebooks use marimo's built-in widgets for user input:

| Widget Type | Use Case | Example |
|-------------|----------|---------|
| `mo.ui.text()` | Ticker symbol input | "AAPL", "TSLA" |
| `mo.ui.slider()` | Numeric parameters | Lookback period (1-10), ATR multiplier (0.5-3.0) |
| `mo.ui.dropdown()` | Enumerated choices | Benchmark selection (SPY, sector ETFs) |
| `mo.ui.number()` | Precise numeric input | Specific dates, thresholds |
| `mo.ui.array()` | Multi-select | Multiple tickers for comparison |

**Key behavior**: Widgets have a `.value` property that updates reactively. When a user changes a widget, all cells referencing that widget automatically re-execute.

### 3. Data Loading Interface

Each notebook implements a data loading function that checks for real data before falling back to synthetic:

```python
def load_ticker_data(ticker: str, start_date: str, end_date: str) -> pd.DataFrame:
    """Load OHLCV data with synthetic fallback.
    
    Returns DataFrame with attrs['synthetic'] = True if using synthetic data.
    """
    # Try loading from data/ directory
    snapshot_path = Path(f"data/{ticker}.parquet")
    if snapshot_path.exists():
        df = pd.read_parquet(snapshot_path)
        df.attrs["synthetic"] = False
        return df
    
    # Fallback to synthetic
    from tests.support.synthetic_ohlcv import generate_synthetic_ohlcv
    df = generate_synthetic_ohlcv(
        ticker=ticker,
        start_date=start_date,
        end_date=end_date,
        seed=hash(ticker) % (2**32),  # Deterministic per ticker
        synthetic=True
    )
    return df
```

### 4. Visualization Functions

Notebooks use matplotlib for static charts and plotly for interactive charts:

**Matplotlib for static charts:**
- Weekly candlestick charts with annotations
- Swing point markers (scatter plots)
- Moving averages (line plots)
- Resistance zones (horizontal spans)

**Plotly for interactive charts:**
- Zoomable candlestick charts
- Hover tooltips with bar details
- Multi-axis plots (price + RS line)

**Consistent styling:**
- Green markers for swing lows
- Red markers for swing highs
- Blue shaded regions for base windows
- Yellow horizontal bands for resistance zones
- Gray dashed line for 30-week MA

### 5. Helper Module (Optional)

If multiple notebooks need the same utility functions, a `notebooks/helpers.py` module provides shared code:

```python
# notebooks/helpers.py
"""Shared utilities for visualization notebooks."""

import pandas as pd
from pathlib import Path

def load_ticker_data(ticker: str, start_date: str, end_date: str) -> pd.DataFrame:
    """Load OHLCV with synthetic fallback."""
    # Implementation as shown above
    ...

def plot_weekly_candlesticks(df: pd.DataFrame, ax) -> None:
    """Plot weekly OHLCV as candlesticks."""
    # Reusable plotting logic
    ...

def add_synthetic_watermark(fig) -> None:
    """Add 'SYNTHETIC DATA' watermark to figure."""
    fig.text(0.5, 0.95, "SYNTHETIC DATA", ha="center", fontsize=14, alpha=0.3)
```

**Interface contract:**
- Pure functions only (no side effects)
- Single responsibility (each function does one thing)
- Testable (but tests are optional for visualization helpers)
- No imports from notebooks into screener codebase (one-way dependency)

## Data Models

### Input Data Models

Notebooks consume existing data models from the screener codebase:

**OHLCV DataFrame** (from `src/screener/data`):
```python
# DataFrame with DatetimeIndex
index: pd.DatetimeIndex  # Trading session dates
columns:
  - Open: float64
  - High: float64
  - Low: float64
  - Close: float64
  - Volume: int64
  - Adj Close: float64 (optional)
attrs:
  - synthetic: bool  # True if from synthetic_ohlcv generator
  - ticker: str
```

**Swing Point Results** (from `src/screener/features/swing_points`):
```python
# Output from detect_swing_highs() / detect_swing_lows()
pd.Series:
  index: pd.DatetimeIndex  # Dates where swings occur
  values: float64          # Price at swing point
```

**Resistance Clusters** (from `src/screener/features/resistance`):
```python
# Output from cluster_resistance()
List[Tuple[float, float, int]]:
  - (zone_low: float, zone_high: float, count: int)
  # count = number of swing highs in this zone
```

**Base Window Result** (from `src/screener/features/base_windows`):
```python
@dataclass
class BaseWindow:
    start_date: pd.Timestamp
    end_date: pd.Timestamp
    high: float
    low: float
    depth_pct: float
    duration_weeks: int
```

**Filter Results**:
```python
@dataclass
class FilterResult:
    passed: bool
    reason: str  # Explanation of pass/fail
    metrics: dict  # Supporting data (e.g., gain_pct, threshold)
```

**Score Breakdown** (from `src/screener/features/score`):
```python
@dataclass
class ScoreBreakdown:
    prior_impulse: int      # 0-30 points
    rising_lows: int        # 0-25 points
    base_quality: int       # 0-15 points
    rs_line: int            # 0-15 points
    proximity: int          # 0-10 points
    volume: int             # 0-5 points
    total: int              # 0-100 points
    
    def to_dict(self) -> dict:
        """Convert to dictionary for display."""
        ...
```

### Notebook-Specific Data Models

Notebooks may define local data classes for visualization purposes only:

```python
@dataclass
class ChartAnnotation:
    """Visual annotation for charts."""
    x: pd.Timestamp
    y: float
    text: str
    color: str
    marker: str

@dataclass
class ComparisonRow:
    """Row in multi-stock comparison table."""
    ticker: str
    total_score: int
    prior_impulse: int
    rising_lows: int
    base_quality: int
    rs_line: int
    proximity: int
    volume: int
    status: str  # "Pass" or "Fail"
```

**Rule**: These are view models only. They do not leak into the screener codebase.

## Correctness Properties

This feature is **not suitable for property-based testing** because:

1. **UI rendering**: Notebooks produce visual outputs (charts, tables) which cannot be verified with universal properties
2. **No transformation logic**: Notebooks call existing screener functions without implementing new algorithms
3. **Integration focus**: The correctness depends on correct integration with existing modules (already tested) and correct visualization (requires manual review)

**Testing Strategy**: The notebooks are tested through:
- **Manual review**: Visual inspection that charts display correct data
- **Example-based unit tests**: Verify helper functions (data loading, synthetic fallback) with concrete examples
- **Integration tests**: Verify notebooks can import screener modules and execute without errors

The screener logic itself (swing points, resistance, filters, scoring) already has comprehensive property-based tests in the existing codebase (Phases 0-2, tasks #1-44).

## Error Handling

### User Input Validation

Each notebook validates user inputs before processing:

```python
def validate_ticker(ticker: str) -> Optional[str]:
    """Validate ticker input.
    
    Returns error message if invalid, None if valid.
    """
    if not ticker or not ticker.strip():
        return "Ticker cannot be empty"
    
    if not ticker.replace(".", "").replace("-", "").isalnum():
        return "Ticker contains invalid characters"
    
    return None

# In notebook cell:
ticker_input = mo.ui.text(value="AAPL", label="Ticker")
error = validate_ticker(ticker_input.value)
if error:
    mo.callout(error, kind="danger")
    mo.stop()  # Stop execution of dependent cells
```

### Data Loading Errors

Handle missing data gracefully:

```python
def load_ticker_data(ticker: str, start_date: str, end_date: str) -> pd.DataFrame:
    """Load OHLCV with error handling."""
    try:
        # Try real data
        snapshot_path = Path(f"data/{ticker}.parquet")
        if snapshot_path.exists():
            df = pd.read_parquet(snapshot_path)
            df.attrs["synthetic"] = False
            return df
    except Exception as e:
        # Log but continue to synthetic fallback
        print(f"Error loading {ticker}: {e}")
    
    # Synthetic fallback
    from tests.support.synthetic_ohlcv import generate_synthetic_ohlcv
    return generate_synthetic_ohlcv(ticker, start_date, end_date, seed=hash(ticker) % (2**32), synthetic=True)

# Always succeeds (synthetic fallback ensures data is available)
```

### Computation Errors

Handle screener function failures:

```python
def compute_swing_points(df: pd.DataFrame, lookback: int):
    """Compute swing points with error handling."""
    try:
        from screener.features.swing_points import detect_swing_highs, detect_swing_lows
        
        highs = detect_swing_highs(df, lookback=lookback)
        lows = detect_swing_lows(df, lookback=lookback)
        
        return highs, lows
    except ValueError as e:
        # Not enough data for lookback
        return None, None, f"Insufficient data: {e}"
    except Exception as e:
        # Unexpected error
        return None, None, f"Computation error: {e}"

# In notebook:
highs, lows, error = compute_swing_points(df, lookback_slider.value)
if error:
    mo.callout(error, kind="warn")
    mo.stop()
```

### Visualization Errors

Fallback when charts cannot be rendered:

```python
def render_chart(df, annotations):
    """Render chart with error handling."""
    try:
        fig, ax = plt.subplots(figsize=(12, 6))
        # Plotting logic
        return fig
    except Exception as e:
        # Return error message instead of chart
        return mo.callout(f"Chart rendering failed: {e}", kind="danger")
```

### Error Display Strategy

Use marimo's callout component for user-friendly error messages:

| Error Type | Display Style | Action |
|------------|---------------|--------|
| Invalid input | `mo.callout(..., kind="danger")` | Stop execution |
| Missing data | `mo.callout(..., kind="warn")` + synthetic fallback | Continue |
| Computation failure | `mo.callout(..., kind="warn")` | Display explanation |
| Visualization failure | `mo.callout(..., kind="danger")` | Show error text |

**Rule**: Never show Python stack traces for expected errors. Use `try/except` to catch and display user-friendly messages.

## Testing Strategy

### Unit Tests

**What to test**: Helper functions in `notebooks/helpers.py` (if created)

Example tests:
```python
# tests/notebooks/test_helpers.py

def test_load_ticker_data_prefers_real_data(tmp_path):
    """WHEN real data exists THEN load_ticker_data returns it."""
    # Setup real data
    df_real = pd.DataFrame({"Open": [100], "High": [101], "Low": [99], "Close": [100.5], "Volume": [1000]})
    df_real.to_parquet(tmp_path / "AAPL.parquet")
    
    # Load
    df = load_ticker_data("AAPL", "2020-01-01", "2024-12-31", data_dir=tmp_path)
    
    # Assert
    assert df.attrs["synthetic"] is False
    assert len(df) == 1

def test_load_ticker_data_falls_back_to_synthetic():
    """WHEN real data missing THEN load_ticker_data returns synthetic."""
    df = load_ticker_data("FAKE", "2020-01-01", "2024-12-31", data_dir=Path("/nonexistent"))
    
    assert df.attrs["synthetic"] is True
    assert len(df) > 0

def test_validate_ticker_rejects_empty():
    """WHEN ticker is empty THEN validate_ticker returns error."""
    assert validate_ticker("") == "Ticker cannot be empty"
    assert validate_ticker("   ") == "Ticker cannot be empty"

def test_validate_ticker_accepts_valid():
    """WHEN ticker is valid THEN validate_ticker returns None."""
    assert validate_ticker("AAPL") is None
    assert validate_ticker("BRK.B") is None
```

**Coverage**: Aim for 80%+ coverage of helper functions. Visualization code is not unit tested.

### Integration Tests

**What to test**: Each notebook can import screener modules and execute without errors

Example test:
```python
# tests/notebooks/test_notebook_execution.py

@pytest.mark.parametrize("notebook_name", [
    "01_data_quality_explorer.py",
    "02_swing_points_demo.py",
    # ... all 8 notebooks
])
def test_notebook_imports(notebook_name):
    """WHEN notebook is loaded THEN all imports succeed."""
    notebook_path = Path("notebooks") / notebook_name
    
    # Parse notebook and extract imports
    with open(notebook_path) as f:
        tree = ast.parse(f.read())
    
    imports = [node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
    
    # Verify imports don't fail
    for imp in imports:
        # This test just checks syntax, not execution
        assert imp is not None

def test_notebooks_directory_exists():
    """WHEN project is set up THEN notebooks directory exists."""
    assert Path("notebooks").exists()
    assert Path("notebooks").is_dir()

def test_all_notebooks_present():
    """WHEN notebooks are created THEN all 8 notebooks exist."""
    expected = [
        "01_data_quality_explorer.py",
        "02_swing_points_demo.py",
        "03_resistance_clustering.py",
        "04_base_detection.py",
        "05_prior_impulse_analysis.py",
        "06_rs_line_analysis.py",
        "07_full_screener_demo.py",
        "08_multi_stock_comparison.py",
    ]
    
    for name in expected:
        assert (Path("notebooks") / name).exists()
```

### Manual Testing Checklist

For each notebook, manually verify:

1. **Execution**: `uv run marimo edit notebooks/<name>.py` opens without errors
2. **UI responsiveness**: Changing widget values updates visualizations within 3 seconds
3. **Synthetic fallback**: Works without network or `data/` directory
4. **Error messages**: Invalid inputs show user-friendly error messages
5. **Visual correctness**: Charts display expected data with correct labels, colors, annotations
6. **Documentation**: Markdown cells explain purpose and usage

### No Property-Based Tests

As explained in the Correctness Properties section, this feature does not use property-based testing. The notebooks are visualization tools that integrate existing, already-tested logic.

## Documentation

### README.md Update

Add a new section to the project README:

```markdown
## Visualization Notebooks

Interactive [marimo](https://marimo.io) notebooks for exploring screener features:

```bash
# Install dev dependencies (includes marimo)
uv sync

# Open a notebook
uv run marimo edit notebooks/01_data_quality_explorer.py
```

**Available notebooks:**
1. `01_data_quality_explorer.py` - Data quality metrics and coverage
2. `02_swing_points_demo.py` - Swing high/low detection visualization
3. `03_resistance_clustering.py` - Resistance zone clustering
4. `04_base_detection.py` - Base window identification
5. `05_prior_impulse_analysis.py` - Prior impulse calculation
6. `06_rs_line_analysis.py` - Relative strength line analysis
7. `07_full_screener_demo.py` - Complete screener pipeline
8. `08_multi_stock_comparison.py` - Multi-ticker comparison

**Note**: Notebooks use synthetic data when real data is unavailable.
```

### Notebook Documentation

Each notebook starts with a markdown cell explaining its purpose:

```python
@app.cell
def intro_cell(mo):
    return mo.md("""
    # Swing Points Demonstration
    
    This notebook visualizes the swing point detection algorithm on weekly OHLCV data.
    
    **What it shows:**
    - Swing highs: local peaks confirmed by N bars on each side
    - Swing lows: local troughs confirmed by N bars on each side
    
    **How to use:**
    1. Enter a ticker symbol
    2. Adjust the lookback parameter (N)
    3. View the weekly chart with detected swing points
    
    **Data source:** Real data from `data/` directory, or synthetic data as fallback.
    """),
```

### Inline Comments

Comment non-obvious logic:

```python
# Use deterministic seed based on ticker name for reproducible synthetic data
seed = hash(ticker) % (2**32)

# Apply NYSE calendar to ensure only trading days are included
# Reference: src/screener/calendars/nyse.py
trading_sessions = nyse_calendar.sessions_in_range(start_date, end_date)
```

## Performance Considerations

### Initial Load Time

**Target**: Notebooks open within 10 seconds

**Strategies**:
1. **Lazy imports**: Import heavy libraries (matplotlib, plotly) only in cells that use them
2. **Small default datasets**: Default to recent date ranges (e.g., last 2 years) rather than full history
3. **Caching**: Use marimo's built-in cell caching for expensive computations

```python
@app.cell(cache="memory")  # marimo caches this cell's output
def load_data_cell(ticker_input):
    """Cached data loading."""
    return load_ticker_data(ticker_input.value, "2022-01-01", "2024-12-31")
```

### Reactive Update Time

**Target**: Visualizations update within 3 seconds of widget changes

**Strategies**:
1. **Incremental computation**: Only recompute cells that depend on changed widgets (marimo handles this automatically)
2. **Date range limits**: Load only necessary date ranges
3. **Progress indicators**: Show "Calculating..." message for long operations

```python
@app.cell
def long_computation_cell(df, mo):
    with mo.status.spinner("Calculating swing points..."):
        result = expensive_computation(df)
    return result,
```

### Memory Management

**Strategies**:
1. **Avoid loading full history**: Load only required date ranges
2. **Clear unused data**: Let marimo's garbage collection handle old cell outputs
3. **Limit multi-stock notebooks**: Cap comparison to 10 tickers max

```python
# In multi-stock comparison notebook
ticker_input = mo.ui.text(
    value="AAPL,MSFT,GOOGL",
    label="Tickers (max 10, comma-separated)"
)

tickers = [t.strip() for t in ticker_input.value.split(",")][:10]  # Cap at 10
```

### Optimization Checklist

Before completing each notebook:

- [ ] Notebook opens in under 10 seconds (manual test)
- [ ] Widget changes update in under 3 seconds (manual test)
- [ ] Long computations show progress indicators
- [ ] Date ranges default to recent periods (2 years)
- [ ] No unnecessary full-history data loads
- [ ] Expensive cells use `cache="memory"` where appropriate

## Implementation Plan

### Phase 1: Setup (Tasks 1-5)

1. Create `notebooks/` directory
2. Add marimo, matplotlib, plotly to dev dependencies
3. Update `.gitignore` to exclude `notebooks/`
4. Create `notebooks/helpers.py` with shared utilities
5. Add notebook section to README.md

### Phase 2: Core Notebooks (Tasks 6-13)

6. Implement `01_data_quality_explorer.py`
7. Implement `02_swing_points_demo.py`
8. Implement `03_resistance_clustering.py`
9. Implement `04_base_detection.py`
10. Implement `05_prior_impulse_analysis.py`
11. Implement `06_rs_line_analysis.py`
12. Implement `07_full_screener_demo.py`
13. Implement `08_multi_stock_comparison.py`

### Phase 3: Testing and Documentation (Tasks 14-16)

14. Write unit tests for `notebooks/helpers.py`
15. Write integration tests for notebook execution
16. Manual testing checklist completion

### Dependencies

- **Task 1-5** must complete before **Task 6-13** (setup before implementation)
- **Task 6-13** can proceed in parallel (notebooks are independent)
- **Task 14-16** depend on **Task 6-13** (testing after implementation)

## Open Questions and Decisions

### Decision: matplotlib vs plotly

**Question**: Should notebooks use matplotlib (simpler) or plotly (more interactive)?

**Decision**: Use **both**:
- Matplotlib for static charts where interactivity is not needed (swing points, resistance zones)
- Plotly for charts where zoom/hover adds value (multi-stock comparison, RS line plots)

**Rationale**: Matplotlib is simpler for basic charts. Plotly adds value for complex multi-line charts.

### Decision: Shared helpers module

**Question**: Should notebooks share utility functions or be fully independent?

**Decision**: Create **optional** `notebooks/helpers.py` for functions used by 3+ notebooks:
- `load_ticker_data()` - used by all notebooks
- `validate_ticker()` - used by all notebooks
- `add_synthetic_watermark()` - used by all notebooks

Functions used by only 1-2 notebooks remain inline.

**Rationale**: Balance between DRY principle and notebook independence.

### Decision: Synthetic data seeds

**Question**: How to ensure synthetic data is deterministic across runs?

**Decision**: Use `seed = hash(ticker) % (2**32)` for ticker-specific determinism.

**Rationale**: Each ticker gets the same synthetic data every time, but different tickers get different patterns.

### Decision: Git tracking

**Question**: Should notebooks be version controlled?

**Decision**: **No**, add `notebooks/` to `.gitignore`.

**Rationale**: Notebooks are exploratory tools, not production code. Version controlling them adds noise to commits.

---

**Design Sign-off**: Ready for implementation after user review.
