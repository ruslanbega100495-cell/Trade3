# TRADING-BOT V3 — MASTER BUILD PLAN

## 0. Goal

Build a new crypto perpetual-futures trading engine from zero in:

`C:\Users\rusla\проект мульти\trading-bot новый -v3`

The existing project:

`C:\Users\rusla\проект мульти\трейдинг новый`

and GitHub repository:

`https://github.com/ruslanbega100495-cell/trading-bot`

are reference/donor sources only.

The old strategy is NOT inherited automatically.

---

## 1. Core principles

- New v3 is cleanly built from zero.
- Old code is reference, not truth.
- Reuse only components that pass audit and tests.
- Never optimize the old strategy to make it profitable.
- No live trading during research/build.
- Default: `TRADING_DISABLED = TRUE`.
- Backtest profitability is not proof of edge.
- No tuning on OOS or final holdout.
- Any strategy change after OOS creates a new version.
- Exchange state is the source of truth for execution.
- Risk engine cannot be bypassed.
- AI is not an autonomous BUY/SELL engine.
- Failed hypotheses are preserved.
- If edge is not demonstrated: `NO TRADE`.

---

# 2. Lifecycle

```text
PHASE 0  Environment + repository audit
   ↓
PHASE 1  Donor component audit
   ↓
PHASE 2  Target architecture
   ↓
PHASE 3  Clean v3 foundation
   ↓
PHASE 4  Market data
   ↓
PHASE 5  Event-driven backtest
   ↓
PHASE 6  Research infrastructure
   ↓
PHASE 7  Edge discovery
   ↓
PHASE 8  Candidate strategy validation
   ↓
PHASE 9  Risk engine
   ↓
PHASE 10 Execution engine
   ↓
PHASE 11 Paper
   ↓
PHASE 12 Bybit demo
   ↓
PHASE 13 Final validation
   ↓
PHASE 14 Controlled live
```

No stage may silently skip its validation gate.

---

# 3. Phase 0 — Environment audit

Verify:

- Windows;
- Python;
- Git;
- PowerShell;
- v3 path;
- donor path;
- GitHub repository/default branch;
- dependencies;
- config files;
- test runner;
- virtual environment strategy;
- absence of secrets in source.

Create:

`docs/ENVIRONMENT.md`

Record versions and project paths.

---

# 4. Phase 1 — Donor audit

Inspect the donor completely and classify each useful component:

### REUSE
Can be reused after audit.

### REFACTOR
Concept is useful, implementation must be rewritten.

### RESEARCH_ONLY
Useful historical/reference material only.

### DO_NOT_USE
Broken, unsafe, obsolete, or too coupled.

Create:

`docs/MIGRATION_AUDIT.md`

Table:

| Component | Source | Purpose | Dependencies | Audit result | Classification | Reason |
|---|---|---|---|---|---|---|

Priority components to inspect:

1. Bybit REST
2. Bybit WebSocket
3. exchange abstraction
4. market data normalization
5. order management
6. execution tracking
7. position management
8. reconciliation
9. risk sizing
10. circuit breakers
11. emergency stop
12. journal
13. persistence
14. logging
15. monitoring
16. notifications
17. configuration
18. tests
19. data loaders
20. backtest utilities

Never assume any component is correct.

---

# 5. Do not automatically copy

Do NOT directly inherit:

- Cascade Confluence;
- old scoring;
- manual probability;
- multi-agent BUY/SELL;
- Kelly;
- old regime thresholds;
- old SL/TP parameters;
- old trailing parameters;
- old entry/exit filters;
- old strategy pipeline;
- old AI trading logic.

These remain historical material until independently proven.

---

# 6. Phase 2 — Target architecture

Target flow:

```text
MARKET DATA
→ DATA QUALITY
→ FEATURES
→ REGIME
→ RESEARCHED STRATEGY
→ EDGE FILTER
→ RISK ENGINE
→ ORDER PLAN
→ EXECUTION
→ FILL
→ POSITION MANAGEMENT
→ EXIT
→ RECONCILIATION
→ JOURNAL
→ MONITORING
```

Keep these independently testable:

- data;
- exchange;
- features;
- regime;
- research;
- strategy;
- backtest;
- risk;
- execution;
- portfolio;
- journal;
- monitoring.

---

# 7. Proposed v3 structure

```text
trading-bot новый -v3/
├── README.md
├── pyproject.toml
├── .gitignore
├── .env.example
├── docs/
│   ├── ARCHITECTURE.md
│   ├── ENVIRONMENT.md
│   ├── MIGRATION_AUDIT.md
│   ├── RESEARCH_PROTOCOL.md
│   ├── VALIDATION_PROTOCOL.md
│   ├── EXECUTION_MODEL.md
│   └── RISK_POLICY.md
├── src/
│   └── trading_engine/
│       ├── config/
│       ├── data/
│       ├── exchange/
│       ├── features/
│       ├── regime/
│       ├── strategies/
│       ├── research/
│       ├── backtest/
│       ├── risk/
│       ├── execution/
│       ├── portfolio/
│       ├── journal/
│       ├── monitoring/
│       └── common/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── deterministic/
│   └── fixtures/
├── research/
│   ├── datasets/
│   ├── hypotheses/
│   ├── results/
│   └── registry/
├── scripts/
└── data/
```

