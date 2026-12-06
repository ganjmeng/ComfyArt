#!/usr/bin/env bash
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
exec "$bundle/harness/replay.sh" "${1:?Pass the candidate checkout.}" \
  b3d848b0fc1c0135c50cb6928886a4a05e7b8baf \
  b23318c91d6745eaf1b7140f46c5c82a7a9f12e7 \
  6ff1e99614677786a2638de4f9c19b5ac4ffb541 \
  "${2:?Pass a new evidence directory.}" continue-before-placement
