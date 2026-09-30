"""
Statistical analysis utilities for research.

These are measurement tools, not proof of edge.
"""
from __future__ import annotations
import math
import random
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional


@dataclass(frozen=True)
class ConfidenceInterval:
    """Bootstrap confidence interval for a statistic."""
    statistic_name: str
    point_estimate: float
    ci_lower: float
    ci_upper: float
    confidence_level: float   # e.g. 0.95
    n_samples: int
    n_bootstrap: int
    method: str               # "bootstrap_percentile" | "normal_approximation"


@dataclass(frozen=True)
class ReturnDistribution:
    """Descriptive statistics for a return series."""
    n: int
    mean: Optional[float]
    median: Optional[float]
    std: Optional[float]
    skew: Optional[float]
    excess_kurtosis: Optional[float]
    q05: Optional[float]
    q25: Optional[float]
    q75: Optional[float]
    q95: Optional[float]
    min_val: Optional[float]
    max_val: Optional[float]
    win_rate: Optional[float]


@dataclass(frozen=True)
class MultipleTestingRecord:
    """Track one test for multiple-testing correction."""
    test_id: str
    hypothesis_id: str
    research_family: str    # e.g. "HYP-A-breakout-BTCUSDT"
    p_value: Optional[float]
    test_statistic: Optional[float]
    n_observations: int


@dataclass
class MultipleTestingTracker:
    """
    Tracks all tests in a research family.
    Supports Bonferroni and Holm corrections.
    Does NOT automatically apply corrections — they must be explicitly requested.
    """
    _records: list = None  # type: ignore

    def __post_init__(self):
        self._records = []

    def register(self, record: MultipleTestingRecord) -> None:
        self._records.append(record)

    def count(self) -> int:
        return len(self._records)

    def bonferroni_threshold(self, alpha: float = 0.05) -> float:
        """Adjusted p-value threshold: alpha / n_tests."""
        n = self.count()
        if n == 0:
            return alpha
        return alpha / n

    def holm_sorted(self, alpha: float = 0.05) -> list[tuple[MultipleTestingRecord, bool]]:
        """
        Holm-Bonferroni step-down procedure.
        Returns list of (record, rejected_null) sorted by p-value ascending.
        """
        with_p = [(r, r.p_value) for r in self._records if r.p_value is not None]
        with_p.sort(key=lambda x: x[1])
        n = len(with_p)
        results = []
        rejected = True
        for i, (rec, pval) in enumerate(with_p):
            threshold = alpha / (n - i)
            if rejected and pval <= threshold:
                results.append((rec, True))
            else:
                rejected = False
                results.append((rec, False))
        return results

    def list_all(self) -> list[MultipleTestingRecord]:
        return list(self._records)


class StatisticsEngine:
    """
    Computes bootstrap CIs and distribution statistics for a return series.
    """

    def __init__(self, seed: int = 42):
        self._seed = seed

    def bootstrap_ci(
        self,
        values: list[float],
        statistic: str = "mean",
        confidence: float = 0.95,
        n_bootstrap: int = 1000,
    ) -> ConfidenceInterval:
        """
        Bootstrap percentile CI for the given statistic.
        statistic: "mean" | "median" | "win_rate"
        """
        if len(values) < 2:
            raise ValueError("Need at least 2 values for bootstrap CI")
        rng = random.Random(self._seed)
        n = len(values)
        boot_stats: list[float] = []
        for _ in range(n_bootstrap):
            sample = [values[rng.randint(0, n - 1)] for _ in range(n)]
            boot_stats.append(self._stat(sample, statistic))
        alpha = 1 - confidence
        boot_stats.sort()
        lo_idx = int(alpha / 2 * n_bootstrap)
        hi_idx = int((1 - alpha / 2) * n_bootstrap)
        return ConfidenceInterval(
            statistic_name=statistic,
            point_estimate=self._stat(values, statistic),
            ci_lower=boot_stats[lo_idx],
            ci_upper=boot_stats[min(hi_idx, n_bootstrap - 1)],
            confidence_level=confidence,
            n_samples=n,
            n_bootstrap=n_bootstrap,
            method="bootstrap_percentile",
        )

    def distribution(self, values: list[float]) -> ReturnDistribution:
        n = len(values)
        if n == 0:
            return ReturnDistribution(
                n=0, mean=None, median=None, std=None, skew=None,
                excess_kurtosis=None, q05=None, q25=None, q75=None, q95=None,
                min_val=None, max_val=None, win_rate=None,
            )
        import statistics as _s
        sorted_v = sorted(values)
        mean = _s.mean(values)
        median = _s.median(values)
        std = _s.stdev(values) if n >= 2 else None
        skew = _skew_stat(values)
        kurt = _kurt_stat(values)
        win_rate = sum(1 for v in values if v > 0) / n

        def _quantile(p: float) -> float:
            idx = p * (n - 1)
            lo = int(idx)
            hi = min(lo + 1, n - 1)
            return sorted_v[lo] + (idx - lo) * (sorted_v[hi] - sorted_v[lo])

        return ReturnDistribution(
            n=n, mean=mean, median=median, std=std, skew=skew,
            excess_kurtosis=kurt,
            q05=_quantile(0.05), q25=_quantile(0.25),
            q75=_quantile(0.75), q95=_quantile(0.95),
            min_val=sorted_v[0], max_val=sorted_v[-1],
            win_rate=win_rate,
        )

    @staticmethod
    def _stat(vals: list[float], name: str) -> float:
        if name == "mean":
            return sum(vals) / len(vals)
        if name == "median":
            s = sorted(vals)
            n = len(s)
            return (s[n // 2] + s[(n - 1) // 2]) / 2
        if name == "win_rate":
            return sum(1 for v in vals if v > 0) / len(vals)
        raise ValueError(f"Unknown statistic: {name!r}")


def _skew_stat(vals: list[float]) -> Optional[float]:
    n = len(vals)
    if n < 3:
        return None
    m = sum(vals) / n
    s = math.sqrt(sum((x - m) ** 2 for x in vals) / n)
    if s == 0:
        return None
    return sum(((x - m) / s) ** 3 for x in vals) / n


def _kurt_stat(vals: list[float]) -> Optional[float]:
    n = len(vals)
    if n < 4:
        return None
    m = sum(vals) / n
    s = math.sqrt(sum((x - m) ** 2 for x in vals) / n)
    if s == 0:
        return None
    return sum(((x - m) / s) ** 4 for x in vals) / n - 3.0
