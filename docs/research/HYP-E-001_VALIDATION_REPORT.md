# HYP-E-001 VALIDATION REPORT

**Research phase:** Phase 7 (Edge Discovery)
**Split:** VALIDATION only — [2025-04-01, 2025-10-01)
**Date:** 2026-10-06
**Researcher:** automated pipeline (frozen parameters, no manual tuning)

---

## 1. Status

TRAIN parameters were frozen before VALIDATION.

No parameter optimization was performed on VALIDATION.

No HOLDOUT data was accessed.

No OOS data was accessed.

No changes were made to HYP-A/B/C/D.

No lookahead was detected.

---

## 2. Hypothesis

When the 4-bar ROC exceeds +1% (LONG) or falls below -1% (SHORT), AND current bar
volume is ≥ 1.5× the mean of the previous 20 bars' volume, do forward returns at
horizons [4, 8, 16, 32] bars exceed the unconditional baseline?

This is an event study — not a trading strategy.

---

## 3. Frozen Parameters

| Parameter | Value |
|---|---|
| MOMENTUM_LOOKBACK | 4 bars |
| MOMENTUM_THRESHOLD | 0.01 (1%) |
| VOLUME_LOOKBACK | 20 bars |
| VOLUME_RATIO_THRESHOLD | 1.5× |
| HORIZONS | [4, 8, 16, 32] |
| Net cost rate (one-way) | 0.1050% |

---

## 4. Parameter Hash

`6da3073a65dd08f8`

Verified before and after run. No change.

---

## 5. Dataset

| Property | Value |
|---|---|
| Symbol | BTCUSDT |
| Timeframe | H4 |
| Dataset file | `2024-01-01_2026-09-30.json` |
| Total candles (all splits) | 6,020 |

---

## 6. Dataset Hash

`e182346101e28d26` ✓

---

## 7. Split

| Split | Period | Candles | Used |
|---|---|---|---|
| TRAIN | 2024-01-01 – 2025-04-01 | 2,736 | Reference only (not re-run) |
| **VALIDATION** | **2025-04-01 – 2025-10-01** | **1,098** | **YES** |
| OOS | 2025-10-01 – 2026-07-01 | — | NOT LOADED |
| HOLDOUT | 2026-07-01 – 2026-10-01 | — | NOT LOADED |

---

## 8. Event Definition

```
ROC_4[t]         = close[t] / close[t-4] - 1
prev_vol_mean[t] = mean(volume[t-20], ..., volume[t-1])   # excludes t
volume_ratio[t]  = volume[t] / prev_vol_mean[t]

LONG  event: ROC_4[t] >= +0.01 AND volume_ratio[t] >= 1.5
SHORT event: ROC_4[t] <= -0.01 AND volume_ratio[t] >= 1.5

available_at = candle[t].close_time
```

Volume baseline uses bars: `[t-20, t-1]` — excludes current bar (causal).

Overlapping events: **allowed** (same as TRAIN methodology — unchanged).

---

## 9. Lookahead Audit

**Lookahead detected: NO**

- `ROC_4[t]` uses `close[t]` and `close[t-4]` — both available at bar close
- `prev_vol_mean[t]` = `mean(volume[t-20..t-1])` — explicitly excludes `volume[t]`
- `volume_ratio[t]` uses `volume[t]` as numerator only (known at bar close)
- `available_at = candle[t].close_time`
- Forward return begins at `available_at`

Identical implementation to TRAIN. No code modifications.

---

## 10. Event Counts

| | TRAIN | VALIDATION |
|---|---|---|
| LONG | 201 | 64 |
| SHORT | 250 | 75 |
| **TOTAL** | **451** | **139** |

VALIDATION has fewer events as expected (1,098 candles vs 2,736 TRAIN candles).
Event rate: ~0.127 events/bar (slightly lower than TRAIN's ~0.165, consistent with
VALIDATION period having different market conditions).

---

## 11. Forward Return Results

### VALIDATION (gross)

| Horizon | Dir | Count | Mean | Median | WinRate | Std | t-stat | p-value |
|---|---|---|---|---|---|---|---|---|
| H4 | LONG | 64 | +0.00258 | −0.00056 | 0.4844 | 0.01454 | 1.419 | 0.16089 |
| H4 | SHORT | 73 | +0.00427 | +0.00424 | 0.6849 | 0.01639 | 2.229 | 0.02897 |
| H8 | LONG | 64 | +0.00966 | +0.00772 | 0.6719 | 0.02383 | 3.242 | 0.00190 |
| H8 | SHORT | 73 | +0.00790 | +0.00410 | 0.6438 | 0.01963 | 3.439 | 0.00097 |
| H16 | LONG | 62 | +0.01250 | +0.00874 | 0.6290 | 0.02904 | 3.389 | 0.00123 |
| H16 | SHORT | 73 | +0.01397 | +0.00972 | 0.6301 | 0.03145 | 3.795 | 0.00030 |
| H32 | LONG | 62 | +0.01363 | +0.01304 | 0.6613 | 0.03524 | 3.045 | 0.00343 |
| H32 | SHORT | 72 | +0.01845 | +0.01072 | 0.6111 | 0.04314 | 3.629 | 0.00053 |

