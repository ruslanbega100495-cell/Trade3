# HYP-A-001 Research Decision

## Status

**WEAK — DO NOT ADVANCE TO OOS**

## Candidate

- Hypothesis: HYP-A-001 — Trend Breakout
- Dataset: BTCUSDT H4
- Source: Bybit public market data
- Period: 2024-01-01 → 2026-09-30
- Dataset records: 6020
- TRAIN records: 2736
- Validation records: 1098
- OOS records: 1638
- HOLDOUT records: 548

## TRAIN Result

The real-data TRAIN event study classified HYP-A-001 as:

EdgeVerdict.WEAK

The result is mixed rather than a demonstrated robust edge.

## Decision

HYP-A-001 is **not promoted to OOS evaluation** at this stage.

The reason is procedural as well as statistical:

1. The current implementation is an event study.
2. The current walk-forward run used a no-trade baseline.
3. Cost stress was performed against the no-trade baseline.
4. Funding was not included in forward-return calculations.
5. OOS and HOLDOUT have not been evaluated.
6. The research verdict is WEAK.
7. OOS/HOLDOUT must not be used to rescue or tune a weak TRAIN result.

## HOLDOUT

HOLDOUT remains untouched.

No parameter selection, tuning, hypothesis modification, or exploratory analysis is permitted against HOLDOUT.

## Next Research Candidate

The next candidate is:

**HYP-B — Breakout + Retest**

It must be treated as a new hypothesis and evaluated independently.

The HYP-B workflow starts from:

DATA → HYPOTHESIS → TRAIN → FREEZE → VALIDATION

and only proceeds to OOS after the relevant TRAIN/VALIDATION gates are satisfied.

## Reproducibility

The original HYP-A-001 report remains the source of truth for its measured TRAIN result.

This decision document does not alter the measured result.

## Research Rule

A weak hypothesis is recorded and rejected for advancement; it is not repaired by looking at OOS/HOLDOUT data.
