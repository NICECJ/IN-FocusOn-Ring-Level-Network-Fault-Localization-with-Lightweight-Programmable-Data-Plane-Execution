# MARS / Themis Reproduction

This workspace keeps the two architectures separated at the P4 and control-plane
levels. Shared code is limited to topology loading, Mininet orchestration,
plotting, datasets, and result summarization.

## Layout

```text
models/mars/p4/mars_l2_faultloc.p4       MARS-only BMv2/v1model dataplane
models/mars/control/                     MARS-only controller package
models/themis/p4/themis_l2_faultloc.p4   Themis-only BMv2/v1model dataplane
models/themis/control/                   Themis-only controller package

mininet/run_topology_zoo_real.py         shared low-level BMv2/Mininet runner
mininet/real_common.py                   shared Mininet/topology helpers

runners/run_mars_real.sh                 run MARS only
runners/run_themis_real.sh               run Themis only
runners/run_comparison_real.sh           run MARS then Themis sequentially

tools/                                   dataset, training, ablation, plotting tools
datasets/                                generated training datasets
results/                                 experiment outputs and figures
topologies/                              edge-list and raw Topology Zoo inputs
docs/                                    current experiment plan/checklists
tests/                                   core regression tests
```

There is no combined root `p4/` program anymore. Cross-architecture comparison is
done by running the two independent dataplanes/controllers sequentially with the
same topology and trial parameters.

## Local Simulation

```bash
cd /Users/chenjing/Documents/New\ project/mars_themis_repro
python3 examples/run_demo.py
python3 -m unittest discover -s tests
PYTHONPATH=src python3 -m faultloc.cli --system both --topology mesh --output results/mesh.csv
```

The `src/faultloc` package is the lightweight algorithmic simulator. The real
BMv2/Mininet reproduction is under `models/`, `mininet/`, and `runners/`.

## VM BMv2/Mininet Runs

Run these inside the Ubuntu/P4 VM:

```bash
cd ~/mars_themis_repro

p4c --target bmv2 --arch v1model models/mars/p4/mars_l2_faultloc.p4 -o build
p4c --target bmv2 --arch v1model models/themis/p4/themis_l2_faultloc.p4 -o build

sudo mn -c
runners/run_mars_real.sh --topology sanren --hosts 8 --active-pairs 8 --trials 20 --detection-mode dataplane

sudo mn -c
runners/run_themis_real.sh --topology sanren --hosts 8 --active-pairs 8 --trials 20 --detection-mode dataplane

sudo mn -c
runners/run_comparison_real.sh --topology sanren --hosts 8 --active-pairs 8 --trials 20 --detection-mode dataplane
```

Useful follow-up commands:

```bash
tools/run_themis_pretrained_pipeline.sh results/topology_zoo_real_themis_sanren_*.json
tools/run_real_ablation_matrix.sh sanity
tools/run_sanren20_complete.sh
tools/start_large_topology_tmux.sh
python3 tools/plot_current_results.py
```

`tools/run_sanren20_complete.sh` is the current end-to-end sanity path for the
five dataplane/XGBoost fixes: MARS Sanren 20 trials, Themis real-trial feature
collection, 7:3 XGBoost evaluation, fixed-model Themis Sanren 20 trials, CSV
summary, SVG figures, and an HTML result table.

`tools/start_large_topology_tmux.sh` starts the long representative-topology
pipeline in a detached VM tmux session. Defaults: `fattree_k4`,
`spineleaf_8x24`, `wanmesh_64`, 20 trials per architecture phase.

## Current Reproduction Boundary

- MARS has independent dataplane telemetry/registers, epoch reset semantics,
  report suppression, controller reservoir threshold updates, SBFL ranking, and
  telemetry-backed fault-type signature classification.
- Themis has independent warning/probe registers, PFLS candidate selection,
  fixed pretrained XGBoost support, feature extraction tools, and PFLS-size
  controls.
- The shared runner keeps `mars_degraded_pairs` and `themis_degraded_pairs`
  separate. MARS localization consumes only MARS dataplane reports; Themis PFLS
  consumes only Themis warning signals.
- Remaining paper-level gaps are tracked in `docs/FULL_REPLICATION_CHECKLIST.md`.
