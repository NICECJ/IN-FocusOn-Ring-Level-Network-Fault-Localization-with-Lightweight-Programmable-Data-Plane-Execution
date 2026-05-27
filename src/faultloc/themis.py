from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, Iterable, List, Sequence, Tuple

from .graph import Graph, Link, Node, canonical_link, path_contains_link

FeatureVector = Tuple[float, ...]


def select_monitors(graph: Graph, count: int) -> List[Node]:
    """Greedy progressive monitor selection from Themis Algorithm 1.

    A monitor covers a source-destination pair when the shortest path passes
    through that monitor. Each iteration selects the node with the largest
    additional covered path set.
    """

    paths = graph.all_shortest_paths()
    covered: set[Tuple[Node, Node]] = set()
    selected: List[Node] = []
    for _ in range(min(count, len(graph.nodes))):
        best_node = None
        best_gain: set[Tuple[Node, Node]] = set()
        for node in graph.nodes:
            if node in selected:
                continue
            gain = {
                pair
                for pair, path in paths.items()
                if node in path and pair not in covered and path
            }
            if len(gain) > len(best_gain):
                best_node = node
                best_gain = gain
        if best_node is None:
            break
        selected.append(best_node)
        covered.update(best_gain)
    return selected


def topology_features(
    graph: Graph,
    monitors: Sequence[Node],
    failed_link: Link | None = None,
) -> FeatureVector:
    """Build coarse source-destination traffic-change features.

    Themis reports topology-level features around selected monitors. In this
    no-dependency prototype, each feature is the fraction of monitored paths
    affected by a candidate failure.
    """

    failed = canonical_link(*failed_link) if failed_link else None
    features: List[float] = []
    for monitor in monitors:
        monitored_paths = [
            path
            for path in graph.all_shortest_paths().values()
            if path and monitor in path and path[0] != path[-1]
        ]
        by_src: defaultdict[Node, List[Tuple[Node, ...]]] = defaultdict(list)
        for path in monitored_paths:
            by_src[path[0]].append(path)
        for src in graph.nodes:
            paths = by_src.get(src, [])
            if not paths:
                features.append(0.0)
                continue
            affected = sum(path_contains_link(path, failed) for path in paths) if failed else 0
            features.append(affected / len(paths))
    return tuple(features)


@dataclass(frozen=True)
class PassivePrediction:
    link: Link
    distance: float
    confidence: float


class PassiveFailureLocator:
    """Lightweight passive locator for Themis-style PFLS inference.

    The paper uses XGBoost. This replacement uses nearest centroids so the
    repository runs without external packages, while preserving the same
    input/output contract: topology-level features in, ranked PFLS out.
    """

    def __init__(self) -> None:
        self._centroids: Dict[Link, FeatureVector] = {}

    def fit(self, graph: Graph, monitors: Sequence[Node], failures: Iterable[Link] | None = None) -> None:
        links = tuple(failures) if failures is not None else graph.links
        self._centroids = {
            canonical_link(*link): topology_features(graph, monitors, failed_link=link)
            for link in links
        }

    def predict(self, features: FeatureVector, top_k: int = 3) -> List[PassivePrediction]:
        if not self._centroids:
            raise RuntimeError("PassiveFailureLocator.fit must be called before predict.")
        scored: List[Tuple[Link, float]] = []
        for link, centroid in self._centroids.items():
            scored.append((link, _euclidean(features, centroid)))
        scored.sort(key=lambda item: (item[1], item[0]))
        scale = scored[-1][1] or 1.0
        return [
            PassivePrediction(link, distance, max(0.0, 1.0 - distance / scale))
            for link, distance in scored[:top_k]
        ]


def active_probe(candidates: Sequence[Link], failed_link: Link | None) -> Link | None:
    """Probe PFLS candidates and return the first confirmed failed link."""

    if failed_link is None:
        return None
    failed = canonical_link(*failed_link)
    for link in candidates:
        if canonical_link(*link) == failed:
            return failed
    return None


def _euclidean(a: Sequence[float], b: Sequence[float]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))
