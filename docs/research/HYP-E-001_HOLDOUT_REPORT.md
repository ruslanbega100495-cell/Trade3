# HYP-E-001 HOLDOUT REPORT

**Research phase:** Phase 8 (Final HOLDOUT Evaluation)
**Split:** HOLDOUT only — [2025-10-01, 2026-10-01)
**Date:** 2026-10-06
**Researcher:** automated pipeline (frozen parameters, one-shot evaluation)

---

## 1. Executive Summary

HYP-E-001 (Momentum + Volume, frozen parameters `6da3073a65dd08f8`) was applied
to the **final HOLDOUT period [2025-10-01, 2026-10-01)** — 12 months of data that
was never seen during TRAIN or VALIDATION.

**HOLDOUT verdict: `EdgeVerdict.REJECTED`**

Key findings:
- **0/8** cells positive after transaction costs
- **0/8** Bonferroni-significant positive cells
- **1/8** bootstrap CI excludes zero (SHORT H32 — but in negative direction)
- Only SHORT H32 is statistically significant (p=0.0027), but its mean return is −1.29%
- Unconditional baseline was negative at all horizons during HOLDOUT period (market in down regime)
- Walk-forward: 18/18 windows completed, all with events

**Conclusion:** The edge that appeared in TRAIN (SUPPORTED, 3/8 Bonferroni) and
VALIDATION (SUPPORTED, 6/8 Bonferroni) did **not persist** in the HOLDOUT period.
This is an honest negative result. Parameters remain frozen. No modifications made.

---

## 2. Frozen Parameters

| Parameter | Value |
|---|---|
| MOMENTUM_LOOKBACK | 4 bars |
| MOMENTUM_THRESHOLD | 0.01 (1%) |
| VOLUME_LOOKBACK | 20 bars |
| VOLUME_RATIO_THRESHOLD | 1.5× |
| HORIZONS | [4, 8, 16, 32] |
| Net cost rate (one-way) | 0.1050% |

**Parameter hash verified before and after run: `6da3073a65dd08f8` ✓**

---

## 3. Dataset

| Property | Value |
|---|---|
| Symbol | BTCUSDT |
| Timeframe | H4 |
| Dataset file | `2024-01-01_2026-09-30.json` |
| Total candles (all splits) | 6,020 |
| Dataset hash | `e182346101e28d26` ✓ |

---

## 4. HOLDOUT Split

| Property | Value |
|---|---|
| Start | 2025-10-01 (inclusive) |
| End | 2026-10-01 (exclusive) |
| HOLDOUT candles | **2,186** |
| First bar | 2025-10-01 |
| Last bar | 2026-09-30 |
| Overlap with TRAIN/VALIDATION | NONE (verified) |

Note: This HOLDOUT period (2025-10-01 to 2026-10-01) covers both the "OOS" and
"HOLDOUT" ranges as labeled in splits.py — neither was accessed in any prior run.
Combined unseen period = 12 months.

| Split | Period | Status |
|---|---|---|
| TRAIN | 2024-01-01 – 2025-04-01 | NOT re-used for HOLDOUT metrics |
| VALIDATION | 2025-04-01 – 2025-10-01 | NOT re-used for HOLDOUT metrics |
| **HOLDOUT** | **2025-10-01 – 2026-10-01** | **YES — this run** |

---

## 5. Event Counts

| | TRAIN | VALIDATION | HOLDOUT |
|---|---|---|---|
| LONG | 201 | 64 | **126** |
| SHORT | 250 | 75 | **173** |
| **TOTAL** | **451** | **139** | **299** |

Event rate: ~0.137 events/bar (between TRAIN's ~0.165 and VALIDATION's ~0.127).

---

## 6. Results by Horizon and Direction

### HOLDOUT gross results

