# HYP-E-001 — Momentum + Volume Event Study

**Research phase:** Phase 7 (Edge Discovery)
**Status:** COMPLETED — TRAIN split only
**Verdict:** `EdgeVerdict.SUPPORTED`
**Date:** 2026-10-06
**Researcher:** automated pipeline (no manual parameter tuning)

---

## A. Hypothesis

When the 4-bar Rate-of-Change (ROC) in price exceeds +1% (LONG) or falls below -1% (SHORT),
AND the current bar's volume is at least 1.5× the rolling mean of the previous 20 bars' volume,
do forward returns at horizons [4, 8, 16, 32] bars exceed the unconditional baseline?

**Formal null hypothesis:**
H₀: Mean forward return at horizon H for direction D is ≤ 0 (no positive edge).

**Alternative:**
H₁: Momentum + volume events produce positive forward returns relative to baseline.

---

## B. Formal Specification

```
ROC_4[t]         = close[t] / close[t-4] - 1
prev_vol_mean[t] = mean(volume[t-20], ..., volume[t-1])   # excludes t
volume_ratio[t]  = volume[t] / prev_vol_mean[t]

LONG  event: ROC_4[t] >= +0.01 AND volume_ratio[t] >= 1.5
SHORT event: ROC_4[t] <= -0.01 AND volume_ratio[t] >= 1.5

available_at = candle[t].close_time
```

Both conditions must hold simultaneously on the same bar. No look-forward.

---

## C. Pre-registered Parameters (immutable)

| Parameter | Value | Rationale |
|---|---|---|
| MOMENTUM_LOOKBACK | 4 bars | Short-term momentum (1 trading day on H4) |
| MOMENTUM_THRESHOLD | 0.01 (1%) | Minimum absolute move to qualify |
| VOLUME_LOOKBACK | 20 bars | Rolling mean period (previous bars only) |
| VOLUME_RATIO_THRESHOLD | 1.5× | Volume must meaningfully exceed baseline |
| HORIZONS | [4, 8, 16, 32] | H4 timeframe: 16d, 32d, 64d, 128d |
| Taker fee | 0.0550% | Bybit taker rate |
| Slippage | 0.0500% | Conservative estimate |
| Net cost rate | 0.1050% (one-way) | Fee + slippage |

---

## D. Parameter Hash

`6da3073a65dd08f8`

---

## E. Dataset

| Property | Value |
|---|---|
| Symbol | BTCUSDT |
| Timeframe | H4 |
| Dataset file | `2024-01-01_2026-09-30.json` |
| Total candles | 6,020 |

---

## F. Dataset Hash

`e182346101e28d26` ✓

---

## G. Split Definition (TRAIN only — OOS/HOLDOUT not loaded)

| Split | Period | Used |
|---|---|---|
| TRAIN | 2024-01-01 – 2025-04-01 | **YES** |
| VALIDATION | 2025-04-01 – 2025-10-01 | NOT LOADED |
| OOS | 2025-10-01 – 2026-07-01 | NOT LOADED |
| HOLDOUT | 2026-07-01 – 2026-10-01 | NOT LOADED |

**TRAIN candles: 2,736**

---

## H. Warmup

```
WARMUP_BARS = max(MOMENTUM_LOOKBACK, VOLUME_LOOKBACK) = max(4, 20) = 20 bars
```

At bar index 20:
- ROC_4[20] = close[20]/close[16] − 1 ✓ (needs index ≥ 4)
- prev_vol_mean[20] = mean(volume[0..19]) ✓ (needs index ≥ 20)

---

## I. Event Counts

| | Count |
|---|---|
| LONG events | 201 |
| SHORT events | 250 |
| **TOTAL events** | **451** |
| Period | 2024-01-01 – 2025-04-01 |

Event rate: ~0.165 events/bar (1 event per 6 bars). Substantially higher than HYP-D (107 events).

---

## J. Forward Returns (TRAIN, gross)

