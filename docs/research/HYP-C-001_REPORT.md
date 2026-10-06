# HYP-C-001 RESEARCH REPORT
## Trend Pullback Continuation — BTCUSDT H4 TRAIN

**WEAK/REJECTED is an acceptable research outcome.**

---

## A. Hypothesis

> After an objectively defined trend (EMA20 > EMA50 for a minimum of 3 consecutive
> bars), a counter-trend pullback (close < EMA20 for LONG, close > EMA20 for SHORT)
> followed by a confirmation bar (close > EMA20 for LONG, close < EMA20 for SHORT)
> produces positive forward returns relative to the unconditional baseline.

Research question:
Does the Trend Pullback Continuation pattern produce a statistically significant
forward-return anomaly relative to baseline on BTCUSDT H4 TRAIN data?

---

## B. Formal Specification

### Trend (LONG)

```
EMA20[t] > EMA50[t]
for at least TREND_MIN_BARS = 3 consecutive bars
```

### Trend (SHORT)

```
EMA20[t] < EMA50[t]
for at least TREND_MIN_BARS = 3 consecutive bars
```

### Pullback (LONG)

```
close[t] < EMA20[t]                              (price dips below fast EMA)
AND close[t] >= EMA50[t] * (1 - 0.005)          (not invalidated — within 0.5%)
```

### Pullback (SHORT)

```
close[t] > EMA20[t]                              (price rises above fast EMA)
AND close[t] <= EMA50[t] * (1 + 0.005)          (not invalidated — within 0.5%)
```

### Invalidation

```
LONG:  close[t] < EMA50[t] * (1 - PULLBACK_TOLERANCE)   -> sequence terminated
SHORT: close[t] > EMA50[t] * (1 + PULLBACK_TOLERANCE)   -> sequence terminated
```

### Confirmation (LONG)

```
close[t] > EMA20[t]           (price returned above fast EMA after pullback)
on a bar STRICTLY AFTER the pullback bar
```

### Confirmation (SHORT)

```
close[t] < EMA20[t]           (price returned below fast EMA after pullback)
on a bar STRICTLY AFTER the pullback bar
```

### Event

```
EVENT registered at confirmation_candle.available_at
available_at = confirmation_candle.close_time
```

---

## C. Dataset

```
Symbol:    BTCUSDT
Timeframe: H4
Period:    2024-01-01 to 2026-09-30
Total:     6020 candles
```

## D. Dataset Hash

```
e182346101e28d26
```

Hash verified before research. STOP CONDITION would trigger if hash differs.

---

## E. ParameterSnapshot

| Parameter | Value |
|---|---|
| ema_fast_period | 20 |
| ema_slow_period | 50 |
| trend_min_bars | 3 |
| pullback_tolerance | 0.005 (0.5%) |
| horizons | [4, 8, 16, 32] |

---

## F. Parameter Hash

```
d8011966e54c2f5b
```

Computed as `_compute_hash(parameters)`. Immutable after registration.
Parameters were registered before seeing any results.

---

## G. Trend Definition

EMA (Exponential Moving Average) computed causally:

```
alpha = 2 / (period + 1)
EMA[t] = alpha * close[t] + (1 - alpha) * EMA[t-1]
Seed:    EMA[period-1] = SMA(close[0:period])
```

No future data. EMA[t] depends only on close[0..t].

EMA20 (`alpha = 2/21 ≈ 0.0952`) reacts faster to price changes than
EMA50 (`alpha = 2/51 ≈ 0.0392`).

**LONG trend**: EMA20[t] > EMA50[t] for at least 3 consecutive bars.
**SHORT trend**: EMA20[t] < EMA50[t] for at least 3 consecutive bars.

---

## H. Pullback Definition

After trend establishment, price must:
- **LONG**: close below EMA20 (but not below EMA50*(1-0.5%))
- **SHORT**: close above EMA20 (but not above EMA50*(1+0.5%))

If price exceeds the invalidation zone (0.5% beyond EMA50), the sequence
is terminated. No event is emitted.

---

