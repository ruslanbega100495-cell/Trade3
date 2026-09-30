"""
Typed exception hierarchy for V3 trading engine.

Rules:
- Each domain has its own base exception.
- All exceptions carry a human-readable message.
- Never catch base Exception in business logic — use specific types.
"""


class TradingEngineError(Exception):
    """Base for all trading engine exceptions."""


# ---------------------------------------------------------------------------
# Data / exchange errors
# ---------------------------------------------------------------------------

class ExchangeError(TradingEngineError):
    """Raised when the exchange returns an error or unexpected response."""


class RateLimitError(ExchangeError):
    """Exchange rate limit hit."""


class AuthenticationError(ExchangeError):
    """API key / signature invalid."""


class InsufficientBalanceError(ExchangeError):
    """Not enough balance to place the order."""


class OrderNotFoundError(ExchangeError):
    """Order ID not found on exchange."""


class DataQualityError(TradingEngineError):
    """OHLCV / market data failed quality checks."""


class MissingDataError(DataQualityError):
    """Required data not available (e.g., symbol not downloaded yet)."""


class LookaheadError(DataQualityError):
    """A feature or bar was accessed before it was available (lookahead bias)."""


class HTFAlignmentError(DataQualityError):
    """Higher timeframe bar accessed before it closed."""


# ---------------------------------------------------------------------------
# Risk / execution errors
# ---------------------------------------------------------------------------

class RiskEngineError(TradingEngineError):
    """Base for risk engine failures."""


class CircuitBreakerTriggered(RiskEngineError):
    """Trading paused by circuit breaker."""


class DrawdownLimitExceeded(RiskEngineError):
    """Live drawdown limit reached."""


class TradingDisabledError(RiskEngineError):
    """TRADING_DISABLED=True — all order creation paths are blocked."""


class PositionSizeError(RiskEngineError):
    """Position size calculation produced an invalid result."""


class ExecutionError(TradingEngineError):
    """Order placement or fill tracking failed."""


class ReconciliationError(TradingEngineError):
    """Exchange state diverged from local state unexpectedly."""


# ---------------------------------------------------------------------------
# Research / validation errors
# ---------------------------------------------------------------------------

class ResearchError(TradingEngineError):
    """Base for research pipeline errors."""


class HypothesisNotValidated(ResearchError):
    """
    Strategy attempted to trade but its hypothesis has not passed
    TRAIN → VALIDATION → OOS pipeline.
    """


class OOSAlreadyOpened(ResearchError):
    """OOS split was opened more than once for this hypothesis version."""


class HoldoutAlreadyConsumed(ResearchError):
    """Final holdout was opened more than once."""


# ---------------------------------------------------------------------------
# Configuration errors
# ---------------------------------------------------------------------------

class ConfigurationError(TradingEngineError):
    """Required configuration value is missing or invalid."""