| Horizon | Dir | Count | Mean | Median | WinRate | Std | t-stat | p-value |
|---|---|---|---|---|---|---|---|---|
| H4 | LONG | 200 | +0.00426 | +0.00252 | 0.555 | 0.02320 | 2.599 | 0.01005 |
| H4 | SHORT | 250 | +0.00197 | +0.00395 | 0.564 | 0.02769 | 1.127 | 0.26071 |
| H8 | LONG | 200 | +0.00540 | +0.00467 | 0.560 | 0.03055 | 2.498 | 0.01330 |
| H8 | SHORT | 250 | +0.00274 | +0.00197 | 0.544 | 0.03574 | 1.214 | 0.22599 |
| H16 | LONG | 200 | +0.01193 | +0.00890 | 0.605 | 0.04272 | **3.951** | **0.00011** |
| H16 | SHORT | 249 | +0.00635 | +0.00599 | 0.562 | 0.04926 | 2.033 | 0.04316 |
| H32 | LONG | 200 | +0.01562 | +0.00801 | 0.560 | 0.06459 | **3.421** | **0.00076** |
| H32 | SHORT | 247 | +0.01599 | +0.01159 | 0.599 | 0.06100 | **4.120** | **0.00005** |

---

## K. Baseline (unconditional forward returns)

| Horizon | Mean | WinRate | n |
|---|---|---|---|
| H4 | +0.00118 | 0.5280 | 2,712 |
| H8 | +0.00233 | 0.5332 | 2,708 |
| H16 | +0.00469 | 0.5304 | 2,700 |
| H32 | +0.00954 | 0.5391 | 2,684 |

LONG H16 vs baseline: +0.01193 vs +0.00469 — event mean 2.5× baseline.
LONG H32 vs baseline: +0.01562 vs +0.00954 — event mean 1.6× baseline.
SHORT H32 vs baseline: +0.01599 vs +0.00954 — event mean 1.7× baseline.

---

## L. Multiple Testing Correction

**Bonferroni threshold: 0.006250** (α = 0.05 / 8 tests)

| Test ID | p-value | Bonferroni | Holm |
|---|---|---|---|
| HYP-E-001-SHORT-H32 | **0.00005** | **REJECT** | **SIG** |
| HYP-E-001-LONG-H16 | **0.00011** | **REJECT** | **SIG** |
| HYP-E-001-LONG-H32 | **0.00076** | **REJECT** | **SIG** |
| HYP-E-001-LONG-H4 | 0.01005 | ACCEPT | n.s. |
| HYP-E-001-LONG-H8 | 0.01330 | ACCEPT | n.s. |
| HYP-E-001-SHORT-H16 | 0.04316 | ACCEPT | n.s. |
| HYP-E-001-SHORT-H8 | 0.22599 | ACCEPT | n.s. |
| HYP-E-001-SHORT-H4 | 0.26071 | ACCEPT | n.s. |

**Bonferroni-significant: 3/8** (SUPPORTED requires ≥ 2 ✓)

---

## M. Bootstrap 95% Confidence Intervals

| Direction | Horizon | CI Lower | CI Upper | Contains Zero |
|---|---|---|---|---|
| LONG | H4 | +0.00111 | +0.00760 | **NO** ✓ |
| LONG | H8 | +0.00149 | +0.00955 | **NO** ✓ |
| LONG | H16 | +0.00659 | +0.01805 | **NO** ✓ |
| LONG | H32 | +0.00692 | +0.02439 | **NO** ✓ |
| SHORT | H4 | −0.00124 | +0.00525 | YES |
| SHORT | H8 | −0.00154 | +0.00762 | YES |
| SHORT | H16 | +0.00079 | +0.01278 | **NO** ✓ |
| SHORT | H32 | +0.00894 | +0.02469 | **NO** ✓ |

6/8 CIs exclude zero. LONG direction: all 4 CIs strictly positive. SHORT: only H32 and H16 exclude zero.

