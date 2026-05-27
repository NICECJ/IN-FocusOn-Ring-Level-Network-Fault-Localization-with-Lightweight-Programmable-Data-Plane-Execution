#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import html
import math
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple


Color = str
Row = Dict[str, str]


PALETTE: Dict[str, Color] = {
    "mars": "#2563eb",
    "themis": "#d97706",
    "themis_alt": "#0f766e",
    "signal": "#7c3aed",
    "baseline": "#64748b",
    "grid": "#d8dee9",
    "axis": "#334155",
    "text": "#111827",
    "muted": "#64748b",
    "background": "#ffffff",
}


def read_rows(path: Path) -> List[Row]:
    if not path.exists():
        return []
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def to_float(row: Row, key: str, default: float = 0.0) -> float:
    value = row.get(key, "")
    if value in ("", None):
        return default
    return float(value)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def fmt_ratio(value: float) -> str:
    return "%.2f" % value


def fmt_ms(value: float) -> str:
    if value >= 1000:
        return "%.1fs" % (value / 1000.0)
    if value >= 10:
        return "%.0fms" % value
    if value >= 1:
        return "%.1fms" % value
    return "%.2fms" % value


def fmt_plain(value: float) -> str:
    if abs(value) >= 100:
        return "%.0f" % value
    if abs(value) >= 10:
        return "%.1f" % value
    return "%.2f" % value


def nice_topology(name: str) -> str:
    replacements = {
        "fattree_k4": "Fat-tree k=4",
        "fattree_k6": "Fat-tree k=6",
        "spineleaf_8x24": "Spine-leaf 8x24",
        "wanmesh_64": "WAN mesh 64",
        "sanren": "Sanren",
        "amres": "Amres",
        "carnet": "Carnet",
    }
    return replacements.get(name, name.replace("_", " ").title())


def nice_family(name: str) -> str:
    replacements = {
        "data-center/fat-tree": "Fat-tree",
        "data-center/spine-leaf": "Spine-leaf",
        "topology-zoo/wan": "Topology Zoo WAN",
        "wide-area/mesh": "WAN mesh",
    }
    return replacements.get(name, name)


def split_label(label: str, max_len: int = 14) -> List[str]:
    words = label.replace("/", " / ").split()
    lines: List[str] = []
    current = ""
    for word in words:
        candidate = word if not current else current + " " + word
        if len(candidate) <= max_len:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines[:3]


def y_pos(
    value: float,
    plot_top: float,
    plot_height: float,
    y_min: float,
    y_max: float,
    transform: Optional[Callable[[float], float]] = None,
) -> float:
    if transform:
        low = transform(y_min)
        high = transform(y_max)
        point = transform(value)
    else:
        low = y_min
        high = y_max
        point = value
    if high == low:
        return plot_top + plot_height
    ratio = (point - low) / (high - low)
    ratio = min(1.0, max(0.0, ratio))
    return plot_top + plot_height - ratio * plot_height


def svg_header(width: int, height: int, title: str, subtitle: str) -> List[str]:
    return [
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" role="img" aria-label="%s">'
        % (width, height, width, height, esc(title)),
        '<rect width="100%%" height="100%%" fill="%s"/>' % PALETTE["background"],
        '<text x="36" y="42" font-family="Arial, sans-serif" font-size="24" font-weight="700" fill="%s">%s</text>'
        % (PALETTE["text"], esc(title)),
        '<text x="36" y="68" font-family="Arial, sans-serif" font-size="13" fill="%s">%s</text>'
        % (PALETTE["muted"], esc(subtitle)),
    ]


def legend(items: Sequence[Tuple[str, Color]], x: float, y: float) -> List[str]:
    output: List[str] = []
    cursor = x
    for label, color in items:
        output.append('<rect x="%.1f" y="%.1f" width="13" height="13" rx="2" fill="%s"/>' % (cursor, y - 10, color))
        output.append(
            '<text x="%.1f" y="%.1f" font-family="Arial, sans-serif" font-size="12" fill="%s">%s</text>'
            % (cursor + 19, y, PALETTE["text"], esc(label))
        )
        cursor += 19 + len(label) * 7.2 + 20
    return output


