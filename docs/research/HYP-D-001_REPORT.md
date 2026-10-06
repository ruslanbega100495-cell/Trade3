# HYP-D-001 — Volatility Expansion Event Study

**Research phase:** Phase 7 (Edge Discovery)  
**Status:** COMPLETED — TRAIN split only  
**Verdict:** `EdgeVerdict.WEAK`  
**Date:** 2026-10-06  
**Researcher:** automated pipeline (no manual parameter tuning)

---

## A. Research Question

After a period of ATR(14)/close falling below the 25th percentile of the preceding 50 bars
(compression), when ATR_norm expands above that level and price moves directionally
(close > prev_close for LONG, close < prev_close for SHORT), does this produce positive
forward returns relative to the unconditional baseline?

**Formal null hypothesis:**  
H₀: Mean forward return at horizon H for direction D is ≤ 0.

**Alternative hypothesis:**  
H₁: The compression→expansion transition generates positive forward returns.

---

## B. Pre-registered Parameters (immutable)

| Parameter | Value | Justification |
|---|---|---|
| ATR period | 14 | Wilder (1978) standard; market convention |
| ATR smoothing | wilder (alpha=1/14) | Original Wilder formula; NOT standard EMA |
| Compression lookback | 50 bars | Matches HYP-A/B/C warmup convention |
| Compression percentile | 25th | Conventional squeeze threshold |
| Horizons | [4, 8, 16, 32] bars | H4 timeframe: 16d, 32d, 64d, 128d |
| Taker fee | 0.0550% | Bybit taker rate |
| Slippage | 0.0500% | Conservative 2–3 pip estimate |
| Net cost rate | 0.1050% (one-way) | Fee + slippage |

**Parameter hash:** `216c3d7c889a0608`  
**Code version:** `phase-7-hyp-d-001`

---

## C. Dataset

| Property | Value |
|---|---|
| Symbol | BTCUSDT |
| Timeframe | H4 |
| Dataset file | `2024-01-01_2026-09-30.json` |
| Dataset hash | `e182346101e28d26` |
| Total candles | 6,020 |

**Split (TRAIN only — OOS/HOLDOUT not loaded):**

| Split | Period | Candles |
|---|---|---|
| TRAIN | 2024-01-01 – 2025-04-01 | 2,736 |
| VALIDATION | 2025-04-01 – 2025-10-01 | NOT LOADED |
| OOS | 2025-10-01 – 2026-07-01 | NOT LOADED |
| HOLDOUT | 2026-07-01 – 2026-10-01 | NOT LOADED |

---

## D. Methodology

### D.1 ATR Computation (Wilder EMA)

```
True Range[0]  = high[0] - low[0]             (no prev_close on first bar)
True Range[t]  = max(H-L, |H-prev_C|, |L-prev_C|)
ATR seed       = SMA(TR[0..period-1])          at index period-1
ATR[t]         = (1/14) × TR[t] + (13/14) × ATR[t-1]
ATR_norm[t]    = ATR[t] / close[t]            (price-normalized)
```

Note: alpha = 1/N (Wilder), not 2/(N+1) (standard EMA). Documented in `ATR_SMOOTHING="wilder"` field of parameter snapshot.

### D.2 Compression/Expansion Detection

```
threshold[t]     = rolling_percentile_25(ATR_norm, window=ATR_norm[t-50..t-1])
was_compressed   = ATR_norm[t-1] <= threshold[t-1]
is_expanded      = ATR_norm[t]   >  threshold[t]
LONG if close[t] > close[t-1] AND was_compressed AND is_expanded
SHORT if close[t] < close[t-1] AND was_compressed AND is_expanded
```

### D.3 No-Lookahead Guarantee

- `ATR[t]` uses only `candles[0..t]` — causal
- Percentile threshold at bar t uses `ATR_norm[t-50..t-1]` — excludes current bar
- Direction uses `close[t]` and `close[t-1]` — both known at `available_at`
- `available_at = expansion_bar.close_time` — forward return starts here

### D.4 Warmup

`WARMUP_BARS = ATR_PERIOD + COMPRESSION_LOOKBACK = 14 + 50 = 64`  
No events generated for bars with index < 64.

### D.5 Multiple Testing

8 pre-registered tests: 4 horizons × 2 directions.  
Bonferroni threshold: α = 0.05 / 8 = **0.00625**  
Holm–Bonferroni applied as secondary correction.

### D.6 Walk-Forward

24 sliding windows, train_bars=300, test_bars=100. Each window runs independent event detection and forward-return collection.

---

## E. Event Counts

| | Count |
|---|---|
| LONG events | 36 |
| SHORT events | 71 |
| **TOTAL events** | **107** |
| Period | 2024-01-01 – 2025-04-01 |

---

