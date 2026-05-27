#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -lt 1 ]]; then
  echo "usage: $0 results/topology_zoo_real_*.json [more.json ...]" >&2
  exit 2
fi

DATASET="${DATASET:-datasets/themis_trials_pretrained.csv}"
EVAL_OUT="${EVAL_OUT:-results/themis_xgboost_pretrained_eval.json}"
MODEL_DIR="${MODEL_DIR:-build/themis_xgboost_models}"
TEST_RATIO="${TEST_RATIO:-0.30}"
SEED="${SEED:-7}"
TRAFFIC_MODEL="${TRAFFIC_MODEL:-ppbp-like}"

python3 tools/build_themis_dataset.py "$@" --out "${DATASET}"
python3 tools/train_themis_xgboost.py "${DATASET}" \
  --out "${EVAL_OUT}" \
  --model-dir "${MODEL_DIR}" \
  --test-ratio "${TEST_RATIO}" \
  --seed "${SEED}" \
  --deploy-train-all

cat <<EOF
Pretrained Themis models written to ${MODEL_DIR}

Run fixed-model validation in the VM with:
  THEMIS_MODEL=xgboost-pretrained THEMIS_PRETRAINED_DIR=${MODEL_DIR} \\
  TRAFFIC_MODEL=${TRAFFIC_MODEL} \\
  THEMIS_FEATURE_MODE=windowed PFLS_SIZE=3 \\
  tools/run_scaled_real_experiments.sh sanity
EOF
