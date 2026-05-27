from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import List

from .experiments import metrics_dict, run_mars_experiment, run_themis_experiment
from .graph import Graph
from .io import load_edge_list
from .simulation import Failure, fat_tree_like_topology, mesh_topology


def main() -> None:
    parser = argparse.ArgumentParser(description="Run MARS/Themis reproduction experiments.")
    parser.add_argument("--system", choices=("mars", "themis", "both"), default="both")
    parser.add_argument("--topology", choices=("fat-tree", "mesh"), default="mesh")
    parser.add_argument("--edges", type=Path, default=None, help="Optional custom edge-list topology.")
    parser.add_argument("--output", type=Path, default=None, help="Optional CSV path for detailed rows.")
    args = parser.parse_args()

    graph = load_edge_list(args.edges) if args.edges else _topology(args.topology)
    failures = _failures(graph)
    all_rows = []
    if args.system in {"mars", "both"}:
        metrics, rows = run_mars_experiment(graph, failures)
        all_rows.extend(rows)
        print("MARS", metrics_dict(metrics))
    if args.system in {"themis", "both"}:
        metrics, rows = run_themis_experiment(graph, failures)
        all_rows.extend(rows)
        print("Themis", metrics_dict(metrics))
    if args.output:
        _write_csv(args.output, all_rows)
        print(f"wrote {args.output}")


def _topology(name: str) -> Graph:
    if name == "fat-tree":
        return fat_tree_like_topology()
    return mesh_topology()


def _failures(graph: Graph) -> List[Failure]:
    kinds = ("delay", "queue", "drop")
    return [
        Failure(link=link, start_epoch=8, end_epoch=13, kind=kinds[idx % len(kinds)], severity=1.0)
        for idx, link in enumerate(graph.links)
    ]


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = sorted({field for row in rows for field in row})
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
