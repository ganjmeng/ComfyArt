#!/usr/bin/env bash
set -euo pipefail
repo=$(realpath "$1")
output=$(realpath -m "$2")
test_root=$(cd "$(dirname "$0")" && pwd)
python_bin=$(command -v "${COMFYART_TEST_PYTHON:-python3}")
stage=$(mktemp -d "${TMPDIR:-/tmp}/comfyart-view-contract.XXXXXX")
trap 'rm -r -- "$stage"' EXIT
mkdir "$stage/home"
mkdir -p "$(dirname "$output")"
cd "$repo"
env -i PATH="$PATH" HOME="$stage/home" TMPDIR="$stage" GATE=1 \
  COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH="$PWD/tests:$PWD:$PWD/..${COMFYART_TEST_EXTRA_PATH:+:$COMFYART_TEST_EXTRA_PATH}" \
  "$python_bin" -m pytest -c "$PWD/pyproject.toml" -q -p conftest -p no:cacheprovider \
  --tb=short --basetemp="$stage/pytest" --junitxml="$output" "$test_root/test_usage_projection_contract.py"
