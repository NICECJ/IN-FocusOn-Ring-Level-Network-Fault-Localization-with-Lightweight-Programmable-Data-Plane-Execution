from __future__ import annotations

from dataclasses import asdict
from typing import Dict, Iterable, List, Sequence, Tuple

from .graph import Graph, Link, canonical_link
from .mars import StaticThreshold, frequency_rank, ReservoirThreshold, merge_culprit_causes, mine_frequent_patterns, sbfl_rank
from .simulation import (
    ExperimentMetrics,
    Failure,
    generate_flows,
    rank_metrics,
    simulate_packets,
    split_paths_by_failure,
    telemetry_by_pattern,
)
from .themis import PassiveFailureLocator, active_probe, select_monitors, topology_features


def run_mars_experiment(
    graph: Graph,
    failures: Sequence[Failure],
    epochs: int = 18,
    flows_per_failure: int = 80,
    top_k: int = 5,
    threshold_mode: str = "reservoir",
    outlier_penalty: bool = True,
    pattern_max_len: int = 2,
    ranker: str = "sbfl",
) -> Tuple[ExperimentMetrics, List[Dict[str, object]]]:
    rankings: List[List[Link]] = []
    truth: List[Link] = []
    reports: List[int] = []
    probes: List[int] = []
    rows: List[Dict[str, object]] = []
    for index, failure in enumerate(failures):
        flows = generate_flows(graph, flows_per_failure, epochs, seed=101 + index)
        observations = simulate_packets(graph, flows, epochs, failure=failure, seed=201 + index)
        detector = (
            StaticThreshold(threshold=35.0)
            if threshold_mode == "static"
            else ReservoirThreshold(capacity=128, sigma_factor=2.5, seed=301 + index, outlier_penalty=outlier_penalty)
        )
        anomalous_epochs = set()
        for obs in observations:
            decision = detector.update(obs.delay + obs.queue_depth / 200.0)
            if decision.is_outlier:
                anomalous_epochs.add(obs.epoch)

        abnormal_paths, normal_paths = split_paths_by_failure(observations, failure)
        patterns = mine_frequent_patterns(abnormal_paths, min_support=max(2, len(abnormal_paths) // 12), max_len=pattern_max_len)
        ranked = frequency_rank(abnormal_paths, patterns) if ranker == "frequency" else sbfl_rank(abnormal_paths, normal_paths, patterns)
        telemetry = telemetry_by_pattern(observations, [item.pattern for item in ranked[:top_k]])
        causes = merge_culprit_causes(ranked[:top_k], telemetry)
        ranked_links = _unique_links(item.pattern for item in ranked if len(item.pattern) == 2)
        if not ranked_links and pattern_max_len == 1:
            ranked_links = _links_from_switch_patterns(graph, [item.pattern for item in ranked])
        rankings.append(ranked_links[:top_k])
        truth.append(canonical_link(*failure.link))
        reports.append(len(anomalous_epochs))
        probes.append(0)
        rows.append(
            {
                "system": "MARS",
                "failure": canonical_link(*failure.link),
                "kind": failure.kind,
                "ranked": rankings[-1],
                "reports": reports[-1],
                "causes": causes[:3],
            }
        )
    return rank_metrics(rankings, truth, reports, probes), rows


def run_themis_experiment(
    graph: Graph,
    failures: Sequence[Failure],
    monitor_count: int = 4,
    pfls_size: int = 3,
) -> Tuple[ExperimentMetrics, List[Dict[str, object]]]:
    monitors = select_monitors(graph, monitor_count)
    locator = PassiveFailureLocator()
    locator.fit(graph, monitors)

    rankings: List[List[Link]] = []
    truth: List[Link] = []
    reports: List[int] = []
    probes: List[int] = []
    rows: List[Dict[str, object]] = []
    for failure in failures:
        features = topology_features(graph, monitors, failed_link=failure.link)
        pfls = locator.predict(features, top_k=pfls_size)
        ranked = [pred.link for pred in pfls]
        confirmed = active_probe(ranked, failure.link)
        if confirmed and confirmed in ranked:
            ranked = [confirmed] + [link for link in ranked if link != confirmed]
        rankings.append(ranked)
        truth.append(canonical_link(*failure.link))
        reports.append(len(monitors))
        probes.append(len(pfls))
        rows.append(
            {
                "system": "Themis",
                "failure": canonical_link(*failure.link),
                "kind": failure.kind,
                "monitors": monitors,
                "ranked": ranked,
                "reports": reports[-1],
                "probes": probes[-1],
            }
        )
    return rank_metrics(rankings, truth, reports, probes), rows


def metrics_dict(metrics: ExperimentMetrics) -> Dict[str, float]:
    return {key: round(value, 4) for key, value in asdict(metrics).items()}


def _unique_links(patterns: Iterable[Tuple[str, ...]]) -> List[Link]:
    seen = set()
    links: List[Link] = []
    for pattern in patterns:
        link = canonical_link(*pattern)
        if link in seen:
            continue
        seen.add(link)
        links.append(link)
    return links


def _links_from_switch_patterns(graph: Graph, patterns: Iterable[Tuple[str, ...]]) -> List[Link]:
    seen = set()
    links: List[Link] = []
    for pattern in patterns:
        if len(pattern) != 1:
            continue
        node = pattern[0]
        for neighbor in sorted(graph.adjacency.get(node, ())):
            link = canonical_link(node, neighbor)
            if link in seen:
                continue
            seen.add(link)
            links.append(link)
    return links
