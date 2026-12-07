#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
root=$(dirname "$here")
checkout=$(realpath -e "${CLOTHING_CHECKOUT:?Provide the exact product checkout}")
checkout_parent=$(dirname "$checkout")
out=$(realpath -m "${1:?Provide a fresh output directory}")
archive=$(realpath -e "${CLOTHING_REVIEW_ASSETS:?Provide the review archive}")
shared="$archive/qa/product-packaging-native-befc01b/fixture"
reference=$(realpath -e "${CLOTHING_REFERENCES:?Provide the frozen #39 inputs directory}")
historical=$(realpath -e "${CLOTHING_HISTORICAL:?Provide the archived #39 output directory}")
python_bin=$(command -v "${CLOTHING_QA_PYTHON:-python3}")
extra=${CLOTHING_TEST_PYTHONPATH:-}
cd "$checkout"
"$python_bin" - "$here/pins.json" <<'PY_PINS'
import json, subprocess, sys
with open(sys.argv[1], encoding='utf-8') as fh:
    expected = json.load(fh)
actual = subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines()
if actual != [expected[key] for key in ('head', 'tree', 'dist')]:
    raise SystemExit('Checkout does not match the evidence pins.')
PY_PINS
[[ ! -e "$out" && -z $(git status --porcelain) && "$out/" != "$checkout/"* ]]
mkdir -m700 "$out"
tmp=$(mktemp -d /tmp/ca1196.XXXXXX)
scenario=${CLOTHING_QA_SCENARIO:-replay}
[[ "$scenario" == replay || "$scenario" == mobile ]]
trap 'rm -r -- "$tmp"' EXIT
mkdir -m700 "$tmp/home"
cc -Wall -Wextra -shared -fPIC -o "$tmp/loopback.so" "$shared/loopback.c" -ldl
env -i HOME="$tmp/home" TMPDIR="$tmp" PATH="$PATH" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  PACKAGING_QA_OUT="$out" COMFYART_REFERENCE_ORDER_SHOTS="$out" CLOTHING_CHECKOUT="$checkout" CLOTHING_REFERENCES="$reference" CLOTHING_HISTORICAL="$historical" \
  PYTHONPATH="$checkout:$checkout_parent:$checkout/tests:$shared${extra:+:$extra}" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/$scenario.py" 2>&1 | tee "$out/browser.log"
[[ -z $(git status --porcelain) ]]
