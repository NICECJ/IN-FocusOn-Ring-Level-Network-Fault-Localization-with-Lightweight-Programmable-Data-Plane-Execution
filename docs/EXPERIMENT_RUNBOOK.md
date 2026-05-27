# Experiment Runbook: MARS/Themis Completion Path

This runbook turns the staged plan into repeatable commands and artifacts.
Run BMv2/Mininet commands inside the Ubuntu/P4 VM unless noted otherwise.

## Stage 2: MARS Data Plane

Goal: move MARS closer to on-demand telemetry and anomaly-triggered reporting.

Implemented artifacts:

- `models/mars/p4/mars_l2_faultloc.p4`
  - MARS-only data plane, independent from Themis tables/registers.
- `models/mars/control/`
  - MARS-only control package and wrapper entrypoint.
- `runners/run_comparison_real.sh`
  - Runs MARS and Themis sequentially with independent dataplanes/controllers.
  - The old combined P4 path has been removed to avoid signal mixing.
- `models/themis/p4/themis_l2_faultloc.p4`
  - Themis-only data plane, independent from MARS tables/registers.
- `models/themis/control/`
  - Themis-only control package and wrapper entrypoint.
- `mininet/run_topology_zoo_real.py`
  - Shared BMv2/Mininet orchestration for `--system mars|themis`.
  - `--p4-src`, `--mars-control`, `--themis-control`.
  - separated `mars_degraded_pairs` and `themis_degraded_pairs`.
  - controller-side reservoir threshold updates per epoch.
  - gap and byte thresholds written back to P4 registers.
  - dataplane report reader that exports per-pair telemetry summaries and resets MARS epoch counters after reads.
  - source/sink packet and byte counters generate one epoch-level MARS report for loss/throughput drop.
- MARS dataplane fields:
  - PathID/FlowID registers.
  - source/sink role counters.
  - gap, byte-count, queue-depth, source/sink delivery and report counters.
  - report suppression register to avoid repeated reports during one fault period.

VM validation:

```bash
cd ~/mars_themis_repro
p4c --target bmv2 --arch v1model models/mars/p4/mars_l2_faultloc.p4 -o build
p4c --target bmv2 --arch v1model models/themis/p4/themis_l2_faultloc.p4 -o build
sudo mn -c
sudo python3 models/mars/control/run_topology_zoo_real.py \
  --topology sanren \
  --hosts 8 \
  --active-pairs 8 \
  --trials 8 \
  --detection-mode dataplane
```

Run the two architectures together as independent sequential jobs:

```bash
sudo mn -c
runners/run_comparison_real.sh \
  --topology sanren \
  --hosts 8 \
  --active-pairs 8 \
  --trials 8 \
  --detection-mode dataplane
```

Completion check:

- output JSON contains `dataplane_reports.mars_pair_summary`.
- output JSON contains separated `mars_degraded_pairs`, `themis_degraded_pairs`, and total `degraded_pairs`.
- each MARS result contains `report_count`, `predicted_fault_type`, `expected_fault_type`.
- `mars_report_count` is lower than raw alert count when report suppression is active.
- Sanren 2-trial VM sanity after the split: MARS Top-3 1.0, mean rank 2.0, mean reports 1.0; pure delay still needs a dataplane latency signal.

## Stage 3: MARS Root-Cause Classification

Goal: evaluate not only where the fault is, but also what kind of fault it is.

Implemented artifacts:

- `src/faultloc/mars.py`
  - `classify_fault_signature`.
  - normalized classes: `delay/process-rate`, `drop`, `queue/congestion`, `microburst`, `ecmp imbalance`, `cut`.
- `tools/summarize_real_results.py`
  - exports `mars_predicted_fault_type`, `mars_expected_fault_type`, `mars_fault_type_match`.
- `tools/summarize_by_fault_type.py`
  - aggregates Top-k and type accuracy per injected fault kind.

