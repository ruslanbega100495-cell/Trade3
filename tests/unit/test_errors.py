"""Unit tests for common/errors.py — hierarchy and catchability."""

import pytest
from trading_engine.common.errors import (
    TradingEngineError,
    ExchangeError,
    RateLimitError,
    DataQualityError,
    LookaheadError,
    HTFAlignmentError,
    RiskEngineError,
    CircuitBreakerTriggered,
    TradingDisabledError,
    ResearchError,
    HypothesisNotValidated,
    ConfigurationError,
)


def test_exchange_error_is_engine_error():
    with pytest.raises(TradingEngineError):
        raise ExchangeError("test")


def test_rate_limit_is_exchange_error():
    with pytest.raises(ExchangeError):
        raise RateLimitError("429")


def test_lookahead_is_data_quality():
    with pytest.raises(DataQualityError):
        raise LookaheadError("future bar accessed")


def test_htf_alignment_is_data_quality():
    with pytest.raises(DataQualityError):
        raise HTFAlignmentError("H4 bar not yet closed")


def test_circuit_breaker_is_risk_error():
    with pytest.raises(RiskEngineError):
        raise CircuitBreakerTriggered("loss streak")


def test_trading_disabled_is_risk_error():
    with pytest.raises(RiskEngineError):
        raise TradingDisabledError("kill switch active")


def test_hypothesis_not_validated_is_research_error():
    with pytest.raises(ResearchError):
        raise HypothesisNotValidated("HYP-001 not validated")


def test_all_are_base_engine_error():
    errors = [
        ExchangeError, RateLimitError, DataQualityError, LookaheadError,
        HTFAlignmentError, RiskEngineError, CircuitBreakerTriggered,
        TradingDisabledError, ResearchError, HypothesisNotValidated,
        ConfigurationError,
    ]
    for cls in errors:
        with pytest.raises(TradingEngineError):
            raise cls("test")
