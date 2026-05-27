#!/usr/bin/env python3
"""Themis-only entrypoint for the shared Topology Zoo BMv2 runner."""

from __future__ import annotations

import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RUNNER = ROOT / "mininet" / "run_topology_zoo_real.py"
P4_SRC = ROOT / "models" / "themis" / "p4" / "themis_l2_faultloc.p4"


def main() -> None:
    args = [
        sys.executable,
        str(RUNNER),
        "--system",
        "themis",
        "--p4-src",
        str(P4_SRC),
        "--themis-control",
        str(ROOT / "models" / "themis" / "control" / "themis.py"),
        "--themis-optional-control",
        str(ROOT / "models" / "themis" / "control" / "optional_models.py"),
    ] + sys.argv[1:]
    os.execv(sys.executable, args)


if __name__ == "__main__":
    main()
