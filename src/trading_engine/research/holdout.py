from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional
from .models import DataSplit, ResearchError, SplitType


@dataclass
class HoldoutLock:
    """
    Protects the FINAL HOLDOUT from being used for tuning or parameter selection.

    Once locked:
    - TUNING raises ResearchError
    - PARAMETER_SELECTION raises ResearchError
    - STRATEGY_SELECTION raises ResearchError
    - FINAL_EVALUATION is allowed (one-shot)

    After a final evaluation is performed, the holdout is 'consumed':
    a second final evaluation raises ResearchError.
    """

    split: DataSplit
    locked_at: datetime
    _consumed: bool = False

    @classmethod
    def lock(cls, split: DataSplit) -> "HoldoutLock":
        if split.split_type != SplitType.HOLDOUT:
            raise ResearchError("Only a HOLDOUT split can be locked.")
        return cls(split=split, locked_at=datetime.now(timezone.utc))

    @property
    def is_locked(self) -> bool:
        return True

    @property
    def is_consumed(self) -> bool:
        return self._consumed

    def request_use(self, purpose: str) -> None:
        """
        Check whether a given purpose is allowed.
        purpose must be one of: "TUNING", "PARAMETER_SELECTION",
        "STRATEGY_SELECTION", "FINAL_EVALUATION".
        """
        FORBIDDEN = {"TUNING", "PARAMETER_SELECTION", "STRATEGY_SELECTION"}
        if purpose in FORBIDDEN:
            raise ResearchError(
                f"Holdout is LOCKED. Purpose '{purpose}' is forbidden. "
                "Holdout may only be used for FINAL_EVALUATION."
            )
        if purpose == "FINAL_EVALUATION":
            if self._consumed:
                raise ResearchError(
                    "Holdout already consumed by a prior FINAL_EVALUATION. "
                    "Once viewed, it cannot be reused."
                )
            self._consumed = True
            return
        raise ResearchError(f"Unknown holdout purpose: {purpose!r}")