### Baseline (unconditional, VALIDATION period)

| Horizon | Mean | WinRate | n |
|---|---|---|---|
| H4 | +0.00127 | 0.5279 | 1,074 |
| H8 | +0.00254 | 0.5514 | 1,070 |
| H16 | +0.00508 | 0.5687 | 1,062 |
| H32 | +0.01072 | 0.5860 | 1,046 |

Notable: LONG H4 win rate = 48.4% (below baseline 52.8%). Only weak cell.

---

## 12. Statistical Tests

6/8 cells Bonferroni-significant. Only LONG H4 (p=0.161) and SHORT H4 (p=0.029) do not survive Bonferroni.

---

## 13. Multiple Testing

**Bonferroni threshold: 0.006250** (α = 0.05 / 8)

| Test ID | p-value | Bonferroni | Holm |
|---|---|---|---|
| HYP-E-001-SHORT-H16 | **0.00030** | **REJECT** | **SIG** |
| HYP-E-001-SHORT-H32 | **0.00053** | **REJECT** | **SIG** |
| HYP-E-001-SHORT-H8 | **0.00097** | **REJECT** | **SIG** |
| HYP-E-001-LONG-H16 | **0.00123** | **REJECT** | **SIG** |
| HYP-E-001-LONG-H8 | **0.00190** | **REJECT** | **SIG** |
| HYP-E-001-LONG-H32 | **0.00343** | **REJECT** | **SIG** |
| HYP-E-001-SHORT-H4 | 0.02897 | ACCEPT | n.s. |
| HYP-E-001-LONG-H4 | 0.16089 | ACCEPT | n.s. |

**Bonferroni-significant: 6/8**
**Holm-significant: 6/8**

---

## 14. Bootstrap Confidence Intervals (95%)

| Direction | Horizon | CI Lower | CI Upper | Contains Zero |
|---|---|---|---|---|
| LONG | H4 | −0.00119 | +0.00592 | **YES** |
| LONG | H8 | +0.00468 | +0.01557 | **NO** ✓ |
| LONG | H16 | +0.00480 | +0.01965 | **NO** ✓ |
| LONG | H32 | +0.00489 | +0.02203 | **NO** ✓ |
| SHORT | H4 | +0.00048 | +0.00814 | **NO** ✓ |
| SHORT | H8 | +0.00373 | +0.01228 | **NO** ✓ |
| SHORT | H16 | +0.00665 | +0.02143 | **NO** ✓ |
| SHORT | H32 | +0.00805 | +0.02735 | **NO** ✓ |

7/8 CIs exclude zero. Only LONG H4 contains zero.

---

## 15. Cost Robustness

| Mult | LH4 | LH8 | LH16 | LH32 | SH4 | SH8 | SH16 | SH32 |
|---|---|---|---|---|---|---|---|---|
| 1.00× | +0.0005 | +0.0076 | +0.0104 | +0.0115 | +0.0022 | +0.0058 | +0.0119 | +0.0164 |
| 1.25× | −0.0000 | +0.0070 | +0.0099 | +0.0110 | +0.0016 | +0.0053 | +0.0113 | +0.0158 |
| 1.50× | −0.0006 | +0.0065 | +0.0093 | +0.0105 | +0.0011 | +0.0048 | +0.0108 | +0.0153 |
| 2.00× | −0.0016 | +0.0055 | +0.0083 | +0.0094 | +0.0001 | +0.0037 | +0.0098 | +0.0143 |

At 1.0× cost: 7/8 positive (LONG H4 = +0.0005, marginally positive).
At 2.0× cost: 7/8 positive (LONG H4 flips to −0.0016).

**Cost-robust cells: LONG H8, H16, H32; SHORT H4, H8, H16, H32 — all positive even at 2× cost.**

---

## 16. Walk-Forward

| Property | Value |
|---|---|
| Total windows | 7 |
| Completed | 7 |
| Skipped (0 events) | 0 |
| Failed | 0 |

All windows contain events. Note: VALIDATION has only 1,098 candles, so walk-forward
produces 7 windows (vs 24 on TRAIN). Each window has a non-trivial number of events.

Note: Walk-forward on VALIDATION uses the same window configuration as TRAIN
(train_bars=300, test_bars=100). Given VALIDATION has only 1,098 candles, the
windows cover the tail end of the period (starting after warmup=300 bars).
This is the same framework — no configuration change.

---

## 17. TRAIN vs VALIDATION Comparison

