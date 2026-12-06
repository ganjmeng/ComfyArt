#!/usr/bin/env bash
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
exec "$bundle/harness/replay.sh" "${1:?Pass the candidate checkout.}" \
  e3d773994beb8dd7889cc2e057bb40c83b20ebf7 \
  744158f0d6de2e7f5549f95b48964b12f419ee25 \
  6ff1e99614677786a2638de4f9c19b5ac4ffb541 \
  "${2:?Pass a new evidence directory.}" "${3:-wrong-quote}"
