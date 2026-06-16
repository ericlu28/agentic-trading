# agentic-trading

A small, **buy-only** agentic trading experiment on Robinhood, built around a
clean separation between deciding and executing.

> **This is a learning experiment with a deliberately tiny, isolated budget.**
> It trades a 2x leveraged ETF (SSO) that was stress-tested and intentionally
> sized small. Nothing here is investment advice. You are responsible for every
> order placed in your account.

## How it works: brain vs. hands

```
   ┌─────────────┐   writes    ┌──────────────┐   reads    ┌──────────────┐
   │   BRAIN     │ ─────────▶  │ signal file  │ ─────────▶ │    HANDS     │
   │ brain.py    │  (JSON+MD)  │ signals/...  │            │ Claude Code  │
   │ (launchd)   │             └──────────────┘            │ + RH MCP     │
   └─────────────┘                                         └──────────────┘
   decides what to buy        the daily decision           places the order
   (never touches RH)         (auditable on disk)          (authenticated)
```

- **Brain** (`agents/<name>/brain.py`): a scheduled Python script. Fetches the
  prior official VIX close, applies the strategy, and writes a dated signal.
  It never authenticates to Robinhood — so it can run anywhere, hold no secrets.
- **Hands** (Claude Code + Robinhood Trading MCP): reads the pending signal and
  places exactly that order, in the **isolated Agentic account only**. See
  `CLAUDE.md` for its operating rules.

Why split them? The brain is pure, testable logic with no credentials. The hands
hold the authenticated session that *must* live on your machine. Robinhood's
official agentic MCP has **no headless server token** — auth is an interactive
OAuth session — so unattended cloud execution isn't possible safely. This design
gets automated scheduling + decisioning while keeping the authenticated step on
the one machine where you logged in.

## The strategy (sso-vix-bonus)

Buy-only, "balanced split":
- **$3 of SSO every trading day** (base dollar-cost-averaging).
- **+$250 of SSO** on any day the prior **VIX close ≥ 28** (the "buy the fear" bonus).
- Self-funded sleeve: ~**$2,000 seed + $100/month**, capped at the Robinhood
  Agentic account balance.

It was chosen after backtesting showed: (1) a VIX timing rule that sits in cash
underperforms; (2) a buy-only DCA + fear-bonus has a real but modest edge; (3) on
2x leverage the edge is larger but regime-fragile (a 2000–2013 "lost decade"
simulation produced ~0% with an ~83% drawdown); (4) at a $2k budget the splits
barely differ, so this is a **learning experiment**, not an optimized engine.
The real guardrail is the **isolated account** — losses can't exceed the sleeve.

## Repo layout

```
shared/          reusable logic (VIX fetch, signal format, guardrails)
agents/
  sso-vix-bonus/
    config.yaml  strategy params (edit thresholds here, not in code)
    brain.py     the decision engine
    signals/     dated signal files  (gitignored)
    logs/        decision + execution logs (gitignored)
scheduler/       launchd plist for the morning run
CLAUDE.md        operating rules for the hands
```

Adding another strategy later = copy `agents/sso-vix-bonus/`, change the config.
Shared logic stays in `shared/`; agents never entangle.

## Setup

```bash
# 1. install deps (a venv is recommended)
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. test the brain with no side effects
python agents/sso-vix-bonus/brain.py --dry-run

# 3. edit scheduler/com.user.sso-vix-brain.plist — set your real paths,
#    then install it (or let Claude Code do steps 3–4 for you):
cp scheduler/com.user.sso-vix-brain.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.user.sso-vix-brain.plist

# 4. in Claude Code (the hands), connect the Robinhood Trading MCP per
#    Robinhood's docs, then have it follow CLAUDE.md to execute pending signals.
```

## Guardrails (defense in depth)

- **Isolated account** — the hard cap on any possible loss.
- **Idempotency** — brain won't write twice for one date; hands won't double-buy.
- **VIX sanity/staleness bounds** — bad data → `no_action`, never a trade.
- **`max_single_order` cap** — a config typo can't fire an oversized order.
- **Cash check by the hands** — unaffordable order is skipped, never partial-filled.
- **Auditable signals** — every decision is on disk in JSON + Markdown.

## Recommended first week

Even though execution is autonomous, watch it daily at first: read each day's
`signals/signal-*.md`, confirm the order in the Robinhood app matches, and check
the logs. Once it's behaved correctly through normal days (and ideally one VIX
spike), let it run unattended. The kill switch is the Robinhood app — you can
disconnect the agent anytime.
