#!/usr/bin/env bash
set -euo pipefail
umask 077

fixtures=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?ComfyArt candidate checkout}")
out=$(realpath -m "${2:?New evidence directory}")
python=${COMFYART_QA_PYTHON:-/workspace/.comfyart-test/bin/python}
chromium=${COMFYART_QA_CHROMIUM:-/usr/bin/chromium}
extra=${COMFYART_QA_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}
export GIT_NO_LAZY_FETCH=1
cd "$repo"
[[ ! -e "$out" && "$out/" != "$repo/"* ]]
[[ $(git rev-parse 'HEAD^{tree}') == 8521cfa91483556c49bc57a5387479e7e59aa534 ]]
[[ $(git rev-parse HEAD:dist) == 74d0b8fd4e5b19d719248280999ebab5097191b7 ]]
[[ -z $(git status --porcelain) ]]
mkdir "$out"
git rev-parse HEAD 'HEAD^{tree}' HEAD:dist HEAD^ > "$out/pins.txt"
tmp=$(mktemp -d /tmp/ca-shared-confirm-stop.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
cc -shared -fPIC "$fixtures/loopback.c" -o "$tmp/loopback.so" -ldl

s8=tests/test_paid_gen_guard.py::test_s8_replay_claude_code_fifth_paid_submit_is_zero
lease=tests/test_agent_budget_391_el.py::test_long_call_over_60s_keeps_the_lease
run_case() (
  name=$1
  shift
  mkdir "$tmp/$name" "$tmp/$name/home"
  env -i PATH="$PATH" HOME="$tmp/$name/home" TMPDIR="$tmp/$name" LANG=C.UTF-8 \
    GATE=1 COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    LD_PRELOAD="$tmp/loopback.so" POSTER_CHROMIUM="$chromium" EXPLICIT_QUOTE_OUT="$out" \
    HEARTBEAT_TRACE="$out/heartbeat.jsonl" COMFYART_PAID_CAP_TRACE="$out/controlled-admission.jsonl" \
    PYTHONPATH="$fixtures:$repo:$repo/..:$repo/tests:$extra" \
    "$python" -B "$@" -q -p no:cacheprovider --tb=short --color=no \
      --basetemp="$tmp/$name/pytest" --junitxml="$out/$name.xml" 2>&1 | tee "$out/$name.log"
)

run_native() {
  run_case native "$fixtures/playwright-replay.py" -p conftest -c "$repo/pyproject.toml" \
    "$fixtures/test_native_explicit_quote.py"
}
if [[ ${3:-all} == native ]]; then
  run_native
  exit
fi

result=0
run_case focused "$fixtures/sync-chromium.py" \
  tests/test_explicit_quote_1213.py tests/test_plan_quote_235.py tests/test_plan_quote_card_235.py \
  tests/test_plan_quote_zero_904.py tests/test_quote_awaiting_418.py tests/test_quote_resubmit_1144.py \
  tests/test_requote_and_void_1027.py tests/test_single_gen_confirm_418.py || result=1
run_case stopping -m pytest -p paid_cap_interleave "$s8" || result=1
run_case waiting -m pytest -p heartbeat_observed \
  "$s8" "$lease" tests/test_mcp_paid_guard_730.py tests/test_external_agent_238.py || result=1
run_native || result=1
exit "$result"
