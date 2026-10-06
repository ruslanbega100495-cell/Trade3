# HYP-B-001 — Breakout + Retest — TRAIN Research Report

**Date**: 2026-10-06  
**Status**: TRAIN COMPLETED — WEAK — DO NOT ADVANCE TO VALIDATION  
**Researcher**: V3 Research Engine  
**Version**: phase-7-hyp-b-001

---

## A. Hypothesis

A directional breakout of a prior N-bar high/low, followed by a retest of the broken level and
confirmation that the level holds, produces forward returns that are statistically
distinguishable from zero and superior to the unconditional baseline.

This is an event study. Not a trading strategy. Not proof of edge.

---

## B. Formal Definition

### Breakout (step 1)

For each candle `t`:

```
level_high[t] = max(high[t-20 : t])   ← previous 20 bars only, bar t excluded
level_low[t]  = min(low[t-20 : t])

LONG  breakout: close[t] > level_high[t]
SHORT breakout: close[t] < level_low[t]
```

Both directions evaluated independently on the same candle.

### Retest (step 2)

After a valid breakout at bar `b` with level `L`:

```
LONG  retest: any bar j > b where  low[j]  <= L * (1 + tolerance)
                               AND high[j] >= L * (1 - tolerance)
              AND close[j] does NOT invalidate (close[j] >= L * (1 - invalidation_tolerance))

SHORT retest: any bar j > b where  high[j] >= L * (1 - tolerance)
                               AND low[j]  <= L * (1 + tolerance)
              AND close[j] does NOT invalidate (close[j] <= L * (1 + invalidation_tolerance))
```

First retest bar `r` per breakout is used. If price invalidates before retest → sequence aborted.

### Confirmation (step 3)

```
LONG  confirmation: first bar c > r where close[c] > L
                    AND close[c] does NOT invalidate
SHORT confirmation: first bar c > r where close[c] < L
                    AND close[c] does NOT invalidate
```

### Entry Event

```
available_at = confirmation_candle.available_at
             = confirmation_candle.close_time
```

No future information used. The event becomes known only after the confirmation candle closes.

### Invalidation

```
LONG  invalidated: close < L * (1 - invalidation_tolerance)
SHORT invalidated: close > L * (1 + invalidation_tolerance)
```

Invalidation during retest search or confirmation search → sequence aborted, no event.

---

## C. Dataset

| Field | Value |
|---|---|
| Symbol | BTCUSDT |
| Timeframe | H4 |
| Source | Bybit V5 public klines |
| Full period | 2024-01-01 → 2026-09-30 |
| Total candles | 6020 |
| **Dataset hash** | **e182346101e28d26** |

---

## D. Data Splits

| Split | Period | Candles | Status |
|---|---|---|---|
| TRAIN | 2024-01-01 → 2025-04-01 | 2736 | Used |
| VALIDATION | 2025-04-01 → 2025-10-01 | 1098 | NOT loaded |
| OOS | 2025-10-01 → 2026-07-01 | 1638 | NOT loaded |
| HOLDOUT | 2026-07-01 → 2026-10-01 | 548 | NOT loaded, SEALED |

HOLDOUT was not accessed at any point.

---

## E. Parameter Snapshot

| Parameter | Value |
|---|---|
| `breakout_lookback` | 20 |
| `retest_tolerance` | 0.001 (0.10%) |
| `invalidation_tolerance` | 0.001 (0.10%) |
| `horizons` | [4, 8, 16, 32] |
| `taker_fee` | 0.00055 (0.055%) |
| `slippage` | 0.0005 (0.05%) |
| `net_cost_rate` | 0.00105 (0.105%) one-way |
| **parameter_hash** | **437f11b66cb07fc3** |
| `code_version` | phase-7-hyp-b-001 |
| `dataset_hash` | e182346101e28d26 |
| `strategy_version` | event-study-only |
| `cost_model_version` | v1-taker-only |
| `feature_set_version` | raw-ohlcv-v1 |

Parameters were pre-registered before any results were observed.
No post-hoc tuning was performed.

---