## I. Confirmation Definition

After pullback, price must:
- **LONG**: close above EMA20 on the NEXT available bar
- **SHORT**: close below EMA20 on the NEXT available bar

Pullback and confirmation cannot be on the same bar (strictly sequential).

---

## J. available_at Semantics

```
event.confirmation_available_at = confirmation_candle.available_at
                                 = confirmation_candle.close_time
```

This is the earliest moment the full TREND → PULLBACK → CONFIRMATION
sequence is known. No future data is used.

Forward returns measured from this timestamp.

---

## K. No-Lookahead Guarantees

1. `EMA[t]` uses only `close[0..t]` — verified by `test_ema_causal_future_does_not_affect_past`
2. Trend state at bar `t` uses EMA values at `t` and prior bars only
3. Pullback detected at bar `t` using only `close[t]` and `EMA[t]`
4. Confirmation detected at bar `t` using only `close[t]` and `EMA[t]`
5. `available_at = confirmation_candle.close_time` — earliest knowledge moment
6. **Mutation test** (`test_mutation_future_candles_does_not_change_event`):
   Changing candles after confirmation bar does not change event classification

---

## L. Warmup

EMA_SLOW_PERIOD = 50 bars required for valid EMA50.
Events cannot occur during warmup (first 50 bars).
TRAIN starts 2024-01-01; first eligible event after warmup.

---

## M. Event Counts (TRAIN)

| Direction | Count |
|---|---|
| LONG | 58 |
| SHORT | 48 |
| **TOTAL** | **106** |

TRAIN period: 2024-01-01 to 2025-04-01 (2736 candles)

---

## N. TRAIN Metrics

| Horizon | Dir | N | Mean | Median | WinRate | Std | t-stat | p-value |
|---|---|---|---|---|---|---|---|---|
| H4  | LONG  | 58 | +0.00349 | +0.00234 | 0.569 | 0.02304 | 1.154 | 0.2534 |
| H4  | SHORT | 47 | +0.00177 | -0.00016 | 0.489 | 0.02363 | 0.515 | 0.6091 |
| H8  | LONG  | 58 | +0.00395 | -0.00039 | 0.483 | 0.02931 | 1.026 | 0.3091 |
| H8  | SHORT | 47 | +0.00445 | +0.00229 | 0.532 | 0.03210 | 0.951 | 0.3464 |
| H16 | LONG  | 58 | +0.01124 | +0.00494 | 0.569 | 0.04800 | 1.784 | 0.0798 |
| H16 | SHORT | 47 | +0.01007 | +0.00588 | 0.575 | 0.03709 | 1.862 | 0.0691 |
| H32 | LONG  | 56 | **+0.02429** | **+0.01235** | **0.607** | 0.06275 | **2.896** | **0.0054** |
| H32 | SHORT | 47 | +0.01102 | -0.00132 | 0.489 | 0.05193 | 1.454 | 0.1527 |

---

## O. Baseline (Unconditional Forward Return)

| Horizon | Mean | WinRate | N |
|---|---|---|---|
| H4  | +0.00110 | 0.5272 | 2682 |
| H8  | +0.00219 | 0.5310 | 2678 |
| H16 | +0.00439 | 0.5270 | 2670 |
| H32 | +0.00950 | 0.5384 | 2654 |

**HYP-C vs Baseline excess:**

| Horizon | Dir | HYP-C Mean | Baseline | Excess |
|---|---|---|---|---|
| H32 | LONG | +0.02429 | +0.00950 | **+0.01479** |
| H16 | LONG | +0.01124 | +0.00439 | +0.00685 |
| H16 | SHORT | +0.01007 | +0.00439 | +0.00568 |
| H32 | SHORT | +0.01102 | +0.00950 | +0.00152 |

LONG H32 shows the largest excess over baseline (+1.48%).

---

## P. Multiple Testing

8 tests: LONG × {H4, H8, H16, H32} + SHORT × {H4, H8, H16, H32}

Bonferroni threshold: α/n = 0.05/8 = **0.00625**

