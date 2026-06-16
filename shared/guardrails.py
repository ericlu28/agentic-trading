"""
shared/guardrails.py
====================
Safety checks shared by all agents. These are the brain-side guardrails; the
hands (Claude Code) enforce their own final checks too (real cash balance,
order confirmation). Defense in depth: both sides verify.

The most important guardrail for live money is NOT in this file -- it is the
isolated Robinhood Agentic account itself, funded with only the sleeve capital.
No code bug can lose more than what is deposited there.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from dataclasses import dataclass


@dataclass
class RunState:
    """Tracks the last date the brain produced a signal, for idempotency."""
    last_run_date: str = ""

    @classmethod
    def load(cls, path: Path) -> "RunState":
        if path.exists():
            try:
                return cls(**json.loads(path.read_text()))
            except Exception:
                return cls()
        return cls()

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"last_run_date": self.last_run_date}, indent=2))


def already_ran_today(state: RunState, trade_date: str) -> bool:
    """Idempotency: if we already produced a signal for this date, do not again.
    Protects against the scheduler firing twice or a manual re-run."""
    return state.last_run_date == trade_date


def bonus_within_budget(bonus_amount: float, daily_amount: float,
                        max_single_order: float) -> bool:
    """Sanity cap: a single day's total buy must not exceed max_single_order.
    Guards against a config typo turning a $250 bonus into $25000."""
    return (bonus_amount + daily_amount) <= max_single_order
