#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import random
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from faultloc.experiments import metrics_dict, run_mars_experiment
from faultloc.io import load_edge_list
from faultloc.simulation import Failure, fat_tree_like_topology, mesh_topology


VARIANTS = (
    {
        "variant": "mars_full",
        "threshold_mode": "reservoir",
        "outlier_penalty": True,
        "pattern_max_len": 2,
        "ranker": "sbfl",
    },
    {
        "variant": "static_threshold",
        "threshold_mode": "static",
        "outlier_penalty": True,
        "pattern_max_len": 2,
        "ranker": "sbfl",
    },
    {
        "variant": "no_outlier_penalty",
        "threshold_mode": "reservoir",
        "outlier_penalty": False,
        "pattern_max_len": 2,
        "ranker": "sbfl",
    },
    {
        "variant": "switch_only_pattern",
        "threshold_mode": "reservoir",
        "outlier_penalty": True,
        "pattern_max_len": 1,
        "ranker": "sbfl",
    },
    {
        "variant": "frequency_rank",
        "threshold_mode": "reservoir",
        "outlier_penalty": True,
        "pattern_max_len": 2,
        "ranker": "frequency",
    },
)


def load_topology(name: str):
    if name == "mesh":
        return mesh_topology()
    if name == "fat_tree_like":
        return fat_tree_like_topology()
    return load_edge_list(ROOT / "topologies" / f"{name}.edges")


def sample_failures(graph, trials: int, seed: int) -> List[Failure]:
    rng = random.Random(seed)
    kinds = ("delay", "drop", "queue", "cut", "microburst", "ecmp")
    links = [link for link in graph.links if not link[0].startswith("h") and not link[1].startswith("h")]
    if not links:
        links = list(graph.links)
    failures: List[Failure] = []
    for idx in range(trials):
        failures.append(
            Failure(
                link=rng.choice(links),
                start_epoch=6,
                end_epoch=12,
                kind=kinds[idx % len(kinds)],
                severity=1.0,
            )
        )
    return failures


def write_csv(path: Path, rows: List[Dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "topology",
        "variant",
        "trials",
        "top1",
        "top3",
        "top5",
        "mean_rank",
        "reports",
        "probes",
    ]
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run MARS ablation experiments in the local simulator.")
    parser.add_argument("--topologies", nargs="+", default=["mesh", "fat_tree_like", "sanren", "amres", "carnet"])
    parser.add_argument("--trials", type=int, default=30)
    parser.add_argument("--epochs", type=int, default=18)
    parser.add_argument("--flows", type=int, default=80)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "mars_ablation.csv")
    args = parser.parse_args()

    rows: List[Dict[str, object]] = []
    for topo_idx, name in enumerate(args.topologies):
        graph = load_topology(name)
        failures = sample_failures(graph, args.trials, args.seed + topo_idx * 1000)
        for variant in VARIANTS:
            metrics, _detail = run_mars_experiment(
                graph,
                failures,
                epochs=args.epochs,
                flows_per_failure=args.flows,
                threshold_mode=str(variant["threshold_mode"]),
                outlier_penalty=bool(variant["outlier_penalty"]),
                pattern_max_len=int(variant["pattern_max_len"]),
                ranker=str(variant["ranker"]),
            )
            row: Dict[str, object] = {
                "topology": name,
                "variant": variant["variant"],
                "trials": args.trials,
            }
            row.update(metrics_dict(metrics))
            rows.append(row)

    write_csv(args.out, rows)
    print("wrote %d rows to %s" % (len(rows), args.out))


if __name__ == "__main__":
    main()
