#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List


def walk_tree(tree: Dict[str, Any], tree_idx: int, rows: List[Dict[str, Any]]) -> None:
    if "leaf" in tree:
        rows.append(
            {
                "tree": tree_idx,
                "node": tree["nodeid"],
                "kind": "leaf",
                "feature": "",
                "threshold_float": "",
                "threshold_q16": "",
                "yes": "",
                "no": "",
                "missing": "",
                "leaf_value": tree["leaf"],
            }
        )
        return
    threshold = float(tree["split_condition"])
    rows.append(
        {
            "tree": tree_idx,
            "node": tree["nodeid"],
            "kind": "branch",
            "feature": tree["split"],
            "threshold_float": threshold,
            "threshold_q16": int(round(threshold * 65535.0)),
            "yes": tree["yes"],
            "no": tree["no"],
            "missing": tree["missing"],
            "leaf_value": "",
        }
    )
    for child in tree.get("children", []):
        walk_tree(child, tree_idx, rows)


def dump_rows(model_path: Path) -> List[Dict[str, Any]]:
    try:
        import xgboost as xgb
    except ImportError as exc:
        raise RuntimeError("Install xgboost before exporting tree rules.") from exc
    booster = xgb.Booster()
    booster.load_model(model_path)
    rows: List[Dict[str, Any]] = []
    for idx, raw in enumerate(booster.get_dump(dump_format="json")):
        walk_tree(json.loads(raw), idx, rows)
    return rows


def write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["tree", "node", "kind", "feature", "threshold_float", "threshold_q16", "yes", "no", "missing", "leaf_value"]
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def write_p4_include(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        """/* Auto-generated P4 skeleton for a distilled Themis tree evaluator.
 *
 * This include is intentionally table-only. The control plane should load the
 * generated CSV as match-action entries after mapping each tree/node threshold
 * into integer Q16 feature values. BMv2/v1model cannot execute XGBoost
 * directly; this is the quantized rule surface used for approximation.
 */

typedef bit<16> themis_feature_q16_t;
typedef bit<16> themis_tree_id_t;
typedef bit<16> themis_node_id_t;
typedef bit<16> themis_class_id_t;

struct themis_distill_meta_t {
    themis_tree_id_t tree_id;
    themis_node_id_t node_id;
    themis_feature_q16_t feature_value;
    themis_node_id_t next_node;
    themis_class_id_t class_id;
    bit<1> is_leaf;
}

control ThemisDistilledTree(inout themis_distill_meta_t tm) {
    action goto_node(themis_node_id_t next_node) {
        tm.next_node = next_node;
        tm.is_leaf = 0;
    }

    action set_leaf(themis_class_id_t class_id) {
        tm.class_id = class_id;
        tm.is_leaf = 1;
    }

    table themis_tree_node {
        key = {
            tm.tree_id: exact;
            tm.node_id: exact;
            tm.feature_value: ternary;
        }
        actions = {
            goto_node;
            set_leaf;
            NoAction;
        }
        size = 16384;
        default_action = NoAction();
    }

    apply {
        themis_tree_node.apply();
    }
}
"""
    )


def write_cli_template(path: Path, rows: Iterable[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Template only: replace ternary masks/ranges with the concrete Q16 feature encoding used by the integrated P4 program.",
        "# table_add ThemisDistilledTree.themis_tree_node ThemisDistilledTree.goto_node <tree> <node> <feature&&&mask> => <next_node>",
        "# table_add ThemisDistilledTree.themis_tree_node ThemisDistilledTree.set_leaf <tree> <node> <feature&&&mask> => <class_id>",
    ]
    for row in rows:
        if row["kind"] == "branch":
            lines.append(
                "# tree {tree} node {node}: if {feature} <= {threshold_q16} then {yes} else {no}".format(**row)
            )
        else:
            lines.append("# tree {tree} leaf {node}: value {leaf_value}".format(**row))
    path.write_text("\n".join(lines) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Export XGBoost trees into quantized rule tables for P4 distillation.")
    parser.add_argument("model", type=Path)
    parser.add_argument("--csv-out", type=Path, default=Path("build/themis_xgboost_rules.csv"))
    parser.add_argument("--p4-out", type=Path, default=Path("models/themis/p4/themis_distilled_tables.p4inc"))
    parser.add_argument("--cli-out", type=Path, default=Path("build/themis_xgboost_rules_cli.txt"))
    args = parser.parse_args()
    rows = dump_rows(args.model)
    write_csv(args.csv_out, rows)
    write_p4_include(args.p4_out)
    write_cli_template(args.cli_out, rows)
    print("exported %d tree nodes/leaves" % len(rows))
    print("csv:", args.csv_out)
    print("p4:", args.p4_out)
    print("cli:", args.cli_out)


if __name__ == "__main__":
    main()
