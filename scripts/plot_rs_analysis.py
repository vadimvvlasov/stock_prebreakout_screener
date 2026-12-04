"""Generate static RS line analysis chart for a given ticker."""

import sys
from datetime import date, timedelta
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

# Make notebooks/_support importable
project_root = Path(__file__).parent.parent / "notebooks"
sys.path.insert(0, str(project_root))

from _support.helpers import load_ticker_data


def plot_rs_analysis(ticker: str, benchmark: str = "SPY", output_path: str = None):
    """Generate RS line analysis chart.
    
    Args:
        ticker: Stock ticker symbol
        benchmark: Benchmark ticker (default: SPY)
        output_path: Path to save the plot (optional, shows if None)
    """
    # Load data for last 3 years
    end_date = date.today()
    start_date = end_date - timedelta(days=3 * 365)
    
    print(f"Loading data for {ticker} and {benchmark}...")
    ticker_df = load_ticker_data(ticker, start_date, end_date)
    benchmark_df = load_ticker_data(benchmark, start_date, end_date)
    
    if ticker_df is None or benchmark_df is None:
        print("❌ Failed to load data")
        return
    
    # Resample to weekly
    ticker_weekly = ticker_df.resample("W-FRI").agg({
        "Open": "first",
        "High": "max",
        "Low": "min",
        "Close": "last",
        "Volume": "sum",
    })
    benchmark_weekly = benchmark_df.resample("W-FRI").agg({
        "Open": "first",
        "High": "max",
        "Low": "min",
        "Close": "last",
        "Volume": "sum",
    })
    
    # Align dates
    common_dates = ticker_weekly.index.intersection(benchmark_weekly.index)
    ticker_weekly = ticker_weekly.loc[common_dates].dropna()
    benchmark_weekly = benchmark_weekly.loc[common_dates].dropna()
    
    if len(ticker_weekly) < 52:
        print(f"❌ Insufficient data: {len(ticker_weekly)} weeks (need 52)")
        return
    
    print(f"✓ Loaded {len(ticker_weekly)} weeks of data")
    
    # Calculate RS line
    rs_line = ticker_weekly["Close"] / benchmark_weekly["Close"]
    rs_ma_10 = rs_line.rolling(window=10).mean()
    
    # Calculate metrics
    rs_52w_high = rs_line[-52:].max()
    rs_52w_low = rs_line[-52:].min()
    rs_current = rs_line.iloc[-1]
    distance_pct = ((rs_52w_high - rs_current) / rs_52w_high) * 100
    
    # Calculate slope (using last 26 weeks as "base period")
    base_weeks = min(26, len(rs_line))
    log_rs = np.log(rs_line.iloc[-base_weeks:])
    weeks = np.arange(len(log_rs))
    slope = np.polyfit(weeks, log_rs, 1)[0]  # slope in log units per week
    slope_degrees = np.degrees(np.arctan(slope))
    slope_pct_per_week = slope * 100
    
    # Determine pass/fail
    distance_ok = distance_pct <= 10.0
    slope_ok = slope >= 0.0
    bonus = distance_pct <= 5.0
    passed = distance_ok and slope_ok
    
    # Create figure
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 10), sharex=True)
    
    # Top panel: Ticker price
    dates = ticker_weekly.index
    ax1.plot(dates, ticker_weekly["Close"], label=f"{ticker} Price", color="blue", linewidth=2)
    ax1.set_ylabel("Price ($)", fontsize=12, fontweight="bold")
    ax1.set_title(f"{ticker} Price Chart", fontsize=14, fontweight="bold")
    ax1.grid(True, alpha=0.3)
    ax1.legend(loc="upper left", fontsize=11)
    
    # Bottom panel: RS line
    ax2.plot(dates, rs_line, label=f"RS Line ({ticker}/{benchmark})", color="purple", linewidth=2)
    ax2.plot(dates, rs_ma_10, label="10-week MA", color="orange", linewidth=2.5, linestyle="--")
    ax2.axhline(y=rs_52w_high, color="green", linestyle=":", linewidth=2, label="52-week High")
    
    # Highlight current RS level
    ax2.plot(dates[-1], rs_current, 'ro', markersize=10, label="Current RS", zorder=5)
    
    ax2.set_xlabel("Date", fontsize=12, fontweight="bold")
    ax2.set_ylabel("RS Ratio", fontsize=12, fontweight="bold")
    ax2.set_title(f"Relative Strength: {ticker} vs {benchmark}", fontsize=14, fontweight="bold")
    ax2.grid(True, alpha=0.3)
    ax2.legend(loc="upper left", fontsize=11)
    
    plt.tight_layout()
    
    # Print metrics
    print("\n" + "="*60)
    print(f"RS LINE ANALYSIS: {ticker} vs {benchmark}")
    print("="*60)
    print("\n📊 Summary Statistics:")
    print(f"  • Current RS ratio: {rs_current:.4f}")
    print(f"  • 52-week RS high: {rs_52w_high:.4f}")
    print(f"  • 52-week RS low: {rs_52w_low:.4f}")
    print(f"  • RS range: {rs_52w_low:.4f} - {rs_52w_high:.4f}")
    
    print("\n📈 Filter Criteria:")
    distance_status = "✅ PASS" if distance_ok else "❌ FAIL"
    bonus_str = " 🌟 BONUS" if bonus else ""
    print(f"  • Distance from 52-week High: {distance_pct:.2f}% {distance_status}{bonus_str}")
    print("    Threshold: ≤ 10% (bonus if ≤ 5%)")
    
    slope_status = "✅ PASS" if slope_ok else "❌ FAIL"
    print(f"  • RS Slope: {slope_degrees:.2f}° ({slope_pct_per_week:+.4f}% per week) {slope_status}")
    print("    Threshold: ≥ 0.0° (non-negative)")
    
    overall_status = "✅ PASS" if passed else "❌ FAIL"
    print(f"\n🎯 Overall Filter Result: {overall_status}")
    
    if rs_current > 1.0:
        print(f"\n💡 {ticker} is OUTPERFORMING {benchmark} (RS > 1.0)")
    else:
        print(f"\n💡 {ticker} is UNDERPERFORMING {benchmark} (RS < 1.0)")
    
    print("="*60 + "\n")
    
    # Save or show
    if output_path:
        plt.savefig(output_path, dpi=150, bbox_inches="tight")
        print(f"💾 Saved chart to: {output_path}")
    else:
        plt.show()


if __name__ == "__main__":
    ticker = sys.argv[1] if len(sys.argv) > 1 else "AAPL"
    benchmark = sys.argv[2] if len(sys.argv) > 2 else "SPY"
    output = sys.argv[3] if len(sys.argv) > 3 else None
    
    plot_rs_analysis(ticker, benchmark, output)
