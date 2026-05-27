#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def parse_gml(path: Path):
    lines = path.read_text(errors="ignore").splitlines()
    nodes = {}
    edges = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line == "node [":
            block = []
            i += 1
            while i < len(lines) and lines[i].strip() != "]":
                block.append(lines[i].strip())
                i += 1
            data = _parse_block(block)
            nodes[int(data["id"])] = data
        elif line == "edge [":
            block = []
            i += 1
            while i < len(lines) and lines[i].strip() != "]":
                block.append(lines[i].strip())
                i += 1
            data = _parse_block(block)
            edges.append((int(data["source"]), int(data["target"])))
        i += 1
    return nodes, edges


def _parse_block(lines):
    data = {}
    for line in lines:
        match = re.match(r"(\w+)\s+(.+)", line)
        if match:
            data[match.group(1)] = match.group(2).strip().strip('"')
    return data


def convert(name: str, raw_dir: Path, out_dir: Path) -> tuple[int, int]:
    nodes, edges = parse_gml(raw_dir / f"{name}.gml")
    keep = set(nodes)
    # Themis reports AMRES as 24 nodes / 23 links. The raw Topology Zoo file
    # includes an extra external leaf named "Telekom Serbia"; remove it to
    # match the paper's experimental topology size.
    if name.lower() == "amres":
        keep = {node_id for node_id, data in nodes.items() if data.get("label") != "Telekom Serbia"}

    ordered = sorted(keep)
    remap = {old: f"s{idx + 1}" for idx, old in enumerate(ordered)}
    out_edges = [(remap[a], remap[b]) for a, b in edges if a in keep and b in keep]

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{name.lower()}.edges").write_text(
        "\n".join(f"{a} {b}" for a, b in out_edges) + "\n"
    )
    mapping = {
        remap[old]: {
            "topology_zoo_id": old,
            "label": nodes[old].get("label"),
            "internal": nodes[old].get("Internal") == "1",
            "type": nodes[old].get("type"),
        }
        for old in ordered
    }
    (out_dir / f"{name.lower()}_mapping.json").write_text(json.dumps(mapping, indent=2, sort_keys=True))
    return len(ordered), len(out_edges)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-dir", type=Path, default=Path("topologies/raw"))
    parser.add_argument("--out-dir", type=Path, default=Path("topologies"))
    parser.add_argument("names", nargs="*", default=["Sanren", "Amres", "Carnet"])
    args = parser.parse_args()
    for name in args.names:
        nodes, links = convert(name, args.raw_dir, args.out_dir)
        print(f"{name}: {nodes} nodes, {links} links")


if __name__ == "__main__":
    main()
