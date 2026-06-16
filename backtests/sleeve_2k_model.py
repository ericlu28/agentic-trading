#!/usr/bin/env python3
"""
$2,000 AGENTIC SLEEVE -- scaled to a real, fundable budget with monthly top-ups
===============================================================================

Reality check: earlier backtests deployed hundreds of thousands of dollars
(>$1.1M of bonuses in the unlimited case). Your actual sleeve is $2,000 seed +
$100/month top-ups. This script scales the strategy to THAT budget and compares
several DCA-vs-bonus splits so you can pick one.

Mechanics modelled honestly for a small, cash-constrained account:
  * Start with SEED ($2,000) cash in the sleeve.
  * Add TOPUP ($100) cash on the 1st trading day of each month.
  * Each trading day: try to buy DAILY_AMOUNT of SSO -- but ONLY if cash allows.
  * On a VIX>=VIX_LEVEL day: try to buy BONUS_AMOUNT of SSO -- ONLY if cash allows.
  * If cash is short, the buy is skipped (you cannot spend money you don't have).
    This is the key difference from the big-budget backtests, which implicitly
    assumed infinite liquidity.

We report, per split: final value, total contributed, ROI-CAGR, max drawdown,
how many daily buys and bonus buys actually executed vs. were SKIPPED for lack
of cash, and average idle cash. A split that skips most bonuses (because the
base drained the account) is failing to do the one thing the strategy is for.

Run on REAL SSO history (2006-2026). Dividends reinvested. Leveraged-ETF risks
from earlier analysis still apply -- this only addresses SIZING. Not advice.

Requirements:  pip install yfinance pandas numpy
Run:           python sleeve_2k_model.py
"""

import sys
import numpy as np
import pandas as pd

# ----------------------------------------------------------------------
SEED       = 2000.0
TOPUP      = 100.0          # added on first trading day of each month
VIX_LEVEL  = 28.0
START_DATE = "2006-06-21"   # SSO inception
END_DATE   = None

# Splits to compare: (label, daily_amount, bonus_amount)
SPLITS = [
    ("Mostly DCA      ($5/day + $100 spike)", 5.0, 100.0),
    ("Balanced        ($3/day + $250 spike)", 3.0, 250.0),
    ("Save for spikes ($1/day + $500 spike)", 1.0, 500.0),
    ("Spike-heavy     ($1/day + $800 spike)", 1.0, 800.0),
]

SSO_TICKER = "SSO"
VIX_TICKER = "^VIX"


def fetch():
    try:
        import yfinance as yf
    except ImportError:
        sys.exit("Missing dependency. Run:  pip install yfinance pandas numpy")
    print("Downloading SSO and ^VIX ...")
    sso = yf.download(SSO_TICKER, start=START_DATE, end=END_DATE, auto_adjust=False, progress=False)
    vix = yf.download(VIX_TICKER, start=START_DATE, end=END_DATE, auto_adjust=False, progress=False)
    if sso.empty or vix.empty:
        sys.exit("No data returned. Check connection/tickers.")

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
    a, r = data["adj"].pct_change(), data["close"].pct_change()
    data["div_factor"] = ((1 + a) / (1 + r)).fillna(1.0)
    return data


