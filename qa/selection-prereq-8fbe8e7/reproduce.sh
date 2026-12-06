#!/usr/bin/env bash
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
exec "$bundle/harness/replay.sh" "${1:?Pass the candidate checkout.}" \
  8fbe8e7a251e0337fbb165ef5e14750d580ad4b8 \
  5a7592ea38edc2daf9cb9637f2ca90cbc9836497 \
  6ff1e99614677786a2638de4f9c19b5ac4ffb541 \
  "${2:?Pass a new evidence directory.}" continue-stale
