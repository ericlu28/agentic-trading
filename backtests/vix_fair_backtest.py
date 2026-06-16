#!/usr/bin/env python3
"""
Is VIX fear-timing actually better, holding TOTAL DOLLARS EQUAL?  (BUY ONLY)
===========================================================================

The earlier backtest showed the "DCA + $2000 VIX bonus" plan with a higher ROI
than plain $20/day DCA -- but that comparison was unfair: the bonus plan simply
invested far MORE money, and invested it specifically during crashes. A high ROI
is almost guaranteed for cash deployed at market bottoms. That conflates two
different questions:
      (a) is fear-TIMING good?   vs   (b) is investing MORE at lows good?

This script isolates question (a) by holding TOTAL DOLLARS INVESTED EQUAL across
the plans. The only thing that varies is WHEN the same pool of money goes in.

Plan A  -- THE STRATEGY:   $20/day + $2000 on each day VIX close >= 28.
We measure its exact total contribution, then build two equal-dollar benchmarks:

Plan B  -- FLAT (exact match):  the SAME total dollars as Plan A, spread evenly
           across every trading day as one larger flat daily amount. No bonus.
           This is the optimistic timing test: it pretends the bonus cash needed
           no waiting -- it was simply invested steadily instead of in spikes.

Plan C  -- RESERVE (realistic):  you commit the same total budget up front, but
           the bonus portion sits in a cash reserve earning RESERVE_APY until a
           VIX>=28 day deploys $2000 of it. This charges the real opportunity
           cost of holding 'dry powder' idle while waiting for fear. The base
           $20/day still flows daily. If the reserve is exhausted, bonuses stop.

Fair metric: because all three end with (near-)equal dollars invested, you can
compare FINAL VALUE directly, and ROI confirms it. If Plan A doesn't clearly
beat B and C, then fear-timing added little beyond 'deploy more capital.'

Dividends reinvested. Buys at the open. Research tool, NOT investment advice.

Requirements:  pip install yfinance pandas numpy
Run:           python vix_fair_backtest.py
"""

import sys
import numpy as np
import pandas as pd

# ----------------------------------------------------------------------
# Parameters
# ----------------------------------------------------------------------
DAILY_AMOUNT = 20.0       # base DCA, every trading day, all plans
BONUS_AMOUNT = 2000.0     # Plan A extra buy on each VIX>=VIX_LEVEL day
VIX_LEVEL    = 28.0
RESERVE_APY  = 0.04       # Plan C: annual yield on idle reserve cash (e.g. 4% HYSA/T-bills)
START_DATE   = "2010-09-09"
END_DATE     = None

VIX_TICKER = "^VIX"
VOO_TICKER = "VOO"


def fetch_data():
    try:
        import yfinance as yf
    except ImportError:
        sys.exit("Missing dependency. Run:  pip install yfinance pandas numpy")

    print(f"Downloading {VOO_TICKER} and {VIX_TICKER} ...")
    voo = yf.download(VOO_TICKER, start=START_DATE, end=END_DATE,
                      auto_adjust=False, progress=False)
    vix = yf.download(VIX_TICKER, start=START_DATE, end=END_DATE,
                      auto_adjust=False, progress=False)
    if voo.empty or vix.empty:
        sys.exit("No data returned. Check your internet connection or tickers.")

    def col(df, name):
        if isinstance(df.columns, pd.MultiIndex):
            return df[name].iloc[:, 0]
        return df[name]

    data = pd.DataFrame({
        "voo_open":  col(voo, "Open"),
        "voo_close": col(voo, "Close"),
        "voo_adj":   col(voo, "Adj Close"),
        "vix_close": col(vix, "Close"),
    }).dropna()

    adj_ret = data["voo_adj"].pct_change()
    raw_ret = data["voo_close"].pct_change()
    data["div_factor"] = ((1 + adj_ret) / (1 + raw_ret)).fillna(1.0)
    return data


def plan_a_strategy(data):
    """$20/day + $2000 on each VIX>=VIX_LEVEL day. Returns curve + total contributed + bonus day count."""
    shares = 0.0
    contributed = 0.0
    bonus_days = 0
    rows = []
    for date in data.index:
        r = data.loc[date]
        op, cl, vix_c, dvf = float(r["voo_open"]), float(r["voo_close"]), float(r["vix_close"]), float(r["div_factor"])
        if shares > 0:
            shares *= dvf
        shares += DAILY_AMOUNT / op
        contributed += DAILY_AMOUNT
        if vix_c >= VIX_LEVEL:
            shares += BONUS_AMOUNT / op
            contributed += BONUS_AMOUNT
            bonus_days += 1
        rows.append((date, shares * cl, contributed))
    curve = pd.DataFrame(rows, columns=["date", "equity", "contributed"]).set_index("date")
    return curve, contributed, bonus_days


