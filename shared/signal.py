"""
shared/signal.py
================
The brain writes a signal; the hands (Claude Code) read it. This module is the
single source of truth for the signal format, so brain and hands never disagree.

Each signal is written as BOTH:
  * a JSON file  -> parsed reliably by Claude Code
  * a .md mirror -> human-readable, so you can eyeball the decision each morning

Signal lifecycle (the `status` field):
  "pending"   -> brain decided a buy; hands have not acted yet
  "no_action" -> brain decided nothing to do today (e.g. non-trading day)
  "executed"  -> hands placed the order and wrote back the result
  "failed"    -> hands tried and failed (records why)
  "skipped"   -> hands intentionally did not act (e.g. insufficient cash)
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Optional


SCHEMA_VERSION = 1


@dataclass
class Signal:
    schema_version: int
    agent: str                       # e.g. "sso-vix-bonus"
    trade_date: str                  # ISO date the signal is for
    created_at: str                  # ISO timestamp
    status: str                      # pending | no_action | executed | failed | skipped
    symbol: str                      # e.g. "SSO"
    daily_amount: float              # base DCA dollars
    bonus_amount: float              # extra dollars if VIX triggered (0 if not)
    total_amount: float              # daily + bonus -> what to actually buy
    vix_value: float                 # the VIX close that drove the decision
    vix_triggered: bool              # did VIX >= threshold fire the bonus?
    reason: str                      # human explanation of the decision
    # filled in by the hands after acting:
    executed_at: Optional[str] = None
    execution_note: str = ""
    order_ref: str = ""              # any broker/agent order id for audit

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    def to_markdown(self) -> str:
        trig = "YES" if self.vix_triggered else "no"
        return (
            f"# Trade signal -- {self.agent}\n\n"
            f"- **Date:** {self.trade_date}\n"
            f"- **Status:** `{self.status}`\n"
            f"- **Symbol:** {self.symbol}\n"
            f"- **Daily (DCA):** ${self.daily_amount:.2f}\n"
            f"- **Bonus:** ${self.bonus_amount:.2f}  (VIX triggered: {trig})\n"
            f"- **TOTAL to buy:** **${self.total_amount:.2f}**\n"
            f"- **VIX close seen:** {self.vix_value:.2f}\n"
            f"- **Reason:** {self.reason}\n"
            f"- **Created:** {self.created_at}\n"
            + (f"- **Executed:** {self.executed_at}\n" if self.executed_at else "")
            + (f"- **Execution note:** {self.execution_note}\n" if self.execution_note else "")
            + (f"- **Order ref:** `{self.order_ref}`\n" if self.order_ref else "")
        )


def signal_paths(signals_dir: Path, trade_date: str) -> tuple[Path, Path]:
    """Deterministic file names per date, so a re-run overwrites the same day
    rather than creating duplicates (supports idempotency)."""
    base = signals_dir / f"signal-{trade_date}"
    return base.with_suffix(".json"), base.with_suffix(".md")


def write_signal(signals_dir: Path, sig: Signal) -> tuple[Path, Path]:
    signals_dir.mkdir(parents=True, exist_ok=True)
    json_path, md_path = signal_paths(signals_dir, sig.trade_date)
    json_path.write_text(sig.to_json())
    md_path.write_text(sig.to_markdown())
    return json_path, md_path


def read_signal(json_path: Path) -> Signal:
    data = json.loads(Path(json_path).read_text())
    return Signal(**data)


def todays_signal_exists(signals_dir: Path, trade_date: str) -> bool:
    json_path, _ = signal_paths(signals_dir, trade_date)
    return json_path.exists()
