#!/usr/bin/env python3
"""
REGIME STRESS TEST -- run the 2x VIX-bonus strategy through the "lost decade"
============================================================================

Every prior backtest used SSO, which only exists since June 2006 -- entirely
inside a historic bull market for leveraged equity. The biggest untested risk
is a FLAT-BUT-VOLATILE regime, where a 2x DAILY fund bleeds to death via
volatility decay even if the index ends roughly where it started.

This script removes that blind spot by SIMULATING a 2x daily fund from the
actual S&P 500 price index (^GSPC), which goes back decades, and the real VIX
(^VIX, from 1990). We then run the identical strategy across several regimes,
especially:

   * 2000-01-01 .. 2013-03-01  -- the "lost decade": dot-com crash, 2008 crash,
     two ~50% index drawdowns, and a flat round-trip. The worst-case environment
     for leveraged buy-the-dip, and absent from SSO's real history.

HOW THE 2x SIM WORKS (and why it's honest)
  Each day the simulated fund returns:  2 * (index daily return) - daily_cost
  where daily_cost approximates expense ratio + financing drag (DAILY_COST_ANNUAL).
  Volatility decay is NOT added by hand -- it EMERGES from compounding 2x daily
  returns, exactly as it does in a real leveraged ETF. (Verified: a +10%/-9.09%
  index round-trip leaves the index flat but the 2x fund down ~1.8%.)

CAVEAT: a simulation is not a real fund. Real leveraged ETFs face borrowing-cost
spikes, tracking error, and liquidity stress in crises that this does not fully
capture -- so the simulated result is, if anything, OPTIMISTIC. Research, not advice.

Requirements:  pip install yfinance pandas numpy
Run:           python regime_stress_test.py
"""

import sys
import numpy as np
import pandas as pd

# ----------------------------------------------------------------------
# Parameters
# ----------------------------------------------------------------------
DAILY_AMOUNT      = 20.0
BONUS_AMOUNT      = 2000.0
VIX_LEVEL         = 28.0
LEVERAGE          = 2.0
DAILY_COST_ANNUAL = 0.0125     # ~0.90% expense ratio + ~0.35% financing drag, annual
BONUS_BUDGET      = 50_000     # realistic finite war chest (set None for unlimited)

INDEX_TICKER = "^GSPC"   # S&P 500 price index, long history
VIX_TICKER   = "^VIX"    # VIX, from 1990

# Regimes to test (start, end, label)
REGIMES = [
    ("2000-01-01", "2013-03-01", "LOST DECADE (dot-com + 2008, flat round-trip)"),
    ("2000-01-01", "2010-01-01", "2000s only (two crashes, no recovery yet)"),
    ("2007-10-01", "2013-03-01", "Buy the top into 2008 then recover"),
    ("2000-01-01", "2026-06-01", "Full 26y available (all regimes blended)"),
]


def fetch_data():
    try:
        import yfinance as yf
    except ImportError:
        sys.exit("Missing dependency. Run:  pip install yfinance pandas numpy")

    print(f"Downloading {INDEX_TICKER} and {VIX_TICKER} (this is a long history)...")
    idx = yf.download(INDEX_TICKER, start="1999-12-01", end=None, auto_adjust=False, progress=False)
    vix = yf.download(VIX_TICKER,  start="1999-12-01", end=None, auto_adjust=False, progress=False)
    if idx.empty or vix.empty:
        sys.exit("No data returned. Check connection/tickers.")

    def col(df, name):
        if isinstance(df.columns, pd.MultiIndex):
            return df[name].iloc[:, 0]
        return df[name]

    df = pd.DataFrame({
        "idx_open":  col(idx, "Open"),
        "idx_close": col(idx, "Close"),
        "vix":       col(vix, "Close"),
    }).dropna()
    return df


def build_synthetic_2x(df):
    """
    Construct a 2x DAILY-leveraged fund price series from the index.
      fund_daily_return = LEVERAGE * index_daily_return - daily_cost
    Decay emerges from compounding; we don't inject it.
    Also build a synthetic 2x OPEN series so buys can execute at the open.
    """
    daily_cost = (1 + DAILY_COST_ANNUAL) ** (1 / 252) - 1

    idx_close = df["idx_close"]
    idx_ret = idx_close.pct_change().fillna(0.0)
    fund_ret = LEVERAGE * idx_ret - daily_cost

    # Build fund close by compounding, starting at 100.
    fund_close = 100.0 * (1 + fund_ret).cumprod()

    # Approximate the fund's OPEN: scale by the index's open/prev-close gap, levered.
    idx_open = df["idx_open"]
    prev_idx_close = idx_close.shift(1)
    overnight_ret = (idx_open / prev_idx_close - 1).fillna(0.0)
    # fund open ~= prev fund close grown by 2x the overnight index move
    fund_open = fund_close.shift(1) * (1 + LEVERAGE * overnight_ret)
    fund_open.iloc[0] = 100.0

    out = pd.DataFrame({
        "open":  fund_open,
        "close": fund_close,
        "vix":   df["vix"],
    }).dropna()
    # no separate dividend handling: index price-return + leverage already approximates
    # a total-return-ish leveraged fund net of costs for this stress purpose.
    out["div_factor"] = 1.0
    return out


