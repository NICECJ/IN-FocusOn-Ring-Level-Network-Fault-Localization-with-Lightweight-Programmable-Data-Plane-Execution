#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from faultloc.graph import Graph, Node
from faultloc.io import load_edge_list


def degraded_pairs(before: Sequence[Dict[str, object]], after: Sequence[Dict[str, object]]) -> set[Tuple[str, str]]:
    before_by_pair = {tuple(row["pair"]): row for row in before}  # type: ignore[arg-type]
    degraded: set[Tuple[str, str]] = set()
    for row in after:
        pair = tuple(row["pair"])  # type: ignore[arg-type]
        base = before_by_pair.get(pair)
        if not base:
            continue
        rtt = row.get("ping_avg_ms")
        base_rtt = base.get("ping_avg_ms")
        loss = float(row.get("loss_pct") or 0.0)
        base_loss = float(base.get("loss_pct") or 0.0)
        changed = rtt is None or base_rtt is None or float(rtt) > float(base_rtt) + 25.0 or loss > base_loss + 2.0
        if changed:
            degraded.add((str(pair[0]), str(pair[1])))
    return degraded


def observed_features(hgraph: Graph, monitors: Sequence[str], before, after) -> List[float]:
    changed = degraded_pairs(before, after)
    all_paths = hgraph.all_shortest_paths()
    features: List[float] = []
    for monitor in monitors:
        by_src: Dict[Node, List[Tuple[Node, Node]]] = {}
        for pair, path in all_paths.items():
            if path and monitor in path and pair[0] != pair[1]:
                by_src.setdefault(pair[0], []).append(pair)
        for src in hgraph.nodes:
            pairs = by_src.get(src, [])
            if not pairs:
                features.append(0.0)
                continue
            affected = sum(1 for pair in pairs if pair in changed)
            features.append(float(affected) / len(pairs))
    return features


def host_graph(topology: str, host_attach: Dict[str, str]) -> Graph:
    graph = load_edge_list(ROOT / "topologies" / f"{topology}.edges")
    return Graph.from_edges(list(graph.links) + [(host, sw) for host, sw in host_attach.items()])


def rows_from_result(path: Path) -> Iterable[Dict[str, object]]:
    payload = json.loads(path.read_text())
    for result in payload.get("results", []):
        topology = result["topology"]
        hgraph = host_graph(topology, result["host_attach"])
        monitors = result["monitors"]
        for scenario in result.get("scenarios", []):
            if scenario.get("themis_feature_vector"):
                features = [float(value) for value in scenario["themis_feature_vector"]]
                feature_source = scenario.get("themis_feature_summary", {}).get("feature_source", "p4_windowed_src_dst")
            else:
                features = observed_features(hgraph, monitors, scenario["before"], scenario["after"])
                feature_source = "observed_src_dst"
            row: Dict[str, object] = {
                "source_file": path.name,
                "topology": topology,
                "trial": scenario.get("trial", ""),
                "fault_kind": scenario.get("kind", ""),
                "label": "-".join(scenario["truth"]),
                "monitors": ";".join(monitors),
                "feature_source": feature_source,
                "feature_count": len(features),
            }
            for idx, value in enumerate(features):
                row[f"f{idx}"] = value
            yield row


def write_csv(path: Path, rows: List[Dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    feature_count = max((int(row["feature_count"]) for row in rows), default=0)
    fields = ["source_file", "topology", "trial", "fault_kind", "label", "monitors", "feature_source", "feature_count"]
    fields.extend(f"f{idx}" for idx in range(feature_count))
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, 0.0 if field.startswith("f") else "") for field in fields})


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Themis PFLS training rows from real BMv2/Mininet JSON trials.")
    parser.add_argument("json_files", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "datasets" / "themis_trials.csv")
    args = parser.parse_args()
    rows = []
    for path in args.json_files:
        rows.extend(rows_from_result(path))
    write_csv(args.out, rows)
    print("wrote %d rows to %s" % (len(rows), args.out))


if __name__ == "__main__":
    main()
