from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, Iterable, List, Sequence, Tuple

from .graph import Graph, Link, Node, Path, canonical_link, path_contains_link


@dataclass(frozen=True)
class Flow:
    flow_id: str
    src: Node
    dst: Node
    packets: int
    bytes_per_packet: int
    start_epoch: int
    duration: int


@dataclass(frozen=True)
class Failure:
    link: Link
    start_epoch: int
    end_epoch: int
    kind: str = "delay"
    severity: float = 1.0

    def active_at(self, epoch: int) -> bool:
        return self.start_epoch <= epoch <= self.end_epoch


@dataclass(frozen=True)
class PacketObservation:
    epoch: int
    flow_id: str
    path: Path
    delay: float
    queue_depth: float
    dropped: bool
    size: int


@dataclass(frozen=True)
class ExperimentMetrics:
    top1: float
    top3: float
    top5: float
    mean_rank: float
    reports: float
    probes: float


def fat_tree_like_topology() -> Graph:
    """Small Clos/fat-tree inspired topology used by default demos."""

    return Graph.from_edges(
        [
            ("h1", "s1"),
            ("h2", "s1"),
            ("h3", "s2"),
            ("h4", "s2"),
            ("s1", "a1"),
            ("s1", "a2"),
            ("s2", "a1"),
            ("s2", "a2"),
            ("a1", "c1"),
            ("a1", "c2"),
            ("a2", "c1"),
            ("a2", "c2"),
        ]
    )


def mesh_topology() -> Graph:
    """Asymmetric general topology for Themis-style experiments."""

    return Graph.from_edges(
        [
            ("A", "B"),
            ("B", "C"),
            ("C", "D"),
            ("D", "E"),
            ("E", "F"),
            ("F", "A"),
            ("B", "E"),
            ("C", "F"),
            ("B", "G"),
            ("G", "D"),
        ]
    )


