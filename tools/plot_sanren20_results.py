#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import html
import json
from pathlib import Path
from typing import Dict, Iterable, List


def read_csv(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def to_float(row: Dict[str, str], key: str) -> float:
    value = row.get(key, "")
    return float(value) if value not in ("", None) else 0.0


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def nice_system(row: Dict[str, str]) -> str:
    system = row.get("system", "")
    model = row.get("themis_model", "")
    if system == "mars":
        return "MARS"
    if system == "themis" and model:
        return "Themis " + model
    return system or model or "unknown"


def svg_bars(path: Path, title: str, labels: List[str], values: List[float], color: str, ymax: float, suffix: str = "") -> None:
    width = 920
    height = 420
    left = 82
    right = 34
    top = 76
    bottom = 88
    plot_w = width - left - right
    plot_h = height - top - bottom
    ymax = max(ymax, max(values or [0.0]), 1.0)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="34" y="42" font-family="Arial, sans-serif" font-size="22" font-weight="700" fill="#111827">{esc(title)}</text>',
    ]
    for tick in range(5):
        value = ymax * tick / 4.0
        y = top + plot_h - (value / ymax) * plot_h
        out.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width-right}" y2="{y:.1f}" stroke="#e5e7eb"/>')
        out.append(f'<text x="{left-10}" y="{y+4:.1f}" text-anchor="end" font-family="Arial, sans-serif" font-size="11" fill="#64748b">{value:.2f}</text>')
    group = plot_w / max(1, len(labels))
    bar_w = min(72, group * 0.48)
    for idx, (label, value) in enumerate(zip(labels, values)):
        x = left + idx * group + group / 2.0 - bar_w / 2.0
        h = 0 if ymax == 0 else (value / ymax) * plot_h
        y = top + plot_h - h
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{h:.1f}" rx="4" fill="{color}"/>')
        out.append(f'<text x="{x + bar_w/2:.1f}" y="{max(top + 14, y - 8):.1f}" text-anchor="middle" font-family="Arial, sans-serif" font-size="12" fill="#334155">{value:.2f}{suffix}</text>')
        parts = label.split()
        for line_idx, part in enumerate(parts[:3]):
            out.append(f'<text x="{x + bar_w/2:.1f}" y="{top + plot_h + 24 + line_idx * 14:.1f}" text-anchor="middle" font-family="Arial, sans-serif" font-size="11" fill="#111827">{esc(part)}</text>')
    out.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out), encoding="utf-8")


def html_table(path: Path, summary_rows: List[Dict[str, str]], eval_json: Path | None) -> None:
    headers = [
        "system",
        "scenarios",
        "mars_top3",
        "mars_mean_rank",
        "mars_mean_reports",
        "mars_mean_raw_alerts",
        "mars_fault_type_accuracy",
        "themis_top1",
        "themis_top3",
        "themis_mean_rank",
        "themis_mean_probes",
    ]
    body = []
    for row in summary_rows:
        cells = [nice_system(row) if key == "system" else row.get(key, "") for key in headers]
        body.append("<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in cells) + "</tr>")
    xgb_rows = ""
    if eval_json and eval_json.exists():
        payload = json.loads(eval_json.read_text())
        for result in payload.get("results", []):
            xgb_rows += (
                "<tr>"
                f"<td>{esc(result.get('topology', ''))}</td>"
                f"<td>{esc(result.get('rows', ''))}</td>"
                f"<td>{esc(result.get('train_rows', ''))}</td>"
                f"<td>{esc(result.get('test_rows', ''))}</td>"
                f"<td>{float(result.get('top1', 0.0)):.3f}</td>"
                f"<td>{float(result.get('top3', 0.0)):.3f}</td>"
                f"<td>{float(result.get('mean_rank', 0.0)):.3f}</td>"
                f"<td>{esc(result.get('test_rows_unseen_labels', ''))}</td>"
                "</tr>"
            )
    text = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <title>Sanren 20 Trial Summary</title>
  <style>
    body {{ font-family: Arial, sans-serif; margin: 28px; color: #111827; }}
    h1 {{ margin: 0 0 16px; }}
    h2 {{ margin: 26px 0 8px; font-size: 18px; }}
    table {{ border-collapse: collapse; width: 100%; margin-bottom: 18px; }}
    th, td {{ border: 1px solid #d8dee9; padding: 8px 10px; font-size: 13px; text-align: left; }}
    th {{ background: #f1f5f9; }}
  </style>
</head>
<body>
  <h1>Sanren 20 Trial Summary</h1>
  <h2>Runtime Validation</h2>
  <table>
    <thead><tr>{''.join(f'<th>{esc(key)}</th>' for key in headers)}</tr></thead>
    <tbody>{''.join(body)}</tbody>
  </table>
  <h2>Themis XGBoost 7:3 Evaluation</h2>
  <table>
    <thead><tr><th>topology</th><th>rows</th><th>train</th><th>test</th><th>top1</th><th>top3</th><th>mean_rank</th><th>unseen_labels</th></tr></thead>
    <tbody>{xgb_rows}</tbody>
  </table>
</body>
</html>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Sanren 20-trial result tables and SVG figures.")
    parser.add_argument("--summary", type=Path, default=Path("results/sanren20_summary.csv"))
    parser.add_argument("--xgb-eval", type=Path, default=Path("results/themis_xgboost_sanren20_eval.json"))
    parser.add_argument("--out-dir", type=Path, default=Path("results/figures"))
    args = parser.parse_args()

    rows = read_csv(args.summary)
    labels = [nice_system(row) for row in rows]
    accuracy = [
        to_float(row, "mars_top3") if row.get("system") == "mars" else to_float(row, "themis_top3")
        for row in rows
    ]
    overhead = [
        to_float(row, "mars_mean_reports") if row.get("system") == "mars" else to_float(row, "themis_mean_probes")
        for row in rows
    ]
    raw_alerts = [to_float(row, "mars_mean_raw_alerts") for row in rows if row.get("system") == "mars"]

    svg_bars(args.out_dir / "sanren20_accuracy.svg", "Sanren 20: Top-3 Accuracy", labels, accuracy, "#2563eb", 1.0)
    svg_bars(args.out_dir / "sanren20_overhead.svg", "Sanren 20: Reports / Probes", labels, overhead, max(5.0, max(overhead or [0.0]) * 1.2))
    if raw_alerts:
        svg_bars(args.out_dir / "sanren20_mars_raw_alerts.svg", "Sanren 20: MARS Raw Alerts", ["MARS"], raw_alerts[:1], "#7c3aed", max(5.0, max(raw_alerts) * 1.2))
    html_table(args.out_dir / "sanren20_table.html", rows, args.xgb_eval)
    print(args.out_dir / "sanren20_accuracy.svg")
    print(args.out_dir / "sanren20_overhead.svg")
    print(args.out_dir / "sanren20_table.html")


if __name__ == "__main__":
    main()