Commands:

```bash
python3 tools/summarize_real_results.py results/topology_zoo_real_*.json \
  --trials-out results/real_trials.csv \
  --summary-out results/real_summary.csv

python3 tools/summarize_by_fault_type.py results/real_trials.csv \
  --out results/fault_type_breakdown.csv
```

Completion check:

- `results/fault_type_breakdown.csv` has one row per injected fault kind.
- new runs have nonzero `mars_fault_type_samples`.

## Stage 4: Themis Fixed-Model Path

Goal: stop evaluating Themis with online/template training and use fixed topology-specific models.

Implemented artifacts:

- `models/themis/p4/themis_l2_faultloc.p4`
  - Themis-only data plane, independent from MARS registers.
- `models/themis/control/`
  - Themis-only control package and wrapper entrypoint.
- `tools/build_themis_dataset.py`
  - extracts real trial features.
- `tools/train_themis_xgboost.py`
  - performs train/test split and can retrain deployment models on all rows.
- `tools/run_themis_pretrained_pipeline.sh`
  - wraps dataset build, 7:3 evaluation, and deployment model export.
- `mininet/run_topology_zoo_real.py`
  - `--themis-model xgboost-pretrained`.
  - `--themis-pretrained-dir`.
  - `--pfls-size`.

Commands:

```bash
tools/run_themis_pretrained_pipeline.sh \
  results/topology_zoo_real_sanren_*.json \
  results/topology_zoo_real_amres_*.json \
  results/topology_zoo_real_carnet_*.json

THEMIS_MODEL=xgboost-pretrained \
THEMIS_PRETRAINED_DIR=build/themis_xgboost_models \
THEMIS_FEATURE_MODE=windowed \
PFLS_SIZE=3 \
tools/run_scaled_real_experiments.sh sanity
```

Themis-only dataplane sanity:

```bash
sudo mn -c
sudo python3 models/themis/control/run_topology_zoo_real.py \
  --topology sanren \
  --hosts 8 \
  --active-pairs 8 \
  --trials 2 \
  --detection-mode dataplane \
  --themis-model centroid
```

Completion check:

- `results/themis_xgboost_pretrained_eval.json` reports train/test Top-1, Top-3 and mean rank.
- validation runs use `themis_model=xgboost-pretrained` and do not train inside `run_topology_zoo_real.py`.

Sanren 20 end-to-end command:

```bash
tools/run_sanren20_complete.sh
```

This command compiles the independent MARS/Themis P4 programs, runs MARS Sanren
20 trials, collects Themis windowed features from real trials, trains/evaluates
a pretrained XGBoost model with a 7:3 split, runs Themis Sanren 20 trials with
the fixed model, and writes `results/sanren20_summary.csv`,
`results/sanren20_trials.csv`, and `results/figures/sanren20_*.svg/html`.

Representative large-topology background command:

```bash
tools/start_large_topology_tmux.sh
```

Defaults:

```text
TOPOLOGIES="fattree_k4 spineleaf_8x24 wanmesh_64"
TRIALS=20
TRAIN_TRIALS=20
HOSTS=8
ACTIVE_PAIRS=8
```

The detached tmux job writes `results/large_topology_trials.csv`,
`results/large_topology_summary.csv`,
`results/themis_xgboost_large_topology_eval.json`, and
`results/figures/large_topology_*.svg/html`.

## Stage 5: Ablation Experiments

Goal: prove which modules are responsible for the observed behavior.

Implemented artifacts:

- `tools/run_mars_ablation.py`
  - full MARS vs static threshold.
  - with/without reservoir outlier penalty.
  - switch-only vs switch+link patterns.
  - SBFL vs frequency-only ranking.
- `tools/run_real_ablation_matrix.sh`
  - real BMv2/Mininet matrix for PFLS size, traffic coverage and host density.