| Horizon | Dir | Count | Mean | Median | WinRate | Std | t-stat | p-value |
|---|---|---|---|---|---|---|---|---|
| H4 | LONG | 126 | +0.00004 | −0.00141 | 0.4921 | 0.01870 | 0.025 | 0.97975 |
| H4 | SHORT | 173 | −0.00007 | −0.00015 | 0.4971 | 0.02304 | −0.041 | 0.96722 |
| H8 | LONG | 126 | −0.00054 | −0.00351 | 0.4444 | 0.02626 | −0.232 | 0.81730 |
| H8 | SHORT | 173 | −0.00348 | +0.00027 | 0.5029 | 0.03481 | −1.316 | 0.19006 |
| H16 | LONG | 126 | −0.00160 | −0.00359 | 0.4206 | 0.03721 | −0.481 | 0.63114 |
| H16 | SHORT | 170 | −0.00174 | −0.00149 | 0.4765 | 0.04629 | −0.489 | 0.62516 |
| H32 | LONG | 126 | −0.00045 | −0.00592 | 0.4444 | 0.05339 | −0.094 | 0.92509 |
| H32 | SHORT | 170 | −0.01289 | −0.01016 | 0.4118 | 0.05525 | −3.042 | 0.00273 |

### Baseline (unconditional, HOLDOUT period)

| Horizon | Mean | WinRate | n |
|---|---|---|---|
| H4 | −0.00053 | 0.4921 | 2,162 |
| H8 | −0.00107 | 0.5014 | 2,158 |
| H16 | −0.00218 | 0.4758 | 2,150 |
| H32 | −0.00430 | 0.4616 | 2,134 |

**Important:** The unconditional baseline is **negative** at all horizons during the HOLDOUT
period. This indicates the HOLDOUT period was characterized by a downward-trending or
sideways market. The event study returns are roughly in line with (or worse than) the
unconditional baseline.

---

## 7. Statistical Tests Summary

- **0/8** cells pass Bonferroni correction (threshold: 0.00625)
- **1/8** cells pass Bonferroni: SHORT H32 (p=0.0027) — but with **negative** mean (−1.29%)
- All positive-mean cells (none exist) are statistically insignificant

---

## 8. Bonferroni

**Bonferroni threshold: 0.006250** (α = 0.05 / 8)

| Test ID | p-value | Bonferroni | Holm |
|---|---|---|---|
| HYP-E-001-SHORT-H32 | **0.00273** | **REJECT** | **SIG** (negative direction) |
| HYP-E-001-SHORT-H8 | 0.19006 | ACCEPT | n.s. |
| HYP-E-001-SHORT-H16 | 0.62516 | ACCEPT | n.s. |
| HYP-E-001-LONG-H16 | 0.63114 | ACCEPT | n.s. |
| HYP-E-001-LONG-H8 | 0.81730 | ACCEPT | n.s. |
| HYP-E-001-LONG-H32 | 0.92509 | ACCEPT | n.s. |
| HYP-E-001-SHORT-H4 | 0.96722 | ACCEPT | n.s. |
| HYP-E-001-LONG-H4 | 0.97975 | ACCEPT | n.s. |

**Bonferroni-significant positive: 0/8**
**Bonferroni-significant (any direction): 1/8 — negative**

---

## 9. Holm

**Holm-significant: 1/8** — SHORT H32 only, negative direction.

---

## 10. Bootstrap Confidence Intervals (95%)

| Direction | Horizon | CI Lower | CI Upper | Contains Zero |
|---|---|---|---|---|
| LONG | H4 | −0.00336 | +0.00319 | **YES** |
| LONG | H8 | −0.00505 | +0.00375 | **YES** |
| LONG | H16 | −0.00834 | +0.00458 | **YES** |
| LONG | H32 | −0.00889 | +0.00866 | **YES** |
| SHORT | H4 | −0.00357 | +0.00348 | **YES** |
| SHORT | H8 | −0.00911 | +0.00155 | **YES** |
| SHORT | H16 | −0.00866 | +0.00552 | **YES** |
| SHORT | H32 | −0.02178 | −0.00528 | **NO** (negative) |

7/8 CIs contain zero (no detectable effect). Only SHORT H32 excludes zero —
but the CI is entirely negative (−2.2% to −0.5%), confirming a negative effect.

