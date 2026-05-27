from __future__ import annotations

import math
import random
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Dict, Iterable, List, Sequence, Tuple

from .graph import Path, path_contains_pattern

Pattern = Tuple[str, ...]


@dataclass
class ReservoirDecision:
    value: float
    threshold: float
    is_outlier: bool
    absorbed: bool
    consecutive_outliers: int


class ReservoirThreshold:
    """MARS-style adaptive threshold: theta = median + sigma_factor * stdev.

    The paper describes a flexible reservoir and a nonlinear penalty
    alpha = exp(-co) that lowers the probability of absorbing consecutive
    outliers. This implementation keeps the policy deterministic enough for
    reproducible experiments while retaining that penalty behavior.
    """

    def __init__(
        self,
        capacity: int = 256,
        sigma_factor: float = 3.0,
        seed: int = 7,
        warmup: int = 8,
        outlier_penalty: bool = True,
    ) -> None:
        self.capacity = capacity
        self.sigma_factor = sigma_factor
        self.warmup = warmup
        self.outlier_penalty = outlier_penalty
        self._rng = random.Random(seed)
        self._values: List[float] = []
        self._seen = 0
        self._consecutive_outliers = 0

    @property
    def values(self) -> Tuple[float, ...]:
        return tuple(self._values)

    def threshold(self) -> float:
        if len(self._values) < 2:
            return float("inf")
        median = statistics.median(self._values)
        stdev = statistics.pstdev(self._values)
        return median + self.sigma_factor * stdev

    def update(self, value: float) -> ReservoirDecision:
        theta = self.threshold()
        is_outlier = len(self._values) >= self.warmup and value > theta
        if is_outlier:
            self._consecutive_outliers += 1
        else:
            self._consecutive_outliers = 0

        alpha = math.exp(-self._consecutive_outliers) if is_outlier and self.outlier_penalty else 1.0
        absorbed = self._absorb(value, alpha)
        return ReservoirDecision(value, theta, is_outlier, absorbed, self._consecutive_outliers)

    def _absorb(self, value: float, probability: float) -> bool:
        self._seen += 1
        if self._rng.random() > probability:
            return False
        if len(self._values) < self.capacity:
            self._values.append(value)
            return True
        idx = self._rng.randrange(self._seen)
        if idx < self.capacity:
            self._values[idx] = value
            return True
        return False


class StaticThreshold:
    """Fixed-threshold detector used for MARS ablation experiments."""

    def __init__(self, threshold: float) -> None:
        self._threshold = threshold

    def threshold(self) -> float:
        return self._threshold

    def update(self, value: float) -> ReservoirDecision:
        return ReservoirDecision(value, self._threshold, value > self._threshold, False, int(value > self._threshold))


def mine_frequent_patterns(
    paths: Iterable[Path],
    min_support: int = 2,
    max_len: int = 2,
) -> Dict[Pattern, int]:
    """Mine frequent switch/link sequence patterns from abnormal paths.

    MARS uses FSM over path sequences. The paper highlights switch patterns
    and link patterns, so the default `max_len=2` mines both.
    """

    support: Counter[Pattern] = Counter()
    for path in paths:
        seen_in_path = set()
        for width in range(1, max_len + 1):
            for i in range(0, len(path) - width + 1):
                seen_in_path.add(tuple(path[i : i + width]))
        support.update(seen_in_path)
    return {pattern: count for pattern, count in support.items() if count >= min_support}


@dataclass(frozen=True)
class SbflResult:
    pattern: Pattern
    score: float
    abnormal_with_pattern: int
    normal_with_pattern: int


def sbfl_rank(
    abnormal_paths: Sequence[Path],
    normal_paths: Sequence[Path],
    patterns: Iterable[Pattern] | None = None,
) -> List[SbflResult]:
    """Rank culprit patterns with MARS' relative-risk SBFL score."""

    if patterns is None:
        patterns = mine_frequent_patterns(abnormal_paths).keys()
    ranked: List[SbflResult] = []
    for pattern in patterns:
        npf = sum(path_contains_pattern(path, pattern) for path in abnormal_paths)
        nps = sum(path_contains_pattern(path, pattern) for path in normal_paths)
        nnf = len(abnormal_paths) - npf
        nns = len(normal_paths) - nps
        fail_rate = npf / (npf + nps) if (npf + nps) else 0.0
        nonfail_rate = nnf / (nnf + nns) if (nnf + nns) else 0.0
        if nonfail_rate == 0:
            score = float("inf") if fail_rate > 0 else 0.0
        else:
            score = fail_rate / nonfail_rate
        ranked.append(SbflResult(pattern, score, npf, nps))
    return sorted(ranked, key=lambda item: (-item.score, -len(item.pattern), item.pattern))