Final structure may change after the audit.

---

# 8. Phase 3 — Clean foundation

Build only the minimum foundation:

- package structure;
- configuration;
- environment handling;
- logging;
- typed domain models;
- errors;
- time utilities;
- IDs;
- tests.

No trading strategy yet.

---

# 9. Phase 4 — Market data

Core exchange: Bybit USDT perpetuals.

Research data:

- OHLCV;
- volume;
- funding;
- Open Interest;
- mark price;
- index price;
- basis;
- spread;
- BTC context;
- order book/order flow where historical quality is sufficient.

Every feature must distinguish:

`event_time`

from:

`available_at`

No future information.

---

# 10. Data quality

Validate:

- timestamp ordering;
- timezone;
- duplicate candles;
- missing candles;
- gaps;
- closed candles;
- warmup;
- HTF alignment;
- exchange outages;
- feature availability;
- lookahead;
- leakage.

---

# 11. Phase 5 — Event-driven backtest

Backtest must model the decision/execution lifecycle.

Include:

- signal timestamp;
- order timestamp;
- latency;
- market/limit order;
- fill;
- partial fill;
- average fill;
- spread;
- slippage;
- maker/taker fee;
- funding;
- SL;
- TP;
- trailing;
- max hold;
- emergency exit;
- balance;
- portfolio exposure.

Backtest and live share decision semantics but may use different execution adapters.

---

# 12. Intrabar ambiguity

If SL and TP are both touched within a candle:

- use lower timeframe replay when available;
- otherwise use a documented conservative deterministic rule.

Never choose the favorable outcome arbitrarily.

---

# 13. Backtest correctness tests

Required:

1. 100 deterministic trade cases.
2. Signal price vs fill price.
3. Limit-order fill behavior.
4. Partial fills.
5. Fees.
6. Funding.
7. Slippage.
8. Intrabar SL/TP ambiguity.
9. Weekend handling.
10. Missing candles.
11. Duplicate candles.
12. Position sizing.
13. Balance evolution.
14. Portfolio exposure.
15. Reconciliation.

---

# 14. Phase 6 — Research infrastructure

Every hypothesis receives an ID.

Record:

- hypothesis;
- date;
- dataset;
- symbols;
- timeframe;
- features;
- parameter ranges;
- number of variants;
- train result;
- validation result;
- OOS result;
- walk-forward result;
- costs;
- decision;
- rejection reason.

Failed experiments are retained.

---

# 15. Phase 7 — Edge discovery

Research independently:

A. Trend breakout  
B. Breakout + retest  
C. Trend pullback continuation  
D. Volatility expansion  
E. Momentum + volume  
F. Price + Open Interest  
G. Funding + Open Interest  
H. Basis / perp-vs-spot  
I. Liquidity / order flow  
J. Mean reversion

These are hypotheses, not assumptions.

---

# 16. Funding + Open Interest

Do NOT hard-code:

`z-score > 2.5 → fade crowd → 8-24h`

Test inside TRAIN:

- threshold;
- direction;
- persistence;
- price interaction;
- OI interaction;
- funding interaction;
- volatility;
- regime;
- holding period.

After parameter selection:

`TRAIN → FREEZE → VALIDATION → OOS`

---

# 17. Mean reversion

Do not define mean reversion as `ADX < 20`.

Do not treat OU half-life alone as proof.

Investigate:

- stationarity;
- autocorrelation;
- persistence;
- OU behavior;
- half-life;
- spread properties;
- random-walk rejection where appropriate;
- regime dependence;
- OOS stability.

---

# 18. Event-based strategy design

Prefer:

`EVENT → ENTRY → INVALIDATION → EXIT`

Avoid indicator accumulation unless each feature demonstrates incremental value.

---

# 19. Probability

Never use manual scores as probabilities.

If probability is required:

`P(TP before SL | state)`

must be estimated from historical outcomes.

Validate:

- sample size;
- calibration;
- confidence intervals;
- OOS calibration;
- reliability.

If it adds no measurable value, remove it.

---

# 20. Phase 8 — Validation

Mandatory:

```text
TRAIN
→ PARAMETER SELECTION
→ FREEZE
→ VALIDATION
→ OOS
→ WALK-FORWARD
→ FINAL HOLDOUT
```

No tuning on OOS.

No tuning on holdout.

Any change after OOS creates a new strategy version.

Any change after holdout requires a new validation cycle and new holdout.

---

# 21. Overfitting controls

Investigate:

- lookahead;
- leakage;
- parameter sensitivity;
- temporal stability;
- symbol stability;
- regime stability;
- cost sensitivity;
- slippage sensitivity;
- funding sensitivity;
- trade concentration;
- multiple testing.