---

## 11. Cost Robustness

| Mult | LH4 | LH8 | LH16 | LH32 | SH4 | SH8 | SH16 | SH32 |
|---|---|---|---|---|---|---|---|---|
| 1.00× | −0.0021 | −0.0026 | −0.0037 | −0.0025 | −0.0022 | −0.0056 | −0.0038 | −0.0150 |
| 1.25× | −0.0026 | −0.0032 | −0.0042 | −0.0031 | −0.0027 | −0.0061 | −0.0044 | −0.0155 |
| 1.50× | −0.0031 | −0.0037 | −0.0047 | −0.0036 | −0.0032 | −0.0066 | −0.0049 | −0.0160 |
| 2.00× | −0.0042 | −0.0047 | −0.0058 | −0.0046 | −0.0043 | −0.0077 | −0.0059 | −0.0171 |

**0/8 positive cells at any cost multiplier.** All cells negative even at baseline (1.0×) cost.

---

## 12. Walk-Forward

| Property | Value |
|---|---|
| Total windows | 18 |
| Completed | 18 |
| Skipped (0 events) | 0 |
| Failed | 0 |

All 18 windows contained events. No warmup/data issues. Walk-forward framework
applied identically to TRAIN/VALIDATION (no configuration changes).

---

## 13. Lookahead Audit

**Lookahead detected: NO**

- `ROC_4[t]` uses `close[t]` and `close[t-4]` — both available at bar close
- `prev_vol_mean[t]` = `mean(volume[t-20..t-1])` — excludes `volume[t]`
- `volume_ratio[t]` uses `volume[t]` as numerator only (known at bar close)
- `available_at = candle[t].close_time`
- Forward return begins at `available_at`
- HOLDOUT start 2025-10-01 > VALIDATION end 2025-10-01 — no contamination
- Code unchanged from TRAIN/VALIDATION: identical `detect_momentum_volume_events()`

**LOOKAHEAD AUDIT: PASS**

---

## 14. Reproducibility

| Run | Events | Param Hash | Dataset Hash | Verdict |
|---|---|---|---|---|
| Run 1 (official) | 299 (L=126, S=173) | `6da3073a65dd08f8` | `e182346101e28d26` | REJECTED |

Per research protocol, no second experiment was run on HOLDOUT.
The first correct run is the only official result.

**REPRODUCIBILITY: N/A (single run, as required by HOLDOUT protocol)**

---

## 15. TRAIN vs VALIDATION vs HOLDOUT

| Metric | TRAIN | VALIDATION | HOLDOUT |
|---|---|---|---|
| Period | 2024-01-01 – 2025-04-01 | 2025-04-01 – 2025-10-01 | 2025-10-01 – 2026-10-01 |
| Candles | 2,736 | 1,098 | 2,186 |
| LONG events | 201 | 64 | 126 |
| SHORT events | 250 | 75 | 173 |
| TOTAL events | 451 | 139 | 299 |
| H4 LONG mean | +0.00426 | +0.00258 | +0.00004 |
| H8 LONG mean | +0.00540 | +0.00966 | −0.00054 |
| H16 LONG mean | +0.01193 | +0.01250 | −0.00160 |
| H32 LONG mean | +0.01562 | +0.01363 | −0.00045 |
| H4 SHORT mean | +0.00197 | +0.00427 | −0.00007 |
| H8 SHORT mean | +0.00274 | +0.00790 | −0.00348 |
| H16 SHORT mean | +0.00635 | +0.01397 | −0.00174 |
| H32 SHORT mean | +0.01599 | +0.01845 | −0.01289 |
| Bonferroni sig (positive) | 3/8 | 6/8 | **0/8** |
| Positive net cells | 7/8 | 7/8 | **0/8** |
| Walk-forward | 24/24 | 7/7 | **18/18** |
| **EdgeVerdict** | **SUPPORTED** | **SUPPORTED** | **REJECTED** |

**Parameter hash (all three): `6da3073a65dd08f8` ✓**

