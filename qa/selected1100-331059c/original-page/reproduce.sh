#!/usr/bin/env bash
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
exec "$bundle/harness/replay.sh" "${1:?Pass the candidate checkout.}" \
  331059cb5862e6c28a9d94999e15cb4fdf378ad6 \
  f068c661a0a58ec83915406e36eb38b63badb4fb \
  6ff1e99614677786a2638de4f9c19b5ac4ffb541 \
  "${2:?Pass a new evidence directory.}" "${3:-continue-with-source-audit}"
