#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
exec sudo python3 models/themis/control/run_topology_zoo_real.py "$@"