## F. Event Counts (TRAIN)

| Direction | Count |
|---|---|
| LONG | 66 |
| SHORT | 45 |
| **TOTAL** | **111** |
| Period | 2024-01-01 → 2025-04-01 (460 days, 2736 bars) |

Average: ~0.24 events per day, ~1.0 event per 4 days.

---

## G. TRAIN Forward Return Results

### Gross Returns

| Horizon | Dir | Valid N | Mean | Median | Win Rate | Std | t-stat | p-value |
|---|---|---|---|---|---|---|---|---|
| H4 | LONG | 66 | +0.00191 | +0.00154 | 0.530 | 0.02007 | 0.774 | 0.4417 |
| H4 | SHORT | 45 | −0.00378 | −0.00283 | 0.444 | 0.02475 | −1.024 | 0.3115 |
| H8 | LONG | 66 | +0.00455 | +0.00095 | 0.530 | 0.02843 | 1.302 | 0.1976 |
| H8 | SHORT | 45 | −0.00277 | −0.00546 | 0.422 | 0.02865 | −0.648 | 0.5204 |
| H16 | LONG | 66 | +0.00274 | +0.00186 | 0.530 | 0.03845 | 0.579 | 0.5647 |
| H16 | SHORT | 44 | −0.00001 | −0.00257 | 0.455 | 0.04160 | −0.002 | 0.9982 |
| H32 | LONG | 65 | +0.00745 | +0.00900 | 0.554 | 0.05820 | 1.032 | 0.3061 |
| H32 | SHORT | 44 | +0.00622 | +0.00526 | 0.523 | 0.05552 | 0.743 | 0.4613 |

**All p-values >> 0.05. No horizon is statistically significant at conventional thresholds.**

### t-test Interpretation

One-sample t-test H₀: population mean = 0.

The smallest p-value is LONG H8 at 0.198 — far from significance.  
With 8 tests and Bonferroni threshold = 0.00625, no test survives correction.

---

## H. Baseline Comparison

Unconditional baseline (all bars after warmup, 2736 − 20 = 2716 eligible):

| Horizon | Baseline Mean | Baseline Win Rate | LONG Mean | LONG vs Base | SHORT Mean | SHORT vs Base |
|---|---|---|---|---|---|---|
| H4 | +0.00118 | 0.528 | +0.00191 | +0.00073 | −0.00378 | −0.00496 |
| H8 | +0.00233 | 0.533 | +0.00455 | +0.00222 | −0.00277 | −0.00510 |
| H16 | +0.00469 | 0.530 | +0.00274 | −0.00195 | −0.00001 | −0.00470 |
| H32 | +0.00954 | 0.539 | +0.00745 | −0.00209 | +0.00622 | −0.00332 |

**LONG returns are not consistently above baseline. At H16 and H32, LONG returns are below the unconditional baseline.**

**SHORT returns are below baseline at all horizons.**

The retest structure does not produce clear incremental value over the unconditional market return.

---

## I. Multiple Testing (Bonferroni + Holm)

Family: `HYP-B-breakout-retest-BTCUSDT-H4`  
Tests: 8 (4 horizons × 2 directions)  
Bonferroni threshold α = 0.05 / 8 = **0.00625**

| Test ID | p-value | Bonferroni | Holm |
|---|---|---|---|
| HYP-B-001-LONG-H8 | 0.19762 | n.s. | n.s. |
| HYP-B-001-LONG-H32 | 0.30605 | n.s. | n.s. |
| HYP-B-001-SHORT-H4 | 0.31153 | n.s. | n.s. |
| HYP-B-001-LONG-H4 | 0.44166 | n.s. | n.s. |
| HYP-B-001-SHORT-H32 | 0.46130 | n.s. | n.s. |
| HYP-B-001-SHORT-H8 | 0.52039 | n.s. | n.s. |
| HYP-B-001-LONG-H16 | 0.56465 | n.s. | n.s. |
| HYP-B-001-SHORT-H16 | 0.99816 | n.s. | n.s. |

**Result: 0 of 8 tests survive multiple-testing correction.**

---