| Test | p-value | Bonferroni | Holm |
|---|---|---|---|
| LONG  H32 | **0.00541** | **REJECT** | **SIG** |
| SHORT H16 | 0.06906 | ACCEPT | n.s. |
| LONG  H16 | 0.07978 | ACCEPT | n.s. |
| SHORT H32 | 0.15268 | ACCEPT | n.s. |
| LONG  H4  | 0.25337 | ACCEPT | n.s. |
| LONG  H8  | 0.30911 | ACCEPT | n.s. |
| SHORT H8  | 0.34639 | ACCEPT | n.s. |
| SHORT H4  | 0.60907 | ACCEPT | n.s. |

**1/8 tests survive Bonferroni correction.**
LONG H32 is the only test to survive multiple-testing correction.
This is marginally below the threshold (0.00541 < 0.00625).

---

## Q. Bootstrap 95% CIs

| Direction | Horizon | CI Lower | CI Upper | Contains Zero |
|---|---|---|---|---|
| LONG  | H4  | -0.00244 | +0.00916 | YES |
| LONG  | H8  | -0.00378 | +0.01132 | YES |
| LONG  | H16 | -0.00007 | +0.02375 | YES |
| **LONG** | **H32** | **+0.00858** | **+0.04130** | **NO** |
| SHORT | H4  | -0.00499 | +0.00884 | YES |
| SHORT | H8  | -0.00379 | +0.01296 | YES |
| SHORT | H16 | -0.00041 | +0.02177 | YES |
| SHORT | H32 | -0.00254 | +0.02836 | YES |

**Only LONG H32 bootstrap CI excludes zero.**

---

## R. Cost Model

```
Taker fee:  0.055% per leg
Slippage:   0.05% per leg
Net cost:   0.105% one-way = 0.21% round-trip
```

Event study forward return = gross return from entry to exit.
Cost adjustment is a research sensitivity check, not a full execution model.
Funding not included (limitation).

---

## S. Cost Robustness (Net Return After Round-Trip Cost)

| Cost Mult | LH4 | LH8 | LH16 | **LH32** | SH4 | SH8 | SH16 | SH32 |
|---|---|---|---|---|---|---|---|---|
| 1.00x | +0.0014 | +0.0018 | +0.0091 | **+0.0222** | -0.0003 | +0.0024 | +0.0080 | +0.0089 |
| 1.25x | +0.0009 | +0.0013 | +0.0086 | **+0.0217** | -0.0009 | +0.0018 | +0.0074 | +0.0084 |
| 1.50x | +0.0003 | +0.0008 | +0.0081 | **+0.0211** | -0.0014 | +0.0013 | +0.0069 | +0.0079 |
| 2.00x | -0.0007 | -0.0003 | +0.0070 | **+0.0201** | -0.0024 | +0.0003 | +0.0059 | +0.0068 |

**LONG H32 remains positive under 2x cost (+0.0201).** This is noteworthy but
only for one horizon. Cost robustness should be evaluated in VALIDATION, not
used to select parameters.

---

## T. Walk-Forward

24 windows (train=300 bars, test=100 bars)

```
Total windows:       24
Completed:           24
Skipped (0 events):   0
Failed:               0
```

Events were present in every walk-forward window (no SKIPPED).
This is better temporal distribution than HYP-B (which had skipped windows).

Selected windows:

| Window | Test Period | LONG | SHORT |
|---|---|---|---|
| WF-01 | 2024-02-20 → 2024-03-07 | 7 | 0 |
| WF-02 | 2024-03-07 → 2024-03-24 | 0 | 4 |
| WF-22 | 2025-02-04 → 2025-02-20 | 0 | 7 |
| WF-24 | 2025-03-09 → 2025-03-26 | 2 | 4 |

Events distributed across the full TRAIN period.

---

## U. EdgeVerdict

```
EdgeVerdict.WEAK
```

**Reasoning:**

