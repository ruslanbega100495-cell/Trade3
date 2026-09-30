from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional
from .models import ExperimentRun, RunStatus, ResearchError


class ResultsStore:
    """
    Append-only store for experiment runs.
    Rules:
    - No overwrite: same run_id raises ResearchError.
    - Failed runs are stored as-is (never deleted).
    - Negative results are preserved.
    """

    def __init__(self):
        self._runs: dict[str, ExperimentRun] = {}

    def save(self, run: ExperimentRun) -> None:
        if run.run_id in self._runs:
            raise ResearchError(
                f"run_id {run.run_id!r} already exists. "
                "Results are immutable. Create a new run instead."
            )
        self._runs[run.run_id] = run

    def get(self, run_id: str) -> ExperimentRun:
        if run_id not in self._runs:
            raise KeyError(f"Run {run_id!r} not found")
        return self._runs[run_id]

    def list_by_hypothesis(self, hypothesis_id: str) -> list[ExperimentRun]:
        return sorted(
            [r for r in self._runs.values() if r.hypothesis_id == hypothesis_id],
            key=lambda r: r.started_at,
        )

    def list_by_status(self, status: RunStatus) -> list[ExperimentRun]:
        return [r for r in self._runs.values() if r.status == status]

    def list_all(self) -> list[ExperimentRun]:
        return sorted(self._runs.values(), key=lambda r: r.started_at)

    def count(self) -> int:
        return len(self._runs)
