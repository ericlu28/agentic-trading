#!/usr/bin/env python3
"""
VIX-triggered VOO backtest
==========================

Strategy under test
-------------------
  - BUY  VOO (all-in, 100% of cash) when the VIX *closes* at or above BUY_THRESHOLD (28)
  - SELL all VOO              when the VIX *closes* at or below SELL_THRESHOLD (15)

  (i.e. buy into fear / high volatility, sell into calm / low volatility)

Execution: signals are generated on the day's close, then executed at the
NEXT trading day's OPEN. This avoids look-ahead bias (you cannot trade at a
close you only know after the market shut). Dividends are reinvested while
holding VOO (both the strategy and the buy-and-hold benchmark).

This is a research/backtest tool only. It is NOT investment advice, and past
performance does not predict future results. See notes at the bottom.

Requirements
------------
  pip install yfinance pandas numpy

Run
---
  python vix_voo_backtest.py
"""

import sys
import numpy as np
import pandas as pd

# ----------------------------------------------------------------------
# Parameters — edit these to test different rules
# ----------------------------------------------------------------------
BUY_THRESHOLD  = 28.0     # buy VOO when VIX close >= this (buy the fear)
SELL_THRESHOLD = 15.0     # sell VOO when VIX close <= this (sell the calm)
START_DATE     = "2010-09-09"   # VOO inception; set to e.g. "2018-01-01" to shorten
END_DATE       = None           # None = today
STARTING_CASH  = 10_000.0
EXECUTION      = "next_open"     # "next_open" (realistic) or "same_close" (simpler)

VIX_TICKER = "^VIX"
VOO_TICKER = "VOO"


def fetch_data():
    """Download VIX and VOO daily OHLC from Yahoo Finance."""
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

    # yfinance may return a MultiIndex on columns for single tickers; flatten it.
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

    # Dividend reinvestment factor.
    # Adj Close embeds reinvested dividends; raw Close does not. The daily ratio
    # of adjusted-return to raw-price-return is the multiplicative "bonus" from
    # dividends on a day a dividend is paid (≈1.0 on all other days). While
    # holding VOO we grow the share count by this factor each day, simulating
    # dividends being reinvested into more shares.
    adj_ret = data["voo_adj"].pct_change()
    raw_ret = data["voo_close"].pct_change()
    # div_factor = (1 + adjusted return) / (1 + raw return); ~1.0 except on ex-div days
    data["div_factor"] = ((1 + adj_ret) / (1 + raw_ret)).fillna(1.0)

    return data


def run_backtest(data):
    """
    Walk the price series day by day, holding either cash or VOO.
    Signals fire on VIX close; trades execute per EXECUTION setting.
    """
    cash = STARTING_CASH
    shares = 0.0
    in_market = False

    rows = []          # daily equity curve
    trades = []        # individual round-trip / leg records
    pending = None     # signal waiting to execute at next open

    dates = data.index.to_list()

    for i, date in enumerate(dates):
        row = data.loc[date]
        vix_c = float(row["vix_close"])
        voo_o = float(row["voo_open"])
        voo_c = float(row["voo_close"])
        div_factor = float(row["div_factor"])

        # --- 0. Reinvest dividends: if holding VOO, grow shares on ex-div days ---
        if in_market and shares > 0:
            shares *= div_factor

        # --- 1. Execute any pending signal from yesterday's close ---
        if pending is not None and EXECUTION == "next_open":
            price = voo_o
            if pending == "BUY" and not in_market:
                shares = cash / price
                cash = 0.0
                in_market = True
                trades.append(("BUY", date, price))
            elif pending == "SELL" and in_market:
                cash = shares * price
                trades.append(("SELL", date, price, cash))
                shares = 0.0
                in_market = False
            pending = None

        # --- 2. Generate today's signal from the VIX close ---
        signal = None
        if vix_c >= BUY_THRESHOLD and not in_market:
            signal = "BUY"
        elif vix_c <= SELL_THRESHOLD and in_market:
            signal = "SELL"

        if signal:
            if EXECUTION == "same_close":
                price = voo_c
                if signal == "BUY":
                    shares = cash / price
                    cash = 0.0
                    in_market = True
                    trades.append(("BUY", date, price))
                else:
                    cash = shares * price
                    trades.append(("SELL", date, price, cash))
                    shares = 0.0
                    in_market = False
            else:  # next_open: defer to tomorrow
                pending = signal

        # --- 3. Record end-of-day equity (mark-to-market on close) ---
        equity = cash + shares * voo_c
        rows.append((date, equity, in_market, vix_c))

    equity_curve = pd.DataFrame(rows, columns=["date", "equity", "in_market", "vix_close"]).set_index("date")
    return equity_curve, trades