def run_split(data, daily_amt, bonus_amt):
    cash = SEED
    shares = 0.0
    contributed_cash = SEED            # total dollars put INTO the sleeve (seed + topups)
    invested = 0.0                     # dollars actually deployed into SSO

    daily_done = daily_skip = 0
    bonus_done = bonus_skip = 0
    idle_cash_samples = []
    eq = []

    last_month = None
    for date in data.index:
        rrow = data.loc[date]
        op, cl, vix_c, dvf = float(rrow["open"]), float(rrow["close"]), float(rrow["vix"]), float(rrow["div_factor"])
        if op <= 0:
            op = cl

        # monthly top-up on first trading day of a new month
        ym = (date.year, date.month)
        if ym != last_month:
            if last_month is not None:       # don't top up on the very first day (seed already there)
                cash += TOPUP
                contributed_cash += TOPUP
            last_month = ym

        # dividend reinvestment on held shares
        if shares > 0:
            shares *= dvf

        # daily buy (only if affordable)
        if cash >= daily_amt:
            shares += daily_amt / op
            cash -= daily_amt
            invested += daily_amt
            daily_done += 1
        else:
            daily_skip += 1

        # bonus buy on fear days (only if affordable)
        if vix_c >= VIX_LEVEL:
            if cash >= bonus_amt:
                shares += bonus_amt / op
                cash -= bonus_amt
                invested += bonus_amt
                bonus_done += 1
            else:
                bonus_skip += 1

        idle_cash_samples.append(cash)
        eq.append(shares * cl + cash)      # total sleeve value = SSO + idle cash

    eq = pd.Series(eq, index=data.index)
    final = eq.iloc[-1]
    yrs = (data.index[-1] - data.index[0]).days / 365.25
    cagr = (final / contributed_cash) ** (1 / yrs) - 1 if yrs > 0 else float("nan")
    max_dd = (eq / eq.cummax() - 1).min()
    return {
        "final": final, "contributed": contributed_cash, "invested": invested,
        "cagr": cagr, "max_dd": max_dd,
        "daily_done": daily_done, "daily_skip": daily_skip,
        "bonus_done": bonus_done, "bonus_skip": bonus_skip,
        "avg_idle": float(np.mean(idle_cash_samples)),
    }


def main():
    data = fetch()
    yrs = (data.index[-1] - data.index[0]).days / 365.25
    total_in = SEED + TOPUP * (yrs * 12)
    print(f"Loaded {len(data)} trading days: {data.index[0].date()} -> {data.index[-1].date()}")
    print(f"Sleeve funding: ${SEED:,.0f} seed + ${TOPUP:,.0f}/mo  "
          f"(~${total_in:,.0f} total contributed over {yrs:.1f} yrs)\n")

    print("=" * 118)
    print("SCALED $2,000 SLEEVE -- split comparison on real SSO (2x). Cash-constrained: unaffordable buys are SKIPPED.")
    print("=" * 118)
    print(f"{'Split':<40} | {'final':>9} | {'in':>7} | {'CAGR':>7} | {'maxDD':>7} | "
          f"{'bonuses (done/skip)':>19} | {'avg idle':>8}")
    print("-" * 118)
    for label, d, b in SPLITS:
        res = run_split(data, d, b)
        print(f"{label:<40} | ${res['final']:>7,.0f} | ${res['contributed']:>6,.0f} | "
              f"{res['cagr']*100:>6.2f}% | {res['max_dd']*100:>6.1f}% | "
              f"{res['bonus_done']:>6} / {res['bonus_skip']:<10} | ${res['avg_idle']:>6,.0f}")
    print("-" * 118)
    print("HOW TO READ THIS:")
    print("  * 'bonuses done/skip' is the key column. SKIPPED bonuses = a VIX>=28 day arrived but the")
    print("    sleeve was too low on cash to act. Many skips means the split can't actually buy the fear --")
    print("    the whole point of the strategy. 'Save-for-spikes' splits skip fewer bonuses but buy less daily.")
    print("  * 'avg idle' = cash sitting uninvested waiting for spikes. High idle drags returns (this is")
    print("    leveraged equity's opposite: cash earns nothing here). It's the dry-powder cost, scaled down.")
    print("  * CAGR here is modest in dollars because the account is tiny -- judge the SHAPE/behavior, not")
    print("    the dollar totals. The split you pick is the one whose bonus-skip rate and idle cash you")
    print("    find acceptable. We can then wire THAT split into the live agent.")
    print("=" * 118)
    print("\nNOTE: Still a 2x leveraged product with all the regime risks established earlier (lost-decade")
    print("decay, deep drawdowns). This step only right-sizes the dollars to your real $2k+$100/mo budget.")
    print("Not investment advice.")


if __name__ == "__main__":
    main()