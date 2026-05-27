#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import html
import math
from pathlib import Path
from typing import Dict, List, Sequence, Tuple


Row = Dict[str, str]


COLORS = {
    "mars": "#2563eb",
    "themis": "#d97706",
    "themis_top1": "#0f766e",
    "raw": "#7c3aed",
    "grid": "#e5e7eb",
    "axis": "#334155",
    "text": "#111827",
    "muted": "#64748b",
}


def read_rows(path: Path) -> List[Row]:
    if not path.exists():
        return []
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def to_float(row: Row | None, key: str) -> float:
    if row is None:
        return 0.0
    value = row.get(key, "")
    return float(value) if value not in ("", None) else 0.0


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def nice_topology(name: str) -> str:
    labels = {
        "fattree_k4": "Fat-tree k=4",
        "fattree_k6": "Fat-tree k=6",
        "spineleaf_8x24": "Spine-leaf 8x24",
        "wanmesh_64": "WAN mesh 64",
        "sanren": "Sanren",
        "amres": "Amres",
        "carnet": "Carnet",
    }
    return labels.get(name, name.replace("_", " ").title())


def fmt(value: float) -> str:
    if abs(value) >= 100:
        return "%.0f" % value
    if abs(value) >= 10:
        return "%.1f" % value
    return "%.2f" % value


def y_pos(value: float, top: float, height: float, y_min: float, y_max: float, log_scale: bool = False) -> float:
    if log_scale:
        value = math.log10(max(value, y_min))
        y_min = math.log10(max(y_min, 0.0001))
        y_max = math.log10(max(y_max, y_min + 0.0001))
    if y_max == y_min:
        return top + height
    return top + height - max(0.0, min(1.0, (value - y_min) / (y_max - y_min))) * height


def grouped_bars(
    path: Path,
    title: str,
    subtitle: str,
    categories: Sequence[str],
    series: Sequence[Tuple[str, Sequence[float], str]],
    y_max: float,
    log_scale: bool = False,
    y_min: float = 0.0,
) -> None:
    width = 1120
    height = 600
    left = 86
    right = 42
    top = 104
    bottom = 126
    plot_w = width - left - right
    plot_h = height - top - bottom
    if log_scale:
        y_min = max(y_min, 0.01)
    y_max = max(y_max, max([max(values or [0.0]) for _label, values, _color in series] or [1.0]), 1.0)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="36" y="42" font-family="Arial, sans-serif" font-size="23" font-weight="700" fill="{COLORS["text"]}">{esc(title)}</text>',
        f'<text x="36" y="68" font-family="Arial, sans-serif" font-size="13" fill="{COLORS["muted"]}">{esc(subtitle)}</text>',
    ]
    cursor = left
    for label, _values, color in series:
        out.append(f'<rect x="{cursor}" y="84" width="13" height="13" rx="2" fill="{color}"/>')
        out.append(f'<text x="{cursor + 19}" y="95" font-family="Arial, sans-serif" font-size="12" fill="{COLORS["text"]}">{esc(label)}</text>')
        cursor += 19 + len(label) * 7.5 + 28
    ticks = [0.01, 0.1, 1, 10, 100, 1000, 10000] if log_scale else [y_max * idx / 4 for idx in range(5)]
    for tick in ticks:
        if tick < y_min or tick > y_max:
            continue
        y = y_pos(tick, top, plot_h, y_min, y_max, log_scale)
        out.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width-right}" y2="{y:.1f}" stroke="{COLORS["grid"]}"/>')
        out.append(f'<text x="{left-10}" y="{y+4:.1f}" text-anchor="end" font-family="Arial, sans-serif" font-size="11" fill="{COLORS["muted"]}">{fmt(tick)}</text>')
    baseline = y_pos(y_min, top, plot_h, y_min, y_max, log_scale)
    out.append(f'<line x1="{left}" y1="{baseline:.1f}" x2="{width-right}" y2="{baseline:.1f}" stroke="{COLORS["axis"]}"/>')
    out.append(f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top+plot_h}" stroke="{COLORS["axis"]}"/>')
    group_w = plot_w / max(1, len(categories))
    bar_w = min(34.0, group_w * 0.72 / max(1, len(series)))
    inner = bar_w * len(series)
    for idx, category in enumerate(categories):
        center = left + idx * group_w + group_w / 2
        for sidx, (_label, values, color) in enumerate(series):
            value = values[idx]
            x = center - inner / 2 + sidx * bar_w
            y = y_pos(value, top, plot_h, y_min, y_max, log_scale)
            h = max(0.0, baseline - y)
            out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(1.0, bar_w-3):.1f}" height="{h:.1f}" rx="3" fill="{color}"/>')
            out.append(f'<text x="{x + (bar_w-3)/2:.1f}" y="{max(top+13, y-7):.1f}" text-anchor="middle" font-family="Arial, sans-serif" font-size="10.5" fill="{COLORS["axis"]}">{fmt(value)}</text>')
        label_lines = nice_topology(category).split()
        for line_idx, line in enumerate(label_lines[:3]):
            out.append(f'<text x="{center:.1f}" y="{top + plot_h + 28 + line_idx * 15:.1f}" text-anchor="middle" font-family="Arial, sans-serif" font-size="11.5" fill="{COLORS["text"]}">{esc(line)}</text>')
    out.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out), encoding="utf-8")