## J. Bootstrap 95% Confidence Intervals (Mean Return)

All confidence intervals were estimated using bootstrap percentile method (n=500, seed=42):

| Direction | Horizon | CI Lower | CI Upper | Contains Zero |
|---|---|---|---|---|
| LONG | H4 | −0.00292 | +0.00649 | YES |
| LONG | H8 | −0.00205 | +0.01166 | YES |
| LONG | H16 | −0.00684 | +0.01181 | YES |
| LONG | H32 | −0.00884 | +0.02068 | YES |
| SHORT | H4 | −0.01091 | +0.00272 | YES |
| SHORT | H8 | −0.01117 | +0.00566 | YES |
| SHORT | H16 | −0.01246 | +0.01276 | YES |
| SHORT | H32 | −0.01157 | +0.02262 | YES |

**All 8 CIs contain zero. No direction or horizon shows a CI strictly above (or below) zero.**

---

## K. Cost Model

```
taker_fee   = 0.055%  (0.00055)
slippage    = 0.050%  (0.0005)
net_cost    = 0.105%  one-way
round_trip  = 0.210%  (0.0021)
```

Funding not included (event study forward-return proxy only). This is a documented limitation.

### Net Returns After Round-Trip Cost (1x)

| Horizon | LONG net | SHORT net |
|---|---|---|
| H4 | −0.0002 | −0.0059 |
| H8 | +0.0025 | −0.0049 |
| H16 | +0.0006 | −0.0021 |
| H32 | +0.0053 | +0.0041 |

After subtracting round-trip costs, only LONG H8, H16, H32 and SHORT H32 remain marginally positive.

---

## L. Cost Robustness

| Multiplier | LH4 | LH8 | LH16 | LH32 | SH4 | SH8 | SH16 | SH32 |
|---|---|---|---|---|---|---|---|---|
| 1.00x | −0.0002 | +0.0025 | +0.0006 | +0.0053 | −0.0059 | −0.0049 | −0.0021 | +0.0041 |
| 1.25x | −0.0007 | +0.0019 | +0.0001 | +0.0048 | −0.0064 | −0.0054 | −0.0026 | +0.0036 |
| 1.50x | −0.0012 | +0.0014 | −0.0004 | +0.0043 | −0.0069 | −0.0059 | −0.0032 | +0.0031 |
| 2.00x | −0.0023 | +0.0004 | −0.0015 | +0.0032 | −0.0080 | −0.0070 | −0.0042 | +0.0020 |

At 2× cost, only LH32 (+0.0032) and SH32 (+0.0020) remain positive.  
Margin is thin and not statistically significant, so cost stress does not rescue the hypothesis.

---

## M. Parameter Neighbourhood

Parameter neighbourhood analysis was not performed separately.  
The parameters used (lookback=20, tolerance=0.001, invalidation=0.001) represent the canonical
research configuration, consistent with the HYP-A-001 baseline.

Any alternative parameter set would constitute a new hypothesis version with a new parameter_hash.

---

## N. Walk-Forward (Event Study per Window)

Configuration: train_bars=300, test_bars=100, step=100 bars.  
Total windows: 24 | Completed: 23 | Skipped (0 events): 1 | Failed: 0

