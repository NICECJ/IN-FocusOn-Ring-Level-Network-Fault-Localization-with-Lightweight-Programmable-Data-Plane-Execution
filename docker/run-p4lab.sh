#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE="${P4LAB_IMAGE:-p4lang/p4app:rc-2.0.0}"
PLATFORM="${P4LAB_PLATFORM:-linux/amd64}"

docker run --rm -it \
  --platform "${PLATFORM}" \
  --privileged \
  --name mars-themis-p4lab \
  --entrypoint /bin/bash \
  -v "${ROOT_DIR}:/workspace" \
  -w /workspace \
  "${IMAGE}"