---

## 16. Stability Analysis

**TRAIN → VALIDATION → HOLDOUT trajectory:**

| Metric | TRAIN → VALIDATION | VALIDATION → HOLDOUT |
|---|---|---|
| LONG H4 mean | +0.00426 → +0.00258 (↓) | +0.00258 → +0.00004 (↓↓) |
| LONG H16 mean | +0.01193 → +0.01250 (≈) | +0.01250 → −0.00160 (↓↓) |
| SHORT H32 mean | +0.01599 → +0.01845 (↑) | +0.01845 → −0.01289 (↓↓) |
| Bonferroni sig | 3/8 → 6/8 (↑) | 6/8 → 0/8 (↓↓) |
| Positive cells | 7/8 → 7/8 (=) | 7/8 → 0/8 (↓↓) |

Observations:
1. **Complete sign reversal on HOLDOUT.** All directions and horizons that were positive
   in TRAIN and VALIDATION become negative or near-zero in HOLDOUT.
2. **Regime change hypothesis.** The unconditional baseline is negative throughout
   the HOLDOUT period (H4 = −0.05%, H32 = −0.43%), suggesting a persistent
   downtrend or sideways distribution during Oct 2025 – Sep 2026. Events are
   not distinguishable from the unconditional drift.
3. **Not a LONG-only or SHORT-only artifact.** Both directions failed.
4. **Not a single-horizon artifact.** All four horizons failed.
5. **Small-sample concern (TRAIN/VALIDATION).** TRAIN had 2736 candles, VALIDATION
   had 1098. The apparent edge may have been confined to the 2024–2025 bull market.
6. **SHORT H32 significant but negative.** p=0.0027 is the only significant cell,
   but it shows the SHORT direction *underperforms* on H32 — opposite of TRAIN/VALIDATION.

---

## 17. EdgeVerdict

**HOLDOUT: `EdgeVerdict.REJECTED`**

Criteria (per project rules):
- SUPPORTED = ≥ 2 Bonferroni-significant AND ratio ≥ 0.75 (positive/total)
- WEAK = ratio ≥ 0.50
- REJECTED = majority negative (< 0.50 positive)

Achieved: **0/8 positive net** → REJECTED

### Summary across all splits:

| Split | Verdict |
|---|---|
| TRAIN | SUPPORTED |
| VALIDATION | SUPPORTED |
| **HOLDOUT** | **REJECTED** |
| **OVERALL** | **REJECTED** |

The edge did not survive the HOLDOUT. The overall research conclusion is REJECTED.

---

## 18. Production Readiness Audit

**HOLDOUT REJECTED → Live trading is NOT authorized.**

Even if HOLDOUT had been SUPPORTED, the following gaps would remain before
any live trading consideration:

| # | Question | Status |
|---|---|---|
| 1 | Does research edge map to executable signal? | Partially (entry defined by event) |
| 2 | What is the entry? | Close of event bar |
| 3 | What is the exit? | NOT DEFINED (event study measures passive forward return) |
| 4 | Stop-loss definition? | NOT DEFINED |
| 5 | Take-profit definition? | NOT DEFINED |
| 6 | Position sizing? | NOT DEFINED |
| 7 | Leverage model? | NOT DEFINED |
| 8 | Fee accounting (maker vs taker)? | Taker modeled; maker rate not modeled |
| 9 | Slippage model? | Conservative 0.05% assumed; not validated |
| 10 | Partial fills? | NOT HANDLED |
| 11 | Missing candles / exchange disconnect? | NOT HANDLED |
| 12 | Duplicate orders? | NOT HANDLED |
| 13 | Trade journal? | NOT IMPLEMENTED |
| 14 | Risk limit / position cap? | NOT DEFINED |
| 15 | Daily loss limit? | NOT DEFINED |
| 16 | Kill switch? | NOT IMPLEMENTED |
| 17 | Max concurrent positions? | NOT DEFINED |
| 18 | Funding costs (perpetual)? | NOT MODELED |
| 19 | Signal frequency / turnover? | ~0.14 events/bar (~1 per 7 bars on H4) |
| 20 | Regime filter? | NOT DEFINED |

