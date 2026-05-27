#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List


def load_result(path: Path) -> Iterable[Dict[str, Any]]:
    payload = json.loads(path.read_text())
    for result in payload.get("results", []):
        result["_source_file"] = path.name
        yield result


def flatten_trials(results: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for result in results:
        for scenario in result.get("scenarios", []):
            latency = scenario.get("latency_loss_summary", {})
            mars = scenario.get("mars", {})
            themis = scenario.get("themis", {})
            mars_rank = mars.get("truth_rank", "")
            themis_rank = themis.get("truth_rank", "")
            rows.append(
                {
                    "source_file": result["_source_file"],
                    "system": result.get("system", "both"),
                    "topology": result["topology"],
                    "switches": result["switches"],
                    "links": result["links"],
                    "hosts": result.get("hosts", 4),
                    "themis_model": result.get("themis_model", scenario.get("themis", {}).get("model", "unknown")),
                    "detection_mode": result.get("detection_mode", scenario.get("themis", {}).get("event_source", "unknown")),
                    "active_probe_mode": result.get("active_probe_mode", "unknown"),
                    "themis_pfls_size": result.get("themis_pfls_size", themis.get("pfls_size", "")),
                    "traffic_pair_count": len(result.get("traffic_pairs", [])),
                    "trial": scenario.get("trial", ""),
                    "fault_kind": scenario.get("kind", ""),
                    "truth_link": "-".join(scenario.get("truth", [])),
                    "mars_rank": mars_rank,
                    "mars_top3": int(mars_rank <= 3) if isinstance(mars_rank, (int, float)) else "",
                    "mars_latency_ms": mars.get("localization_time_ms", ""),
                    "mars_report_count": mars.get("report_count", mars.get("abnormal_path_count", "")),
                    "mars_raw_alert_count": mars.get("raw_alert_count", ""),
                    "mars_ranked_links": ";".join("-".join(link) for link in mars.get("ranked_links", [])),
                    "mars_predicted_fault_type": mars.get("predicted_fault_type", top_cause(mars)),
                    "mars_expected_fault_type": mars.get("expected_fault_type", ""),
                    "mars_fault_type_match": mars.get("fault_type_match", ""),
                    "mars_fault_type_sample": int(mars.get("fault_type_match", "") not in ("", None)),
                    "themis_rank": themis_rank,
                    "themis_top1": int(themis_rank == 1) if isinstance(themis_rank, (int, float)) else "",
                    "themis_top3": int(themis_rank <= 3) if isinstance(themis_rank, (int, float)) else "",
                    "themis_probe_count": themis.get("probe_count", ""),
                    "themis_latency_ms": themis.get("localization_time_ms", ""),
                    "themis_pfls": ";".join("-".join(item["link"]) for item in themis.get("pfls", [])),
                    "impacted_rtt_delta_ms": latency.get("impacted_rtt_delta_ms", ""),
                    "unaffected_rtt_delta_ms": latency.get("unaffected_rtt_delta_ms", ""),
                    "impacted_loss_delta_pct": latency.get("impacted_loss_delta_pct", ""),
                    "unaffected_loss_delta_pct": latency.get("unaffected_loss_delta_pct", ""),
                    "trial_runtime_s": scenario.get("trial_runtime_s", ""),
                }
            )
    return rows


def top_cause(mars: Dict[str, Any]) -> str:
    causes = mars.get("causes", [])
    if not causes:
        return ""
    first = causes[0]
    if isinstance(first, (list, tuple)) and first:
        return str(first[0])
    return ""


def summarize_trials(trials: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for row in trials:
        key = row["source_file"] + "|" + row["topology"]
        groups.setdefault(key, []).append(row)

    summaries: List[Dict[str, Any]] = []
    for rows in groups.values():
        first = rows[0]
        total = len(rows) or 1
        summaries.append(
            {
                "source_file": first["source_file"],
                "system": first["system"],
                "topology": first["topology"],
                "switches": first["switches"],
                "links": first["links"],
                "hosts": first["hosts"],
                "themis_model": first["themis_model"],
                "detection_mode": first["detection_mode"],
                "active_probe_mode": first["active_probe_mode"],
                "themis_pfls_size": first["themis_pfls_size"],
                "traffic_pair_count": first["traffic_pair_count"],
                "scenarios": len(rows),
                "mars_top3": mean_numeric(rows, "mars_top3"),
                "mars_mean_rank": mean_numeric(rows, "mars_rank"),
                "mars_mean_latency_ms": mean_numeric(rows, "mars_latency_ms"),
                "mars_mean_reports": mean_numeric(rows, "mars_report_count"),
                "mars_mean_raw_alerts": mean_numeric(rows, "mars_raw_alert_count"),
                "mars_fault_type_accuracy": mean_numeric(rows, "mars_fault_type_match"),
                "mars_fault_type_samples": sum(int(row.get("mars_fault_type_sample", 0)) for row in rows),
                "themis_top1": mean_numeric(rows, "themis_top1"),
                "themis_top3": mean_numeric(rows, "themis_top3"),
                "themis_mean_rank": mean_numeric(rows, "themis_rank"),
                "themis_mean_probes": mean_numeric(rows, "themis_probe_count"),
                "themis_mean_latency_ms": mean_numeric(rows, "themis_latency_ms"),
                "mean_impacted_rtt_delta_ms": mean_numeric(rows, "impacted_rtt_delta_ms"),
                "mean_unaffected_rtt_delta_ms": mean_numeric(rows, "unaffected_rtt_delta_ms"),
                "mean_impacted_loss_delta_pct": mean_numeric(rows, "impacted_loss_delta_pct"),
                "mean_unaffected_loss_delta_pct": mean_numeric(rows, "unaffected_loss_delta_pct"),
                "mean_trial_runtime_s": mean_numeric(rows, "trial_runtime_s"),
            }
        )
    return summaries


def mean_numeric(rows: Iterable[Dict[str, Any]], key: str) -> float:
    values = []
    for row in rows:
        value = row.get(key)
        if value in ("", None):
            continue
        values.append(float(value))
    return mean(values)


def mean(values: Iterable[float]) -> float:
    items = list(values)
    return sum(items) / len(items) if items else 0.0


def write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("")
        return
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Flatten and summarize real BMv2/Mininet experiment JSON files.")
    parser.add_argument("json_files", nargs="+", type=Path)
    parser.add_argument("--trials-out", type=Path, default=Path("results/real_trials.csv"))
    parser.add_argument("--summary-out", type=Path, default=Path("results/real_summary.csv"))
    args = parser.parse_args()

    results = []
    for path in args.json_files:
        results.extend(load_result(path))
    trials = flatten_trials(results)
    summaries = summarize_trials(trials)
    write_csv(args.trials_out, trials)
    write_csv(args.summary_out, summaries)
    print("wrote %d trial rows to %s" % (len(trials), args.trials_out))
    print("wrote %d summary rows to %s" % (len(summaries), args.summary_out))


if __name__ == "__main__":
    main()