- `tools/summarize_sensitivity.py`
  - aggregates matrix results by `traffic_pair_count`, `themis_pfls_size` or `hosts`.

Commands:

```bash
python3 tools/run_mars_ablation.py \
  --topologies mesh sanren amres carnet \
  --trials 30 \
  --out results/mars_ablation.csv

tools/run_real_ablation_matrix.sh pfls
tools/run_real_ablation_matrix.sh traffic
tools/run_real_ablation_matrix.sh hosts
```

After BMv2 runs:

```bash
python3 tools/summarize_real_results.py results/topology_zoo_real_*pfls*.json \
  --trials-out results/pfls_size_trials.csv \
  --summary-out results/pfls_size_summary_raw.csv
python3 tools/summarize_sensitivity.py results/pfls_size_summary_raw.csv \
  --group-by themis_pfls_size \
  --out results/pfls_size_sensitivity.csv

python3 tools/summarize_real_results.py results/topology_zoo_real_*h*_t*.json \
  --trials-out results/traffic_coverage_trials.csv \
  --summary-out results/traffic_coverage_summary_raw.csv
python3 tools/summarize_sensitivity.py results/traffic_coverage_summary_raw.csv \
  --group-by traffic_pair_count \
  --out results/traffic_coverage_sensitivity.csv
python3 tools/summarize_sensitivity.py results/traffic_coverage_summary_raw.csv \
  --group-by hosts \
  --out results/host_density_sensitivity.csv
```

Completion check:

- `results/mars_ablation.csv` exists.
- `results/pfls_size_sensitivity.csv`, `results/traffic_coverage_sensitivity.csv`, and `results/host_density_sensitivity.csv` exist after VM runs.

## Stage 6: Scale-Up Order

Run scale-up only after Stage 2-5 sanity checks pass.

Recommended order:

```bash
TOPOLOGIES=sanren TRIALS_BASE=100 tools/run_real_ablation_matrix.sh baseline
TOPOLOGIES=amres TRIALS_BASE=100 tools/run_real_ablation_matrix.sh baseline
TOPOLOGIES=carnet TRIALS_BASE=100 tools/run_real_ablation_matrix.sh baseline

TOPOLOGIES="fattree_k4 fattree_k6 spineleaf_8x24 wanmesh_64" \
REP_TRIALS=50 \
tools/run_real_ablation_matrix.sh representative

THEMIS_MODEL=xgboost-pretrained \
THEMIS_PRETRAINED_DIR=build/themis_xgboost_models \
tools/run_scaled_real_experiments.sh paper
```

Paper-scale target:

- Sanren: 1600 trials.
- Amres: 500 trials.
- Carnet: 440 trials.

## Stage 7: Figures

Implemented artifacts:

- `tools/topology_structure_metrics.py`
  - links, degree, leaf count, density, cycle rank, diameter, bridge count.
- `tools/plot_current_results.py`
  - accuracy, mean rank, latency, overhead, RTT signal.
  - fault-type breakdown.
  - MARS ablation.
  - PFLS, traffic and host sensitivity when their CSVs exist.
  - topology structure vs accuracy.

Commands:

```bash
python3 tools/topology_structure_metrics.py \
  --summary results/real_summary_h8_observed.csv \
  --out results/topology_structure_metrics.csv

python3 tools/summarize_by_fault_type.py results/real_trials_h8_observed.csv \
  --out results/fault_type_breakdown.csv

python3 tools/plot_current_results.py
```

Completion check:

- `results/figures/dashboard.html` opens and contains all generated SVGs.
- SVG XML parses cleanly.

## Stage 8: Report Structure

Use this order:

1. Reproduced architecture and execution environment.
2. Completed modules vs prototype substitutions.
3. MARS behavior by topology and root cause.
4. Themis PFLS failure modes and fixed-model results.
5. Topology structure sensitivity.
6. Data-plane overhead and localization latency.
7. Gap to strict paper reproduction.
