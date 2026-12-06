#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
exec "$here/replay.sh" "${1:?Pass the exact checkout.}" 1ac6ab3ea79bc137164fe044fe19b1b42c06b48c ce61a3b274ff1ff46643508b428400cf62441c40 265c7e2ad9733cd548c2b21b674b45ce534a54a4 "${2:?Pass a new output directory.}" "${3:-frozen}"
