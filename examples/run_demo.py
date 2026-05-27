from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from faultloc import Graph, PassiveFailureLocator, ReservoirThreshold, active_probe
from faultloc.experiments import metrics_dict, run_mars_experiment, run_themis_experiment
from faultloc.mars import merge_culprit_causes, mine_frequent_patterns, sbfl_rank
from faultloc.simulation import Failure, mesh_topology
from faultloc.themis import select_monitors, topology_features


def build_topology() -> Graph:
    return Graph.from_edges(
        [
            ("A", "B"),
            ("B", "C"),
            ("C", "D"),
            ("C", "E"),
            ("B", "F"),
            ("F", "E"),
            ("D", "E"),
        ]
    )


def run_mars_demo(graph: Graph) -> None:
    print("== MARS demo ==")
    detector = ReservoirThreshold(capacity=64, sigma_factor=2.5, seed=1)
    delays = [10, 11, 9, 10, 12, 10, 11, 10, 13, 12, 11, 10, 55, 58, 61]
    decisions = [detector.update(delay) for delay in delays]
    print("outliers:", [(d.value, round(d.threshold, 2)) for d in decisions if d.is_outlier])

    normal = [
        graph.shortest_path("A", "D"),
        graph.shortest_path("A", "E"),
        graph.shortest_path("F", "D"),
        graph.shortest_path("D", "A"),
    ]
    abnormal = [
        graph.shortest_path("A", "D"),
        graph.shortest_path("A", "E"),
        graph.shortest_path("F", "D"),
        graph.shortest_path("E", "A"),
    ]
    patterns = mine_frequent_patterns(abnormal, min_support=2)
    ranked = sbfl_rank(abnormal, normal, patterns)
    for result in ranked[:5]:
        print("culprit", result.pattern, "score", round(result.score, 3))
    causes = merge_culprit_causes(
        ranked[:3],
        {
            ("B", "C"): {"queue_depth": 1800},
            ("C",): {"queue_depth": 1400},
        },
    )
    print("causes:", causes[:2])


def run_themis_demo(graph: Graph) -> None:
    print("\n== Themis demo ==")
    monitors = select_monitors(graph, count=3)
    failed = ("B", "C")
    locator = PassiveFailureLocator()
    locator.fit(graph, monitors)
    features = topology_features(graph, monitors, failed_link=failed)
    predictions = locator.predict(features, top_k=3)
    print("monitors:", monitors)
    print("PFLS:", [(p.link, round(p.confidence, 3)) for p in predictions])
    confirmed = active_probe([p.link for p in predictions], failed)
    print("active confirmed:", confirmed)


def run_full_experiment_demo() -> None:
    print("\n== full experiment demo ==")
    graph = mesh_topology()
    failures = [
        Failure(link=link, start_epoch=8, end_epoch=13, kind=("delay", "queue", "drop")[idx % 3])
        for idx, link in enumerate(graph.links)
    ]
    mars_metrics, _ = run_mars_experiment(graph, failures, flows_per_failure=50)
    themis_metrics, _ = run_themis_experiment(graph, failures, monitor_count=4, pfls_size=3)
    print("MARS metrics:", metrics_dict(mars_metrics))
    print("Themis metrics:", metrics_dict(themis_metrics))


if __name__ == "__main__":
    topo = build_topology()
    run_mars_demo(topo)
    run_themis_demo(topo)
    run_full_experiment_demo()
