#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
mode=${1:?Specify --dry or --official}
out=$(realpath -m "${2:?Fresh evidence directory}")
case "$mode" in
  --dry) price_mode=dry ;;
  --official) price_mode=official; [[ $(basename "$out") == official-01 ]] ;;
  *) exit 2 ;;
esac
[[ $# == 2 ]]
export BEFORE_AFTER_SCENARIO=$(realpath -e "${BEFORE_AFTER_SCENARIO:-$here/scenario-seedream-a83c6eb0.json}")
transport=$(realpath -e "${BEFORE_AFTER_TRANSPORT_DIR:?Directory containing before_transport.py}")
quote_guard=$(realpath -e "${BEFORE_AFTER_QUOTE_GUARD_DIR:?Directory containing quote_transport.py}")
release_helper=$(realpath -e "${BEFORE_AFTER_RELEASE_HELPER_DIR:?Directory containing released_one_image.py}")
job_guard=$(realpath -e "${BEFORE_AFTER_JOB_GUARD_DIR:?Directory containing one_image_fence.py}")
export BEFORE_AFTER_TEST_PYTHONPATH="$transport:$quote_guard:$release_helper:$job_guard${BEFORE_AFTER_TEST_PYTHONPATH:+:$BEFORE_AFTER_TEST_PYTHONPATH}"
export BEFORE_AFTER_ACTION=cancel BEFORE_AFTER_PRICE_FENCE_MODE="$price_mode"
if [[ "$price_mode" == official ]]; then
  scenario_sha=$(sha256sum "$BEFORE_AFTER_SCENARIO")
  scenario_sha=${scenario_sha%% *}
  export BEFORE_AFTER_PRICE_MARKER="$here/reserved-official-$scenario_sha.json"
else
  export BEFORE_AFTER_PRICE_MARKER="$out/reserved-dry-price.json"
fi
exec "$here/run.sh" "$out"
