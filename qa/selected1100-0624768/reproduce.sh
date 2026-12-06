#!/usr/bin/env bash
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
exec "$bundle/harness/replay.sh" "${1:?Pass the candidate checkout.}" \
  0624768c639b3a3e3aba64af0a9d35949f716674 \
  9ddad7e1a0af4b81de4cfa0040b9ede82415f8ed \
  6ff1e99614677786a2638de4f9c19b5ac4ffb541 \
  "${2:?Pass a new evidence directory.}" "${3:-wrong-quote}"
