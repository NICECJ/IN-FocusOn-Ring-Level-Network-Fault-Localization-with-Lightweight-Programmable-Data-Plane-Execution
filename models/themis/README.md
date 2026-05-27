# Themis Architecture Split

This folder contains the Themis-specific data-plane and control-plane files.

- `p4/themis_l2_faultloc.p4`: Themis-only BMv2/v1model program with source-destination counters, windowed features, warning/detection registers, and active-probe counters.
- `control/themis.py`: Themis PFLS/control-plane model code copied into the model-specific folder.
- `control/optional_models.py`: Optional XGBoost/pretrained model loader used by Themis.
- `control/graph.py`: local graph helper required by the Themis control package.
- `control/run_topology_zoo_real.py`: Themis-only wrapper for the shared Mininet runner.

The shared runner now compiles a per-topology Themis BMv2 variant under `build/generated_p4/` so that `W` and the window shift match the topology preset more closely. Window length is rounded to the nearest power-of-two microsecond interval because the current BMv2 `p4c` target does not accept the paper's runtime `ingress_global_timestamp / Wlen % W` form directly.

The shared runner and result files remain at repository level:

- `mininet/run_topology_zoo_real.py`
- `results/`
