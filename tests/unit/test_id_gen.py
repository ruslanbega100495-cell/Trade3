"""Unit tests for common/id_gen.py"""

import time
import pytest
from trading_engine.common.id_gen import generate_order_id, parse_order_id


class TestGenerateOrderId:
    def test_format(self):
        oid = generate_order_id()
        parts = oid.split("-")
        assert len(parts) == 3

    def test_default_prefix(self):
        oid = generate_order_id()
        assert oid.startswith("v3-")

    def test_custom_prefix(self):
        oid = generate_order_id("hyp-a")
        assert oid.startswith("hyp-a-")

    def test_unique_per_call(self):
        ids = {generate_order_id() for _ in range(1000)}
        assert len(ids) == 1000

    def test_timestamp_reasonable(self):
        before = int(time.time() * 1000)
        oid = generate_order_id()
        after = int(time.time() * 1000)
        _, ts_ms, _ = parse_order_id(oid)
        assert before <= ts_ms <= after

    def test_random_part_is_hex(self):
        oid = generate_order_id()
        _, _, rand = parse_order_id(oid)
        int(rand, 16)  # should not raise


class TestParseOrderId:
    def test_roundtrip(self):
        oid = generate_order_id("test")
        prefix, ts_ms, rand = parse_order_id(oid)
        assert prefix == "test"
        assert ts_ms > 0
        assert len(rand) == 6

    def test_invalid_format_raises(self):
        with pytest.raises(ValueError, match="Invalid order_id format"):
            parse_order_id("no-dashes")

    def test_invalid_timestamp_raises(self):
        with pytest.raises(ValueError, match="Invalid timestamp"):
            parse_order_id("prefix-notanint-abc123")