def grouped_bar_chart(
    path: Path,
    title: str,
    subtitle: str,
    categories: Sequence[str],
    series: Sequence[Tuple[str, Sequence[float], Color]],
    y_min: float,
    y_max: float,
    y_ticks: Sequence[float],
    y_format: Callable[[float], str],
    label_format: Callable[[float], str],
    transform: Optional[Callable[[float], float]] = None,
    height: int = 620,
) -> None:
    width = 1120
    left = 82
    right = 36
    top = 102
    bottom = 118
    plot_width = width - left - right
    plot_height = height - top - bottom
    baseline = y_pos(y_min, top, plot_height, y_min, y_max, transform)
    output = svg_header(width, height, title, subtitle)
    output += legend([(name, color) for name, _, color in series], left, 90)

    for tick in y_ticks:
        y = y_pos(tick, top, plot_height, y_min, y_max, transform)
        output.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="%s" stroke-width="1"/>' % (left, y, width - right, y, PALETTE["grid"]))
        output.append(
            '<text x="%d" y="%.1f" text-anchor="end" font-family="Arial, sans-serif" font-size="11" fill="%s">%s</text>'
            % (left - 10, y + 4, PALETTE["muted"], esc(y_format(tick)))
        )

    output.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="%s" stroke-width="1.4"/>' % (left, baseline, width - right, baseline, PALETTE["axis"]))
    output.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="1.4"/>' % (left, top, left, top + plot_height, PALETTE["axis"]))

    count = len(categories)
    group_width = plot_width / max(1, count)
    series_count = len(series)
    bar_width = min(34.0, group_width * 0.72 / max(1, series_count))
    group_inner = bar_width * series_count

    for index, category in enumerate(categories):
        center = left + group_width * index + group_width / 2.0
        output.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#eef2f7" stroke-width="1"/>' % (center, top, center, top + plot_height))
        for item_index, (_, values, color) in enumerate(series):
            value = values[index]
            x = center - group_inner / 2.0 + item_index * bar_width
            y = y_pos(value, top, plot_height, y_min, y_max, transform)
            bar_height = max(0.0, baseline - y)
            output.append(
                '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="3" fill="%s"/>'
                % (x, y, max(1.0, bar_width - 3), bar_height, color)
            )
            label_y = max(top + 12, y - 7)
            output.append(
                '<text x="%.1f" y="%.1f" text-anchor="middle" font-family="Arial, sans-serif" font-size="10.5" fill="%s">%s</text>'
                % (x + (bar_width - 3) / 2.0, label_y, PALETTE["axis"], esc(label_format(value)))
            )

        lines = split_label(category)
        label_y = top + plot_height + 25
        for line_index, line in enumerate(lines):
            output.append(
                '<text x="%.1f" y="%.1f" text-anchor="middle" font-family="Arial, sans-serif" font-size="11.5" fill="%s">%s</text>'
                % (center, label_y + line_index * 15, PALETTE["text"], esc(line))
            )

    output.append("</svg>")
    write_text(path, "\n".join(output))


