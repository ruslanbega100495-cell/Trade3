"""Unit tests for config/settings.py"""

import pytest
from trading_engine.config.settings import Settings
from trading_engine.common.errors import TradingDisabledError, ConfigurationError


class TestDefaultSafety:
    def test_trading_disabled_by_default(self):
        s = Settings()
        assert s.trading_disabled is True

    def test_live_mode_false_by_default(self):
        s = Settings()
        assert s.live_mode is False

    def test_testnet_true_by_default(self):
        s = Settings()
        assert s.bybit_testnet is True


class TestAssertLiveSafe:
    def test_raises_when_trading_disabled(self):
        s = Settings(trading_disabled=True)
        with pytest.raises(TradingDisabledError):
            s.assert_live_safe()

    def test_raises_when_no_api_key(self):
        s = Settings(trading_disabled=False, bybit_api_key="", bybit_api_secret="")
        with pytest.raises(ConfigurationError):
            s.assert_live_safe()

    def test_passes_with_keys_and_enabled(self):
        s = Settings(
            trading_disabled=False,
            bybit_api_key="key123",
            bybit_api_secret="secret123",
        )
        s.assert_live_safe()  # should not raise


class TestValidation:
    def test_invalid_log_level_raises(self):
        with pytest.raises(Exception):
            Settings(log_level="VERBOSE")

    def test_valid_log_levels(self):
        for level in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            s = Settings(log_level=level)
            assert s.log_level == level

    def test_risk_pct_upper_bound(self):
        with pytest.raises(Exception):
            Settings(risk_per_trade_pct=0.10)  # > 0.05 limit

    def test_api_key_stripped(self):
        s = Settings(bybit_api_key="  mykey  ")
        assert s.bybit_api_key == "mykey"
