from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional

from .models import (
    Hypothesis, HypothesisStatus, ResearchError, VALID_TRANSITIONS
)

class HypothesisRegistry:
    """
    Immutable hypothesis storage.
    - IDs are unique and never reused.
    - Hypotheses cannot be mutated in place; status changes create new versions.
    - Tracks full status history.
    """

    def __init__(self):
        self._hypotheses: dict[str, Hypothesis] = {}
        self._history: dict[str, list[tuple[datetime, HypothesisStatus]]] = {}

    def register(self, hypothesis: Hypothesis) -> Hypothesis:
        """
        Register a new hypothesis. Hypothesis must be in DRAFT status.
        Returns hypothesis with REGISTERED status.
        Raises ResearchError if ID already exists.
        """
        if hypothesis.hypothesis_id in self._hypotheses:
            raise ResearchError(
                f"Hypothesis ID {hypothesis.hypothesis_id!r} already exists. "
                "Each hypothesis ID is unique and immutable."
            )
        registered = hypothesis.with_status(HypothesisStatus.REGISTERED)
        self._hypotheses[registered.hypothesis_id] = registered
        self._history[registered.hypothesis_id] = [
            (datetime.now(timezone.utc), HypothesisStatus.REGISTERED)
        ]
        return registered

    def transition(self, hypothesis_id: str, new_status: HypothesisStatus) -> Hypothesis:
        """
        Transition a hypothesis to a new status.
        Returns updated Hypothesis (stored internally).
        """
        hyp = self.get(hypothesis_id)
        updated = hyp.with_status(new_status)
        self._hypotheses[hypothesis_id] = updated
        self._history[hypothesis_id].append((datetime.now(timezone.utc), new_status))
        return updated

    def get(self, hypothesis_id: str) -> Hypothesis:
        if hypothesis_id not in self._hypotheses:
            raise KeyError(f"Hypothesis {hypothesis_id!r} not found")
        return self._hypotheses[hypothesis_id]

    def list_all(self) -> list[Hypothesis]:
        return sorted(self._hypotheses.values(), key=lambda h: h.created_at)

    def list_by_status(self, status: HypothesisStatus) -> list[Hypothesis]:
        return [h for h in self._hypotheses.values() if h.status == status]

    def status_history(self, hypothesis_id: str) -> list[tuple[datetime, HypothesisStatus]]:
        return list(self._history.get(hypothesis_id, []))