def horizontal_bar_chart(
    path: Path,
    title: str,
    subtitle: str,
    labels: Sequence[str],
    values: Sequence[float],
    color: Color,
    value_format: Callable[[float], str],
) -> None:
    width = 1120
    row_height = 54
    height = 150 + row_height * len(labels)
    left = 230
    right = 66
    top = 112
    plot_width = width - left - right
    max_value = max(values) if values else 1.0
    output = svg_header(width, height, title, subtitle)
    output.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s"/>' % (left, top - 18, left, height - 50, PALETTE["axis"]))

    for index, (label, value) in enumerate(zip(labels, values)):
        y = top + index * row_height
        width_value = 0.0 if max_value == 0 else plot_width * value / max_value
        output.append(
            '<text x="%d" y="%.1f" text-anchor="end" font-family="Arial, sans-serif" font-size="13" fill="%s">%s</text>'
            % (left - 14, y + 18, PALETTE["text"], esc(label))
        )
        output.append('<rect x="%d" y="%.1f" width="%.1f" height="24" rx="4" fill="%s"/>' % (left, y, width_value, color))
        output.append(
            '<text x="%.1f" y="%.1f" font-family="Arial, sans-serif" font-size="12" fill="%s">%s</text>'
            % (left + width_value + 8, y + 17, PALETTE["axis"], esc(value_format(value)))
        )

    output.append("</svg>")
    write_text(path, "\n".join(output))


def scatter_chart(
    path: Path,
    title: str,
    subtitle: str,
    points: Sequence[Tuple[str, float, float, Color]],
    x_label: str,
    y_label: str,
    x_format: Callable[[float], str],
    y_format: Callable[[float], str],
) -> None:
    width = 1120
    height = 620
    left = 86
    right = 46
    top = 104
    bottom = 84
    plot_width = width - left - right
    plot_height = height - top - bottom
    xs = [point[1] for point in points] or [0.0]
    ys = [point[2] for point in points] or [0.0]
    x_min = min(0.0, min(xs))
    x_max = max(xs) * 1.12 if max(xs) > 0 else 1.0
    y_min = min(0.0, min(ys))
    y_max = max(1.0, max(ys) * 1.12)
    output = svg_header(width, height, title, subtitle)

    for idx in range(6):
        x_tick = x_min + (x_max - x_min) * idx / 5.0
        x = left + (x_tick - x_min) / (x_max - x_min) * plot_width
        output.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="%s"/>' % (x, top, x, top + plot_height, PALETTE["grid"]))
        output.append(
            '<text x="%.1f" y="%d" text-anchor="middle" font-family="Arial, sans-serif" font-size="11" fill="%s">%s</text>'
            % (x, top + plot_height + 22, PALETTE["muted"], esc(x_format(x_tick)))
        )
    for idx in range(6):
        y_tick = y_min + (y_max - y_min) * idx / 5.0
        y = top + plot_height - (y_tick - y_min) / (y_max - y_min) * plot_height
        output.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="%s"/>' % (left, y, width - right, y, PALETTE["grid"]))
        output.append(
            '<text x="%d" y="%.1f" text-anchor="end" font-family="Arial, sans-serif" font-size="11" fill="%s">%s</text>'
            % (left - 10, y + 4, PALETTE["muted"], esc(y_format(y_tick)))
        )

    output.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="1.4"/>' % (left, top + plot_height, width - right, top + plot_height, PALETTE["axis"]))
    output.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="1.4"/>' % (left, top, left, top + plot_height, PALETTE["axis"]))
    output.append(
        '<text x="%.1f" y="%d" text-anchor="middle" font-family="Arial, sans-serif" font-size="13" fill="%s">%s</text>'
        % (left + plot_width / 2.0, height - 24, PALETTE["axis"], esc(x_label))
    )
    output.append(
        '<text x="18" y="%.1f" transform="rotate(-90 18 %.1f)" text-anchor="middle" font-family="Arial, sans-serif" font-size="13" fill="%s">%s</text>'
        % (top + plot_height / 2.0, top + plot_height / 2.0, PALETTE["axis"], esc(y_label))
    )

    for label, x_value, y_value, color in points:
        x = left + (x_value - x_min) / (x_max - x_min) * plot_width
        y = top + plot_height - (y_value - y_min) / (y_max - y_min) * plot_height
        output.append('<circle cx="%.1f" cy="%.1f" r="6" fill="%s"/>' % (x, y, color))
        output.append(
            '<text x="%.1f" y="%.1f" font-family="Arial, sans-serif" font-size="11" fill="%s">%s</text>'
            % (x + 9, y - 8, PALETTE["text"], esc(label))
        )

    output.append("</svg>")
    write_text(path, "\n".join(output))


