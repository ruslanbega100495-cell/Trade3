"""Tests for exchange/errors.py — retCode mapping and exception hierarchy."""

import pytest
from trading_engine.exchange.errors import (
    BybitAPIError,
    DuplicateOrderError,
    OrderNotFoundError,
    InsufficientBalanceError,
    RateLimitError,
    raise_for_retcode,
)
from trading_engine.common.errors import ExchangeError


class TestRaiseForRetcode:
    def test_zero_does_not_raise(self):
        raise_for_retcode(0, "OK")  # no exception

    def test_duplicate_order_link_id(self):
        with pytest.raises(DuplicateOrderError) as exc_info:
            raise_for_retcode(170141, "duplicate orderLinkId")
        assert exc_info.value.ret_code == 170141

    def test_duplicate_order_id(self):
        with pytest.raises(DuplicateOrderError):
            raise_for_retcode(110030, "duplicate orderId")

    def test_order_not_found(self):
        with pytest.raises(OrderNotFoundError) as exc_info:
            raise_for_retcode(110001, "order not found")
        assert exc_info.value.ret_code == 110001

    def test_insufficient_balance_110004(self):
        with pytest.raises(InsufficientBalanceError):
            raise_for_retcode(110004, "wallet balance insufficient")

    def test_insufficient_balance_110007(self):
        with pytest.raises(InsufficientBalanceError):
            raise_for_retcode(110007, "available balance insufficient")

    def test_rate_limit_10006(self):
        with pytest.raises(RateLimitError):
            raise_for_retcode(10006, "Too many visits")

    def test_rate_limit_10018(self):
        with pytest.raises(RateLimitError):
            raise_for_retcode(10018, "IP rate limit")

    def test_unknown_code_raises_base_bybit_error(self):
        with pytest.raises(BybitAPIError) as exc_info:
            raise_for_retcode(99999, "some unknown error")
        assert exc_info.value.ret_code == 99999
        assert "99999" in str(exc_info.value)


class TestExceptionHierarchy:
    def test_duplicate_is_bybit_api_error(self):
        with pytest.raises(BybitAPIError):
            raise DuplicateOrderError(170141, "dup")

    def test_duplicate_is_exchange_error(self):
        with pytest.raises(ExchangeError):
            raise DuplicateOrderError(170141, "dup")

    def test_not_found_is_exchange_error(self):
        with pytest.raises(ExchangeError):
            raise OrderNotFoundError(110001, "not found")