## F. Forward Return Results (TRAIN, gross)

| Horizon | Dir | Count | Mean | Median | WinRate | Std | t-stat | p-value |
|---|---|---|---|---|---|---|---|---|
| H4 | LONG | 36 | +0.00166 | +0.00413 | 0.611 | 0.02294 | 0.433 | 0.66741 |
| H4 | SHORT | 71 | +0.00020 | +0.00061 | 0.507 | 0.02249 | 0.075 | 0.94034 |
| H8 | LONG | 36 | +0.00204 | +0.00308 | 0.500 | 0.03187 | 0.385 | 0.70273 |
| H8 | SHORT | 71 | +0.00382 | +0.00625 | 0.563 | 0.03010 | 1.070 | 0.28832 |
| H16 | LONG | 36 | +0.00465 | +0.00013 | 0.528 | 0.04981 | 0.560 | 0.57903 |
| H16 | SHORT | 71 | +0.00349 | +0.00275 | 0.507 | 0.04279 | 0.687 | 0.49437 |
| H32 | LONG | 36 | +0.00140 | −0.00636 | 0.417 | 0.06158 | 0.136 | 0.89223 |
| H32 | SHORT | 71 | +0.00243 | +0.00304 | 0.578 | 0.05471 | 0.375 | 0.70884 |

---

## G. Unconditional Baseline (all TRAIN bars after warmup)

| Horizon | Mean | WinRate | n |
|---|---|---|---|
| H4 | +0.00111 | 0.5270 | 2,668 |
| H8 | +0.00226 | 0.5323 | 2,664 |
| H16 | +0.00472 | 0.5297 | 2,656 |
| H32 | +0.00996 | 0.5413 | 2,640 |

---

## H. Multiple Testing Correction (Bonferroni / Holm)

Bonferroni threshold: **0.006250**

| Test ID | p-value | Bonferroni | Holm |
|---|---|---|---|
| HYP-D-001-SHORT-H8 | 0.28832 | ACCEPT | n.s. |
| HYP-D-001-SHORT-H16 | 0.49437 | ACCEPT | n.s. |
| HYP-D-001-LONG-H16 | 0.57903 | ACCEPT | n.s. |
| HYP-D-001-LONG-H4 | 0.66741 | ACCEPT | n.s. |
| HYP-D-001-LONG-H8 | 0.70273 | ACCEPT | n.s. |
| HYP-D-001-SHORT-H32 | 0.70884 | ACCEPT | n.s. |
| HYP-D-001-LONG-H32 | 0.89223 | ACCEPT | n.s. |
| HYP-D-001-SHORT-H4 | 0.94034 | ACCEPT | n.s. |

**Bonferroni-significant tests: 0 / 8**

---

## I. Bootstrap 95% Confidence Intervals (Mean Return)

| Direction | Horizon | CI lower | CI upper | Contains zero |
|---|---|---|---|---|
| LONG | H4 | −0.00612 | +0.00898 | **YES** |
| LONG | H8 | −0.00896 | +0.01231 | **YES** |
| LONG | H16 | −0.01105 | +0.02297 | **YES** |
| LONG | H32 | −0.01860 | +0.02327 | **YES** |
| SHORT | H4 | −0.00513 | +0.00559 | **YES** |
| SHORT | H8 | −0.00353 | +0.01090 | **YES** |
| SHORT | H16 | −0.00689 | +0.01308 | **YES** |
| SHORT | H32 | −0.00945 | +0.01439 | **YES** |

All 8 CIs contain zero. No evidence of systematic directional edge.

---

## J. Cost Robustness (Net Return After Round-Trip Cost)

| Cost multiplier | LH4 | LH8 | LH16 | LH32 | SH4 | SH8 | SH16 | SH32 |
|---|---|---|---|---|---|---|---|---|
| 1.00× | −0.0004 | −0.0001 | +0.0025 | −0.0007 | −0.0019 | +0.0017 | +0.0014 | +0.0003 |
| 1.25× | −0.0010 | −0.0006 | +0.0020 | −0.0012 | −0.0024 | +0.0012 | +0.0009 | −0.0002 |
| 1.50× | −0.0015 | −0.0011 | +0.0015 | −0.0017 | −0.0029 | +0.0007 | +0.0003 | −0.0007 |
| 2.00× | −0.0025 | −0.0022 | +0.0004 | −0.0028 | −0.0040 | −0.0004 | −0.0007 | −0.0018 |

At 1.0× cost: 4/8 positive. At 2.0× cost: 2/8 positive. Positive cells are economically small and not statistically significant.

---

## K. Walk-Forward Summary

| Property | Value |
|---|---|
| Total windows | 24 |
| Completed | 24 |
| Skipped (0 events) | 0 |
| Failed | 0 |

