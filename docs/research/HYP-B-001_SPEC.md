# HYP-B-001 — Breakout + Retest

## Status

DESIGN ONLY — NOT YET IMPLEMENTED

This document defines the research hypothesis before implementation.

HYP-A-001 was classified as:

WEAK — DO NOT ADVANCE TO OOS

HYP-B-001 is a new independent hypothesis.

OOS and HOLDOUT must remain untouched during this design stage.

---

## 1. Hypothesis

A directional breakout followed by a successful retest of the broken level may contain more persistent directional information than a breakout event observed in isolation.

The hypothesis is:

EVENT → BREAKOUT → RETEST → CONFIRMATION → ENTRY

The research objective is to test whether the retest structure provides incremental information over a simple breakout baseline.

This is a hypothesis, not an assumption of edge.

---

## 2. Market

Primary research market:

BTCUSDT linear perpetual

Primary timeframe:

H4

Primary dataset:

Existing verified Bybit BTCUSDT H4 dataset used by the V3 research framework.

Data quality requirements remain unchanged.

---

## 3. Breakout Definition

Initial research definition:

For each candle t:

- define the prior breakout range from the previous N completed candles;
- LONG breakout occurs when the current candle closes above the prior range high;
- SHORT breakout occurs when the current candle closes below the prior range low.

Initial parameter:

LOOKBACK = 20 candles

No parameter optimization is performed in this design document.

---

## 4. Retest Definition

After a valid breakout:

LONG:

- price subsequently returns toward the broken prior range high;
- the retest must occur after the breakout;
- price must interact with the breakout level without invalidating the breakout structure;
- confirmation requires a subsequent bullish close.

SHORT:

- price subsequently returns toward the broken prior range low;
- the retest must occur after the breakout;
- price must interact with the breakout level without invalidating the breakout structure;
- confirmation requires a subsequent bearish close.

The exact numerical tolerance for "interaction with the breakout level" must be explicitly parameterized before implementation.

It must not be silently chosen after observing results.

---

## 5. Entry Event

The research event is:

BREAKOUT → RETEST → CONFIRMATION

Entry occurs at the first candle satisfying the confirmation condition after a valid retest.

There must be no look-ahead.

Only information available at or before the entry candle may be used.

---

## 6. Invalidation

A retest is invalidated if price moves sufficiently through the broken level before confirmation.

The invalidation tolerance must be an explicit frozen parameter.

It must not be tuned against validation or OOS results.

---

## 7. Horizons

Initial forward-return horizons:

- H4
- H8
- H16
- H32

These are event-study horizons.

They are not yet a production trading strategy.

---

## 8. Direction

Both directions are evaluated independently:

- LONG
- SHORT

No assumption is made that one direction has an edge.

---

## 9. Baseline

HYP-B must be compared against the corresponding breakout baseline.

The comparison must determine whether adding the retest requirement changes:

- event frequency;
- forward return;
- win rate;
- median return;
- robustness across horizons;
- robustness across directions.

The objective is incremental information, not merely a positive raw result.

---

## 10. Costs

The existing research cost model remains the reference model.

Initial event-study proxy:

gross forward return
minus
2 × (fee + slippage)

Funding is not included in the event-study forward-return proxy unless explicitly added by the research implementation.

Any limitation must be documented.

---

## 11. Research Sequence

The required sequence is:

DATA
→ HYPOTHESIS
→ TRAIN
→ FREEZE
→ VALIDATION
→ OOS
→ WALK-FORWARD
→ FINAL HOLDOUT

HYP-B design is currently before TRAIN.

OOS and HOLDOUT must not be loaded during design or implementation testing.

---

## 12. Parameter Freeze Requirement

Before any validation/OOS evaluation:

- breakout lookback must be frozen;
- retest tolerance must be frozen;
- invalidation tolerance must be frozen;
- confirmation rule must be frozen;
- horizon set must be frozen;
- cost assumptions must be frozen.

Parameters must not be selected using OOS or HOLDOUT observations.

---

## 13. Required Implementation Checks

Implementation must include tests for:

1. no look-ahead;
2. breakout level uses only completed prior candles;
3. retest occurs after breakout;
4. retest cannot be counted before breakout;
5. invalidation is respected;
6. confirmation occurs after retest;
7. LONG and SHORT are independent;
8. repeated candles cannot create duplicate events incorrectly;
9. event timestamps remain ordered;
10. OOS/HOLDOUT are not accessed by the design-stage entry point.

---

## 14. Current Decision

HYP-B-001 is:

DESIGN APPROVED FOR IMPLEMENTATION

This does NOT mean the hypothesis has demonstrated an edge.

Next permitted step:

implement the event specification and unit tests.

Not permitted at this stage:

- OOS evaluation;
- HOLDOUT evaluation;
- parameter tuning against OOS;
- parameter tuning against HOLDOUT;
- production strategy integration;
- declaring HYP-B successful before TRAIN research.

---

## 15. Success Criteria

No success threshold is assigned at the design stage.

Research classification must be based on the existing research framework and documented evidence.

A positive result in one horizon or direction is not by itself sufficient to establish robustness.

---

## 16. Reproducibility

The implementation must record:

- dataset identity/hash;
- parameter values;
- code version;
- split;
- event count;
- LONG/SHORT counts;
- forward-return statistics;
- cost assumptions;
- limitations.

---

## 17. Safety Boundary

HYP-B design and implementation must not consume the final HOLDOUT.

HOLDOUT remains reserved for final evaluation only.

OOS remains unavailable until the protocol explicitly permits advancement after TRAIN and parameter freeze.

---

## 18. Next Step

Implement HYP-B event detection and its unit tests.

STOP before TRAIN execution and report the implementation state for review.