def make_dashboard(path: Path, figures: Sequence[Tuple[str, str]], source_notes: Sequence[Tuple[str, int]]) -> None:
    cards = "\n".join(
        '<section><h2>%s</h2><img src="%s" alt="%s"/></section>' % (esc(title), esc(filename), esc(title))
        for title, filename in figures
    )
    rows = "\n".join("<tr><td>%s</td><td>%d rows</td></tr>" % (esc(name), count) for name, count in source_notes)
    text = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>MARS/Themis Current Results</title>
  <style>
    body {
      margin: 0;
      font-family: Arial, sans-serif;
      color: #111827;
      background: #f8fafc;
    }
    main {
      max-width: 1180px;
      margin: 0 auto;
      padding: 28px 24px 48px;
    }
    h1 {
      font-size: 28px;
      margin: 0 0 6px;
    }
    p {
      color: #475569;
      margin: 0 0 22px;
      line-height: 1.45;
    }
    section {
      margin: 22px 0;
      padding: 0;
      background: transparent;
    }
    h2 {
      font-size: 17px;
      margin: 0 0 8px;
    }
    img {
      width: 100%%;
      height: auto;
      display: block;
      border: 1px solid #d8dee9;
      background: #fff;
    }
    table {
      border-collapse: collapse;
      width: 100%%;
      background: #fff;
      border: 1px solid #d8dee9;
    }
    td, th {
      padding: 10px 12px;
      border-bottom: 1px solid #e5e7eb;
      text-align: left;
      font-size: 14px;
    }
    th {
      background: #f1f5f9;
    }
  </style>
</head>
<body>
  <main>
    <h1>MARS/Themis Current Experiment Results</h1>
    <p>Generated from the CSV summaries currently present under <code>results/</code>. Latency chart uses a log scale because MARS control-plane ranking and Themis active probing differ by several orders of magnitude in these runs.</p>
    %s
    <section>
      <h2>Data sources</h2>
      <table>
        <thead><tr><th>CSV</th><th>Rows used</th></tr></thead>
        <tbody>%s</tbody>
      </table>
    </section>
  </main>
