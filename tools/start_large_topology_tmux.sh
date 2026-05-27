#!/usr/bin/env bash
set -euo pipefail

SESSION="${SESSION:-mars_large_topologies}"
LOG="${LOG:-results/large_topology_tmux.log}"
TOPOLOGIES="${TOPOLOGIES:-fattree_k4 spineleaf_8x24 wanmesh_64}"
TRIALS="${TRIALS:-20}"
TRAIN_TRIALS="${TRAIN_TRIALS:-20}"
HOSTS="${HOSTS:-8}"
ACTIVE_PAIRS="${ACTIVE_PAIRS:-8}"
PFLS_SIZE="${PFLS_SIZE:-3}"
BASE_SEED="${BASE_SEED:-71000}"

cd "$(dirname "$0")/.."
mkdir -p "$(dirname "${LOG}")"

tmux has-session -t "${SESSION}" 2>/dev/null && {
  echo "tmux session ${SESSION} already exists"
  echo "attach: tmux attach -t ${SESSION}"
  echo "log: tail -f ${LOG}"
  exit 0
}

tmux new-session -d -s "${SESSION}" \
  "cd $(pwd) && TOPOLOGIES='${TOPOLOGIES}' TRIALS='${TRIALS}' TRAIN_TRIALS='${TRAIN_TRIALS}' HOSTS='${HOSTS}' ACTIVE_PAIRS='${ACTIVE_PAIRS}' PFLS_SIZE='${PFLS_SIZE}' BASE_SEED='${BASE_SEED}' tools/run_large_topology_pipeline.sh > '${LOG}' 2>&1"

echo "started tmux session: ${SESSION}"
echo "attach: tmux attach -t ${SESSION}"
echo "log: tail -f ${LOG}"
