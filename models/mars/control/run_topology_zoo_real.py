#!/usr/bin/env python3
"""MARS-only entrypoint for the shared Topology Zoo BMv2 runner."""

from __future__ import annotations

import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RUNNER = ROOT / "mininet" / "run_topology_zoo_real.py"
P4_SRC = ROOT / "models" / "mars" / "p4" / "mars_l2_faultloc.p4"


def main() -> None:
    args = [
        sys.executable,
        str(RUNNER),
        "--system",
        "mars",
        "--p4-src",
        str(P4_SRC),
        "--mars-control",
        str(ROOT / "models" / "mars" / "control" / "mars.py"),
    ] + sys.argv[1:]
    os.execv(sys.executable, args)


if __name__ == "__main__":
    main()
