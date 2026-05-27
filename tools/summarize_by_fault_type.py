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


def aggregate(rows: List[Dict[str, str]]) -> List[Dict[str, object]]:
    groups: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    for row in rows:
        groups[row.get("fault_kind", "unknown") or "unknown"].append(row)

    output: List[Dict[str, object]] = []
    for fault_kind, items in sorted(groups.items()):
        fault_type_items = [row for row in items if row.get("mars_fault_type_match") not in ("", None)]
        output.append(
            {
                "fault_kind": fault_kind,
                "trials": len(items),
                "mars_top3": mean(to_float(row["mars_top3"]) for row in items),
                "mars_mean_rank": mean(to_float(row["mars_rank"]) for row in items),
                "mars_fault_type_accuracy": mean(to_float(row["mars_fault_type_match"]) for row in fault_type_items),
                "mars_fault_type_samples": len(fault_type_items),
                "themis_top1": mean(to_float(row["themis_top1"]) for row in items),
                "themis_top3": mean(to_float(row["themis_top3"]) for row in items),
                "themis_mean_rank": mean(to_float(row["themis_rank"]) for row in items),
                "impacted_rtt_delta_ms": mean(to_float(row["impacted_rtt_delta_ms"]) for row in items),
                "impacted_loss_delta_pct": mean(to_float(row["impacted_loss_delta_pct"]) for row in items),
            }
        )
    return output


def write_csv(path: Path, rows: List[Dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0].keys()) if rows else []
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Aggregate real experiment trials by injected fault kind.")
    parser.add_argument("trials_csv", type=Path, nargs="?", default=Path("results/real_trials_h8_observed.csv"))
    parser.add_argument("--out", type=Path, default=Path("results/fault_type_breakdown.csv"))
    args = parser.parse_args()

    rows = aggregate(read_rows(args.trials_csv))
    write_csv(args.out, rows)
    print("wrote %d rows to %s" % (len(rows), args.out))


if __name__ == "__main__":
    main()
