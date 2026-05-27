#!/usr/bin/env bash
set -euo pipefail

MODE="${1:-sanity}"
TOPOLOGIES="${TOPOLOGIES:-sanren amres carnet}"
HOSTS_BASE="${HOSTS_BASE:-8}"
TRIALS_BASE="${TRIALS_BASE:-30}"
SEED="${SEED:-21000}"
THEMIS_MODEL="${THEMIS_MODEL:-centroid}"
THEMIS_FEATURE_MODE="${THEMIS_FEATURE_MODE:-windowed}"
THEMIS_PRETRAINED_DIR="${THEMIS_PRETRAINED_DIR:-}"
DETECTION_MODE="${DETECTION_MODE:-observed}"
ACTIVE_PROBE_MODE="${ACTIVE_PROBE_MODE:-rtt}"
SYSTEM="${SYSTEM:-mars}"
P4_SRC="${P4_SRC:-}"
MARS_CONTROL="${MARS_CONTROL:-}"
THEMIS_CONTROL="${THEMIS_CONTROL:-}"
THEMIS_OPTIONAL_CONTROL="${THEMIS_OPTIONAL_CONTROL:-}"

run_one() {
  local topology="$1"
  local trials="$2"
  local hosts="$3"
  local active_pairs="$4"
  local pfls_size="$5"
  local seed="$6"

  echo "== system=${SYSTEM} topology=${topology} trials=${trials} hosts=${hosts} active_pairs=${active_pairs} pfls_size=${pfls_size} model=${THEMIS_MODEL} detection=${DETECTION_MODE}"
  sudo mn -c >/dev/null 2>&1 || true
  if [[ "${SYSTEM}" != "mars" && "${SYSTEM}" != "themis" ]]; then
    echo "SYSTEM must be mars or themis. Use runners/run_comparison_real.sh to run both architectures sequentially." >&2
    exit 2
  fi

  local cmd=(
    sudo python3 mininet/run_topology_zoo_real.py
    --system "${SYSTEM}"
    --topology "${topology}"
    --hosts "${hosts}"
    --trials "${trials}"
    --active-pairs "${active_pairs}"
    --seed "${seed}"
    --themis-model "${THEMIS_MODEL}"
    --themis-feature-mode "${THEMIS_FEATURE_MODE}"
    --detection-mode "${DETECTION_MODE}"
    --active-probe-mode "${ACTIVE_PROBE_MODE}"
    --pfls-size "${pfls_size}"
  )
  if [[ -z "${P4_SRC}" && "${SYSTEM}" == "mars" ]]; then
    cmd+=(--p4-src models/mars/p4/mars_l2_faultloc.p4 --mars-control models/mars/control/mars.py)
  elif [[ -z "${P4_SRC}" && "${SYSTEM}" == "themis" ]]; then
    cmd+=(--p4-src models/themis/p4/themis_l2_faultloc.p4 --themis-control models/themis/control/themis.py --themis-optional-control models/themis/control/optional_models.py)
  fi
  if [[ -n "${P4_SRC}" ]]; then
    cmd+=(--p4-src "${P4_SRC}")
  fi
  if [[ -n "${MARS_CONTROL}" ]]; then
    cmd+=(--mars-control "${MARS_CONTROL}")
  fi
  if [[ -n "${THEMIS_CONTROL}" ]]; then
    cmd+=(--themis-control "${THEMIS_CONTROL}")
  fi
  if [[ -n "${THEMIS_OPTIONAL_CONTROL}" ]]; then
    cmd+=(--themis-optional-control "${THEMIS_OPTIONAL_CONTROL}")
  fi
  if [[ -n "${THEMIS_PRETRAINED_DIR}" ]]; then
    cmd+=(--themis-pretrained-dir "${THEMIS_PRETRAINED_DIR}")
  fi
  "${cmd[@]}"
}

run_topology_set() {
  local trials="$1"
  local hosts="$2"
  local active_pairs="$3"
  local pfls_size="$4"
  local seed_offset="$5"
  local idx=0
  for topology in ${TOPOLOGIES}; do
    run_one "${topology}" "${trials}" "${hosts}" "${active_pairs}" "${pfls_size}" "$((SEED + seed_offset + idx * 1000))"
    idx=$((idx + 1))
  done
}

case "${MODE}" in
  sanity)
    run_topology_set "${SANITY_TRIALS:-8}" "${HOSTS_BASE}" "${ACTIVE_PAIRS:-8}" "${PFLS_SIZE:-3}" 0
    ;;
  baseline)
    run_topology_set "${TRIALS_BASE}" "${HOSTS_BASE}" "${ACTIVE_PAIRS:-8}" "${PFLS_SIZE:-3}" 10000
    ;;
  pfls)
    for size in ${PFLS_SIZES:-3 5 10}; do
      run_topology_set "${PFLS_TRIALS:-20}" "${HOSTS_BASE}" "${ACTIVE_PAIRS:-8}" "${size}" "$((20000 + size * 100))"
    done
    ;;
  traffic)
    for pairs in ${ACTIVE_PAIR_COUNTS:-4 8 16 32}; do
      run_topology_set "${TRAFFIC_TRIALS:-20}" "${HOSTS_BASE}" "${pairs}" "${PFLS_SIZE:-3}" "$((30000 + pairs * 100))"
    done
    ;;
  hosts)
    for hosts in ${HOST_COUNTS:-4 8 16}; do
      run_topology_set "${HOST_TRIALS:-20}" "${hosts}" "${ACTIVE_PAIRS:-8}" "${PFLS_SIZE:-3}" "$((40000 + hosts * 100))"
    done
    ;;
  representative)
    TOPOLOGIES="${REP_TOPOLOGIES:-fattree_k4 fattree_k6 spineleaf_8x24 wanmesh_64}" \
      run_topology_set "${REP_TRIALS:-20}" "${HOSTS_BASE}" "${ACTIVE_PAIRS:-8}" "${PFLS_SIZE:-3}" 50000
    ;;
  all)
    "$0" baseline
    "$0" pfls
    "$0" traffic
    "$0" hosts
    "$0" representative
    ;;
  *)
    echo "usage: $0 {sanity|baseline|pfls|traffic|hosts|representative|all}" >&2
    exit 2
    ;;
esac
