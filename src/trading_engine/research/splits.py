"""
Pre-defined research data splits for HYP-A-001.

Splits are frozen at the START of research.
NEVER change after seeing results.

Period: 2024-01-01 → 2026-09-30 (≈2.75 years of H4)

TRAIN:      2024-01-01 → 2025-03-31  (15 months)
VALIDATION: 2025-04-01 → 2025-09-30  (6 months)
OOS:        2025-10-01 → 2026-06-30  (9 months)
HOLDOUT:    2026-07-01 → 2026-09-30  (3 months) — DO NOT TOUCH for param selection
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional

from trading_engine.data.models import CandleRecord
from trading_engine.research.models import DataSplit, SplitType


_UTC = timezone.utc

SPLIT_BOUNDARIES = {
    "train_start":      datetime(2024, 1, 1, tzinfo=_UTC),
    "train_end":        datetime(2025, 4, 1, tzinfo=_UTC),   # exclusive
    "validation_start": datetime(2025, 4, 1, tzinfo=_UTC),
    "validation_end":   datetime(2025, 10, 1, tzinfo=_UTC),
    "oos_start":        datetime(2025, 10, 1, tzinfo=_UTC),
    "oos_end":          datetime(2026, 7, 1, tzinfo=_UTC),
    "holdout_start":    datetime(2026, 7, 1, tzinfo=_UTC),
    "holdout_end":      datetime(2026, 10, 1, tzinfo=_UTC),
}


def make_splits(dataset_id: str, dataset_hash: str) -> dict[str, DataSplit]:
    """
    Create all four DataSplit objects with the pre-defined boundaries.
    Returns dict with keys: "train", "validation", "oos", "holdout"
    """
    b = SPLIT_BOUNDARIES
    return {
        "train": DataSplit(
            split_type=SplitType.TRAIN,
            start=b["train_start"],
            end=b["train_end"],
            dataset_id=dataset_id,
            dataset_hash=dataset_hash,
        ),
        "validation": DataSplit(
            split_type=SplitType.VALIDATION,
            start=b["validation_start"],
            end=b["validation_end"],
            dataset_id=dataset_id,
            dataset_hash=dataset_hash,
        ),
        "oos": DataSplit(
            split_type=SplitType.OOS,
            start=b["oos_start"],
            end=b["oos_end"],
            dataset_id=dataset_id,
            dataset_hash=dataset_hash,
        ),
        "holdout": DataSplit(
            split_type=SplitType.HOLDOUT,
            start=b["holdout_start"],
            end=b["holdout_end"],
            dataset_id=dataset_id,
            dataset_hash=dataset_hash,
        ),
    }


def filter_by_split(candles: list[CandleRecord], split: DataSplit) -> list[CandleRecord]:
    """Return only candles whose open_time falls within [split.start, split.end)."""
    return [c for c in candles if split.start <= c.open_time < split.end]