| Metric | TRAIN | VALIDATION |
|---|---|---|
| Period | 2024-01-01 – 2025-04-01 | 2025-04-01 – 2025-10-01 |
| Candles | 2,736 | 1,098 |
| LONG events | 201 | 64 |
| SHORT events | 250 | 75 |
| TOTAL events | 451 | 139 |
| H4 LONG mean | +0.00426 | +0.00258 |
| H8 LONG mean | +0.00540 | +0.00966 |
| H16 LONG mean | +0.01193 | +0.01250 |
| H32 LONG mean | +0.01562 | +0.01363 |
| H4 SHORT mean | +0.00197 | +0.00427 |
| H8 SHORT mean | +0.00274 | +0.00790 |
| H16 SHORT mean | +0.00635 | +0.01397 |
| H32 SHORT mean | +0.01599 | +0.01845 |
| Bonferroni sig | 3/8 | **6/8** |
| Positive cells (net) | 7/8 | **7/8** |
| Verdict | SUPPORTED | **SUPPORTED** |

VALIDATION shows **stronger** results than TRAIN: 6/8 Bonferroni (vs 3/8), longer-horizon
means broadly similar or higher. H4 LONG is the weakest cell in both splits (win rate
below baseline on VALIDATION). SHORT direction improved across all horizons.

Important caveat: VALIDATION covers a 6-month period in 2025 (Apr–Sep). TRAIN covered
15 months in 2024. Market regimes may differ. A single positive out-of-sample result
does not confirm production readiness.

---

## 18. Reproducibility

| Run | Events | Param Hash | Dataset Hash | Verdict |
|---|---|---|---|---|
| Run 1 | 139 (L=64, S=75) | `6da3073a65dd08f8` | `e182346101e28d26` | SUPPORTED |
| Run 2 | 139 (L=64, S=75) | `6da3073a65dd08f8` | `e182346101e28d26` | SUPPORTED |

**REPRODUCIBILITY: PASS** — deterministic results.

---

## 19. Regression Tests

**pytest: 881 passed, 0 failed**

HYP-A-001 unchanged: **YES** (git diff clean)
HYP-B-001 unchanged: **YES** (git diff clean)
HYP-C-001 unchanged: **YES** (git diff clean)
HYP-D-001 unchanged: **YES** (git diff clean)

---

## 20. Verdict

**`EdgeVerdict.SUPPORTED`**

Criteria (per project rules):
- SUPPORTED = ≥ 2 Bonferroni-significant AND ratio ≥ 0.75 (positive cells / total)
- Achieved: 6/8 Bonferroni-significant ✓, 7/8 positive net ✓

---

## 21. Limitations

1. **139 events** — smaller sample than TRAIN (451). Lower statistical power for H4.
2. **6 months only**: VALIDATION covers Apr–Sep 2025. A single time period.
3. **LONG H4 is weak**: win rate = 48.4%, CI contains zero, net barely positive.
4. **2025 market**: BTC Apr–Sep 2025 may have a specific regime. Not generalizable.
5. **SUPPORTED ≠ production-ready**: OOS [2025-10-01, 2026-07-01) not yet tested.
6. **Event clustering**: not formally tested. Temporal autocorrelation not modeled.
7. **Walk-forward**: only 7 windows (vs 24 on TRAIN) due to shorter period.

---

## 22. HOLDOUT Status

**HOLDOUT: NOT USED**

HOLDOUT split (2026-07-01 – 2026-10-01) was not loaded, not evaluated, not accessed.
No decisions were made based on HOLDOUT data.

---

## 23. Final Conclusion

HYP-E-001 (Momentum + Volume, frozen parameters `6da3073a65dd08f8`) survived the
predefined VALIDATION protocol on an out-of-sample period [2025-04-01, 2025-10-01).

- 6/8 cells Bonferroni-significant (stricter than TRAIN's 3/8)
- 7/8 cells positive net after transaction costs
- All bootstrap CIs except LONG H4 exclude zero
- Cost robust to 2× slippage for 7/8 cells
- Results fully reproducible

**SUPPORTED on VALIDATION does not mean live trading is proven.**

It means: the predefined edge definition survived a predefined out-of-sample test.
Next required step (if researcher chooses) would be OOS [2025-10-01 – 2026-07-01),
followed by HOLDOUT. Each step is an independent decision by the researcher.

The weakest cell (LONG H4) should be noted: win rate is below unconditional baseline
on VALIDATION. If any live implementation is ever considered, LONG H4 specifically
deserves scrutiny.

---

## Code References

| File | Purpose |
|---|---|
| `scripts/run_hyp_e_validation.py` | VALIDATION-only runner |
| `docs/research/hyp_e_001_validation_results.jsonl` | Stored validation results |
| `src/trading_engine/research/hypotheses/hyp_e_001.py` | Unchanged from TRAIN |
| `src/trading_engine/research/hypotheses/study_runner_e.py` | Unchanged from TRAIN |
