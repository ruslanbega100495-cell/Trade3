"""
ConditionalEventStudy — filters event study events by market regime.

Wraps the existing EventStudyEngine. Given a list of events (any type
with .bar_index, .direction, .available_at, .entry_price) and a list
of regime labels for the same candle series, it returns only those
events that occurred during a target regime.

No new statistics computed here — pass the filtered events directly
to the existing EventStudyEngine infrastructure.

TRADING_DISABLED = True.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from trading_engine.research.regime.detector import MarketRegime
from trading_engine.research.regime.labeler import RegimeLabelRecord


# ── Event protocol ────────────────────────────────────────────────────────────

@runtime_checkable
class HasBarIndex(Protocol):
    """Minimal interface required from any event type."""
    bar_index: int
    direction: str


# ── ConditionalEventStudy ─────────────────────────────────────────────────────

@dataclass
class RegimeFilterResult:
    """Output of filtering events by regime."""
    regime: MarketRegime
    total_events: int
    regime_events_long: list
    regime_events_short: list

    @property
    def regime_event_count(self) -> int:
        return len(self.regime_events_long) + len(self.regime_events_short)


class ConditionalEventStudy:
    """
    Filter event lists by market regime.

    Usage:
        ces = ConditionalEventStudy()
        result = ces.filter_events(events, regime_labels, MarketRegime.TREND_UP)
        # Then pass result.regime_events_long / _short to EventStudyEngine
    """

    def filter_events(
        self,
        events: list,
        regime_labels: list[RegimeLabelRecord],
        target_regime: MarketRegime,
    ) -> RegimeFilterResult:
        """
        Return only events whose bar_index falls in the target_regime.

        Regime is assigned at the bar of the event (regime at bar t = the regime
        in effect when the event signal is generated, available_at = close_time[t]).
        No lookahead: we check regime_labels[event.bar_index].regime, which was
        computed causally.
        """
        # Build fast lookup: bar_index → regime
        regime_by_bar: dict[int, MarketRegime] = {
            r.bar_index: r.regime for r in regime_labels
        }

        long_events = []
        short_events = []

        for ev in events:
            if not isinstance(ev, HasBarIndex):
                raise TypeError(f"Event {ev!r} does not implement HasBarIndex protocol")
            bar_regime = regime_by_bar.get(ev.bar_index, MarketRegime.UNKNOWN)
            if bar_regime != target_regime:
                continue
            if ev.direction == "LONG":
                long_events.append(ev)
            elif ev.direction == "SHORT":
                short_events.append(ev)

        return RegimeFilterResult(
            regime=target_regime,
            total_events=len(events),
            regime_events_long=long_events,
            regime_events_short=short_events,
        )

    def filter_all_regimes(
        self,
        events: list,
        regime_labels: list[RegimeLabelRecord],
        regimes: list[MarketRegime] | None = None,
    ) -> dict[MarketRegime, RegimeFilterResult]:
        """
        Filter events for all regimes at once.
        Skips UNKNOWN by default.
        """
        if regimes is None:
            regimes = [r for r in MarketRegime if r != MarketRegime.UNKNOWN]
        return {
            regime: self.filter_events(events, regime_labels, regime)
            for regime in regimes
        }
