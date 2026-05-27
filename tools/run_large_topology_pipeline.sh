#!/usr/bin/env bash
set -euo pipefail

TOPOLOGIES="${TOPOLOGIES:-fattree_k4 spineleaf_8x24 wanmesh_64}"
HOSTS="${HOSTS:-8}"
ACTIVE_PAIRS="${ACTIVE_PAIRS:-8}"
TRIALS="${TRIALS:-20}"
TRAIN_TRIALS="${TRAIN_TRIALS:-20}"
PFLS_SIZE="${PFLS_SIZE:-3}"
BASE_SEED="${BASE_SEED:-71000}"
MODEL_DIR="${MODEL_DIR:-build/themis_xgboost_models_large}"
DATASET="${DATASET:-datasets/themis_large_topology_windowed.csv}"
EVAL_OUT="${EVAL_OUT:-results/themis_xgboost_large_topology_eval.json}"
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

run_real() {
  local system="$1"
  local topology="$2"
  local trials="$3"
  local seed="$4"
  shift 4
  clean_mininet
  if [[ "${system}" == "mars" ]]; then
    run_sudo python3 models/mars/control/run_topology_zoo_real.py \
      --topology "${topology}" \
      --hosts "${HOSTS}" \
      --active-pairs "${ACTIVE_PAIRS}" \
      --trials "${trials}" \
      --seed "${seed}" \
      --detection-mode dataplane \
      --active-probe-mode rtt \
      --pfls-size "${PFLS_SIZE}" \
      "$@"
  else
    run_sudo python3 models/themis/control/run_topology_zoo_real.py \
      --topology "${topology}" \
      --hosts "${HOSTS}" \
      --active-pairs "${ACTIVE_PAIRS}" \
      --trials "${trials}" \
      --seed "${seed}" \
      --detection-mode dataplane \
      --themis-feature-mode windowed \
      --active-probe-mode rtt \
      --pfls-size "${PFLS_SIZE}" \
      "$@"
  fi
}

json_name() {
  local system="$1"
  local topology="$2"
  local model="$3"
  local trials="$4"
  echo "results/topology_zoo_real_${system}_${topology}_dataplane_rtt_${model}_windowed_pfls${PFLS_SIZE}_h${HOSTS}_t${trials}.json"
}

cd "$(dirname "$0")/.."
mkdir -p build results datasets results/figures

echo "== compile independent P4 programs"
p4c --target bmv2 --arch v1model models/mars/p4/mars_l2_faultloc.p4 -o build
p4c --target bmv2 --arch v1model models/themis/p4/themis_l2_faultloc.p4 -o build

train_jsons=()
mars_jsons=()
fixed_jsons=()
idx=0
for topology in ${TOPOLOGIES}; do
  echo "== MARS ${topology} trials=${TRIALS}"
  run_real mars "${topology}" "${TRIALS}" "$((BASE_SEED + idx * 1000))"
  mars_jsons+=("$(json_name mars "${topology}" centroid "${TRIALS}")")

  echo "== Themis training collection ${topology} trials=${TRAIN_TRIALS}"
  run_real themis "${topology}" "${TRAIN_TRIALS}" "$((BASE_SEED + 100000 + idx * 1000))" --themis-model centroid
  train_jsons+=("$(json_name themis "${topology}" centroid "${TRAIN_TRIALS}")")
  idx=$((idx + 1))
done

echo "== train/evaluate pretrained Themis XGBoost"
DATASET="${DATASET}" \
EVAL_OUT="${EVAL_OUT}" \
MODEL_DIR="${MODEL_DIR}" \
TEST_RATIO=0.30 \
SEED="${BASE_SEED}" \
tools/run_themis_pretrained_pipeline.sh "${train_jsons[@]}"

idx=0
for topology in ${TOPOLOGIES}; do
  echo "== Themis fixed pretrained ${topology} trials=${TRIALS}"
  run_real themis "${topology}" "${TRIALS}" "$((BASE_SEED + 200000 + idx * 1000))" \
    --themis-model xgboost-pretrained \
    --themis-pretrained-dir "${MODEL_DIR}"
  fixed_jsons+=("$(json_name themis "${topology}" xgboost-pretrained "${TRIALS}")")
  idx=$((idx + 1))
done

echo "== summarize"
python3 tools/summarize_real_results.py "${mars_jsons[@]}" "${fixed_jsons[@]}" \
  --trials-out results/large_topology_trials.csv \
  --summary-out results/large_topology_summary.csv

echo "== plot"
python3 tools/plot_large_topology_results.py \
  --summary results/large_topology_summary.csv \
  --out-dir results/figures

echo "Large-topology artifacts:"
echo "  ${DATASET}"
echo "  ${EVAL_OUT}"
echo "  ${MODEL_DIR}"
echo "  results/large_topology_trials.csv"
echo "  results/large_topology_summary.csv"
echo "  results/figures/large_topology_dashboard.html"