def generate_flows(
    graph: Graph,
    count: int,
    epochs: int,
    seed: int = 11,
    hosts: Sequence[Node] | None = None,
) -> List[Flow]:
    rng = random.Random(seed)
    candidates = tuple(hosts or graph.nodes)
    flows: List[Flow] = []
    for idx in range(count):
        src, dst = rng.sample(candidates, 2)
        start = rng.randrange(max(1, epochs // 3))
        duration = rng.randint(max(2, epochs // 4), epochs)
        packets = rng.randint(4, 16)
        flows.append(
            Flow(
                flow_id=f"f{idx}",
                src=src,
                dst=dst,
                packets=packets,
                bytes_per_packet=rng.choice((512, 768, 1024, 1400)),
                start_epoch=start,
                duration=duration,
            )
        )
    return flows


def simulate_packets(
    graph: Graph,
    flows: Sequence[Flow],
    epochs: int,
    failure: Failure | None = None,
    seed: int = 17,
) -> List[PacketObservation]:
    rng = random.Random(seed)
    observations: List[PacketObservation] = []
    for epoch in range(epochs):
        active_failure = failure if failure and failure.active_at(epoch) else None
        for flow in flows:
            if not (flow.start_epoch <= epoch < flow.start_epoch + flow.duration):
                continue
            path = graph.shortest_path(flow.src, flow.dst)
            if not path:
                continue
            impacted = bool(active_failure and path_contains_link(path, active_failure.link))
            for _ in range(flow.packets):
                base_delay = rng.gauss(10.0, 1.2) + max(0, len(path) - 2) * 0.7
                queue = max(0.0, rng.gauss(90.0, 20.0))
                dropped = False
                if impacted:
                    if active_failure.kind == "drop":
                        dropped = rng.random() < min(0.8, 0.12 * active_failure.severity)
                        base_delay += rng.uniform(15, 35) * active_failure.severity
                    elif active_failure.kind == "queue":
                        queue += rng.uniform(900, 1600) * active_failure.severity
                        base_delay += rng.uniform(20, 60) * active_failure.severity
                    elif active_failure.kind == "cut":
                        dropped = rng.random() < min(0.95, 0.5 * active_failure.severity)
                        base_delay += rng.uniform(50, 120) * active_failure.severity
                    elif active_failure.kind == "microburst":
                        if rng.random() < 0.25:
                            queue += rng.uniform(1200, 2600) * active_failure.severity
                            base_delay += rng.uniform(80, 180) * active_failure.severity
                        else:
                            base_delay += rng.uniform(5, 20) * active_failure.severity
                    elif active_failure.kind == "ecmp":
                        if rng.random() < 0.45:
                            dropped = rng.random() < min(0.3, 0.05 * active_failure.severity)
                            base_delay += rng.uniform(40, 100) * active_failure.severity
                        else:
                            base_delay += rng.uniform(5, 15) * active_failure.severity
                    else:
                        base_delay += rng.uniform(25, 70) * active_failure.severity
                observations.append(
                    PacketObservation(
                        epoch=epoch,
                        flow_id=flow.flow_id,
                        path=path,
                        delay=max(0.1, base_delay),
                        queue_depth=queue,
                        dropped=dropped,
                        size=flow.bytes_per_packet,
                    )
                )
    return observations


def split_paths_by_failure(
    observations: Sequence[PacketObservation],
    failure: Failure,
) -> Tuple[List[Path], List[Path]]:
    abnormal: List[Path] = []
    normal: List[Path] = []
    for obs in observations:
        if failure.active_at(obs.epoch) and path_contains_link(obs.path, failure.link):
            abnormal.append(obs.path)
        elif not failure.active_at(obs.epoch):
            normal.append(obs.path)
    return abnormal, normal


def telemetry_by_pattern(
    observations: Sequence[PacketObservation],
    patterns: Iterable[Tuple[str, ...]],
) -> Dict[Tuple[str, ...], Dict[str, float]]:
    from .graph import path_contains_pattern

    result: Dict[Tuple[str, ...], Dict[str, float]] = {}
    for pattern in patterns:
        matched = [obs for obs in observations if path_contains_pattern(obs.path, pattern)]
        if not matched:
            continue
        total = len(matched)
        drops = sum(obs.dropped for obs in matched)
        avg_delay = sum(obs.delay for obs in matched) / total
        avg_queue = sum(obs.queue_depth for obs in matched) / total
        result[pattern] = {
            "drop_ratio": drops / total,
            "loss_delta_pct": 100.0 * drops / total,
            "delivery_ratio": (total - drops) / total,
            "queue_depth": avg_queue,
            "queue_depth_max": max(obs.queue_depth for obs in matched),
            "rtt_delta_ms": max(0.0, avg_delay - 10.0),
            "gap_max_us": max(0.0, (max(obs.delay for obs in matched) - min(obs.delay for obs in matched)) * 1000.0),
            "throughput_skew": _throughput_skew(matched),
        }
    return result


def rank_metrics(rankings: Sequence[Sequence[Link]], truth: Sequence[Link], reports: Sequence[int], probes: Sequence[int]) -> ExperimentMetrics:
    ranks: List[int] = []
    top1 = top3 = top5 = 0
    for ranked, actual in zip(rankings, truth):
        canonical = canonical_link(*actual)
        normalized = [canonical_link(*link) for link in ranked]
        try:
            rank = normalized.index(canonical) + 1
        except ValueError:
            rank = len(normalized) + 1
        ranks.append(rank)
        top1 += int(rank <= 1)
        top3 += int(rank <= 3)
        top5 += int(rank <= 5)
    total = max(1, len(truth))
    return ExperimentMetrics(
        top1=top1 / total,
        top3=top3 / total,
        top5=top5 / total,
        mean_rank=sum(ranks) / total,
        reports=sum(reports) / max(1, len(reports)),
        probes=sum(probes) / max(1, len(probes)),
    )


def _throughput_skew(observations: Sequence[PacketObservation]) -> float:
    by_epoch: defaultdict[int, int] = defaultdict(int)
    for obs in observations:
        if not obs.dropped:
            by_epoch[obs.epoch] += obs.size
    if len(by_epoch) < 2:
        return 0.0
    values = list(by_epoch.values())
    high = max(values)
    low = min(values)
    return (high - low) / high if high else 0.0