**TRADING_DISABLED = True. Status: unchanged.**

---

## 19. Known Limitations

1. **HOLDOUT verdict is final.** Parameters cannot be changed to improve results.
2. **Market regime effect.** HOLDOUT period (Oct 2025 – Sep 2026) was a down/flat
   market. The edge may be regime-dependent (bull market only).
3. **Single asset, single timeframe.** BTCUSDT H4 only.
4. **Short TRAIN/VALIDATION period (21 months total).** Only 1.75 years to establish the edge.
5. **Overlapping events not accounted for.** Some temporal autocorrelation exists.
6. **H32 = 128 days.** Long horizon forward returns may reflect macro factors, not signal.
7. **SHORT H32 anomaly.** Statistically significant negative return (−1.29%, p=0.003) —
   may indicate momentum-based entry actually predicts reversal at long horizons in
   down-trending periods. This is a research finding, not a post-hoc observation.

---

## 20. Final Conclusion

HYP-E-001 (Momentum + Volume, frozen parameters `6da3073a65dd08f8`) **did not
survive** the HOLDOUT evaluation on [2025-10-01, 2026-10-01).

- TRAIN showed statistical evidence of an edge (3/8 Bonferroni, SUPPORTED)
- VALIDATION confirmed it (6/8 Bonferroni, SUPPORTED)
- HOLDOUT rejected it (0/8 positive net, 0/8 Bonferroni, REJECTED)

The most likely interpretation: the positive signal in TRAIN/VALIDATION was
regime-specific (2024–2025 bull market). The HOLDOUT period (Oct 2025 – Sep 2026)
had a negative unconditional drift, and the momentum+volume signal did not
distinguish profitable entries from the unconditional distribution.

**This is a valid research outcome.** Failed experiments are recorded, not deleted.
No parameters were changed. No thresholds were adjusted. The result is what it is.

---

## 21. Recommended Next Step

The decision belongs to the researcher. Options:

1. **Document and archive HYP-E-001.** The edge was regime-specific. Move to HYP-F
   with a different hypothesis if appropriate.
2. **Investigate regime-conditioning** (not modifying HYP-E-001 — a separate hypothesis).
   E.g., HYP-F: same signal but only when market is above 200-bar MA.
3. **No further action.** The Phase 7 discovery cycle is now complete with an honest result.

**DO NOT:**
- Modify HYP-E-001 parameters to improve HOLDOUT results
- Run HOLDOUT again with different boundaries
- Create HYP-E-002 that is retroactively tuned to HOLDOUT data
- Start live trading based on TRAIN/VALIDATION alone

**TRADING_DISABLED = True. Remains unchanged.**

---

## Code References

| File | Purpose |
|---|---|
| `scripts/run_hyp_e_holdout.py` | HOLDOUT-only runner (one-shot) |
| `docs/research/hyp_e_001_holdout_results.jsonl` | Stored HOLDOUT result |
| `src/trading_engine/research/hypotheses/hyp_e_001.py` | Frozen, unchanged |
| `src/trading_engine/research/hypotheses/study_runner_e.py` | Frozen, unchanged |

---

## Pre-Holdout Audit Checklist

- [x] Git state: clean (2 untracked anomalous files, not in pipeline)
- [x] Dataset hash: `e182346101e28d26` ✓
- [x] Parameter hash: `6da3073a65dd08f8` ✓ (before and after run)
- [x] HOLDOUT boundaries: 2025-10-01 to 2026-10-01 ✓
- [x] No overlap with TRAIN/VALIDATION ✓
- [x] No parameter changes ✓
- [x] HoldoutLock consumed (one-shot) ✓
- [x] TRAIN/VALIDATION results NOT used for HOLDOUT metrics ✓
- [x] Lookahead audit: PASS ✓
- [x] Pytest: 881 passed, 0 failed ✓
- [x] HYP-A/B/C/D unchanged ✓
