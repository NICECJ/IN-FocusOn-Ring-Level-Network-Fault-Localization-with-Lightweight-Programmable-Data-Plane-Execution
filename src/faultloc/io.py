from __future__ import annotations

import csv
from pathlib import Path
from typing import List

from .graph import Graph
from .simulation import Flow


def load_edge_list(path: Path) -> Graph:
    """Load a whitespace or comma separated undirected edge list."""

    edges = []
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = [item for item in stripped.replace(",", " ").split() if item]
        if len(parts) < 2:
            raise ValueError(f"invalid edge line: {line!r}")
        edges.append((parts[0], parts[1]))
    return Graph.from_edges(edges)


def load_flows_csv(path: Path) -> List[Flow]:
    """Load flows from CSV columns used by the simulator."""

    flows: List[Flow] = []
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"flow_id", "src", "dst", "packets", "bytes_per_packet", "start_epoch", "duration"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"missing flow CSV columns: {sorted(missing)}")
        for row in reader:
            flows.append(
                Flow(
                    flow_id=row["flow_id"],
                    src=row["src"],
                    dst=row["dst"],
                    packets=int(row["packets"]),
                    bytes_per_packet=int(row["bytes_per_packet"]),
                    start_epoch=int(row["start_epoch"]),
                    duration=int(row["duration"]),
                )
            )
    return flows
