# trading-engine V3

Research-driven trading engine for Bybit USDT perpetuals.

## Status

`TRADING_DISABLED = True` by default. No strategy has passed edge validation yet.

## Phase progress

| Phase | Status | Description |
|-------|--------|-------------|
| 0 | ✅ Complete | Read-only audit of donor project |
| 1 | 🔄 In progress | Project skeleton, common types, injectable clock, tests |
| 2–6 | ⏳ Not started | Exchange, data, journal, risk, execution, backtest |
| 7+ | ⏳ Not started | Strategy research (requires validated infrastructure) |

## Core principles

1. **No inherited strategy.** v1/v2 failed OOS. Start from data.
2. **Edge first, deployment second.** Gate thresholds are a production filter, not a design goal.
3. **Injectable clock everywhere.** `CircuitBreaker` and all time-dependent code accept an abstract `TimeSource`.
4. **AI is research-only.** Not in the BUY/SELL decision path.
5. **Funding is a cost.** Modeled in backtest and tracked in journal.
6. **signal_price ≠ fill_price.** Always separate fields.

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate      # Windows
pip install -e ".[dev]"
cp .env.example .env        # fill in your values
```

## Run tests

```bash
pytest
```

## Project layout

```
src/trading_engine/   # production code
tests/                # unit + integration tests
docs/                 # audit, migration map, architecture, protocols
research/             # hypothesis registry, datasets, results (Phase 6+)
```

## Key documents

- [docs/AUDIT.md](docs/AUDIT.md) — Phase 0 findings
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — decision flow, module map
- [docs/MIGRATION_MAP.md](docs/MIGRATION_MAP.md) — what to reuse/refactor/skip
- [docs/RESEARCH_PROTOCOL.md](docs/RESEARCH_PROTOCOL.md) — hypothesis registry
- [docs/VALIDATION_PROTOCOL.md](docs/VALIDATION_PROTOCOL.md) — edge evaluation + production gate
