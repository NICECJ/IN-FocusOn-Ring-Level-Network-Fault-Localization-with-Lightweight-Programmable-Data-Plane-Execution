# Full Paper Replication Checklist

This checklist tracks the gap between the current BMv2/Mininet prototype and a strict reproduction of MARS and Themis.

## MARS

| Component | Paper requirement | Current status | Next implementation step |
| --- | --- | --- | --- |
| Source switch | Count packets per flow/epoch; insert PathID; periodically insert INT telemetry header | Improved prototype: PathID/FlowID tables, source role table, source epoch counters and MARS header insertion with source timestamp exist in MARS-only P4 | Add telemetry sampling-rate knob |
| All switches | Update PathID and telemetry metadata; detect anomalies at every switch; rate-limit notifications | Improved prototype: gap, byte-count, latency, source/sink delivery, queue-depth, report suppression and raw/report split exist | Calibrate thresholds with Sanren 20 and then Amres/Carnet sanity |
| Sink switch | Record packet count/packet size by PathID/FlowID; extract INT telemetry; remove INT header | Improved prototype: sink role table records sink packet/byte counters, computes latency and strips MARS header before host delivery | Add richer INT field extraction beyond source timestamp |
| Anomaly detection | Flexible reservoir, theta = median + 3 sigma, alpha = exp(-co) outlier penalty | Improved prototype: controller reservoir updates gap/byte/queue/loss baselines, resets epoch counters after reads, and writes thresholds back per epoch | Continue Sanren 8/20-trial sanity before scaled runs |
| Control-plane RCA | FSM + SBFL + culprit merge + signature matching | Improved prototype: SBFL/frequency ablation, telemetry-backed signature labels and fault-type metrics exist | Calibrate signatures with new dataplane trials |
| Evaluation | Tofino + BMv2 fat-tree, micro-burst, ECMP imbalance, process rate decrease, switch delay/drop | Partial: BMv2 delay/drop/queue/cut | Add microburst, ECMP imbalance, process-rate decrease scenarios |

## Themis

| Component | Paper requirement | Current status | Next implementation step |
| --- | --- | --- | --- |
| Monitor selection | Greedy progressive selection | Implemented | Add paper parameter presets: Sanren 3, Amres 5, Carnet 10 monitors |
| Packet header | src_id, dst_id, warn_mark, probe_mark | Implemented in Themis-only P4 | Add digest/packet-in for warning reports |
| Packet-level features | SYN, FIN, retransmission, gap, packet count, CWND-like feature | Partial: gap/probe/warn counters | Add TCP parsing and feature registers |
| Source-destination features | Windowed features indexed by V^2 * Wid + src_id * V + dst_id | Partial: src/dst registers, no window ring | Add W windows and Wlen presets |
| Flow-level features | CRC32 five-tuple hash, flow registers, reset on FIN | Not complete | Add IPv4/TCP parser, hash, flow feature registers |
| Big Flow Detector | GRU teacher distilled via Mousika; 1216 entries | Not complete | Approximate with exported decision-tree/match-action table |
| Failure Detector | Binary decision trees / in-network classifier; warning digest | Partial: calibrated threshold warning register with one warning per pair/epoch | Add table-driven classifier and digest/register report |
| PFLS | XGBoost control-plane locator, train/test split 7:3 | Improved prototype: real-trial dataset builder, 7:3 evaluator, deployment retrain and pretrained fixed-model loading exist | Scale topology-specific training rows before paper-size evaluation |
| Active probe | probe_mark packet-in/packet-out digest for PFLS candidates | Partial: raw probe sender added, register confirmation still under debug | Fix raw probe path and count candidate-link endpoint registers |
| Evaluation | Sanren 1600, Amres 500, Carnet 440, PPBP iperf flows | Partial: Sanren 100, Amres 60, Carnet 50 | Run scaled jobs after pretrained model and features are ready |

## Current Verified Artifacts

- `models/mars/p4/mars_l2_faultloc.p4`: MARS-only BMv2 program; compiles in VM.
- `models/themis/p4/themis_l2_faultloc.p4`: Themis-only BMv2 program; compiles in VM.
- `models/mars/control/*` and `models/themis/control/*`: model-specific control packages used by wrapper entrypoints.
- `mininet/run_topology_zoo_real.py`: supports `--system mars|themis`, `--p4-src`, model-specific control modules, and `--detection-mode observed|dataplane`.
- `runners/run_comparison_real.sh`: runs MARS then Themis sequentially for side-by-side comparison without a combined P4 program.
- `tools/build_themis_dataset.py`: extracts Themis topology-level training rows from real JSON trials.
- `tools/train_themis_xgboost.py`: train/test XGBoost evaluation.
- `tools/export_xgboost_p4_rules.py`: exports Q16 tree rules and P4 table skeleton.
- `tools/run_scaled_real_experiments.sh`: paper-scale run wrapper.

## Immediate Blocking Items

1. Packet-level active probe currently sends raw packets but probe registers did not increment in the last check. Keep RTT confirmation enabled until raw probe confirmation is fixed.
2. Current Themis XGBoost online mode trains from template features, not enough for paper-level accuracy. Use offline pretrained models via `tools/run_themis_pretrained_pipeline.sh`.
3. Pure delay/process-rate now has a MARS header source timestamp and sink-side latency register/report. A guarded controller RTT fallback remains for BMv2/netem cases where per-switch timestamp behavior hides link delay.
