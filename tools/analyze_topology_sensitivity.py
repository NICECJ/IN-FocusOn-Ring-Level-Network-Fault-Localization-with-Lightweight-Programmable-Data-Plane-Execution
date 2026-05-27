#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List


def to_float(value: str) -> float:
    return float(value) if value not in ("", None) else 0.0


def mean(values: Iterable[float]) -> float:
    items = list(values)
    return sum(items) / len(items) if items else 0.0


def classify_topology(row: Dict[str, str]) -> str:
    name = row["topology"]
    if name.startswith("fattree"):
        return "data-center/fat-tree"
    if name.startswith("spineleaf"):
        return "data-center/spine-leaf"
    if name.startswith("wanmesh"):
        return "wide-area/mesh"
    return "topology-zoo/wan"


def read_rows(path: Path) -> List[Dict[str, str]]:
    with path.open() as handle:
        return list(csv.DictReader(handle))


def aggregate(rows: List[Dict[str, str]]) -> List[Dict[str, object]]:
    by_family: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    for row in rows:
        by_family[classify_topology(row)].append(row)

    output = []
    for family, items in sorted(by_family.items()):
        output.append(
            {
                "family": family,
                "topologies": ",".join(sorted(row["topology"] for row in items)),
                "count": len(items),
                "mars_top3": mean(to_float(row["mars_top3"]) for row in items),
                "mars_mean_rank": mean(to_float(row["mars_mean_rank"]) for row in items),
                "mars_mean_latency_ms": mean(to_float(row["mars_mean_latency_ms"]) for row in items),
                "mars_fault_type_accuracy": mean(to_float(row.get("mars_fault_type_accuracy", "")) for row in items),
                "themis_top1": mean(to_float(row["themis_top1"]) for row in items),
                "themis_top3": mean(to_float(row["themis_top3"]) for row in items),
                "themis_mean_probes": mean(to_float(row["themis_mean_probes"]) for row in items),
                "themis_mean_latency_ms": mean(to_float(row["themis_mean_latency_ms"]) for row in items),
                "mean_impacted_rtt_delta_ms": mean(to_float(row["mean_impacted_rtt_delta_ms"]) for row in items),
                "mean_trial_runtime_s": mean(to_float(row["mean_trial_runtime_s"]) for row in items),
                "dominant_risk": risk_label(items),
            }
        )
    return output


def risk_label(items: List[Dict[str, str]]) -> str:
    mars_top3 = mean(to_float(row["mars_top3"]) for row in items)
    themis_top3 = mean(to_float(row["themis_top3"]) for row in items)
    themis_latency = mean(to_float(row["themis_mean_latency_ms"]) for row in items)
    if themis_top3 < 0.34:
        return "Themis PFLS misses faults under sparse observed traffic/model mismatch"
    if themis_latency > 1000.0:
        return "Themis passive inference latency grows with candidate-link count"
    if mars_top3 < 0.75:
        return "MARS SBFL ranking is weak when abnormal/normal path contrast is limited"
    return "no dominant weakness in current small-sample run"


def write_csv(path: Path, rows: List[Dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()) if rows else [])
        if rows:
            writer.writeheader()
            writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze which topology families expose MARS/Themis weaknesses.")
    parser.add_argument("summary_csv", type=Path)
    parser.add_argument("--out", type=Path, default=Path("results/topology_sensitivity.csv"))
    args = parser.parse_args()
    rows = aggregate(read_rows(args.summary_csv))
    write_csv(args.out, rows)
    for row in rows:
        print(
            "{family}: MARS Top-3={mars_top3:.2f}, Themis Top-3={themis_top3:.2f}, "
            "Themis latency={themis_mean_latency_ms:.2f} ms, risk={dominant_risk}".format(**row)
        )


if __name__ == "__main__":
    main()