def buy_and_hold(data):
    """
    Benchmark: buy VOO at the first open, hold to the end, dividends reinvested.
    Uses Adj Close (which embeds reinvested dividends) for the growth path, then
    rescales so the series starts at STARTING_CASH for an apples-to-apples compare.
    """
    adj = data["voo_adj"]
    return STARTING_CASH * (adj / adj.iloc[0])


def metrics(equity, label):
    """Compute summary performance stats for an equity series."""
    ret = equity.iloc[-1] / equity.iloc[0] - 1
    years = (equity.index[-1] - equity.index[0]).days / 365.25
    cagr = (equity.iloc[-1] / equity.iloc[0]) ** (1 / years) - 1 if years > 0 else float("nan")

    daily = equity.pct_change().dropna()
    sharpe = (daily.mean() / daily.std() * np.sqrt(252)) if daily.std() > 0 else float("nan")

    running_max = equity.cummax()
    drawdown = equity / running_max - 1
    max_dd = drawdown.min()

    return {
        "label": label,
        "final": equity.iloc[-1],
        "total_return": ret,
        "cagr": cagr,
        "sharpe": sharpe,
        "max_drawdown": max_dd,
    }


def fmt(m):
    return (f"{m['label']:<24} "
            f"final=${m['final']:>12,.0f}   "
            f"total={m['total_return']*100:>7.1f}%   "
            f"CAGR={m['cagr']*100:>6.2f}%   "
            f"Sharpe={m['sharpe']:>5.2f}   "
            f"maxDD={m['max_drawdown']*100:>7.1f}%")


def main():
    data = fetch_data()
    print(f"Loaded {len(data)} trading days: "
          f"{data.index[0].date()} -> {data.index[-1].date()}\n")

    strat_equity, trades = run_backtest(data)
    bh_equity = buy_and_hold(data)

    # Count time spent invested vs. in cash
    pct_invested = strat_equity["in_market"].mean() * 100

    # Report
    print("=" * 100)
    print(f"STRATEGY: buy VOO when VIX>= {BUY_THRESHOLD}, sell when VIX<= {SELL_THRESHOLD} "
          f"(all-in, execute at {EXECUTION})")
    print("=" * 100)
    print(fmt(metrics(strat_equity["equity"], "VIX strategy")))
    print(fmt(metrics(bh_equity, "Buy & hold VOO")))
    print()
    print(f"Number of trades (legs): {len(trades)}")
    print(f"Time invested in VOO:    {pct_invested:.1f}%  (rest of the time in cash)")
    print()

    # Show the trade log
    if trades:
        print("Trade log:")
        for t in trades:
            if t[0] == "BUY":
                print(f"  BUY   {t[1].date()}  @ ${t[2]:,.2f}")
            else:
                print(f"  SELL  {t[1].date()}  @ ${t[2]:,.2f}   -> cash ${t[3]:,.0f}")
    else:
        print("No trades triggered in this period. "
              "The VIX never closed at/above the buy threshold while in cash, "
              "or never reached the sell threshold while invested.")

    print()
    print("-" * 100)
    print("NOTE: Dividends ARE reinvested (both strategy and benchmark). This")
    print("backtest still ignores trading costs, slippage, and taxes. Real all-in")
    print("trading concentrates risk. Past performance does not predict future")
    print("returns. This is a research tool, not investment advice.")
    print("-" * 100)


if __name__ == "__main__":
    main()