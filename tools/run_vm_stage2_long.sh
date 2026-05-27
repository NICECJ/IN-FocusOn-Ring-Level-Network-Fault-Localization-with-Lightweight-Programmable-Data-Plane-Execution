#!/usr/bin/env bash
set -euo pipefail

SUDO_PASSWORD="${SUDO_PASSWORD:?set SUDO_PASSWORD for noninteractive sudo keepalive}"
RUN_ID="${RUN_ID:-$(date +%Y%m%d_%H%M%S)}"
LOG_DIR="${LOG_DIR:-logs}"
mkdir -p "${LOG_DIR}" results build
LOG_PATH="${LOG_DIR}/stage2_${RUN_ID}.log"

exec > >(tee -a "${LOG_PATH}") 2>&1

echo "run_id=${RUN_ID}"
echo "started=$(date -Is)"
echo "cwd=$(pwd)"
df -h .
free -h || true

sudo_keepalive() {
  while true; do
    printf '%s\n' "${SUDO_PASSWORD}" | sudo -S -v >/dev/null 2>&1 || true
    sleep 60
  done
}
sudo_keepalive &
SUDO_KEEPALIVE_PID=$!
trap 'kill "${SUDO_KEEPALIVE_PID}" >/dev/null 2>&1 || true' EXIT
printf '%s\n' "${SUDO_PASSWORD}" | sudo -S -v

echo "== compile p4"
p4c --target bmv2 --arch v1model models/mars/p4/mars_l2_faultloc.p4 -o build
p4c --target bmv2 --arch v1model models/themis/p4/themis_l2_faultloc.p4 -o build

echo "== python tests"
python3 -m unittest discover -s tests

echo "== mars-only dataplane sanity"
SYSTEM=mars \
P4_SRC=models/mars/p4/mars_l2_faultloc.p4 \
MARS_CONTROL=models/mars/control/mars.py \
TOPOLOGIES="${SANITY_TOPOLOGIES:-sanren}" \
DETECTION_MODE=dataplane \
THEMIS_MODEL=centroid \
THEMIS_FEATURE_MODE=windowed \
HOSTS_BASE="${HOSTS_BASE:-8}" \
ACTIVE_PAIRS="${ACTIVE_PAIRS:-8}" \
SANITY_TRIALS="${SANITY_TRIALS:-8}" \
PFLS_SIZE="${PFLS_SIZE:-3}" \
tools/run_real_ablation_matrix.sh sanity

echo "== themis-only dataplane sanity"
SYSTEM=themis \
P4_SRC=models/themis/p4/themis_l2_faultloc.p4 \
THEMIS_CONTROL=models/themis/control/themis.py \
THEMIS_OPTIONAL_CONTROL=models/themis/control/optional_models.py \
TOPOLOGIES="${SANITY_TOPOLOGIES:-sanren}" \
DETECTION_MODE=dataplane \
THEMIS_MODEL=centroid \
THEMIS_FEATURE_MODE=windowed \
HOSTS_BASE="${HOSTS_BASE:-8}" \
ACTIVE_PAIRS="${ACTIVE_PAIRS:-8}" \
SANITY_TRIALS="${SANITY_TRIALS:-8}" \
PFLS_SIZE="${PFLS_SIZE:-3}" \
tools/run_real_ablation_matrix.sh sanity

echo "== mars-only dataplane baseline"
SYSTEM=mars \
P4_SRC=models/mars/p4/mars_l2_faultloc.p4 \
MARS_CONTROL=models/mars/control/mars.py \
DETECTION_MODE=dataplane \
THEMIS_MODEL=centroid \
THEMIS_FEATURE_MODE=windowed \
HOSTS_BASE="${HOSTS_BASE:-8}" \
ACTIVE_PAIRS="${ACTIVE_PAIRS:-8}" \
TRIALS_BASE="${TRIALS_BASE:-30}" \
PFLS_SIZE="${PFLS_SIZE:-3}" \
tools/run_real_ablation_matrix.sh baseline

echo "== themis-only dataplane baseline"
SYSTEM=themis \
P4_SRC=models/themis/p4/themis_l2_faultloc.p4 \
THEMIS_CONTROL=models/themis/control/themis.py \
THEMIS_OPTIONAL_CONTROL=models/themis/control/optional_models.py \
DETECTION_MODE=dataplane \
THEMIS_MODEL=centroid \
THEMIS_FEATURE_MODE=windowed \
HOSTS_BASE="${HOSTS_BASE:-8}" \
ACTIVE_PAIRS="${ACTIVE_PAIRS:-8}" \
TRIALS_BASE="${TRIALS_BASE:-30}" \
PFLS_SIZE="${PFLS_SIZE:-3}" \
tools/run_real_ablation_matrix.sh baseline

echo "== summarize latest dataplane h${HOSTS_BASE:-8}"
mapfile -t JSON_FILES < <(ls results/topology_zoo_real_*_dataplane_rtt_centroid_windowed_pfls"${PFLS_SIZE:-3}"_h"${HOSTS_BASE:-8}"_t*.json 2>/dev/null | sort)
if [[ "${#JSON_FILES[@]}" -gt 0 ]]; then
  python3 tools/summarize_real_results.py "${JSON_FILES[@]}" \
    --trials-out results/real_trials_dataplane_stage2.csv \
    --summary-out results/real_summary_dataplane_stage2.csv
  python3 tools/summarize_by_fault_type.py results/real_trials_dataplane_stage2.csv \
    --out results/fault_type_breakdown_dataplane_stage2.csv
  python3 tools/topology_structure_metrics.py \
    --summary results/real_summary_dataplane_stage2.csv \
    --out results/topology_structure_metrics_dataplane_stage2.csv
fi

python3 tools/run_mars_ablation.py \
  --topologies mesh sanren amres carnet \
  --trials "${MARS_ABLATION_TRIALS:-30}" \
  --out results/mars_ablation.csv
python3 tools/plot_current_results.py

echo "finished=$(date -Is)"
df -h .