def write_dashboard(path: Path, rows: Sequence[Row], figures: Sequence[str]) -> None:
    headers = [
        "topology",
        "system",
        "scenarios",
        "mars_top3",
        "mars_mean_rank",
        "mars_mean_reports",
        "mars_mean_raw_alerts",
        "mars_fault_type_accuracy",
        "themis_model",
        "themis_top1",
        "themis_top3",
        "themis_mean_rank",
        "themis_mean_probes",
        "mean_trial_runtime_s",
    ]
    table_rows = []
    for row in rows:
        table_rows.append("<tr>" + "".join(f"<td>{esc(row.get(key, ''))}</td>" for key in headers) + "</tr>")
    cards = "\n".join(f'<section><img src="{esc(name)}" alt="{esc(name)}"/></section>' for name in figures)
    text = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <title>Large Topology MARS/Themis Results</title>
  <style>
    body {{ margin: 0; font-family: Arial, sans-serif; color: #111827; background: #f8fafc; }}
    main {{ max-width: 1180px; margin: 0 auto; padding: 28px 24px 48px; }}
    h1 {{ margin: 0 0 18px; }}
    section {{ margin: 22px 0; }}
    img {{ width: 100%; background: #fff; border: 1px solid #d8dee9; }}
    table {{ border-collapse: collapse; width: 100%; background: #fff; border: 1px solid #d8dee9; }}
    th, td {{ padding: 8px 10px; border-bottom: 1px solid #e5e7eb; font-size: 12px; text-align: left; }}
    th {{ background: #f1f5f9; }}
  </style>
</head>
<body>
<main>
  <h1>Large Topology MARS/Themis Results</h1>
  {cards}
  <section>
    <table>
      <thead><tr>{''.join(f'<th>{esc(key)}</th>' for key in headers)}</tr></thead>
      <tbody>{''.join(table_rows)}</tbody>
    </table>
  </section>
</main>
</body>
</html>
"""
    path.write_text(text, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Plot large-topology MARS/Themis summary CSV.")
    parser.add_argument("--summary", type=Path, default=Path("results/large_topology_summary.csv"))
    parser.add_argument("--out-dir", type=Path, default=Path("results/figures"))
    args = parser.parse_args()

    rows = read_rows(args.summary)
    by_topology: Dict[str, Dict[str, Row]] = {}
    for row in rows:
        topology = row.get("topology", "")
        system = row.get("system", "")
        by_topology.setdefault(topology, {})[system] = row
    topologies = sorted(by_topology, key=lambda name: to_float((by_topology[name].get("mars") or by_topology[name].get("themis")), "links"))
    mars_rows = [by_topology[name].get("mars") for name in topologies]
    themis_rows = [by_topology[name].get("themis") for name in topologies]
    figures = []
    grouped_bars(
        args.out_dir / "large_topology_accuracy.svg",
        "Large Topologies: Localization Accuracy",
        "MARS and Themis are run as independent dataplanes/controllers; higher is better.",
        topologies,
        [
            ("MARS Top-3", [to_float(row, "mars_top3") for row in mars_rows], COLORS["mars"]),
            ("Themis Top-3", [to_float(row, "themis_top3") for row in themis_rows], COLORS["themis"]),
            ("Themis Top-1", [to_float(row, "themis_top1") for row in themis_rows], COLORS["themis_top1"]),
        ],
        1.0,
    )
    figures.append("large_topology_accuracy.svg")
    grouped_bars(
        args.out_dir / "large_topology_mean_rank.svg",
        "Large Topologies: Mean Rank",
        "Lower is better.",
        topologies,
        [
            ("MARS", [to_float(row, "mars_mean_rank") for row in mars_rows], COLORS["mars"]),
            ("Themis", [to_float(row, "themis_mean_rank") for row in themis_rows], COLORS["themis"]),
        ],
        max(5.0, max([to_float(row, "mars_mean_rank") for row in mars_rows] + [to_float(row, "themis_mean_rank") for row in themis_rows] + [0.0]) * 1.15),
    )
    figures.append("large_topology_mean_rank.svg")
    grouped_bars(
        args.out_dir / "large_topology_overhead.svg",
        "Large Topologies: Report / Probe Overhead",
        "Counts per scenario; lower is cheaper.",
        topologies,
        [
            ("MARS reports", [to_float(row, "mars_mean_reports") for row in mars_rows], COLORS["mars"]),
            ("Themis probes", [to_float(row, "themis_mean_probes") for row in themis_rows], COLORS["themis"]),
        ],
        max(5.0, max([to_float(row, "mars_mean_reports") for row in mars_rows] + [to_float(row, "themis_mean_probes") for row in themis_rows] + [0.0]) * 1.15),
    )
    figures.append("large_topology_overhead.svg")
    grouped_bars(
        args.out_dir / "large_topology_latency_log.svg",
        "Large Topologies: Localization Latency",
        "Log scale in milliseconds.",
        topologies,
        [
            ("MARS", [max(0.01, to_float(row, "mars_mean_latency_ms")) for row in mars_rows], COLORS["mars"]),
            ("Themis", [max(0.01, to_float(row, "themis_mean_latency_ms")) for row in themis_rows], COLORS["themis"]),
        ],
        10000.0,
        log_scale=True,
        y_min=0.01,
    )
    figures.append("large_topology_latency_log.svg")
    grouped_bars(
        args.out_dir / "large_topology_mars_fault_type.svg",
        "Large Topologies: MARS Fault-Type Accuracy",
        "Higher is better.",
        topologies,
        [("MARS fault type", [to_float(row, "mars_fault_type_accuracy") for row in mars_rows], COLORS["raw"])],
        1.0,
    )
    figures.append("large_topology_mars_fault_type.svg")
    write_dashboard(args.out_dir / "large_topology_dashboard.html", rows, figures)
    for figure in figures:
        print(args.out_dir / figure)
    print(args.out_dir / "large_topology_dashboard.html")


if __name__ == "__main__":
    main()