---

## N. Cost Robustness

Net return after round-trip cost (NET_COST_RATE × mult × 2):

| Mult | LH4 | LH8 | LH16 | LH32 | SH4 | SH8 | SH16 | SH32 |
|---|---|---|---|---|---|---|---|---|
| 1.00× | +0.0022 | +0.0033 | +0.0098 | +0.0135 | −0.0001 | +0.0006 | +0.0042 | +0.0139 |
| 1.25× | +0.0016 | +0.0028 | +0.0093 | +0.0130 | −0.0007 | +0.0001 | +0.0037 | +0.0134 |
| 1.50× | +0.0011 | +0.0022 | +0.0088 | +0.0125 | −0.0012 | −0.0004 | +0.0032 | +0.0128 |
| 2.00× | +0.0001 | +0.0012 | +0.0077 | +0.0114 | −0.0022 | −0.0015 | +0.0021 | +0.0118 |

At 2.0× cost: 6/8 positive, LONG all positive. Edge is robust to cost increases.

---

## O. Walk-Forward Summary

| Property | Value |
|---|---|
| Total windows | 24 |
| Completed | 24 |
| Skipped (0 events) | 0 |
| Failed | 0 |

Events appear in every window (0 skipped). High event frequency (451 over ~15 months) provides good temporal coverage.

---

## P. Lookahead Audit

**Lookahead detected: NO**

- `ROC_4[t]` uses `close[t]` and `close[t-4]` — both known at bar close
- `prev_vol_mean[t]` uses `volume[t-20..t-1]` — explicitly excludes `volume[t]`
- `volume_ratio[t]` uses `volume[t]` as numerator only — known at bar close
- `available_at = candle[t].close_time` — event registered at bar close
- Forward return starts at `available_at`

Tests confirm: changing `close[t+1]` or `volume[t+1]` does NOT affect event at `t`.
Test confirms: `_rolling_volume_mean` excludes current bar.

---

## Q. Holdout

**HOLDOUT USED: NO**

HOLDOUT split (2026-07-01 – 2026-10-01) was not loaded, not evaluated, not accessed.

---

## R. Previous Hypotheses Integrity

| Hypothesis | Changed |
|---|---|
| HYP-A-001 | **NO** |
| HYP-B-001 | **NO** |
| HYP-C-001 | **NO** |
| HYP-D-001 | **NO** |

Confirmed via `git diff -- hyp_a_001.py hyp_b_001.py hyp_c_001.py hyp_d_001.py` → no output.

---

## S. Verdict

**`EdgeVerdict.SUPPORTED`**

Criteria (per project rules):
- SUPPORTED = ≥ 2 Bonferroni-significant AND ratio ≥ 0.75 (6/8)
- Achieved: 3/8 Bonferroni-significant ✓, 7/8 positive net ✓

### Positive cells (net > 0 at 1.0× cost):
1. **LONG H4**: mean=+0.0043, net=+0.0022, WR=55.5%, p=0.010
2. **LONG H8**: mean=+0.0054, net=+0.0033, WR=56.0%, p=0.013
3. **LONG H16**: mean=+0.0119, net=+0.0098, WR=60.5%, p=0.0001 ← Bonferroni ✓
4. **LONG H32**: mean=+0.0156, net=+0.0135, WR=56.0%, p=0.0008 ← Bonferroni ✓
5. **SHORT H8**: mean=+0.0027, net=+0.0006, WR=54.4%, p=0.226 (barely positive)
6. **SHORT H16**: mean=+0.0064, net=+0.0042, WR=56.2%, p=0.043
7. **SHORT H32**: mean=+0.0160, net=+0.0139, WR=59.9%, p=0.00005 ← Bonferroni ✓

### Only negative cell:
8. **SHORT H4**: mean=+0.0020, net=−0.0001, WR=56.4%, p=0.261 — gross positive but net slightly negative

