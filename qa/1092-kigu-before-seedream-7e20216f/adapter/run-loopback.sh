#!/usr/bin/env bash
set -euo pipefail
umask 077

out=$(cd "$(dirname "$0")" && pwd -P)
scratch=$(dirname "$out")
repo=${KIGU_TEST_REPO:-"$scratch/comfyart-1092-kigu-after-one-shot/ComfyArt"}
python=${KIGU_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}
source=${KIGU_TEST_SOURCE:-"$scratch/comfyart-1092-kigu-after-clean-scene/live-after-01/supplier-original.jpg"}
guard="$scratch/comfyart-1092-replay/publish-cc6/loopback.c"
paths="$repo/tests:$repo:$repo/..:$out:$scratch/comfyart-1109-sona-official-quote:$scratch/comfyart-1096-one-job-dry"
temp=$(mktemp -d /tmp/comfyart-kigu-before-fence-test.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
cc -Wall -Wextra -shared -fPIC "$guard" -o "$temp/loopback.so" -ldl
mkdir "$temp/home"

cd "$repo"
env -i PATH="$PATH" HOME="$temp/home" TMPDIR="$temp" PYTHONDONTWRITEBYTECODE=1 \
  GATE=1 LD_PRELOAD="$temp/loopback.so" PYTHONPATH="$paths" COMFYART_SKIP_NODE_TESTS=1 \
  KIGU_TEST_SOURCE="$source" GIT_NO_LAZY_FETCH=1 \
  "$python" -B -m pytest -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider \
  --basetemp="$temp/pytest" -q --tb=short --junitxml="$out/transport.xml" "$out/test_before_transport.py" \
  2>&1 | tee "$out/transport.log"