- 5/8 test combinations are "positive" (positive net return AND win_rate > 0.5)
- BUT only 1/8 survives Bonferroni correction (LONG H32, p=0.00541)
- For SUPPORTED, need ≥ 2 Bonferroni-significant AND ≥ 75% positive
- Ratio 5/8 = 62.5% is ≥ 50% but < 75% → WEAK (not REJECTED)
- LONG H32 is notable but SHORT H32 is not significant

Result: **WEAK** — edge cannot be declared from TRAIN alone.

---

## V. Limitations

1. **Sample size**: 58 LONG / 48 SHORT events. Minimum for VALIDATION_PROTOCOL
   is ≥200 events. TRAIN alone is insufficient for confident inference.

2. **Direction asymmetry**: LONG H32 passes correction, SHORT H32 does not.
   This asymmetry may be spurious at small sample sizes.

3. **Horizon selectivity**: The significant result is only at H32 (32 × 4h = 128h ≈ 5 days).
   H4, H8, H16 are not significant. This suggests the signal may reflect
   general market drift rather than a pattern-specific effect.

4. **Funding costs not included**: Forward returns are gross. Funding costs for
   long positions in perpetuals can be significant and are not modeled.

5. **Single asset**: Only BTCUSDT tested. Symbol stability is unknown.

6. **Single timeframe**: H4 only. Timeframe stability is unknown.

7. **TRAIN only**: VALIDATION and OOS not yet evaluated. TRAIN results
   may not generalize.

8. **LONG H32 CI margin**: Lower bound at 0.00858. If the true mean is
   at the CI lower bound, net return after costs would be ~0.008 − 0.0021 = 0.006,
   which is marginal.

---

## W. Anomalous Files (Repository Hygiene)

The following files were observed to be present and are NOT part of the research dataset:

```
research\datasets\raw\bybit\BTCUSDT\H4\2026-08-28_2026-09-30.json
_step7_3_fix_backup_20261001_181532\
Текстовый документ.txt
```

The pipeline explicitly uses the canonical file `2024-01-01_2026-09-30.json`
and excludes any file with "2026-08-28" in the name.
These files require manual deletion by the user.

---

## X. ResultsStore

File: `docs/research/hyp_c_001_results.jsonl`

2 runs persisted (1 from test infrastructure, 1 from TRAIN run).
Both COMPLETED runs recorded. No runs deleted.

---

## Y. Reproducibility

To reproduce TRAIN results:

```bash
cd "C:\Users\rusla\проект мульти\trading-bot новый -v3"
python -X utf8 scripts/run_hyp_c_train.py
```

Expected:
- Dataset hash: `e182346101e28d26`
- Parameter hash: `d8011966e54c2f5b`
- LONG events: 58, SHORT events: 48
- LONG H32 p-value: ~0.00541
- LONG H32 CI: [+0.00858, +0.04130]

---

## Z. Final Conclusion

```
HYP-C-001: WEAK
```

HYP-C-001 (Trend Pullback Continuation, EMA 20/50, BTCUSDT H4) shows:

- A single noteworthy signal: **LONG H32** passes Bonferroni correction
  (p=0.00541 < 0.00625) with a bootstrap CI that excludes zero
  ([+0.00858, +0.04130]).
- All other 7 test combinations are NOT statistically significant.
- The SHORT direction is consistently weaker.
- The signal is concentrated at the 32-bar horizon (~5 days), which may
  reflect general market uptrend drift rather than a structural pattern effect.

**Decision: HYP-C-001 is classified as WEAK.**

- NOT advanced to VALIDATION automatically.
- Not considered sufficient evidence of edge from TRAIN alone.
- The LONG H32 signal warrants further investigation in a controlled VALIDATION
  step, but only after documenting and freezing this TRAIN result.
- HYP-C-001 parameters are immutable (`parameter_hash: d8011966e54c2f5b`).
- HOLDOUT was NOT used.

---

## AA. Git Commit

See `phase-7/hyp-c-001: trend pullback continuation research`

---

*Report generated: 2026-10-06*
*HYP-A-001 changed: NO*
*HYP-B-001 changed: NO*
*HOLDOUT used: NO*
*Lookahead detected: NO*
