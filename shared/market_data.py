"""
shared/market_data.py
=====================
Market data helpers shared across all agents: fetch yesterday's official VIX
close, basic market-calendar checks, and sanity bounds. No trading logic here.

The VIX value used is the PRIOR official daily close (^VIX), to match how the
strategy was backtested. We deliberately do NOT use a live intraday print --
that would be a different, noisier rule than the one you validated.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo

# Sanity bounds: a VIX outside this range is almost certainly bad/stale data,
# not a real market reading. We refuse to trade on it rather than guess.
VIX_MIN_SANE = 1.0
VIX_MAX_SANE = 150.0

# US market holidays are not exhaustively hardcoded; we rely on yfinance simply
# returning no new row on non-trading days. The weekday check is a cheap
# first-pass guard. For a small learning sleeve this is sufficient; if you scale
# up, swap in `pandas_market_calendars` for exchange-accurate sessions.
EASTERN = ZoneInfo("America/New_York")


@dataclass
class VixReading:
    value: float
    as_of_date: dt.date          # the trading date this close belongs to
    fetched_at: dt.datetime      # when we pulled it
    is_sane: bool
    note: str = ""


def is_probable_trading_day(today: dt.date) -> bool:
    """Cheap guard: weekends are never trading days. Holidays are caught by the
    data layer returning no fresh row (handled by the caller)."""
    return today.weekday() < 5  # Mon-Fri


def fetch_prior_vix_close() -> VixReading:
    """
    Fetch the most recent official VIX daily close via yfinance.
    Returns a VixReading with a sanity flag. Raises only on hard network/library
    failure; otherwise returns is_sane=False so the caller can refuse to trade.
    """
    try:
        import yfinance as yf
    except ImportError as e:
        raise RuntimeError(
            "yfinance not installed. Run: pip install yfinance pandas"
        ) from e

    now = dt.datetime.now(tz=EASTERN)

    # Pull a short window and take the last available close.
    vix = yf.download("^VIX", period="7d", interval="1d",
                      auto_adjust=False, progress=False)
    if vix is None or vix.empty:
        return VixReading(
            value=float("nan"), as_of_date=now.date(), fetched_at=now,
            is_sane=False, note="No VIX data returned from provider.",
        )

    # Flatten possible MultiIndex columns.
    close_col = vix["Close"]
    if hasattr(close_col, "columns"):
        close_col = close_col.iloc[:, 0]

    last_idx = close_col.index[-1]
    value = float(close_col.iloc[-1])
    as_of = last_idx.date() if hasattr(last_idx, "date") else now.date()

    sane = (VIX_MIN_SANE <= value <= VIX_MAX_SANE)
    note = "" if sane else (
        f"VIX {value} outside sane bounds "
        f"[{VIX_MIN_SANE}, {VIX_MAX_SANE}] -- treating as bad data."
    )

    # Staleness check: if the latest close is more than 5 calendar days old,
    # something is off (provider lag, long holiday). Flag it.
    age_days = (now.date() - as_of).days
    if age_days > 5:
        sane = False
        note = f"Latest VIX close is {age_days} days old (as of {as_of}) -- stale."

    return VixReading(value=value, as_of_date=as_of, fetched_at=now,
                      is_sane=sane, note=note)
