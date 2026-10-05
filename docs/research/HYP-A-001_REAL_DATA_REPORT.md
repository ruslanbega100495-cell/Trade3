# HYP-A-001 — REAL DATA REPORT

## Dataset
Source: Bybit public API (linear perpetuals)
Symbol: BTCUSDT
Timeframe: H4
Period: 2024-01-01 → 2026-09-30
Records: 6020
Dataset hash: e182346101e28d26

## Data Quality
Total candles: 6020
Duplicate candles removed: 0
Invalid OHLC removed: 0
Quality issues found: 0

## Splits
TRAIN: 2024-01-01 → 2025-04-01 = 2736 candles
VALIDATION: 2025-04-01 → 2025-10-01 = 1098 candles
OOS: 2025-10-01 → 2026-07-01 = 1638 candles
HOLDOUT: 2026-07-01 → 2026-10-01 = 548 candles

WARNING: HOLDOUT not used for parameter selection.

## Hypothesis
ID: HYP-A-001
Name: Trend Breakout
Lookback: 20
Horizons: [4, 8, 16, 32]
Direction: LONG + SHORT
Code version: phase-7-step-7.2

## Event Counts (TRAIN)
Long events: 142
Short events: 106
Total: 248

## Forward Return Results (TRAIN)

### Horizon 4
  LONG: n=142 mean=0.0067 median=0.0041 win_rate=0.58 std=0.0220
  SHORT: n=106 mean=-0.0001 median=0.0018 win_rate=0.53 std=0.0273
  BASELINE A: n=2712 mean=0.0012 median=0.0010 win_rate=0.53 std=0.0221

### Horizon 8
  LONG: n=142 mean=0.0061 median=0.0039 win_rate=0.57 std=0.0291
  SHORT: n=105 mean=-0.0003 median=0.0009 win_rate=0.54 std=0.0352
  BASELINE A: n=2708 mean=0.0023 median=0.0016 win_rate=0.53 std=0.0304

### Horizon 16
  LONG: n=142 mean=0.0151 median=0.0089 win_rate=0.61 std=0.0415
  SHORT: n=104 mean=0.0032 median=0.0016 win_rate=0.50 std=0.0462
  BASELINE A: n=2700 mean=0.0047 median=0.0027 win_rate=0.53 std=0.0433

### Horizon 32
  LONG: n=142 mean=0.0180 median=0.0147 win_rate=0.55 std=0.0643
  SHORT: n=101 mean=0.0127 median=0.0098 win_rate=0.61 std=0.0584
  BASELINE A: n=2684 mean=0.0095 median=0.0049 win_rate=0.54 std=0.0622

## Cost Model
Taker fee: 0.00055 (0.055%)
Slippage estimate: 0.0005 (0.05%)
Funding: NOT INCLUDED in event study forward return
Net proxy = gross return - 2 x (fee + slippage per side)

## Walk-Forward
Total windows: 24
Completed: 24
Failed: 0
Profitable windows: 0/24
Window win rate: 0.00

  WF-01: 2024-02-20 → 2024-03-07 status=COMPLETED
  WF-02: 2024-03-07 → 2024-03-24 status=COMPLETED
  WF-03: 2024-03-24 → 2024-04-10 status=COMPLETED
  WF-04: 2024-04-10 → 2024-04-26 status=COMPLETED
  WF-05: 2024-04-26 → 2024-05-13 status=COMPLETED
  WF-06: 2024-05-13 → 2024-05-30 status=COMPLETED
  WF-07: 2024-05-30 → 2024-06-15 status=COMPLETED
  WF-08: 2024-06-15 → 2024-07-02 status=COMPLETED
  WF-09: 2024-07-02 → 2024-07-19 status=COMPLETED
  WF-10: 2024-07-19 → 2024-08-04 status=COMPLETED
  WF-11: 2024-08-04 → 2024-08-21 status=COMPLETED
  WF-12: 2024-08-21 → 2024-09-07 status=COMPLETED
  WF-13: 2024-09-07 → 2024-09-23 status=COMPLETED
  WF-14: 2024-09-23 → 2024-10-10 status=COMPLETED
  WF-15: 2024-10-10 → 2024-10-27 status=COMPLETED
  WF-16: 2024-10-27 → 2024-11-12 status=COMPLETED
  WF-17: 2024-11-12 → 2024-11-29 status=COMPLETED
  WF-18: 2024-11-29 → 2024-12-16 status=COMPLETED
  WF-19: 2024-12-16 → 2025-01-01 status=COMPLETED
  WF-20: 2025-01-01 → 2025-01-18 status=COMPLETED
  WF-21: 2025-01-18 → 2025-02-04 status=COMPLETED
  WF-22: 2025-02-04 → 2025-02-20 status=COMPLETED
  WF-23: 2025-02-20 → 2025-03-09 status=COMPLETED
  WF-24: 2025-03-09 → 2025-03-26 status=COMPLETED

## Cost Robustness
  1.00x slippage: POSITIVE
  1.25x slippage: POSITIVE
  1.50x slippage: POSITIVE
  2.00x slippage: POSITIVE

## Edge Evaluation
Verdict: EdgeVerdict.WEAK
Reasoning: Mixed (5/8). H4L: mean=0.0067 win_rate=0.58 net_proxy=0.0046 POSITIVE; H4S: mean=-0.0001 win_rate=0.53 net_proxy=-0.0022 NEGATIVE; H8L: mean=0.0061 win_rate=0.57 net_proxy=0.0040 POSITIVE; H8S: mean=-0.0003 win_rate=0.54 net_proxy=-0.0024 NEGATIVE; H16L: mean=0.0151 win_rate=0.61 net_proxy=0.0130 POSITIVE; H16S: mean=0.0032 win_rate=0.50 net_proxy=0.0011 NEGATIVE; H32L: mean=0.0180 win_rate=0.55 net_proxy=0.0159 POSITIVE; H32S: mean=0.0127 win_rate=0.61 net_proxy=0.0106 POSITIVE

Note: EdgeEvaluator is a research classification tool,
NOT a production acceptance gate.

## Final Research Status
EdgeVerdict.WEAK

## Limitations
- Event study only; no full trading simulation on this split
- Funding not included in forward return calculation
- Walk-forward used no-trade baseline strategy (infrastructure test only)
- Cost stress tested on no-trade strategy (0 trades = 0 impact)
- OOS and HOLDOUT splits not yet evaluated

## Reproducibility
Dataset hash: e182346101e28d26
Parameter hash: d29a28f72e6fdcdb
Code version: phase-7-step-7.2
