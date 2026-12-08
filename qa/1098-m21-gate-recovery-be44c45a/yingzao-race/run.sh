#!/usr/bin/env bash
set -euo pipefail

[[ $# == 3 ]] || { printf 'Usage: bash run.sh CHECKOUT PINS_FILE NEW_OUTPUT_DIR\n' >&2; exit 2; }
fixture=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "$1")
pins=$(realpath -e "$2")
out=$(realpath -m "$3")
python=${NOTICE_PYTHON:-$(command -v python3)}
chromium=${NOTICE_CHROMIUM:-$(command -v chromium)}
extra=${NOTICE_PYTHONPATH:-}
[[ -x "$python" && -x "$chromium" && ! -e "$out" && -f "$repo/dist/index.html" ]]

cd "$repo"
export GIT_NO_LAZY_FETCH=1
git diff --quiet --no-ext-diff
git diff --cached --quiet --no-ext-diff
diff -u "$pins" <(git rev-parse HEAD 'HEAD^{tree}' HEAD:dist)
installed_test=tests/test_notice_replay_local.py
[[ ! -e "$installed_test" ]]
mkdir -p -m 700 "$out"
temp=$(mktemp -d /tmp/comfyart-notice-offline.XXXXXX)
trap 'rm -f -- "$installed_test"; rm -r -- "$temp"' EXIT
mkdir -m 700 "$temp/home"
cp -- "$fixture/test_delayed_skill_link.py" "$installed_test"
cc -shared -fPIC -O2 "$fixture/loopback.c" -o "$temp/loopback.so" -ldl

env -i PATH="$PATH" HOME="$temp/home" LANG=C.UTF-8 TMPDIR="$temp" \
  GATE=1 LD_PRELOAD="$temp/loopback.so" PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  COMFYART_SKIP_KEY_CHECK=1 NOTICE_REVIEW_OUT="$out" NOTICE_CHROMIUM="$chromium" \
  PYTHONPATH="$repo:$repo/..:$repo/tests:$fixture${extra:+:$extra}" \
  "$python" -B -m pytest -c pyproject.toml -p chromium_bridge -p no:cacheprovider \
  -q --tb=short --basetemp="$temp/pytest" --junitxml="$out/e2e.xml" \
  'tests/test_e2e_regression_644.py::test_hidden_skill_notice_clear_of_brand_kit_button[en-light]' \
  "$installed_test" 2>&1 | tee "$out/e2e.log"
