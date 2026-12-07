#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
scratch=$(dirname "$here")
export BEFORE_AFTER_CHECKOUT="${BEFORE_AFTER_CHECKOUT:-$scratch/comfyart-shared-exact-image-edit/draft/ComfyArt}"
export BEFORE_AFTER_HARNESS="${BEFORE_AFTER_HARNESS:-$scratch/comfyart-1092-upload-replay}"
export BEFORE_AFTER_SOURCE="${BEFORE_AFTER_SOURCE:-$scratch/comfyart-1092-kigu-after-clean-scene/live-after-01/supplier-original.jpg}"
export BEFORE_AFTER_QA_PYTHON="${BEFORE_AFTER_QA_PYTHON:-/workspace/.comfyart-test/bin/python}"
export BEFORE_AFTER_TEST_PYTHONPATH="${BEFORE_AFTER_TEST_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}"
export BEFORE_AFTER_TRANSPORT_DIR="${BEFORE_AFTER_TRANSPORT_DIR:-$scratch/comfyart-1092-kigu-before-transport}"
export BEFORE_AFTER_QUOTE_GUARD_DIR="${BEFORE_AFTER_QUOTE_GUARD_DIR:-$scratch/comfyart-1109-sona-official-quote}"
export BEFORE_AFTER_RELEASE_HELPER_DIR="${BEFORE_AFTER_RELEASE_HELPER_DIR:-$scratch/comfyart-1092-kigu-after-clean-scene/release-fixture}"
export BEFORE_AFTER_JOB_GUARD_DIR="${BEFORE_AFTER_JOB_GUARD_DIR:-$scratch/comfyart-1096-one-job-dry}"
export BEFORE_AFTER_REHEARSAL="${BEFORE_AFTER_REHEARSAL:-$here/dry-fenced-02/evidence.json}"
exec "$here/quote-fixture/run-official-cancel.sh" "$@"
