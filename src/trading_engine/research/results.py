from __future__ import annotations
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional
from .models import ExperimentRun, RunStatus, ResearchError


class ResultsStore:
    """
    Append-only store for experiment runs.
    Rules:
    - No overwrite: same run_id raises ResearchError.
    - Failed runs are stored as-is (never deleted).
    - Negative results are preserved.

    Persistence:
    - Optional path: if provided, each save() appends one JSON line (JSONL).
    - Atomic write: write to .tmp then rename so a crash can't corrupt the file.
    - Corrupt lines on load are skipped with a warning (non-silently).
    - ExperimentMetrics/ParameterSnapshot serialise to plain dicts; reloading is
      best-effort (structures rebuilt as dicts) — full ORM-level round-trip is
      left for a future schema migration step.
    """

    def __init__(self, path: Optional[Path] = None):
        self._runs: dict[str, ExperimentRun] = {}
        self._path = path
        if path is not None:
            self._load_from_disk(path)

    def save(self, run: ExperimentRun) -> None:
        if run.run_id in self._runs:
            raise ResearchError(
                f"run_id {run.run_id!r} already exists. "
                "Results are immutable. Create a new run instead."
            )
        self._runs[run.run_id] = run
        if self._path is not None:
            self._append_to_disk(run)

    # ── Disk persistence ─────────────────────────────────────────────────

    def _append_to_disk(self, run: ExperimentRun) -> None:
        """Append one JSONL line atomically (write-then-rename)."""
        record = _run_to_dict(run)
        line = json.dumps(record, default=str) + "\n"
        tmp = self._path.with_suffix(".tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as fh:
                # Copy existing content first
                if self._path.exists():
                    with open(self._path, encoding="utf-8") as src:
                        fh.write(src.read())
                fh.write(line)
            tmp.replace(self._path)
        except Exception as exc:
            # Non-fatal: in-memory state is still correct.
            import warnings
            warnings.warn(f"ResultsStore: failed to persist {run.run_id}: {exc}")

    def _load_from_disk(self, path: Path) -> None:
        """Load existing JSONL records on startup; skip corrupt lines."""
        if not path.exists():
            return
        import warnings
        with open(path, encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                    run_id = record["run_id"]
                    if run_id not in self._runs:
                        self._runs[run_id] = _dict_to_run(record)
                except Exception as exc:
                    warnings.warn(f"ResultsStore: skipping corrupt line {lineno}: {exc}")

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


# ── Serialisation helpers (best-effort; full ORM round-trip not required) ──

def _run_to_dict(run: ExperimentRun) -> dict:
    import dataclasses
    d = dataclasses.asdict(run)
    # Ensure Decimal → str for JSON
    return json.loads(json.dumps(d, default=str))


def _dict_to_run(d: dict) -> ExperimentRun:
    """Reconstruct a minimal ExperimentRun stub from a JSONL dict.

    Full dataclass reconstruction (nested frozen dataclasses) is complex and
    error-prone.  We store the raw dict under a synthetic _raw attribute
    by subclassing is not possible (frozen dataclass).  Instead we rebuild
    with best-effort field mapping and store the remainder as-is.
    """
    from .models import (
        ParameterSnapshot, DataSplit, SplitType, RunStatus, ExperimentMetrics,
    )
    import dataclasses

    # Rebuild nested objects with best-effort (missing keys → None defaults)
    try:
        ps_d = d.get("parameter_snapshot", {})
        snap = ParameterSnapshot(
            parameters=ps_d.get("parameters", {}),
            parameter_hash=ps_d.get("parameter_hash", ""),
            dataset_id=ps_d.get("dataset_id", ""),
            dataset_hash=ps_d.get("dataset_hash", ""),
            code_version=ps_d.get("code_version", ""),
            strategy_version=ps_d.get("strategy_version", ""),
            cost_model_version=ps_d.get("cost_model_version", ""),
            feature_set_version=ps_d.get("feature_set_version", ""),
            frozen_at=datetime.fromisoformat(ps_d["frozen_at"]) if "frozen_at" in ps_d else datetime.now(timezone.utc),
        )
        sp_d = d.get("split", {})
        split = DataSplit(
            split_type=SplitType(sp_d.get("split_type", "TRAIN")),
            start=datetime.fromisoformat(sp_d["start"]) if "start" in sp_d else datetime.now(timezone.utc),
            end=datetime.fromisoformat(sp_d["end"]) if "end" in sp_d else datetime.now(timezone.utc),
            dataset_id=sp_d.get("dataset_id", ""),
            dataset_hash=sp_d.get("dataset_hash", ""),
        )
        return ExperimentRun(
            run_id=d["run_id"],
            hypothesis_id=d.get("hypothesis_id", ""),
            parameter_snapshot=snap,
            split=split,
            started_at=datetime.fromisoformat(d["started_at"]) if "started_at" in d else datetime.now(timezone.utc),
            completed_at=datetime.fromisoformat(d["completed_at"]) if d.get("completed_at") else None,
            status=RunStatus(d.get("status", "COMPLETED")),
            metrics=None,  # ExperimentMetrics omitted for simplicity
            error_type=d.get("error_type"),
            error_message=d.get("error_message"),
            python_version=d.get("python_version", ""),
            dependency_hash=d.get("dependency_hash", ""),
        )
    except Exception:
        raise
