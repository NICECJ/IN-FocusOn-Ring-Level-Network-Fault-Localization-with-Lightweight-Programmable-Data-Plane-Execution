#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import math
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Sequence, Tuple


def read_dataset(path: Path) -> List[Dict[str, object]]:
    with path.open() as handle:
        reader = csv.DictReader(handle)
        rows = []
        for row in reader:
            feature_count = int(row["feature_count"])
            rows.append(
                {
                    "topology": row["topology"],
                    "label": row["label"],
                    "features": [float(row.get(f"f{idx}") or 0.0) for idx in range(feature_count)],
                    "fault_kind": row["fault_kind"],
                    "trial": row["trial"],
                }
            )
        return rows


def split_rows(rows: Sequence[Dict[str, object]], test_ratio: float, seed: int):
    try:
        from sklearn.model_selection import train_test_split
    except ImportError as exc:
        raise RuntimeError("Install scikit-learn to run train/test evaluation.") from exc

    labels = [str(row["label"]) for row in rows]
    counts = Counter(labels)
    test_size = math.ceil(len(rows) * test_ratio)
    train_size = len(rows) - test_size
    can_stratify = (
        len(counts) > 1
        and min(counts.values()) >= 2
        and test_size >= len(counts)
        and train_size >= len(counts)
    )
    stratify = labels if can_stratify else None
    train, test = train_test_split(rows, test_size=test_ratio, random_state=seed, stratify=stratify)
    return list(train), list(test)


def topk_metrics(probabilities, classes: Sequence[str], truth: str, top_k: int = 3) -> Tuple[int, int, int, List[str]]:
    order = sorted(range(len(probabilities)), key=lambda idx: float(probabilities[idx]), reverse=True)
    ranked = [classes[idx] for idx in order]
    rank = ranked.index(truth) + 1 if truth in ranked else len(ranked) + 1
    return int(rank == 1), int(rank <= top_k), rank, ranked[:top_k]


def fit_xgboost(rows: Sequence[Dict[str, object]], labels: Sequence[str], seed: int, args):
    import xgboost as xgb

    label_to_idx = {label: idx for idx, label in enumerate(labels)}
    model = xgb.XGBClassifier(
        objective="multi:softprob",
        num_class=len(labels),
        eval_metric="mlogloss",
        n_estimators=args.n_estimators,
        max_depth=args.max_depth,
        learning_rate=args.learning_rate,
        subsample=args.subsample,
        colsample_bytree=args.colsample_bytree,
        tree_method="hist",
        random_state=seed,
    )
    x_train = [row["features"] for row in rows]
    y_train = [label_to_idx[str(row["label"])] for row in rows]
    started = time.time()
    model.fit(x_train, y_train)
    return model, (time.time() - started) * 1000.0


def evaluate_topology(rows: Sequence[Dict[str, object]], test_ratio: float, seed: int, args) -> Dict[str, object]:
    train, test = split_rows(rows, test_ratio, seed)
    train_labels = sorted({str(row["label"]) for row in train})
    label_to_idx = {label: idx for idx, label in enumerate(train_labels)}
    unseen = [row for row in test if str(row["label"]) not in label_to_idx]
    test_seen = [row for row in test if str(row["label"]) in label_to_idx]
    if len(train_labels) < 2:
        raise RuntimeError("Need at least two labels in training split for topology %s" % rows[0]["topology"])

    model, train_ms = fit_xgboost(train, train_labels, seed, args)

    predictions = []
    infer_times = []
    for row in test_seen:
        started = time.time()
        probs = model.predict_proba([row["features"]])[0]
        infer_times.append((time.time() - started) * 1000.0)
        top1, top3, rank, ranked = topk_metrics(probs, train_labels, str(row["label"]))
        predictions.append(
            {
                "trial": row["trial"],
                "fault_kind": row["fault_kind"],
                "truth": row["label"],
                "rank": rank,
                "top1": top1,
                "top3": top3,
                "pfls": ranked,
            }
        )

    total = max(1, len(predictions))
    return {
        "topology": rows[0]["topology"],
        "rows": len(rows),
        "train_rows": len(train),
        "test_rows": len(test),
        "test_rows_seen_labels": len(test_seen),
        "test_rows_unseen_labels": len(unseen),
        "train_label_count": len(train_labels),
        "top1": sum(item["top1"] for item in predictions) / total,
        "top3": sum(item["top3"] for item in predictions) / total,
        "mean_rank": sum(item["rank"] for item in predictions) / total if predictions else 0.0,
        "train_time_ms": train_ms,
        "mean_inference_time_ms": sum(infer_times) / len(infer_times) if infer_times else 0.0,
        "predictions": predictions,
        "model": model,
        "labels": train_labels,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Train/test Themis XGBoost PFLS models from extracted real-trial features.")
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--out", type=Path, default=Path("results/themis_xgboost_eval.json"))
    parser.add_argument("--model-dir", type=Path, default=Path("build/themis_xgboost_models"))
    parser.add_argument("--test-ratio", type=float, default=0.34)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--n-estimators", type=int, default=80)
    parser.add_argument("--max-depth", type=int, default=3)
    parser.add_argument("--learning-rate", type=float, default=0.2)
    parser.add_argument("--subsample", type=float, default=1.0)
    parser.add_argument("--colsample-bytree", type=float, default=1.0)
    parser.add_argument("--deploy-train-all", action="store_true", help="After 7:3 evaluation, save a deployment model retrained on all rows for each topology.")
    args = parser.parse_args()

    grouped: Dict[str, List[Dict[str, object]]] = defaultdict(list)
    for row in read_dataset(args.dataset):
        grouped[str(row["topology"])].append(row)

    args.model_dir.mkdir(parents=True, exist_ok=True)
    summaries = []
    for idx, (topology, rows) in enumerate(sorted(grouped.items())):
        result = evaluate_topology(rows, args.test_ratio, args.seed + idx * 1000, args)
        eval_model = result.pop("model")
        eval_labels = result.pop("labels")
        model = eval_model
        labels = eval_labels
        deploy_train_time_ms = None
        if args.deploy_train_all:
            labels = sorted({str(row["label"]) for row in rows})
            if len(labels) < 2:
                raise RuntimeError("Need at least two labels to train deployment model for topology %s" % topology)
            model, deploy_train_time_ms = fit_xgboost(rows, labels, args.seed + idx * 1000 + 100000, args)
        model_path = args.model_dir / f"{topology}.json"
        labels_path = args.model_dir / f"{topology}_labels.json"
        model.save_model(model_path)
        labels_path.write_text(json.dumps(labels, indent=2))
        result["model_path"] = str(model_path)
        result["labels_path"] = str(labels_path)
        result["deploy_train_all"] = bool(args.deploy_train_all)
        result["deploy_label_count"] = len(labels)
        result["deploy_train_time_ms"] = deploy_train_time_ms
        summaries.append(result)

    output = {"dataset": str(args.dataset), "results": summaries}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, indent=2, sort_keys=True))
    print(json.dumps({item["topology"]: {k: item[k] for k in ("top1", "top3", "mean_rank", "train_time_ms", "mean_inference_time_ms", "test_rows_unseen_labels")} for item in summaries}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