</body>
</html>
""" % (cards, rows)
    write_text(path, text)


def build_figures(results_dir: Path, out_dir: Path) -> List[Tuple[str, str]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    figures: List[Tuple[str, str]] = []

    current_rows = read_rows(results_dir / "real_summary_h8_observed.csv")
    current_rows.sort(key=lambda row: to_float(row, "links"))
    if current_rows:
        categories = [nice_topology(row["topology"]) for row in current_rows]
        grouped_bar_chart(
            out_dir / "current_accuracy.svg",
            "Current Observed Runs: Localization Accuracy",
            "Source: results/real_summary_h8_observed.csv; higher is better.",
            categories,
            [
                ("MARS Top-3", [to_float(row, "mars_top3") for row in current_rows], PALETTE["mars"]),
                ("Themis Top-3", [to_float(row, "themis_top3") for row in current_rows], PALETTE["themis"]),
                ("Themis Top-1", [to_float(row, "themis_top1") for row in current_rows], PALETTE["themis_alt"]),
            ],
            0.0,
            1.0,
            [0.0, 0.25, 0.5, 0.75, 1.0],
            fmt_ratio,
            fmt_ratio,
        )
        figures.append(("Current observed accuracy", "current_accuracy.svg"))

        grouped_bar_chart(
            out_dir / "current_latency_log.svg",
            "Current Observed Runs: Localization Latency",
            "Source: results/real_summary_h8_observed.csv; log10 scale in milliseconds.",
            categories,
            [
                ("MARS", [max(0.01, to_float(row, "mars_mean_latency_ms")) for row in current_rows], PALETTE["mars"]),
                ("Themis", [max(0.01, to_float(row, "themis_mean_latency_ms")) for row in current_rows], PALETTE["themis"]),
            ],
            0.01,
            20000.0,
            [0.01, 0.1, 1, 10, 100, 1000, 10000],
            fmt_ms,
            fmt_ms,
            transform=lambda value: math.log10(max(0.01, value)),
        )
        figures.append(("Current observed latency", "current_latency_log.svg"))

        if any(row.get("themis_mean_rank") for row in current_rows):
            grouped_bar_chart(
                out_dir / "current_mean_rank.svg",
                "Current Observed Runs: Mean Rank",
                "Source: results/real_summary_h8_observed.csv; lower is better.",
                categories,
                [
                    ("MARS", [to_float(row, "mars_mean_rank") for row in current_rows], PALETTE["mars"]),
                    ("Themis", [to_float(row, "themis_mean_rank") for row in current_rows], PALETTE["themis"]),
                ],
                0.0,
                max(
                    5.0,
                    max(max(to_float(row, "mars_mean_rank"), to_float(row, "themis_mean_rank")) for row in current_rows) * 1.15,
                ),
                [0, 1, 2, 3, 4, 5],
                fmt_plain,
                fmt_plain,
            )
            figures.append(("Current observed mean rank", "current_mean_rank.svg"))

        if any(row.get("mars_mean_reports") for row in current_rows):
            grouped_bar_chart(
                out_dir / "current_overhead.svg",
                "Current Observed Runs: Report and Probe Overhead",
                "Source: results/real_summary_h8_observed.csv; counts per scenario.",
                categories,
                [
                    ("MARS reports", [to_float(row, "mars_mean_reports") for row in current_rows], PALETTE["mars"]),
                    ("Themis probes", [to_float(row, "themis_mean_probes") for row in current_rows], PALETTE["themis"]),
                ],
                0.0,
                max(
                    5.0,
                    max(max(to_float(row, "mars_mean_reports"), to_float(row, "themis_mean_probes")) for row in current_rows) * 1.15,
                ),
                [0, 1, 2, 3, 4, 5],
                fmt_plain,
                fmt_plain,
            )
            figures.append(("Current observed overhead", "current_overhead.svg"))

        if any(to_float(row, "mars_fault_type_samples") > 0 for row in current_rows):
            grouped_bar_chart(
                out_dir / "current_fault_type.svg",
                "Current Observed Runs: MARS Fault-Type Accuracy",
                "Source: results/real_summary_h8_observed.csv; higher is better.",
                categories,
                [("MARS cause", [to_float(row, "mars_fault_type_accuracy") for row in current_rows], PALETTE["signal"])],
                0.0,
                1.0,
                [0.0, 0.25, 0.5, 0.75, 1.0],
                fmt_ratio,
                fmt_ratio,
            )
            figures.append(("Current observed fault type", "current_fault_type.svg"))

        grouped_bar_chart(
            out_dir / "current_rtt_signal.svg",
            "Current Observed Runs: RTT Signal",
            "Source: results/real_summary_h8_observed.csv; larger impacted delta indicates clearer fault signal.",
            categories,
            [
                ("Impacted RTT delta", [to_float(row, "mean_impacted_rtt_delta_ms") for row in current_rows], PALETTE["signal"]),
                ("Unaffected RTT delta", [to_float(row, "mean_unaffected_rtt_delta_ms") for row in current_rows], PALETTE["baseline"]),
            ],
            0.0,
            max(320.0, max(to_float(row, "mean_impacted_rtt_delta_ms") for row in current_rows) * 1.12),
            [0, 50, 100, 150, 200, 250, 300],
            lambda value: "%.0f" % value,
            lambda value: "%.0f" % value,
        )
        figures.append(("Current observed RTT signal", "current_rtt_signal.svg"))

        horizontal_bar_chart(
            out_dir / "current_runtime.svg",
            "Current Observed Runs: Mean Trial Runtime",
            "Source: results/real_summary_h8_observed.csv; seconds per scenario.",
            categories,
            [to_float(row, "mean_trial_runtime_s") for row in current_rows],
            "#475569",
            lambda value: "%.1fs" % value,
        )
        figures.append(("Current observed runtime", "current_runtime.svg"))

    family_rows = read_rows(results_dir / "topology_sensitivity_h8_observed.csv")
    family_rows.sort(key=lambda row: row["family"])
    if family_rows:
        categories = [nice_family(row["family"]) for row in family_rows]
        grouped_bar_chart(
            out_dir / "family_sensitivity.svg",
            "Topology Family Sensitivity",
            "Source: results/topology_sensitivity_h8_observed.csv; higher is better.",
            categories,
            [
                ("MARS Top-3", [to_float(row, "mars_top3") for row in family_rows], PALETTE["mars"]),
                ("Themis Top-3", [to_float(row, "themis_top3") for row in family_rows], PALETTE["themis"]),
            ],
            0.0,
            1.0,
            [0.0, 0.25, 0.5, 0.75, 1.0],
            fmt_ratio,
            fmt_ratio,
            height=560,
        )
        figures.append(("Topology family sensitivity", "family_sensitivity.svg"))

    xgb_rows = read_rows(results_dir / "themis_xgboost_paper_subset_summary.csv")
    xgb_rows.sort(key=lambda row: to_float(row, "links"))
    if xgb_rows:
        categories = [nice_topology(row["topology"]) for row in xgb_rows]
        grouped_bar_chart(
            out_dir / "xgboost_subset_accuracy.svg",
            "XGBoost Subset Runs: Localization Accuracy",
            "Source: results/themis_xgboost_paper_subset_summary.csv; higher is better.",
            categories,
            [
                ("MARS Top-3", [to_float(row, "mars_top3") for row in xgb_rows], PALETTE["mars"]),
                ("Themis Top-3", [to_float(row, "themis_top3") for row in xgb_rows], PALETTE["themis"]),
                ("Themis Top-1", [to_float(row, "themis_top1") for row in xgb_rows], PALETTE["themis_alt"]),
            ],
            0.0,
            1.0,
            [0.0, 0.25, 0.5, 0.75, 1.0],
            fmt_ratio,
            fmt_ratio,
            height=560,
        )
        figures.append(("XGBoost subset accuracy", "xgboost_subset_accuracy.svg"))

    fault_rows = read_rows(results_dir / "fault_type_breakdown.csv")
    if fault_rows:
        categories = [row["fault_kind"].replace("_", " ").title() for row in fault_rows]
        grouped_bar_chart(
            out_dir / "fault_type_breakdown.svg",
            "Fault-Type Breakdown: Localization Accuracy",
            "Source: results/fault_type_breakdown.csv; grouped by injected fault kind.",
            categories,
            [
                ("MARS Top-3", [to_float(row, "mars_top3") for row in fault_rows], PALETTE["mars"]),
                ("Themis Top-3", [to_float(row, "themis_top3") for row in fault_rows], PALETTE["themis"]),
            ],
            0.0,
            1.0,
            [0.0, 0.25, 0.5, 0.75, 1.0],
            fmt_ratio,
            fmt_ratio,
            height=560,
        )
        figures.append(("Fault type breakdown", "fault_type_breakdown.svg"))

    for filename, title in (
        ("traffic_coverage_sensitivity.csv", "Traffic Coverage Sensitivity"),
        ("pfls_size_sensitivity.csv", "PFLS Size Sensitivity"),
        ("host_density_sensitivity.csv", "Host Density Sensitivity"),
    ):
        sensitivity_rows = read_rows(results_dir / filename)
        if not sensitivity_rows:
            continue
        categories = [row["group_value"] for row in sensitivity_rows]
        grouped_bar_chart(
            out_dir / filename.replace(".csv", ".svg"),
            title,
            "Source: results/%s; higher Top-3 is better." % filename,
            categories,
            [
                ("MARS Top-3", [to_float(row, "mars_top3") for row in sensitivity_rows], PALETTE["mars"]),
                ("Themis Top-3", [to_float(row, "themis_top3") for row in sensitivity_rows], PALETTE["themis"]),
            ],
            0.0,
            1.0,
            [0.0, 0.25, 0.5, 0.75, 1.0],
            fmt_ratio,
            fmt_ratio,
            height=560,
        )
        figures.append((title, filename.replace(".csv", ".svg")))

    structure_rows = read_rows(results_dir / "topology_structure_metrics.csv")
    structure_points = [
        (nice_topology(row["topology"]), to_float(row, "links"), to_float(row, "mars_top3"), PALETTE["mars"])
        for row in structure_rows
        if row.get("mars_top3") not in ("", None)
    ]
    if structure_points:
        scatter_chart(
            out_dir / "topology_links_vs_mars_top3.svg",
            "Topology Structure vs MARS Accuracy",
            "Source: results/topology_structure_metrics.csv; each point is one topology.",
            structure_points,
            "Links",
            "MARS Top-3",
            fmt_plain,
            fmt_ratio,
        )
        figures.append(("Topology links vs MARS Top-3", "topology_links_vs_mars_top3.svg"))

    ablation_rows = read_rows(results_dir / "mars_ablation.csv")
    if ablation_rows:
        baseline_order = ["mars_full", "static_threshold", "no_outlier_penalty", "switch_only_pattern", "frequency_rank"]
        by_variant: Dict[str, List[Row]] = {}
        for row in ablation_rows:
            by_variant.setdefault(row["variant"], []).append(row)
        variants = [variant for variant in baseline_order if variant in by_variant]
        labels = [variant.replace("_", " ").title() for variant in variants]
        grouped_bar_chart(
            out_dir / "mars_ablation_top3.svg",
            "MARS Ablation: Top-3 Accuracy",
            "Source: results/mars_ablation.csv; averaged across listed simulated topologies.",
            labels,
            [
                (
                    "Top-3",
                    [
                        sum(to_float(row, "top3") for row in by_variant[variant]) / max(1, len(by_variant[variant]))
                        for variant in variants
                    ],
                    PALETTE["mars"],
                )
            ],
            0.0,
            1.0,
            [0.0, 0.25, 0.5, 0.75, 1.0],
            fmt_ratio,
            fmt_ratio,
            height=560,
        )
        figures.append(("MARS ablation Top-3", "mars_ablation_top3.svg"))

    source_notes = [
        ("results/real_summary_h8_observed.csv", len(current_rows)),
        ("results/topology_sensitivity_h8_observed.csv", len(family_rows)),
        ("results/themis_xgboost_paper_subset_summary.csv", len(xgb_rows)),
        ("results/fault_type_breakdown.csv", len(fault_rows)),
        ("results/topology_structure_metrics.csv", len(structure_rows)),
        ("results/mars_ablation.csv", len(ablation_rows)),
    ]
    make_dashboard(out_dir / "dashboard.html", figures, source_notes)
    return figures


def main() -> None:
    parser = argparse.ArgumentParser(description="Plot current MARS/Themis experiment summaries without third-party packages.")
    parser.add_argument("--results-dir", type=Path, default=Path("results"))
    parser.add_argument("--out-dir", type=Path, default=Path("results/figures"))
    args = parser.parse_args()

    figures = build_figures(args.results_dir, args.out_dir)
    for _, filename in figures:
        print(args.out_dir / filename)
    print(args.out_dir / "dashboard.html")


if __name__ == "__main__":
    main()
