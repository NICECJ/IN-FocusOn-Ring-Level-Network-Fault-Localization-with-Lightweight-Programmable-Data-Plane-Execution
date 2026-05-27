#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from faultloc.io import load_edge_list


Row = Dict[str, object]


def read_summary(path: Path | None) -> Dict[str, Dict[str, str]]:
    if not path or not path.exists():
        return {}
    with path.open(newline="") as handle:
        return {row["topology"]: row for row in csv.DictReader(handle)}


def bfs(adj: Dict[str, set[str]], start: str) -> Dict[str, int]:
    distances = {start: 0}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for neighbor in adj[node]:
            if neighbor not in distances:
                distances[neighbor] = distances[node] + 1
                queue.append(neighbor)
    return distances


def components(adj: Dict[str, set[str]]) -> List[List[str]]:
    seen: set[str] = set()
    output: List[List[str]] = []
    for node in adj:
        if node in seen:
            continue
        stack = [node]
        seen.add(node)
        comp = []
        while stack:
            item = stack.pop()
            comp.append(item)
            for neighbor in adj[item]:
                if neighbor not in seen:
                    seen.add(neighbor)
                    stack.append(neighbor)
        output.append(comp)
    return output


def bridge_count(nodes: Sequence[str], adj: Dict[str, set[str]]) -> int:
    time = 0
    tin: Dict[str, int] = {}
    low: Dict[str, int] = {}
    bridges: set[Tuple[str, str]] = set()

    def dfs(node: str, parent: str | None) -> None:
        nonlocal time
        time += 1
        tin[node] = low[node] = time
        for neighbor in adj[node]:
            if neighbor == parent:
                continue
            if neighbor in tin:
                low[node] = min(low[node], tin[neighbor])
            else:
                dfs(neighbor, node)
                low[node] = min(low[node], low[neighbor])
                if low[neighbor] > tin[node]:
                    bridges.add(tuple(sorted((node, neighbor))))

    for node in nodes:
        if node not in tin:
            dfs(node, None)
    return len(bridges)


def topology_metrics(name: str, summary: Dict[str, str]) -> Row:
    graph = load_edge_list(ROOT / "topologies" / f"{name}.edges")
    adj: Dict[str, set[str]] = defaultdict(set)
    for a, b in graph.links:
        adj[a].add(b)
        adj[b].add(a)
    nodes = sorted(adj)
    node_count = len(nodes)
    link_count = len(graph.links)
    degrees = [len(adj[node]) for node in nodes]
    all_distances = []
    diameter = 0
    for idx, node in enumerate(nodes):
        distances = bfs(adj, node)
        for other in nodes[idx + 1 :]:
            distance = distances[other]
            all_distances.append(distance)
            diameter = max(diameter, distance)
    component_count = len(components(adj))
    row: Row = {
        "topology": name,
        "nodes": node_count,
        "links": link_count,
        "avg_degree": sum(degrees) / node_count if node_count else 0.0,
        "max_degree": max(degrees) if degrees else 0,
        "leaf_nodes": sum(1 for degree in degrees if degree == 1),
        "density": 2.0 * link_count / (node_count * (node_count - 1)) if node_count > 1 else 0.0,
        "cycle_rank": link_count - node_count + component_count,
        "diameter": diameter,
        "avg_shortest_path": sum(all_distances) / len(all_distances) if all_distances else 0.0,
        "bridges": bridge_count(nodes, adj),
    }
    row.update(
        {
            "mars_top3": summary.get("mars_top3", ""),
            "mars_mean_rank": summary.get("mars_mean_rank", ""),
            "themis_top3": summary.get("themis_top3", ""),
            "themis_mean_rank": summary.get("themis_mean_rank", ""),
            "themis_mean_latency_ms": summary.get("themis_mean_latency_ms", ""),
        }
    )
    return row


def write_csv(path: Path, rows: List[Row]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0].keys()) if rows else []
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Calculate topology structure metrics and optionally join result summaries.")
    parser.add_argument("--topologies", nargs="+", default=["sanren", "amres", "carnet", "fattree_k4", "fattree_k6", "spineleaf_8x24", "wanmesh_64"])
    parser.add_argument("--summary", type=Path, default=ROOT / "results" / "real_summary_h8_observed.csv")
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "topology_structure_metrics.csv")
    args = parser.parse_args()

    summary = read_summary(args.summary)
    rows = [topology_metrics(name, summary.get(name, {})) for name in args.topologies]
    write_csv(args.out, rows)
    print("wrote %d rows to %s" % (len(rows), args.out))


if __name__ == "__main__":
    main()
