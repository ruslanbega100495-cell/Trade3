"""
Regime-Based Multi-Strategy Research Framework.

Modules:
  detector   — MarketRegimeDetector (causal, no lookahead)
  labeler    — RegimeLabeler (bulk label a candle series)
  conditional_study — ConditionalEventStudy (filter events by regime)
  registry   — RegimeRegistry, StrategyRegistry
  selector   — StrategySelector (read-only, no live trading)
  models     — RegimeLabel, RegimeConfig, StrategyRegimeResult

TRADING_DISABLED = True
"""
from trading_engine.research.regime.detector import MarketRegime, MarketRegimeDetector
from trading_engine.research.regime.labeler import RegimeLabeler, RegimeLabelRecord
from trading_engine.research.regime.models import RegimeConfig, StrategyRegimeResult

__all__ = [
    "MarketRegime",
    "MarketRegimeDetector",
    "RegimeLabeler",
    "RegimeLabelRecord",
    "RegimeConfig",
    "StrategyRegimeResult",
]
