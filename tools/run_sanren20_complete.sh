#!/usr/bin/env bash
set -euo pipefail

HOSTS="${HOSTS:-8}"
ACTIVE_PAIRS="${ACTIVE_PAIRS:-8}"
TRIALS="${TRIALS:-20}"
TRAIN_TRIALS="${TRAIN_TRIALS:-20}"
PFLS_SIZE="${PFLS_SIZE:-3}"
MARS_SEED="${MARS_SEED:-61000}"
THEMIS_TRAIN_SEED="${THEMIS_TRAIN_SEED:-62000}"
THEMIS_TEST_SEED="${THEMIS_TEST_SEED:-63000}"
MODEL_DIR="${MODEL_DIR:-build/themis_xgboost_models_sanren20}"
DATASET="${DATASET:-datasets/themis_sanren20_windowed.csv}"
EVAL_OUT="${EVAL_OUT:-results/themis_xgboost_sanren20_eval.json}"
SUDO_PASSWORD="${SUDO_PASSWORD:-p4}"

run_sudo() {
  if sudo -n true >/dev/null 2>&1; then
    sudo "$@"
  else
    printf '%s\n' "${SUDO_PASSWORD}" | sudo -S "$@"
  fi
}

clean_mininet() {
  run_sudo mn -c >/dev/null 2>&1 || true
}

mars_json="results/topology_zoo_real_mars_sanren_dataplane_rtt_centroid_windowed_pfls${PFLS_SIZE}_h${HOSTS}_t${TRIALS}.json"
train_json="results/topology_zoo_real_themis_sanren_dataplane_rtt_centroid_windowed_pfls${PFLS_SIZE}_h${HOSTS}_t${TRAIN_TRIALS}.json"
fixed_json="results/topology_zoo_real_themis_sanren_dataplane_rtt_xgboost-pretrained_windowed_pfls${PFLS_SIZE}_h${HOSTS}_t${TRIALS}.json"

cd "$(dirname "$0")/.."

echo "== compile independent P4 programs"
mkdir -p build
p4c --target bmv2 --arch v1model models/mars/p4/mars_l2_faultloc.p4 -o build
p4c --target bmv2 --arch v1model models/themis/p4/themis_l2_faultloc.p4 -o build

echo "== MARS Sanren ${TRIALS} trials"
clean_mininet
run_sudo python3 models/mars/control/run_topology_zoo_real.py \
  --topology sanren \
  --hosts "${HOSTS}" \
  --active-pairs "${ACTIVE_PAIRS}" \
  --trials "${TRIALS}" \
  --seed "${MARS_SEED}" \
  --detection-mode dataplane \
  --active-probe-mode rtt \
  --pfls-size "${PFLS_SIZE}"

echo "== Themis real-trial feature collection for pretrained XGBoost"
clean_mininet
run_sudo python3 models/themis/control/run_topology_zoo_real.py \
  --topology sanren \
  --hosts "${HOSTS}" \
  --active-pairs "${ACTIVE_PAIRS}" \
  --trials "${TRAIN_TRIALS}" \
  --seed "${THEMIS_TRAIN_SEED}" \
  --detection-mode dataplane \
  --themis-model centroid \
  --themis-feature-mode windowed \
  --active-probe-mode rtt \
  --pfls-size "${PFLS_SIZE}"

echo "== train/evaluate fixed Themis XGBoost"
DATASET="${DATASET}" \
EVAL_OUT="${EVAL_OUT}" \
MODEL_DIR="${MODEL_DIR}" \
TEST_RATIO=0.30 \
SEED="${THEMIS_TRAIN_SEED}" \
tools/run_themis_pretrained_pipeline.sh "${train_json}"

echo "== Themis fixed pretrained Sanren ${TRIALS} trials"
clean_mininet
run_sudo python3 models/themis/control/run_topology_zoo_real.py \
  --topology sanren \
  --hosts "${HOSTS}" \
  --active-pairs "${ACTIVE_PAIRS}" \
  --trials "${TRIALS}" \
  --seed "${THEMIS_TEST_SEED}" \
  --detection-mode dataplane \
  --themis-model xgboost-pretrained \
  --themis-pretrained-dir "${MODEL_DIR}" \
  --themis-feature-mode windowed \
  --active-probe-mode rtt \
  --pfls-size "${PFLS_SIZE}"

echo "== summarize and plot"
python3 tools/summarize_real_results.py "${mars_json}" "${fixed_json}" \
  --trials-out results/sanren20_trials.csv \
  --summary-out results/sanren20_summary.csv
python3 tools/plot_sanren20_results.py \
  --summary results/sanren20_summary.csv \
  --xgb-eval "${EVAL_OUT}" \
  --out-dir results/figures

echo "Sanren 20 artifacts:"
echo "  ${mars_json}"
echo "  ${train_json}"
echo "  ${fixed_json}"
echo "  ${DATASET}"
echo "  ${EVAL_OUT}"
echo "  results/sanren20_trials.csv"
echo "  results/sanren20_summary.csv"
echo "  results/figures/sanren20_accuracy.svg"
echo "  results/figures/sanren20_overhead.svg"
echo "  results/figures/sanren20_table.html"
