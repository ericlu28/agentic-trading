#!/usr/bin/env python3
"""
agents/sso-vix-bonus/brain.py
=============================
THE BRAIN. Runs once each morning (via launchd). It decides what to buy and
writes a signal file. It NEVER talks to Robinhood -- placing the order is the
job of the hands (Claude Code reading the signal).

Decision logic (balanced split):
  * If today is not a probable trading day -> write a no_action signal.
  * If we already produced a signal for today -> stop (idempotency).
  * Fetch the prior official VIX close. If it's not sane/stale -> no_action + flag.
  * Buy $daily_amount of SSO. If VIX >= vix_threshold, add $bonus_amount.
  * Write a "pending" signal (JSON + MD) for the hands to execute.

Run manually to test:   python brain.py --dry-run
Run for real (launchd):  python brain.py
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

# Make shared/ importable whether run from repo root or the agent folder.
HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
sys.path.insert(0, str(REPO_ROOT))

from shared import market_data as md          # noqa: E402
from shared import signal as sig_mod           # noqa: E402
from shared import guardrails as gr            # noqa: E402

try:
    import yaml
except ImportError:
    sys.exit("Missing dependency: pip install pyyaml")

EASTERN = ZoneInfo("America/New_York")
CONFIG_PATH = HERE / "config.yaml"
SIGNALS_DIR = HERE / "signals"
LOGS_DIR = HERE / "logs"
STATE_PATH = HERE / "logs" / "run_state.json"


def log(msg: str) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(tz=EASTERN).isoformat(timespec="seconds")
    line = f"[{stamp}] {msg}"
    print(line)
    with open(LOGS_DIR / "brain.log", "a") as f:
        f.write(line + "\n")


def load_config() -> dict:
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def make_signal(cfg: dict, trade_date: str, created_at: str, status: str,
                vix_value: float, vix_triggered: bool, daily: float,
                bonus: float, reason: str) -> sig_mod.Signal:
    return sig_mod.Signal(
        schema_version=sig_mod.SCHEMA_VERSION,
        agent=cfg["agent_name"],
        trade_date=trade_date,
        created_at=created_at,
        status=status,
        symbol=cfg["symbol"],
        daily_amount=daily,
        bonus_amount=bonus,
        total_amount=round(daily + bonus, 2),
        vix_value=vix_value,
        vix_triggered=vix_triggered,
        reason=reason,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true",
                        help="Decide and print, but do not write the signal file.")
    args = parser.parse_args()

    cfg = load_config()
    now = dt.datetime.now(tz=EASTERN)
    trade_date = now.date().isoformat()
    created_at = now.isoformat(timespec="seconds")

    log(f"--- brain run for {trade_date} (dry_run={args.dry_run}) ---")

    # Guardrail: idempotency.
    state = gr.RunState.load(STATE_PATH)
    if gr.already_ran_today(state, trade_date) and not args.dry_run:
        log(f"Already produced a signal for {trade_date}. Stopping (idempotent).")
        return 0

    # Guardrail: config sanity (typo guard on amounts).
    if not gr.bonus_within_budget(cfg["bonus_amount"], cfg["daily_amount"],
                                  cfg["max_single_order"]):
        log(f"CONFIG ERROR: daily+bonus exceeds max_single_order "
            f"({cfg['daily_amount']}+{cfg['bonus_amount']} > {cfg['max_single_order']}). "
            f"Refusing to produce a signal.")
        return 1

    # Trading-day check.
    if not md.is_probable_trading_day(now.date()):
        sig = make_signal(cfg, trade_date, created_at, "no_action",
                          vix_value=float("nan"), vix_triggered=False,
                          daily=0.0, bonus=0.0,
                          reason="Not a trading day (weekend).")
        if not args.dry_run:
            sig_mod.write_signal(SIGNALS_DIR, sig)
            state.last_run_date = trade_date
            state.save(STATE_PATH)
        log("No action: weekend.")
        return 0

    # Fetch prior VIX close.
    try:
        vix = md.fetch_prior_vix_close()
    except Exception as e:
        log(f"VIX fetch hard-failed: {e}. No signal written.")
        return 1

    if not vix.is_sane:
        sig = make_signal(cfg, trade_date, created_at, "no_action",
                          vix_value=vix.value, vix_triggered=False,
                          daily=0.0, bonus=0.0,
                          reason=f"VIX data not usable: {vix.note}")
        if not args.dry_run:
            sig_mod.write_signal(SIGNALS_DIR, sig)
            state.last_run_date = trade_date
            state.save(STATE_PATH)
        log(f"No action: {vix.note}")
        return 0

    # Apply the strategy.
    daily = float(cfg["daily_amount"])
    triggered = vix.value >= float(cfg["vix_threshold"])
    bonus = float(cfg["bonus_amount"]) if triggered else 0.0

    if triggered:
        reason = (f"VIX close {vix.value:.2f} >= {cfg['vix_threshold']} -> "
                  f"base ${daily:.2f} + fear bonus ${bonus:.2f}.")
    else:
        reason = (f"VIX close {vix.value:.2f} < {cfg['vix_threshold']} -> "
                  f"base DCA ${daily:.2f} only.")

    sig = make_signal(cfg, trade_date, created_at, "pending",
                      vix_value=vix.value, vix_triggered=triggered,
                      daily=daily, bonus=bonus, reason=reason)

    if args.dry_run:
        log("DRY RUN -- would write this signal:")
        print(sig.to_markdown())
        return 0

    json_path, md_path = sig_mod.write_signal(SIGNALS_DIR, sig)
    state.last_run_date = trade_date
    state.save(STATE_PATH)
    log(f"Wrote signal: {json_path.name} (total ${sig.total_amount:.2f}). {reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