| Window | Test Period | LONG events | SHORT events | Status |
|---|---|---|---|---|
| WF-01 | 2024-02-20 → 2024-03-07 | 4 | 0 | COMPLETED |
| WF-02 | 2024-03-07 → 2024-03-24 | 2 | 1 | COMPLETED |
| WF-03 | 2024-03-24 → 2024-04-10 | 1 | 0 | COMPLETED |
| WF-04 | 2024-04-10 → 2024-04-26 | 0 | 3 | COMPLETED |
| WF-05 | 2024-04-26 → 2024-05-13 | 1 | 4 | COMPLETED |
| WF-06 | 2024-05-13 → 2024-05-30 | 2 | 0 | COMPLETED |
| WF-07 | 2024-05-30 → 2024-06-15 | 1 | 0 | COMPLETED |
| WF-08 | 2024-06-15 → 2024-07-02 | 1 | 3 | COMPLETED |
| WF-09 | 2024-07-02 → 2024-07-19 | 2 | 3 | COMPLETED |
| WF-10 | 2024-07-19 → 2024-08-04 | 3 | 4 | COMPLETED |
| WF-11 | 2024-08-04 → 2024-08-21 | 1 | 2 | COMPLETED |
| WF-12 | 2024-08-21 → 2024-09-07 | 1 | 2 | COMPLETED |
| WF-13 | 2024-09-07 → 2024-09-23 | 5 | 2 | COMPLETED |
| WF-14 | 2024-09-23 → 2024-10-10 | 2 | 4 | COMPLETED |
| WF-15 | 2024-10-10 → 2024-10-27 | 3 | 1 | COMPLETED |
| WF-16 | 2024-10-27 → 2024-11-12 | 6 | 1 | COMPLETED |
| WF-17 | 2024-11-12 → 2024-11-29 | 3 | 0 | COMPLETED |
| WF-18 | 2024-11-29 → 2024-12-16 | 3 | 1 | COMPLETED |
| WF-19 | 2024-12-16 → 2025-01-01 | 1 | 1 | COMPLETED |
| WF-20 | 2025-01-01 → 2025-01-18 | 7 | 2 | COMPLETED |
| WF-21 | 2025-01-18 → 2025-02-04 | 1 | 3 | COMPLETED |
| WF-22 | 2025-02-04 → 2025-02-20 | 0 | 0 | SKIPPED |
| WF-23 | 2025-02-20 → 2025-03-09 | 1 | 2 | COMPLETED |
| WF-24 | 2025-03-09 → 2025-03-26 | 2 | 1 | COMPLETED |

Walk-forward event counts are low per window (typically 1-7 events).  
Per-window forward return distributions cannot be reliably estimated at this granularity.

---

## O. Limitations

1. **Sample size**: 66 LONG and 45 SHORT events over 460 days. This is a small sample.
   The VALIDATION_PROTOCOL requires ≥ 200 trades for statistical significance — this threshold
   is not met. With N=66, the power to detect moderate effects is low.

2. **Funding not modeled**: Forward-return proxy excludes perpetual funding costs.
   BTCUSDT H4 funding is typically 0.01% per 8h for LONG, which would reduce LONG returns
   by ~0.04% per bar for H4 horizons. This would make LONG H4 net return more negative.

3. **Aggregated forward returns only**: The event study does not model intra-period
   path risk (stop-loss, liquidation). A trade might look profitable at H32 but have
   been stopped out before H32.

4. **Single parameter configuration**: Only one set of parameters was tested
   (lookback=20, tolerance=0.001). The hypothesis was designed with these pre-specified.
   A different configuration would constitute a new hypothesis.

5. **Walk-forward windows too small**: 100-bar test windows contain 1–7 events each,
   making per-window statistics unreliable. Walk-forward confirms event frequency
   but cannot reliably measure directional consistency.

6. **Comparison to HYP-A baseline not computed**: The incremental value of the retest
   structure vs. a simple breakout (HYP-A) has not been formally tested.

---

## P. Edge Verdict

```
EdgeVerdict.WEAK
```

### Reasoning

**LONG direction**: Shows positive gross mean returns at all horizons (+0.19% to +0.75%).
Win rates marginally above 0.5 (0.530–0.554). However:
- No horizon survives Bonferroni correction (smallest p=0.198 >> 0.00625)
- All bootstrap CIs contain zero
- LONG H16 and H32 returns are BELOW the unconditional baseline

**SHORT direction**: Negative mean returns at H4–H16. H32 shows +0.62% gross but with
p=0.461 and CI containing zero. Short events occur in a rising BTCUSDT market (TRAIN
covers mostly 2024 bull run), so structural bias may be present.

**Conclusion**: There is no statistically reliable evidence that the breakout+retest
structure produces returns distinguishable from zero or from the unconditional baseline
at any horizon tested. The positive LONG signal is weak, inconsistent across horizons,
and does not survive multiple-testing correction.

