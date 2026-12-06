#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
exec "$here/replay.sh" "${1:?Pass the exact checkout.}" 78aaa65fe58c47f4094409b9fd74682a6b6d1274 dbae1797df97fc89c6035a7d9e66b486c9af86f2 e3b98d45348a7b7222b320075bc2f4287c257f87 "${2:?Pass a new output directory.}" "${3:-cover-final-only}"
