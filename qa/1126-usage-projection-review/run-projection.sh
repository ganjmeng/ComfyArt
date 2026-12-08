#!/usr/bin/env bash
set -eu
repo=$1
name=$2
test_root=$(cd "$(dirname "$0")" && pwd)
stage=$(mktemp -d /tmp/comfyart-view-contract.XXXXXX)
trap 'rm -r -- "$stage"' EXIT
mkdir "$stage/home"
cd "$repo"
env -i PATH="$PATH" HOME="$stage/home" TMPDIR="$stage" GATE=1 COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/tests:$PWD:$PWD/..:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" /workspace/.comfyart-test/bin/python -m pytest -c "$PWD/pyproject.toml" -q -p conftest -p no:cacheprovider --tb=short --basetemp="$stage/pytest" --junitxml="$test_root/$name.xml" "$test_root/test_usage_projection_contract.py"