No windows failed. 24/24 windows had at least one event. Consistent event detection across the full TRAIN period. Walk-forward does not reveal temporal clustering issues.

---

## L. EdgeVerdict Analysis

### Positive cells (net return at 1.0× cost > 0)
1. LONG H16: mean=+0.0046, net=+0.0025, WR=52.8% — marginal, p=0.579
2. SHORT H8: mean=+0.0038, net=+0.0017, WR=56.3% — most promising, p=0.289
3. SHORT H16: mean=+0.0035, net=+0.0014, WR=50.7% — not > baseline, p=0.494
4. SHORT H32: mean=+0.0024, net=+0.0003, WR=57.8% — positive WR but tiny net, p=0.709

**Ratio positive: 4/8 = 50% → WEAK criterion met (≥50%)**

### Negative cells
5. LONG H4: mean=+0.0017, WR=61.1% (best WR), but net=−0.0004 after costs. p=0.667
6. LONG H8: mean=+0.0020, net=−0.0001, p=0.703
7. LONG H32: mean=+0.0014, WR=41.7%, net=−0.0007, p=0.892
8. SHORT H4: mean=+0.0002, WR=50.7%, net=−0.0019, p=0.940

### Verdict reasoning

- **0/8 Bonferroni-significant tests** (SUPPORTED requires ≥2)
- **4/8 positive net cells** (SUPPORTED requires ≥6 i.e. 75%)
- **4/8 positive = 50%** → WEAK threshold (≥50%)
- **Not REJECTED** because ratio ≥ 50%
- Raw means are positive across 7/8 gross returns, but event count (n=36–71) is too small for statistical power

**Final verdict: `EdgeVerdict.WEAK`**

---

## M. Comparison with Prior Hypotheses

| Hyp | Description | n_events | Bonf. sig | Ratio | Verdict |
|---|---|---|---|---|---|
| HYP-A-001 | Mean reversion | — | 0/8 | — | WEAK |
| HYP-B-001 | Momentum continuation | — | 0/8 | — | WEAK |
| HYP-C-001 | Trend pullback (EMA 20/50) | — | 1/8 | 5/8 | WEAK |
| **HYP-D-001** | **Volatility expansion (ATR)** | **107** | **0/8** | **4/8** | **WEAK** |

All four Phase 7 hypotheses tested on the same TRAIN split return WEAK. No hypothesis has reached SUPPORTED. This is a valid scientific outcome — absence of strong evidence on TRAIN is informative.

---

## N. Limitations

1. **Low event count**: 107 events over 15 months. Short H4 series inflates variance.
2. **Single asset, single timeframe**: BTCUSDT H4 only. No cross-asset or cross-timeframe validation.
3. **TRAIN-only**: Results are for the TRAIN split [2024-01-01, 2025-04-01). No OOS/HOLDOUT evaluated.
4. **Regime sensitivity**: BTC 2024 was a strong bull run with periodic compressions. The event density may not generalize.
5. **No filtering**: Events are not filtered by trend regime, volume confirmation, or other context.

---

## O. Research Integrity Checklist

- [x] Parameters pre-registered before TRAIN run
- [x] Only TRAIN split loaded; OOS/HOLDOUT not accessed
- [x] 8 tests registered before observing results
- [x] Bonferroni correction applied (threshold = 0.00625)
- [x] Bootstrap CIs reported
- [x] Walk-forward validation run
- [x] Cost robustness tested (4 multipliers)
- [x] No parameter modification after observing results
- [x] Negative result documented (not hidden)
- [x] Baseline comparison included
- [x] `TRADING_DISABLED=True` — no live trading

---

## P. Code References

| File | Purpose |
|---|---|
| `src/trading_engine/research/hypotheses/hyp_d_001.py` | ATR computation, event detector, parameter snapshot |
| `src/trading_engine/research/hypotheses/study_runner_d.py` | Full 8-step event study pipeline |
| `tests/unit/test_hyp_d_001.py` | 61 unit tests (all passing) |
| `scripts/run_hyp_d_train.py` | TRAIN-only runner |
| `docs/research/hyp_d_001_results.jsonl` | Stored run results |

---

## Q. Next Steps

This TRAIN result does NOT authorize OOS or HOLDOUT evaluation.

Options for Phase 7 continuation:
1. Proceed to HYP-E (next pre-planned hypothesis)
2. Accept Phase 7 as complete (A/B/C/D all WEAK) and proceed to Phase 8
3. **Optional refinement (requires new hypothesis ID)**: Test HYP-D-002 with additional context filters (e.g., trend direction, volume spike) — treat as separate hypothesis, not a parameter tweak

**Recommendation: Proceed to Phase 8 or next pre-planned hypothesis. Do not modify HYP-D-001 parameters.**
