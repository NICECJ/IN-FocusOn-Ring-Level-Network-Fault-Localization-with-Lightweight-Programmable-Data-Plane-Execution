#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path


def write_edges(path: Path, edges):
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = sorted({tuple(sorted(edge, key=lambda x: int(x[1:]))) for edge in edges})
    path.write_text("\n".join(f"{a} {b}" for a, b in normalized) + "\n")
    nodes = sorted({node for edge in normalized for node in edge}, key=lambda x: int(x[1:]))
    print(f"{path.name}: {len(nodes)} switches, {len(normalized)} links")


def fat_tree(k: int):
    """Switch-only k-ary fat-tree: core + aggregation + edge switches."""
    edges = []
    next_id = 1
    core_count = (k // 2) ** 2
    cores = [f"s{i}" for i in range(next_id, next_id + core_count)]
    next_id += core_count
    core_groups = [cores[i * (k // 2) : (i + 1) * (k // 2)] for i in range(k // 2)]
    for _pod in range(k):
        aggs = [f"s{i}" for i in range(next_id, next_id + k // 2)]
        next_id += k // 2
        edgesw = [f"s{i}" for i in range(next_id, next_id + k // 2)]
        next_id += k // 2
        for edge in edgesw:
            for agg in aggs:
                edges.append((edge, agg))
        for idx, agg in enumerate(aggs):
            for core in core_groups[idx]:
                edges.append((agg, core))
    return edges


def spine_leaf(spines: int = 8, leaves: int = 24):
    edges = []
    spine_nodes = [f"s{i}" for i in range(1, spines + 1)]
    leaf_nodes = [f"s{i}" for i in range(spines + 1, spines + leaves + 1)]
    for leaf in leaf_nodes:
        for spine in spine_nodes:
            edges.append((leaf, spine))
    return edges


def wan_mesh(n: int = 64):
    """Sparse WAN-like ring with long-haul chords."""
    nodes = [f"s{i}" for i in range(1, n + 1)]
    edges = []
    for idx, node in enumerate(nodes):
        edges.append((node, nodes[(idx + 1) % n]))
    for idx in range(0, n, 4):
        edges.append((nodes[idx], nodes[(idx + 11) % n]))
    for idx in range(2, n, 8):
        edges.append((nodes[idx], nodes[(idx + 23) % n]))
    return edges


def main():
    out = Path("topologies")
    write_edges(out / "fattree_k4.edges", fat_tree(4))
    write_edges(out / "fattree_k6.edges", fat_tree(6))
    write_edges(out / "spineleaf_8x24.edges", spine_leaf(8, 24))
    write_edges(out / "wanmesh_64.edges", wan_mesh(64))


if __name__ == "__main__":
    main()