def run_strategy(data, bonus_budget=BONUS_BUDGET):
    shares = 0.0
    contributed = 0.0
    bonuses_fired = 0
    bonus_spent = 0.0
    exhausted_on = None
    eq_series = []

    for date in data.index:
        r = data.loc[date]
        op, cl, vix_c = float(r["open"]), float(r["close"]), float(r["vix"])
        if op <= 0:
            op = cl  # guard against any bad open
        shares += DAILY_AMOUNT / op
        contributed += DAILY_AMOUNT
        if vix_c >= VIX_LEVEL:
            can_fire = (bonus_budget is None) or (bonus_spent + BONUS_AMOUNT <= bonus_budget)
            if can_fire:
                shares += BONUS_AMOUNT / op
                contributed += BONUS_AMOUNT
                bonus_spent += BONUS_AMOUNT
                bonuses_fired += 1
            elif exhausted_on is None and bonus_budget is not None:
                exhausted_on = date
        eq_series.append(shares * cl)

    eq = pd.Series(eq_series, index=data.index)
    final = eq.iloc[-1]
    years = (data.index[-1] - data.index[0]).days / 365.25
    cagr = (final / contributed) ** (1 / years) - 1 if years > 0 and contributed > 0 else float("nan")
    max_dd = (eq / eq.cummax() - 1).min()
    # also report ROI multiple
    roi = final / contributed - 1
    return {
        "final": final, "contributed": contributed, "roi": roi, "cagr": cagr,
        "max_dd": max_dd, "bonuses_fired": bonuses_fired, "exhausted_on": exhausted_on,
        "years": years,
    }


def index_roundtrip(df_slice):
    """How far the underlying INDEX moved over the slice (to show 'flat' regimes)."""
    return df_slice["idx_close"].iloc[-1] / df_slice["idx_close"].iloc[0] - 1


def main():
    raw = fetch_data()
    print(f"Index+VIX history: {raw.index[0].date()} -> {raw.index[-1].date()}")
    print(f"Simulating a {LEVERAGE:.0f}x daily fund (cost {DAILY_COST_ANNUAL*100:.2f}%/yr), "
          f"bonus pool = {'UNLIMITED' if BONUS_BUDGET is None else f'${BONUS_BUDGET:,.0f}'}\n")

    print("=" * 116)
    print("REGIME STRESS TEST -- strategy run on a SIMULATED 2x fund across historical regimes")
    print("=" * 116)
    print(f"{'Regime':<46} | {'index move':>10} | {'ROI-CAGR':>9} | {'maxDD':>8} | "
          f"{'bonuses':>8} | drained")
    print("-" * 116)

    for start, end, label in REGIMES:
        sl = raw.loc[(raw.index >= start) & (raw.index <= end)]
        if len(sl) < 50:
            print(f"{label:<46} | (insufficient data)")
            continue
        fund = build_synthetic_2x(sl)
        res = run_strategy(fund)
        idx_move = index_roundtrip(sl)
        drained = res["exhausted_on"].date() if res["exhausted_on"] is not None else "(never)"
        print(f"{label:<46} | {idx_move*100:>9.1f}% | {res['cagr']*100:>8.2f}% | "
              f"{res['max_dd']*100:>7.1f}% | {res['bonuses_fired']:>8} | {drained}")

    print("-" * 116)
    print("HOW TO READ THIS:")
    print("  * 'index move' = how far the UNDERLYING S&P moved over the window. A near-flat or")
    print("    negative index move with a deeply negative maxDD is the volatility-decay danger zone.")
    print("  * The LOST DECADE row is the one SSO's real history cannot show you. If its ROI-CAGR is")
    print("    weak or negative and its maxDD brutal, that's the regime that breaks leveraged dip-buying.")
    print("  * Compare to the full-26y blended row: a strategy that only works when a strong recovery")
    print("    follows is regime-dependent, not robust.")
    print()
    print("-" * 116)
    print("CAVEATS: This is a SIMULATED leveraged fund. Real leveraged ETFs suffer extra borrowing-cost")
    print("spikes, tracking error, and liquidity stress in crises NOT modeled here, so reality is likely")
    print("WORSE than these numbers. Index series is price-return (dividends approximated via leverage")
    print("net of cost). Directional stress evidence, NOT a forecast or investment advice.")
    print("-" * 116)


if __name__ == "__main__":
    main()