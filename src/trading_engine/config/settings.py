"""
V3 configuration — loaded from environment, typed via pydantic-settings.

Rules:
  - No dead constants. Every field is actively used.
  - TRADING_DISABLED = True is the default. It must be explicitly set False.
  - No hardcoded DEPOSIT constant (P1-8 in donor project). Use live balance.
  - Secrets (API keys) are never logged, never committed.

Add a field only when the code that uses it exists.
"""

from __future__ import annotations

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ------------------------------------------------------------------
    # Safety kill switch — MUST be True by default
    # ------------------------------------------------------------------
    trading_disabled: bool = Field(default=True, description="Master kill switch.")
    live_mode: bool = Field(default=False, description="False = paper/demo mode.")

    # ------------------------------------------------------------------
    # Bybit API
    # ------------------------------------------------------------------
    bybit_api_key: str = Field(default="", description="Bybit API key.")
    bybit_api_secret: str = Field(default="", description="Bybit API secret.")
    bybit_testnet: bool = Field(default=True, description="Use testnet endpoint.")

    # ------------------------------------------------------------------
    # Notifications
    # ------------------------------------------------------------------
    telegram_bot_token: str = Field(default="")
    telegram_chat_id: str = Field(default="")

    # ------------------------------------------------------------------
    # Database
    # ------------------------------------------------------------------
    journal_db_path: str = Field(default="data/journal.db")

    # ------------------------------------------------------------------
    # Risk parameters (research will produce calibrated values later)
    # ------------------------------------------------------------------
    risk_per_trade_pct: float = Field(
        default=0.01,
        gt=0,
        le=0.05,
        description="Fraction of balance risked per trade.",
    )
    max_open_trades: int = Field(default=3, ge=1, le=10)
    max_portfolio_risk_pct: float = Field(default=0.05, gt=0, le=0.20)

    # ------------------------------------------------------------------
    # Circuit breaker
    # ------------------------------------------------------------------
    cb_loss_streak: int = Field(default=5, ge=2, le=20)
    cb_daily_loss_pct: float = Field(default=0.03, gt=0, le=0.10)
    cb_pause_hours: float = Field(default=4.0, gt=0)

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------
    log_level: str = Field(default="INFO")

    # ------------------------------------------------------------------
    # Validators
    # ------------------------------------------------------------------

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        valid = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = v.upper()
        if upper not in valid:
            raise ValueError(f"log_level must be one of {valid}")
        return upper

    @field_validator("bybit_api_key", "bybit_api_secret", mode="before")
    @classmethod
    def strip_whitespace(cls, v: str) -> str:
        return v.strip() if isinstance(v, str) else v

    def assert_live_safe(self) -> None:
        """
        Call before any live order path. Raises if safety checks fail.
        This is belt-and-suspenders on top of kill_switch.py.
        """
        if self.trading_disabled:
            from trading_engine.common.errors import TradingDisabledError
            raise TradingDisabledError("TRADING_DISABLED=True — no live orders allowed.")
        if not self.bybit_api_key or not self.bybit_api_secret:
            from trading_engine.common.errors import ConfigurationError
            raise ConfigurationError("Bybit API credentials not configured.")


# Module-level singleton — import this everywhere.
# Reload with Settings() in tests that need custom values.
settings = Settings()
