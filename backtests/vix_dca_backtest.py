#!/usr/bin/env python3
"""
VOO dollar-cost-averaging + VIX-bonus backtest  (BUY ONLY)
==========================================================

Strategy under test
-------------------
  - Every trading day: buy DAILY_AMOUNT ($20) of VOO.
  - On any day the VIX *closes* at or above VIX_LEVEL (28): buy an EXTRA
    BONUS_AMOUNT ($2000) of VOO that same day. The bonus can fire on every
    qualifying day (no spike de-duplication).
  - Never sells. Pure accumulation.

Benchmark
---------
  Plain DCA: the exact same $20/day, with NO VIX bonus. This isolates whether
  the fear-buying bonus actually improves the outcome, holding contributions
  otherwise identical.

Because the two plans contribute DIFFERENT total amounts of money, the headline
comparison is on RETURN ON CONTRIBUTIONS (final value / total invested), not
just final value -- otherwise the bonus plan "wins" simply by adding more cash.

Execution: each day's buys happen at that day's OPEN. Dividends are reinvested.

This is a research/backtest tool only. NOT investment advice. Past performance
does not predict future results.

Requirements:  pip install yfinance pandas numpy
Run:           python vix_dca_backtest.py
"""

import sys
import numpy as np
import pandas as pd

# ----------------------------------------------------------------------
# Parameters
# ----------------------------------------------------------------------
DAILY_AMOUNT = 20.0       # bought every trading day
BONUS_AMOUNT = 2000.0     # extra buy on each day VIX closes >= VIX_LEVEL
VIX_LEVEL    = 28.0       # the fear threshold for the bonus
START_DATE   = "2010-09-09"   # VOO inception; shorten if you like
END_DATE     = None           # None = today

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

    # Daily dividend reinvestment factor (~1.0 except on ex-div days).
    adj_ret = data["voo_adj"].pct_change()
    raw_ret = data["voo_close"].pct_change()
    data["div_factor"] = ((1 + adj_ret) / (1 + raw_ret)).fillna(1.0)
    return data


def run_accumulation(data, use_bonus):
    """
    Buy-only accumulation. Each day:
      0. reinvest dividends (grow share count)
      1. buy DAILY_AMOUNT at the open
      2. if use_bonus and VIX close >= VIX_LEVEL, buy BONUS_AMOUNT at the open
    Tracks shares, total dollars contributed, and a daily equity curve.
    """
    shares = 0.0
    contributed = 0.0
    rows = []
    bonus_days = 0

    for date in data.index:
        row = data.loc[date]
        open_px = float(row["voo_open"])
        close_px = float(row["voo_close"])
        vix_c = float(row["vix_close"])
        div_factor = float(row["div_factor"])

        # 0. reinvest dividends on shares already held
        if shares > 0:
            shares *= div_factor

        # 1. daily contribution
        shares += DAILY_AMOUNT / open_px
        contributed += DAILY_AMOUNT

        # 2. VIX fear bonus
        if use_bonus and vix_c >= VIX_LEVEL:
            shares += BONUS_AMOUNT / open_px
            contributed += BONUS_AMOUNT
            bonus_days += 1

        equity = shares * close_px
        rows.append((date, equity, contributed))

    curve = pd.DataFrame(rows, columns=["date", "equity", "contributed"]).set_index("date")
    return curve, bonus_days


def summarize(curve, label):
    final = curve["equity"].iloc[-1]
    invested = curve["contributed"].iloc[-1]
    gain = final - invested
    roi = final / invested - 1          # return on dollars contributed

    years = (curve.index[-1] - curve.index[0]).days / 365.25
    # money-weighted-ish annualization on the ROI multiple
    mult = final / invested
    cagr_on_roi = mult ** (1 / years) - 1 if years > 0 else float("nan")

    return {
        "label": label, "final": final, "invested": invested,
        "gain": gain, "roi": roi, "cagr_on_roi": cagr_on_roi,
    }


def fmt(s):
    return (f"{s['label']:<28} "
            f"invested=${s['invested']:>10,.0f}   "
            f"final=${s['final']:>12,.0f}   "
            f"gain=${s['gain']:>12,.0f}   "
            f"ROI={s['roi']*100:>7.1f}%   "
            f"ROI-CAGR={s['cagr_on_roi']*100:>5.2f}%")


def main():
    data = fetch_data()
    print(f"Loaded {len(data)} trading days: "
          f"{data.index[0].date()} -> {data.index[-1].date()}\n")

    bonus_curve, bonus_days = run_accumulation(data, use_bonus=True)
    plain_curve, _          = run_accumulation(data, use_bonus=False)

    print("=" * 116)
    print(f"BUY-ONLY: $%.0f/day DCA, plus $%.0f extra on each day VIX closes >= %.0f"
          % (DAILY_AMOUNT, BONUS_AMOUNT, VIX_LEVEL))
    print("=" * 116)
    print(fmt(summarize(bonus_curve, "DCA + VIX bonus")))
    print(fmt(summarize(plain_curve, "Plain DCA (no bonus)")))
    print()
    print(f"VIX bonus fired on {bonus_days} days  "
          f"(= ${bonus_days * BONUS_AMOUNT:,.0f} of extra contributions)")
    print()
    print("HOW TO READ THIS:")
    print("  * 'final' differs partly just because the bonus plan put in more money.")
    print("  * The fair question is ROI (final / invested): did the EXTRA dollars,")
    print("    timed to fear spikes, earn a BETTER return than the steady $20/day did?")
    print("  * If the bonus plan's ROI beats plain DCA's ROI, fear-timing the extra")
    print("    cash added value. If it's roughly equal or worse, the bonus mostly just")
    print("    means 'invest more money,' which any extra contributions would do.")
    print()
    print("-" * 116)
    print("NOTE: Dividends reinvested. Ignores trading costs, slippage, taxes, and")
    print("assumes you always had the bonus cash available on demand. Research tool,")
    print("not investment advice. Past performance does not predict future returns.")
    print("-" * 116)


if __name__ == "__main__":
    main()