#!/usr/bin/env python3
"""
STRESS TEST for the SSO (2x) VIX-bonus strategy: #3 start-date luck + #2 finite capital
========================================================================================

The single 2006-start backtest returned ~2310% (Plan A). That one path walked
straight into the 2008 generational bottom with an effectively infinite wallet.
This script attacks two assumptions that an AGENT does NOT fix -- both are pure
mechanics, not emotion:

  TEST #3  START-DATE DISTRIBUTION
     Re-run the exact strategy starting on every month from inception onward.
     Report the DISTRIBUTION of outcomes (best / median / worst ROI-CAGR), not
     just the one lucky path. If results swing wildly by start month, the headline
     return is largely luck of timing, not a durable edge.

  TEST #2  FINITE BONUS CAPITAL
     The original assumed $2000 was always available across 567 fear days
     (>$1.1M of bonus capital). Real accounts have a finite war chest. Cap the
     bonus pool at BONUS_BUDGET; once drained, bonuses stop firing. Because
     crashes CLUSTER, a finite pool gets exhausted early in a long bear market --
     exactly when the best buys are still coming. Compare capped vs uncapped.

*** SSO is 2x DAILY-leveraged: ~2x drawdowns, volatility decay, NOT buy-and-hold
    intended. 2008 IS in the data (inception June 2006). Research, not advice. ***

Requirements:  pip install yfinance pandas numpy
Run:           python sso_stress_test.py
"""

import sys
import numpy as np
import pandas as pd

# ----------------------------------------------------------------------
# Parameters
# ----------------------------------------------------------------------
DAILY_AMOUNT   = 20.0
BONUS_AMOUNT   = 2000.0
VIX_LEVEL      = 28.0
START_DATE     = "2006-06-21"   # SSO inception (includes 2008)
END_DATE       = None

# Test #2: finite bonus war chest. Try a few sizes to see sensitivity.
BONUS_BUDGETS  = [25_000, 50_000, 100_000, 250_000, None]   # None = unlimited (original)

# Test #3: minimum window length to count a start month (years), so late starts
# with too little history don't distort the distribution.
MIN_YEARS      = 3.0

VIX_TICKER = "^VIX"
SSO_TICKER = "SSO"


def fetch_data():
    try:
        import yfinance as yf
    except ImportError:
        sys.exit("Missing dependency. Run:  pip install yfinance pandas numpy")
    print(f"Downloading {SSO_TICKER} and {VIX_TICKER} ...")
    sso = yf.download(SSO_TICKER, start=START_DATE, end=END_DATE, auto_adjust=False, progress=False)
    vix = yf.download(VIX_TICKER, start=START_DATE, end=END_DATE, auto_adjust=False, progress=False)
    if sso.empty or vix.empty:
        sys.exit("No data returned. Check your internet connection or tickers.")

    def col(df, name):
        if isinstance(df.columns, pd.MultiIndex):
            return df[name].iloc[:, 0]
        return df[name]

    data = pd.DataFrame({
        "open":  col(sso, "Open"),
        "close": col(sso, "Close"),
        "adj":   col(sso, "Adj Close"),
        "vix":   col(vix, "Close"),
    }).dropna()
    adj_ret = data["adj"].pct_change()
    raw_ret = data["close"].pct_change()
    data["div_factor"] = ((1 + adj_ret) / (1 + raw_ret)).fillna(1.0)
    return data


def run_strategy(data, bonus_budget=None):
    """
    Buy-only: $20/day + $2000 on each VIX>=VIX_LEVEL day, UNTIL the bonus pool
    (bonus_budget) is exhausted. bonus_budget=None means unlimited.
    Returns final equity, total contributed, ROI-CAGR, max drawdown, bonuses fired,
    and the date the pool ran dry (if it did).
    """
    shares = 0.0
    contributed = 0.0
    bonuses_fired = 0
    bonus_spent = 0.0
    exhausted_on = None

    eq_series = []
    for date in data.index:
        r = data.loc[date]
        op, cl, vix_c, dvf = float(r["open"]), float(r["close"]), float(r["vix"]), float(r["div_factor"])
        if shares > 0:
            shares *= dvf
        # base daily
        shares += DAILY_AMOUNT / op
        contributed += DAILY_AMOUNT
        # bonus, subject to remaining budget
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
    running_max = eq.cummax()
    max_dd = (eq / running_max - 1).min()
    return {
        "final": final, "contributed": contributed, "cagr": cagr, "max_dd": max_dd,
        "bonuses_fired": bonuses_fired, "exhausted_on": exhausted_on, "years": years,
    }


