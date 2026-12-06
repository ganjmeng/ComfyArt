#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
exec "$here/replay.sh" "${1:?Pass the exact checkout.}" 93f1752eba0ffb91e49ab22fdbc535d03add2746 0c3b7d69216f3c7d0a918742877bfd2c6e2d12f5 e3b98d45348a7b7222b320075bc2f4287c257f87 "${2:?Pass a new output directory.}" "${3:-mixed}"
