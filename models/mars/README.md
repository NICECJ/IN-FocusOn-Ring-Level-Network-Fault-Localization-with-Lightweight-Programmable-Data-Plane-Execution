# MARS Model Folder

This folder contains MARS-specific artifacts only.

- `p4/mars_l2_faultloc.p4`: MARS-only BMv2/v1model data plane.
- `control/mars.py`: MARS control-plane anomaly detection, SBFL ranking and signature logic.
- `control/graph.py`: local graph helper required by the MARS control package.
- `control/run_topology_zoo_real.py`: model-specific wrapper for the shared real-experiment runner.

Results remain outside the model folder under `results/`.
