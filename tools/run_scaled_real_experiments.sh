#!/usr/bin/env bash
set -euo pipefail

MODE="${1:-paper}"
HOSTS="${HOSTS:-16}"
ACTIVE_PAIRS="${ACTIVE_PAIRS:-16}"
THEMIS_MODEL="${THEMIS_MODEL:-xgboost}"
THEMIS_FEATURE_MODE="${THEMIS_FEATURE_MODE:-windowed}"
THEMIS_PRETRAINED_DIR="${THEMIS_PRETRAINED_DIR:-}"
ACTIVE_PROBE_MODE="${ACTIVE_PROBE_MODE:-rtt}"
PFLS_SIZE="${PFLS_SIZE:-3}"
TRAFFIC_MODEL="${TRAFFIC_MODEL:-constant}"
SEED="${SEED:-12000}"
SYSTEM="${SYSTEM:-mars}"

run_one() {
  local topology="$1"
  local trials="$2"
  echo "== system=${SYSTEM} topology=${topology} trials=${trials} hosts=${HOSTS} active_pairs=${ACTIVE_PAIRS} themis_model=${THEMIS_MODEL} feature_mode=${THEMIS_FEATURE_MODE} traffic_model=${TRAFFIC_MODEL} active_probe=${ACTIVE_PROBE_MODE} pfls_size=${PFLS_SIZE}"
  sudo mn -c >/dev/null 2>&1 || true
  if [[ "${SYSTEM}" != "mars" && "${SYSTEM}" != "themis" && "${SYSTEM}" != "comparison" ]]; then
    echo "SYSTEM must be mars, themis, or comparison" >&2
    exit 2
  fi
  local cmd=(
    --topology "${topology}"
    --hosts "${HOSTS}"
    --trials "${trials}"
    --active-pairs "${ACTIVE_PAIRS}"
    --seed "${SEED}"
    --themis-model "${THEMIS_MODEL}"
    --themis-feature-mode "${THEMIS_FEATURE_MODE}"
    --traffic-model "${TRAFFIC_MODEL}"
    --active-probe-mode "${ACTIVE_PROBE_MODE}"
    --pfls-size "${PFLS_SIZE}"
  )
  if [[ "${SYSTEM}" == "comparison" ]]; then
    cmd=(runners/run_comparison_real.sh "${cmd[@]}")
  elif [[ "${SYSTEM}" == "mars" ]]; then
    cmd=(runners/run_mars_real.sh "${cmd[@]}")
  else
    cmd=(runners/run_themis_real.sh "${cmd[@]}")
  fi
  if [[ -n "${THEMIS_PRETRAINED_DIR}" ]]; then
    cmd+=(--themis-pretrained-dir "${THEMIS_PRETRAINED_DIR}")
  fi
  "${cmd[@]}"
}

case "${MODE}" in
  paper)
    run_one sanren 1600
    run_one amres 500
    run_one carnet 440
    ;;
  representative)
    run_one fattree_k4 "${REP_TRIALS:-100}"
    run_one fattree_k6 "${REP_TRIALS:-100}"
    run_one spineleaf_8x24 "${REP_TRIALS:-100}"
    run_one wanmesh_64 "${REP_TRIALS:-100}"
    ;;
  all)
    "${BASH_SOURCE[0]}" paper
    "${BASH_SOURCE[0]}" representative
    ;;
  sanity)
    HOSTS=8 ACTIVE_PAIRS=8 run_one sanren "${SANITY_TRIALS:-8}"
    ;;
  *)
    echo "usage: $0 {sanity|paper|representative|all}" >&2
    exit 2
    ;;
esac
