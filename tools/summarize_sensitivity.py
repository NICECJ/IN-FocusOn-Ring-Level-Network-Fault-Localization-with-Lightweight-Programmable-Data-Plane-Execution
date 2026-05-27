#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List


def to_float(value: str, default: float = 0.0) -> float:
    if value in ("", None):
        return default
    return float(value)


def mean(values: Iterable[float]) -> float:
    items = list(values)
    return sum(items) / len(items) if items else 0.0


def read_rows(path: Path) -> List[Dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def aggregate(rows: List[Dict[str, str]], group_by: str) -> List[Dict[str, object]]:
    groups: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    for row in rows:
        key = row.get(group_by, "") or "unknown"
        groups[key].append(row)

    output: List[Dict[str, object]] = []
    for value, items in sorted(groups.items(), key=lambda item: sort_key(item[0])):
        output.append(
            {
                "group_by": group_by,
                "group_value": value,
                "runs": len(items),
                "scenarios": sum(int(to_float(row.get("scenarios", "0"))) for row in items),
                "mars_top3": mean(to_float(row["mars_top3"]) for row in items),
                "mars_mean_rank": mean(to_float(row["mars_mean_rank"]) for row in items),
                "mars_mean_reports": mean(to_float(row.get("mars_mean_reports", "")) for row in items),
                "themis_top1": mean(to_float(row["themis_top1"]) for row in items),
                "themis_top3": mean(to_float(row["themis_top3"]) for row in items),
                "themis_mean_rank": mean(to_float(row.get("themis_mean_rank", "")) for row in items),
                "themis_mean_probes": mean(to_float(row["themis_mean_probes"]) for row in items),
                "themis_mean_latency_ms": mean(to_float(row["themis_mean_latency_ms"]) for row in items),
            }
        )
    return output


def sort_key(value: str):
    try:
        return (0, float(value))
    except ValueError:
        return (1, value)


def write_csv(path: Path, rows: List[Dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0].keys()) if rows else []
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Aggregate real summary rows for PFLS, traffic, host-count, and other sensitivity plots.")
    parser.add_argument("summary_csv", type=Path)
    parser.add_argument("--group-by", required=True, choices=("traffic_pair_count", "themis_pfls_size", "hosts", "topology", "detection_mode", "themis_model"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    rows = aggregate(read_rows(args.summary_csv), args.group_by)
    write_csv(args.out, rows)
    print("wrote %d rows to %s" % (len(rows), args.out))


if __name__ == "__main__":
    main()