---

## T. Comparison with Prior Hypotheses (Phase 7)

| Hyp | Description | n_events | Bonf.Sig | Ratio | Verdict |
|---|---|---|---|---|---|
| HYP-A-001 | Trend Breakout | — | 0/8 | — | WEAK |
| HYP-B-001 | Breakout + Retest | — | 0/8 | — | WEAK |
| HYP-C-001 | Trend Pullback (EMA 20/50) | — | 1/8 | 5/8 | WEAK |
| HYP-D-001 | Volatility Expansion (ATR) | 107 | 0/8 | 4/8 | WEAK |
| **HYP-E-001** | **Momentum + Volume** | **451** | **3/8** | **7/8** | **SUPPORTED** |

HYP-E-001 is the **first SUPPORTED hypothesis** in Phase 7.

---

## U. Limitations

1. **TRAIN only**: Results are for [2024-01-01, 2025-04-01) only. VALIDATION, OOS, HOLDOUT not tested.
2. **Single asset, single timeframe**: BTCUSDT H4 only. Not generalized.
3. **2024 was a bull market**: Strong upward trend may inflate LONG momentum returns.
4. **SHORT asymmetry**: SHORT H4/H8 are near-zero net. SHORT only reliable at longer horizons.
5. **Event clustering**: 451 events in 2736 bars — some temporal clustering likely. Not tested here.
6. **SUPPORTED on TRAIN ≠ production-ready**: Must pass VALIDATION → OOS → walk-forward → HOLDOUT per project protocol before any live deployment.
7. **No filtering**: Events not filtered by regime, macro context, or other conditions.

---

## V. Reproducibility

| Run | Events | Param Hash | Dataset Hash | Verdict |
|---|---|---|---|---|
| Run 1 | 451 (L=201, S=250) | `6da3073a65dd08f8` | `e182346101e28d26` | SUPPORTED |
| Run 2 | 451 (L=201, S=250) | `6da3073a65dd08f8` | `e182346101e28d26` | SUPPORTED |

**Reproducibility: PASS** — results are deterministic.

---

## W. Code References

| File | Purpose |
|---|---|
| `src/trading_engine/research/hypotheses/hyp_e_001.py` | ROC/volume computation, event detector, parameter snapshot |
| `src/trading_engine/research/hypotheses/study_runner_e.py` | Full 8-step event study pipeline |
| `tests/unit/test_hyp_e_001.py` | 52 unit tests (all passing) |
| `scripts/run_hyp_e_train.py` | TRAIN-only runner |
| `docs/research/hyp_e_001_results.jsonl` | Stored run results |

---

## X. Research Protocol Compliance

- [x] Parameters pre-registered before TRAIN run
- [x] Only TRAIN split loaded; OOS/HOLDOUT not accessed
- [x] 8 tests registered before observing results
- [x] Bonferroni correction applied (threshold = 0.00625)
- [x] Bootstrap CIs reported
- [x] Walk-forward validation run (24/24 completed)
- [x] Cost robustness tested (4 multipliers)
- [x] No parameter modification after observing results
- [x] HYP-A/B/C/D not modified
- [x] `TRADING_DISABLED=True` — no live trading
- [x] Reproducibility confirmed (2 identical runs)
- [x] Anomalous files not used in pipeline

---

## Y. Next Steps (per Research Protocol)

**SUPPORTED on TRAIN authorizes VALIDATION, not live trading.**

Required before OOS:
1. Document TRAIN findings ← **done (this report)**
2. Freeze parameters ← **done (pre-registered)**
3. Run VALIDATION split [2025-04-01, 2025-10-01)
4. Only if VALIDATION confirms: proceed to OOS

**DO NOT advance to OOS without VALIDATION step.**
**DO NOT modify parameters between TRAIN and VALIDATION.**
**DO NOT use HOLDOUT until all prior steps pass.**

This is the decision point for the researcher — not automated.
