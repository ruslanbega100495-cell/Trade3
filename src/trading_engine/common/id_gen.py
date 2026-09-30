"""
Client order ID generation for idempotency.

Every order submitted to the exchange carries a client_order_id.
This lets us:
  1. Detect duplicate submissions (network retry safety).
  2. Reconcile fill reports back to our TradeRecord.
  3. Audit order history without relying on exchange-assigned IDs.

Format: {prefix}-{timestamp_ms}-{random_hex6}
Example: "v3-1727688000000-a3f2c1"

The prefix encodes strategy version to allow multi-strategy differentiation.
"""

from __future__ import annotations

import secrets
import time


def generate_order_id(strategy_prefix: str = "v3") -> str:
    """
    Generate a unique client_order_id.

    Args:
        strategy_prefix: Short label for the strategy/version (no hyphens in value).

    Returns:
        String like "v3-1727688000000-a3f2c1"
    """
    ts_ms = int(time.time() * 1000)
    rand = secrets.token_hex(3)   # 6 hex chars = 16.7M combinations per millisecond
    return f"{strategy_prefix}-{ts_ms}-{rand}"


def parse_order_id(order_id: str) -> tuple[str, int, str]:
    """
    Parse a client_order_id back into (prefix, timestamp_ms, random_hex).
    Raises ValueError if format doesn't match.
    """
    parts = order_id.split("-")
    if len(parts) != 3:
        raise ValueError(f"Invalid order_id format: {order_id!r}")
    prefix, ts_str, rand = parts
    try:
        ts_ms = int(ts_str)
    except ValueError as e:
        raise ValueError(f"Invalid timestamp in order_id: {order_id!r}") from e
    return prefix, ts_ms, rand
