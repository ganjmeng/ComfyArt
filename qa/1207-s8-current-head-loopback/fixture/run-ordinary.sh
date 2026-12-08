#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?A clean candidate checkout is required}")
out=$(realpath -m "${2:?A fresh output directory is required}")
python=$(command -v "${S8_TEST_PYTHON:-python3}")
head=$(git -C "$repo" rev-parse HEAD)
case "$head" in
  3a62f27198dc8a2e842eddba395b0ca5c03600c6|34de1ae74926781f3b4f3d6aa8f0b877df4150bd) ;;
  *) printf '%s\n' 'Checkout one of the two documented candidates first.' >&2; exit 2 ;;
esac
test -z "$(git -C "$repo" status --porcelain)"
test ! -e "$out"
test "$(git -C "$repo" rev-parse HEAD:dist)" = 74d0b8fd4e5b19d719248280999ebab5097191b7

scratch=$(mktemp -d /tmp/ca1207-ordinary-XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
mkdir "$scratch/home" "$out"
cc -shared -fPIC -O2 "$here/loopback.c" -o "$scratch/loopback.so" -ldl
cd "$repo"
git rev-parse HEAD 'HEAD^{tree}' HEAD:dist > "$out/pins.txt"
env -i PATH="$PATH" HOME="$scratch/home" TMPDIR="$scratch" LANG=C.UTF-8 GATE=1 \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 LD_PRELOAD="$scratch/loopback.so" \
  HEARTBEAT_TRACE="$out/heartbeat.jsonl" \
  PYTHONPATH="$repo:$repo/..:$here${S8_TEST_PYTHONPATH:+:$S8_TEST_PYTHONPATH}" \
  "$python" -m pytest -q -p no:cacheprovider --color=no --tb=short \
    --basetemp="$scratch/pytest" --junitxml="$out/ordinary.xml" -p heartbeat_observed \
    tests/test_paid_gen_guard.py::test_s8_replay_claude_code_fifth_paid_submit_is_zero \
    tests/test_agent_budget_391_el.py::test_long_call_over_60s_keeps_the_lease \
    tests/test_mcp_paid_guard_730.py tests/test_external_agent_238.py \
    2>&1 | tee "$out/pytest.log"