# ----------------------------------------------------------------------
# TEST #2 -- finite capital
# ----------------------------------------------------------------------
def test_finite_capital(data):
    print("\n" + "=" * 100)
    print("TEST #2 -- FINITE BONUS CAPITAL  (does a realistic war chest change the result?)")
    print("=" * 100)
    print(f"{'Bonus pool':>14} | {'final value':>15} | {'invested':>12} | {'ROI-CAGR':>9} | "
          f"{'maxDD':>8} | {'bonuses':>8} | drained on")
    print("-" * 100)
    for budget in BONUS_BUDGETS:
        res = run_strategy(data, bonus_budget=budget)
        label = "UNLIMITED" if budget is None else f"${budget:,.0f}"
        drained = res["exhausted_on"].date() if res["exhausted_on"] is not None else "(never)"
        print(f"{label:>14} | ${res['final']:>14,.0f} | ${res['contributed']:>11,.0f} | "
              f"{res['cagr']*100:>8.2f}% | {res['max_dd']*100:>7.1f}% | "
              f"{res['bonuses_fired']:>8} | {drained}")
    print("-" * 100)
    print("Read: if a realistic pool (e.g. $25k-$50k) drains early and its ROI-CAGR collapses")
    print("toward plain DCA, the strategy's edge DEPENDED on an unrealistic infinite wallet.")
    print("Crashes cluster, so a finite pool tends to empty in the FIRST big bear market.")


# ----------------------------------------------------------------------
# TEST #3 -- start-date distribution
# ----------------------------------------------------------------------
def test_start_date_distribution(data):
    print("\n" + "=" * 100)
    print("TEST #3 -- START-DATE DISTRIBUTION  (is 17% CAGR durable, or a lucky 2006 start?)")
    print("=" * 100)

    # first trading day of each month as candidate start dates
    month_starts = data.resample("MS").first().index
    results = []
    last_date = data.index[-1]
    for start in month_starts:
        sub = data.loc[data.index >= start]
        if len(sub) < 50:
            continue
        yrs = (sub.index[-1] - sub.index[0]).days / 365.25
        if yrs < MIN_YEARS:
            continue
        # use UNLIMITED bonus here so we isolate start-date effect, not capital effect
        res = run_strategy(sub, bonus_budget=None)
        results.append((start, res["cagr"], res["max_dd"], yrs))

    if not results:
        print("Not enough history for the distribution test.")
        return

    cagrs = np.array([r[1] for r in results])
    dds   = np.array([r[2] for r in results])

    def pct(a, p):
        return np.nanpercentile(a, p)

    print(f"Tested {len(results)} start months (each with >= {MIN_YEARS:.0f} yrs of history), "
          f"unlimited bonus, ROI-CAGR measured to {last_date.date()}:\n")
    print(f"  ROI-CAGR   best : {np.nanmax(cagrs)*100:>7.2f}%")
    print(f"             90th : {pct(cagrs,90)*100:>7.2f}%")
    print(f"             median: {np.nanmedian(cagrs)*100:>6.2f}%")
    print(f"             10th : {pct(cagrs,10)*100:>7.2f}%")
    print(f"             worst: {np.nanmin(cagrs)*100:>7.2f}%")
    print()
    print(f"  max drawdown worst across all starts: {np.nanmin(dds)*100:>6.1f}%")
    print(f"  max drawdown median across all starts: {np.nanmedian(dds)*100:>6.1f}%")
    print()

    # show the best and worst few start months concretely
    results_sorted = sorted(results, key=lambda x: x[1])
    print("  Worst 3 start months:")
    for start, c, dd, yrs in results_sorted[:3]:
        print(f"    {start.date()}  ROI-CAGR {c*100:>7.2f}%   maxDD {dd*100:>6.1f}%   ({yrs:.1f} yrs)")
    print("  Best 3 start months:")
    for start, c, dd, yrs in results_sorted[-3:]:
        print(f"    {start.date()}  ROI-CAGR {c*100:>7.2f}%   maxDD {dd*100:>6.1f}%   ({yrs:.1f} yrs)")
    print("-" * 100)
    print("Read: a wide spread between best and worst (and a median far below the 17% headline)")
    print("means the original result leaned heavily on STARTING in 2006 right before the 2008")
    print("bottom. An agent gets whatever sequence the future actually delivers -- not the lucky one.")
    print("NOTE: later start dates have shorter windows, which itself inflates CAGR variance --")
    print("treat this as directional evidence about timing-dependence, not a precise forecast.")


def main():
    data = fetch_data()
    print(f"Loaded {len(data)} trading days: {data.index[0].date()} -> {data.index[-1].date()}")
    print("\n*** SSO is 2x leveraged. Watch the maxDD columns -- account-equity drawdown UNDERSTATES")
    print("    position-level pain because ongoing contributions cushion the percentage. ***")

    test_finite_capital(data)
    test_start_date_distribution(data)

    print("\n" + "=" * 100)
    print("BOTTOM LINE: Neither of these tests involves emotion -- they bite an automated agent")
    print("exactly as hard as a human. If the edge survives a realistic finite war chest AND a")
    print("range of start dates, it's more likely real. If it collapses under either, the 2310%")
    print("was an artifact of infinite capital + a lucky 2006 start. Research tool, not advice.")
    print("=" * 100)


if __name__ == "__main__":
    main()