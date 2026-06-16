#!/usr/bin/env python3
"""
VIX fear-timing on SSO (2x leveraged S&P 500), TOTAL DOLLARS EQUAL.  (BUY ONLY)
==============================================================================

*** LEVERAGE WARNING ***
SSO is a 2x DAILY-leveraged ETF. It resets leverage every day, so over periods
longer than a day its return is NOT 2x the S&P's return -- volatility ("beta")
decay erodes it, and in choppy flat markets it can lose value even when the
index goes nowhere. Drawdowns are roughly double the index: SSO fell ~80% in
the 2008-09 bear market (which IS included in this backtest -- SSO launched
June 2006). This strategy's VIX bonus buys INTO high volatility, which is exactly
when daily-leverage decay and gap-down risk are worst. Treat the upside numbers
with heavy skepticism and the downside (max drawdown / 2008 behavior) as the
real story. Leveraged ETFs are generally intended as short-term tools, not
buy-and-hold vehicles. This is research, NOT investment advice.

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
START_DATE   = "2006-06-21"  # SSO inception -- includes the 2008 crash (good: worst case is IN the data)
END_DATE     = None

VIX_TICKER = "^VIX"
SSO_TICKER = "SSO"


def fetch_data():
    try:
        import yfinance as yf
    except ImportError:
        sys.exit("Missing dependency. Run:  pip install yfinance pandas numpy")

    print(f"Downloading {SSO_TICKER} and {VIX_TICKER} ...")
    sso = yf.download(SSO_TICKER, start=START_DATE, end=END_DATE,
                      auto_adjust=False, progress=False)
    vix = yf.download(VIX_TICKER, start=START_DATE, end=END_DATE,
                      auto_adjust=False, progress=False)
    if sso.empty or vix.empty:
        sys.exit("No data returned. Check your internet connection or tickers.")

    def col(df, name):
        if isinstance(df.columns, pd.MultiIndex):
            return df[name].iloc[:, 0]
        return df[name]

    data = pd.DataFrame({
        "sso_open":  col(sso, "Open"),
        "sso_close": col(sso, "Close"),
        "sso_adj":   col(sso, "Adj Close"),
        "vix_close": col(vix, "Close"),
    }).dropna()

    adj_ret = data["sso_adj"].pct_change()
    raw_ret = data["sso_close"].pct_change()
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
        op, cl, vix_c, dvf = float(r["sso_open"]), float(r["sso_close"]), float(r["vix_close"]), float(r["div_factor"])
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
        op, cl, dvf = float(r["sso_open"]), float(r["sso_close"]), float(r["div_factor"])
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
        op, cl, vix_c, dvf = float(r["sso_open"]), float(r["sso_close"]), float(r["vix_close"]), float(r["div_factor"])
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

    # Max drawdown on the equity curve. Because contributions flow in over time,
    # we measure drawdown of equity against its own running peak -- this captures
    # how deep an account value fell from a prior high, the pain you'd actually feel.
    eq = curve["equity"]
    running_max = eq.cummax()
    dd = (eq / running_max - 1.0)
    max_dd = dd.min()

    return {"label": label, "final": final, "invested": invested,
            "roi": roi, "cagr": cagr, "max_dd": max_dd}


def fmt(s):
    return (f"{s['label']:<34} "
            f"invested=${s['invested']:>11,.0f}   "
            f"final=${s['final']:>13,.0f}   "
            f"ROI={s['roi']*100:>7.1f}%   "
            f"ROI-CAGR={s['cagr']*100:>5.2f}%   "
            f"maxDD={s['max_dd']*100:>7.1f}%")


def main():
    data = fetch_data()
    print(f"Loaded {len(data)} trading days: {data.index[0].date()} -> {data.index[-1].date()}\n")

    a_curve, a_total, bonus_days = plan_a_strategy(data)
    b_curve, flat_daily = plan_b_flat(data, a_total)
    c_curve = plan_c_reserve(data, bonus_days)

    print("=" * 122)
    print("  LEVERAGE WARNING: SSO is 2x DAILY-leveraged. Returns over >1 day are NOT 2x the index due to")
    print("  volatility decay. Drawdowns are ~2x. Watch the maxDD column -- for a leveraged product that is")
    print("  the number that matters most. The VIX bonus buys into volatility, where decay/gap risk is worst.")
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