"""
Exchange-layer typed errors.

Maps Bybit retCode values to typed Python exceptions.
Reference: https://bybit-exchange.github.io/docs/v5/error
"""

from __future__ import annotations

from trading_engine.common.errors import ExchangeError


class BybitAPIError(ExchangeError):
    """Bybit returned a non-zero retCode."""

    def __init__(self, ret_code: int, ret_msg: str) -> None:
        self.ret_code = ret_code
        self.ret_msg = ret_msg
        super().__init__(f"Bybit error {ret_code}: {ret_msg}")


class DuplicateOrderError(BybitAPIError):
    """
    Bybit retCode 170141: duplicate orderLinkId.
    This is the idempotency guard — same clientOrderId submitted twice.
    Caller should fetch the existing order instead of treating this as failure.
    """


class OrderNotFoundError(BybitAPIError):
    """Bybit retCode 110001: order does not exist."""


class InsufficientBalanceError(BybitAPIError):
    """Bybit retCodes 110004 / 110007 / 110012: wallet/available balance insufficient."""


class RateLimitError(BybitAPIError):
    """Bybit retCode 10006 / 10018: rate limit exceeded."""


class UnexpectedResponseError(ExchangeError):
    """API returned a response that doesn't match the expected schema."""


# Bybit retCode → exception class mapping
_RETCODE_MAP: dict[int, type[BybitAPIError]] = {
    170141: DuplicateOrderError,
    110030: DuplicateOrderError,   # duplicate orderId (system-side)
    110001: OrderNotFoundError,
    170213: OrderNotFoundError,    # spot variant
    110004: InsufficientBalanceError,
    110007: InsufficientBalanceError,
    110012: InsufficientBalanceError,
    10006: RateLimitError,
    10018: RateLimitError,
}


def raise_for_retcode(ret_code: int, ret_msg: str) -> None:
    """
    Raise the appropriate typed exception for a non-zero Bybit retCode.
    Falls back to BybitAPIError for unknown codes.
    """
    if ret_code == 0:
        return
    exc_cls = _RETCODE_MAP.get(ret_code, BybitAPIError)
    raise exc_cls(ret_code, ret_msg)