**TRAIN VERDICT: WEAK — NOT SUFFICIENT TO ADVANCE TO VALIDATION**

---

## Q. Decision

HYP-B-001 is **not promoted to VALIDATION evaluation** based on TRAIN results.

Reasons:
1. No test survives Bonferroni correction (0/8)
2. All bootstrap CIs contain zero
3. LONG returns are below unconditional baseline at H16 and H32
4. Sample too small for reliable inference (N=66 LONG, N=45 SHORT)
5. Funding not modeled — actual returns would be lower for LONG
6. The retest structure does not demonstrate incremental value vs. unconditional baseline

This does NOT mean HYP-B is conclusively rejected. With more data, different parameters,
or a different market regime, the structure might show different properties.
It means the current evidence from TRAIN is insufficient.

### What this is NOT:

- This is NOT a license to optimize parameters to achieve better results
- This is NOT a license to look at OOS/HOLDOUT to rescue the hypothesis
- This is NOT a failed experiment — a WEAK TRAIN result is a valid research outcome

### HOLDOUT

HOLDOUT (2026-07-01 → 2026-10-01) was NOT accessed. It remains sealed.

---

## R. ResultsStore Entries

3 run(s) stored in `docs/research/hyp_b_001_results.jsonl`:
- 2 runs from test execution
- 1 run from TRAIN research pipeline

All entries are preserved. No entries deleted.

---

## S. Tests

**707 passed, 0 failed** (total suite)  
**34 HYP-B-specific tests** (test_hyp_b_001.py × 31 + test_hyp_b_001_spec.py × 3)

Tests cover:
- Long/short breakout detection
- No current-bar leakage (level excludes bar i's own high)
- available_at semantics for all three event stages
- Retest tolerance boundary
- Invalidation blocking
- Single-sequence-per-breakout enforcement
- Independent LONG/SHORT processing
- Parameter hash determinism
- ParameterSnapshot structure
- Registry registration and duplicate protection
- Study runner stores completed and failed runs
- MultipleTestingTracker populated in runner
- Baseline A populated
- Zero-event behavior returns INCONCLUSIVE
- Cost stress summary populated
- Walk-forward returns result
- Deterministic experiment identity
- Report hypothesis_id correctness

---

## T. Files Created / Modified

| File | Action |
|---|---|
| [src/trading_engine/research/hypotheses/hyp_b_001.py](../../src/trading_engine/research/hypotheses/hyp_b_001.py) | Extended: HORIZONS, cost constants, make_hypothesis, make_parameter_snapshot, baselines |
| [src/trading_engine/research/hypotheses/study_runner_b.py](../../src/trading_engine/research/hypotheses/study_runner_b.py) | Created: full HYP-B pipeline |
| [tests/unit/test_hyp_b_001.py](../../tests/unit/test_hyp_b_001.py) | Extended: +24 new tests |
| [scripts/run_hyp_b_train.py](../../scripts/run_hyp_b_train.py) | Created: TRAIN research runner |
| [docs/research/HYP-B-001_REPORT.md](HYP-B-001_REPORT.md) | Created: this report |
| [docs/research/hyp_b_001_results.jsonl](hyp_b_001_results.jsonl) | Created: ResultsStore persistence |

---

## U. Git Commit

`phase-7/hyp-b-001: breakout retest research`

---

## V. Next Recommended Step

HYP-B-001 is WEAK on TRAIN. The correct next step is one of:

1. **Proceed to HYP-C (Trend Pullback Continuation)** — HYP-B is recorded as WEAK,
   not advanced to VALIDATION, and research continues with the next hypothesis in the
   pre-registered list.

2. **Analyze limitations** — If there is a specific theoretical reason to believe
   the parameters or detection logic could be improved without lookahead,
   a new hypothesis version (HYP-B-002) with different pre-registered parameters
   can be created as a separate independent experiment.

**Do NOT** use VALIDATION or OOS data to rescue or tune HYP-B-001.  
**Do NOT** modify HYP-B-001 parameters retrospectively.  
**The current HYP-B-001 result is final for this parameter configuration.**