Where appropriate:

- CPCV;
- PBO;
- Deflated Sharpe Ratio.

These are controls, not proof of profitability.

---

# 22. Final holdout

The holdout is sealed.

Never use it for:

- feature selection;
- strategy selection;
- parameter selection;
- threshold selection;
- exit selection;
- risk tuning.

Once viewed, it is consumed.

---

# 23. Phase 9 — Risk engine

Risk is independent from strategy.

Controls:

- risk per trade;
- position size;
- SL distance;
- leverage;
- max simultaneous positions;
- portfolio risk;
- correlated exposure;
- daily loss;
- drawdown;
- loss streak;
- volatility shutdown;
- emergency stop.

No strategy or AI module may bypass risk.

---

# 24. Phase 10 — Execution

Track:

- exchange order ID;
- client order ID;
- idempotency;
- order state;
- partial fills;
- average fill;
- fees;
- retries;
- reconciliation;
- emergency close.

Exchange state is authoritative.

---

# 25. Journal

Store:

- signal price;
- order price;
- actual fill;
- average fill;
- quantity;
- fee;
- funding;
- slippage;
- gross PnL;
- net PnL;
- R;
- MAE;
- MFE;
- holding time;
- exit reason;
- strategy version;
- regime;
- feature snapshot.

Never substitute signal price for actual fill.

---

# 26. Phase 11 — Paper

Only after validation.

Use:

- same decision engine;
- same risk engine;
- different execution adapter.

Compare backtest vs paper on:

- entries;
- exits;
- fills;
- slippage;
- fees;
- funding;
- latency;
- PnL.

---

# 27. Phase 12 — Bybit demo

Only after paper.

Compare:

`BACKTEST vs PAPER vs DEMO`

Investigate material differences.

No live capital.

---

# 28. Phase 13 — Final validation

Before live confirm:

- edge survives OOS;
- edge survives walk-forward;
- costs are realistic;
- execution is understood;
- risk limits work;
- reconciliation works;
- emergency stop works;
- monitoring works;
- journal is complete;
- paper/demo behavior is consistent;
- no unresolved P0/P1 issue.

---

# 29. Phase 14 — Controlled live

Live is a separate approval gate.

Never automatically switch:

`paper → demo → live`

Start with controlled minimal exposure.

No automatic position-size increase.

No autonomous strategy modification.

---

# 30. AI

Allowed:

- research;
- hypothesis generation;
- news/context;
- anomaly explanation;
- post-trade analysis;
- reporting.

Not allowed:

- autonomous BUY/SELL;
- risk override;
- leverage increase;
- circuit-breaker override;
- production strategy modification.

AI hypotheses follow:

`HYPOTHESIS → DATA → BACKTEST → OOS → WALK-FORWARD → VALIDATION`

---

# 31. Market regime

Possible states:

- TREND_UP
- TREND_DOWN
- RANGE
- HIGH_VOL
- LOW_VOL
- UNKNOWN

`UNKNOWN = NO TRADE`

Regime filters must demonstrate measurable benefit.

---

# 32. Migration order

1. Audit donor.
2. Create migration table.
3. Freeze target architecture.
4. Create v3 foundation.
5. Migrate configuration patterns.
6. Migrate exchange abstraction.
7. Migrate Bybit adapter.
8. Migrate market data.
9. Migrate execution infrastructure.
10. Migrate reconciliation.
11. Migrate risk infrastructure.
12. Migrate journal/persistence.
13. Migrate monitoring/notifications.
14. Run integration tests.
15. Build backtest from verified primitives.
16. Start research.

Old strategy code is NOT part of this migration.

---

# 33. Git discipline

Before significant changes:

```powershell
git status
git diff
```

After each logical stage:

- run tests;
- inspect diff;
- commit;
- document.

Keep the donor untouched.

---

# 34. PowerShell workflow

Every work cycle:

1. Assistant gives a batch of PowerShell commands.
2. User runs the batch.
3. User sends complete output.
4. Assistant analyzes it.
5. Assistant gives the next batch.

Do not guess missing output.

Commands must be copy-pasteable.

Prefer related command batches rather than many isolated commands.

---

# 35. Safety

Never:

- delete donor files;
- modify donor files;
- overwrite files outside v3;
- copy `.env` secrets;
- expose API keys;
- enable live trading;
- place real orders;
- disable safety mechanisms.

When checking secrets, show variable names only.

---

# 36. First execution gate

Before writing trading code:

1. inspect v3;
2. inspect donor;
3. inspect GitHub;
4. verify versions;
5. produce migration audit;
6. produce architecture proposal;
7. produce migration order;
8. STOP.

No strategy before this gate.

No live execution before all validation gates.

---

# 37. Current status

```text
v3: EMPTY / NEW
strategy: NONE
live: DISABLED
demo: DISABLED
paper: DISABLED
research: NOT STARTED
holdout: NOT CREATED
```

Next action:

**PHASE 0 — READ-ONLY AUDIT**
