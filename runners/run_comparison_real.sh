#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
sudo python3 models/mars/control/run_topology_zoo_real.py "$@"
sudo python3 models/themis/control/run_topology_zoo_real.py "$@"