def frequency_rank(
    abnormal_paths: Sequence[Path],
    patterns: Iterable[Pattern] | None = None,
) -> List[SbflResult]:
    """Rank culprit patterns by abnormal-path frequency only.

    This is intentionally simpler than SBFL and is used to quantify the value
    of comparing abnormal paths against normal paths.
    """

    if patterns is None:
        patterns = mine_frequent_patterns(abnormal_paths).keys()
    ranked: List[SbflResult] = []
    for pattern in patterns:
        npf = sum(path_contains_pattern(path, pattern) for path in abnormal_paths)
        ranked.append(SbflResult(pattern, float(npf), npf, 0))
    return sorted(ranked, key=lambda item: (-item.score, -len(item.pattern), item.pattern))


def normalize_fault_kind(kind: str) -> str:
    key = (kind or "").strip().lower()
    if key in ("drop", "loss"):
        return "drop"
    if key in ("cut", "link-cut", "link_down", "down"):
        return "cut"
    if key in ("queue", "congestion", "rate-limit", "rate_limit"):
        return "queue/congestion"
    if key in ("microburst", "burst"):
        return "microburst"
    if key in ("ecmp", "ecmp imbalance", "imbalance"):
        return "ecmp imbalance"
    if key in ("delay", "process-rate", "process_rate", "slow"):
        return "delay/process-rate"
    return key or "unknown"


def classify_fault_signature(stats: Dict[str, float]) -> str:
    """Classify the likely root-cause type from MARS telemetry signatures."""

    drop_ratio = max(stats.get("drop_ratio", 0.0), stats.get("missing_ratio", 0.0))
    loss_delta_pct = stats.get("loss_delta_pct", 0.0)
    delivery_ratio = stats.get("delivery_ratio", 1.0)
    queue_depth = max(stats.get("queue_depth", 0.0), stats.get("queue_depth_max", 0.0))
    gap_max_us = max(stats.get("gap_max_us", 0.0), stats.get("gap_spike_us", 0.0))
    rtt_delta_ms = stats.get("rtt_delta_ms", 0.0)
    source_packets = stats.get("source_packets", 0.0)
    sink_packets = stats.get("sink_packets", 0.0)
    raw_alert_count = stats.get("raw_alert_count", 0.0)
    byte_report_count = stats.get("byte_report_count", 0.0)
    gap_report_count = stats.get("gap_report_count", 0.0)
    throughput_skew = max(
        stats.get("throughput_skew", 0.0),
        abs(stats.get("byte_rate_delta_pct", 0.0)),
    )
    report_count = stats.get("report_count", 0.0)

    if (
        stats.get("link_cut", 0.0) > 0.0
        or loss_delta_pct >= 90.0
        or (source_packets >= 3.0 and sink_packets <= 0.0 and delivery_ratio < 0.2)
        or (rtt_delta_ms >= 900.0 and delivery_ratio < 0.2)
    ):
        return "cut"
    if (drop_ratio > 0.08 or loss_delta_pct > 5.0) and delivery_ratio > 0.2:
        return "drop"
    repeated_dataplane_alert = (
        raw_alert_count >= 2.0
        or byte_report_count >= 2.0
        or gap_report_count >= 2.0
    )
    if (
        queue_depth > 1000.0
        and (rtt_delta_ms > 25.0 or gap_max_us > 50000.0 or raw_alert_count > 0.0)
    ) or (
        repeated_dataplane_alert
        and rtt_delta_ms > 25.0
        and drop_ratio < 0.08
        and loss_delta_pct <= 5.0
        and delivery_ratio > 0.8
    ) or (
        rtt_delta_ms > 25.0
        and 0.5 <= loss_delta_pct <= 5.0
        and delivery_ratio > 0.8
    ):
        return "queue/congestion"
    if gap_max_us > 250000.0 and raw_alert_count > 0.0 and report_count <= 3.0:
        return "microburst"
    if throughput_skew > 0.4:
        return "ecmp imbalance"
    if rtt_delta_ms > 25.0 or gap_max_us > 50000.0:
        return "delay/process-rate"
    return "delay/process-rate"


def merge_culprit_causes(
    ranked: Sequence[SbflResult],
    telemetry: Dict[Pattern, Dict[str, float]],
) -> List[Tuple[str, float, Pattern]]:
    """Attach simple signature labels to ranked MARS culprits.

    This is a control-plane stand-in for the paper's signature matching with
    packet counts, throughput and queue depth.
    """

    merged: defaultdict[str, float] = defaultdict(float)
    representative: Dict[str, Pattern] = {}
    for result in ranked:
        stats = telemetry.get(result.pattern, {})
        cause = classify_fault_signature(stats)
        merged[cause] += result.score if math.isfinite(result.score) else 1e9
        representative.setdefault(cause, result.pattern)
    return sorted(
        ((cause, score, representative[cause]) for cause, score in merged.items()),
        key=lambda item: -item[1],
    )
