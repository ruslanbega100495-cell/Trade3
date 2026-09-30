"""
Shared pytest fixtures for V3 tests.

Design: all fixtures use SimulatedTimeSource or FixedTimeSource.
No test ever touches wall clock or real exchange.
"""

import pytest
from datetime import datetime, timezone

from trading_engine.common.time_utils import SimulatedTimeSource, FixedTimeSource

UTC = timezone.utc


@pytest.fixture
def fixed_clock():
    """A deterministic clock frozen at 2024-01-01 00:00 UTC."""
    return FixedTimeSource(datetime(2024, 1, 1, 0, 0, tzinfo=UTC))


@pytest.fixture
def sim_clock():
    """A simulated clock starting at 2024-01-01 00:00 UTC."""
    return SimulatedTimeSource(datetime(2024, 1, 1, 0, 0, tzinfo=UTC))