def plan_b_flat(data, total_dollars):
    """Spread total_dollars evenly across every trading day (no bonus). Exact-match benchmark."""
    n_days = len(data)
    flat_daily = total_dollars / n_days
    shares = 0.0
    contributed = 0.0
    rows = []
    for date in data.index:
        r = data.loc[date]
        op, cl, dvf = float(r["voo_open"]), float(r["voo_close"]), float(r["div_factor"])
        if shares > 0:
            shares *= dvf
        shares += flat_daily / op
        contributed += flat_daily
        rows.append((date, shares * cl, contributed))
    curve = pd.DataFrame(rows, columns=["date", "equity", "contributed"]).set_index("date")
    return curve, flat_daily


def plan_c_reserve(data, bonus_days_count):
    """
    Realistic 'dry powder' model. Up-front budget = (total $20/day) + reserve for
    the SAME number of $2000 bonuses Plan A used. Base $20/day flows daily; the
    reserve sits earning RESERVE_APY and deploys $2000 on each VIX>=VIX_LEVEL day
    until exhausted. Charges the opportunity cost of idle cash.
    """
    n_days = len(data)
    reserve = BONUS_AMOUNT * bonus_days_count   # same dry powder Plan A effectively used
    daily_yield = (1 + RESERVE_APY) ** (1 / 252) - 1

    shares = 0.0
    contributed_to_voo = 0.0
    rows = []
    for date in data.index:
        r = data.loc[date]
        op, cl, vix_c, dvf = float(r["voo_open"]), float(r["voo_close"]), float(r["vix_close"]), float(r["div_factor"])
        # reserve earns yield while idle
        reserve *= (1 + daily_yield)
        if shares > 0:
            shares *= dvf
        # base daily
        shares += DAILY_AMOUNT / op
        contributed_to_voo += DAILY_AMOUNT
        # deploy from reserve on fear days
        if vix_c >= VIX_LEVEL and reserve >= BONUS_AMOUNT:
            shares += BONUS_AMOUNT / op
            reserve -= BONUS_AMOUNT
            contributed_to_voo += BONUS_AMOUNT
        equity = shares * cl + reserve   # leftover reserve still counts as your money
        rows.append((date, equity, contributed_to_voo, reserve))
    curve = pd.DataFrame(rows, columns=["date", "equity", "contributed", "reserve"]).set_index("date")
    return curve


def summarize(curve, label, invested_override=None):
    final = curve["equity"].iloc[-1]
    invested = invested_override if invested_override is not None else curve["contributed"].iloc[-1]
    roi = final / invested - 1
    years = (curve.index[-1] - curve.index[0]).days / 365.25
    cagr = (final / invested) ** (1 / years) - 1 if years > 0 else float("nan")
    return {"label": label, "final": final, "invested": invested, "roi": roi, "cagr": cagr}


def fmt(s):
    return (f"{s['label']:<34} "
            f"invested=${s['invested']:>11,.0f}   "
            f"final=${s['final']:>13,.0f}   "
            f"ROI={s['roi']*100:>7.1f}%   "
            f"ROI-CAGR={s['cagr']*100:>5.2f}%")


def main():
    data = fetch_data()
    print(f"Loaded {len(data)} trading days: {data.index[0].date()} -> {data.index[-1].date()}\n")

    a_curve, a_total, bonus_days = plan_a_strategy(data)
    b_curve, flat_daily = plan_b_flat(data, a_total)
    c_curve = plan_c_reserve(data, bonus_days)

    print("=" * 122)
    print("EQUAL-DOLLAR FAIR TEST: does timing the same money to VIX>=%.0f beat spreading it evenly?" % VIX_LEVEL)
    print("=" * 122)
    print(fmt(summarize(a_curve, "A) $20/day + $2000 per VIX spike")))
    print(fmt(summarize(b_curve, "B) FLAT: same $ spread evenly")))
    print(fmt(summarize(c_curve, "C) RESERVE: dry powder @ %.0f%% APY" % (RESERVE_APY*100))))
    print()
    print(f"Plan A used the $2000 bonus on {bonus_days} days.")
    print(f"Plan B equivalent flat contribution: ${flat_daily:,.2f}/day (vs the $20 base).")
    print(f"Plan C leftover reserve at end: ${c_curve['reserve'].iloc[-1]:,.0f} "
          f"(included in its final value).")
    print()
    print("HOW TO READ THIS:")
    print("  All three deploy ~the same total dollars, so FINAL VALUE is directly comparable.")
    print("  * A > B and A > C  ->  fear-TIMING genuinely added value beyond deploying capital.")
    print("  * A ~= B           ->  timing was a wash; the earlier 'edge' was just more money in.")
    print("  * B > A            ->  spreading evenly actually beat waiting for spikes.")
    print("  Plan B is the optimistic case (no cost to hold dry powder); Plan C is realistic")
    print("  (idle reserve earns only %.0f%%). The honest answer usually sits between B and C." % (RESERVE_APY*100))
    print()
    print("-" * 122)
    print("NOTE: Dividends reinvested. Ignores trading costs, slippage, taxes. Research tool,")
    print("not investment advice. Past performance does not predict future results.")
    print("-" * 122)


if __name__ == "__main__":
    main()