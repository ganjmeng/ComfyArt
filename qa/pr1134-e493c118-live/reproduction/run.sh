#!/usr/bin/env bash
set -euo pipefail
umask 077
mode=${1:?Use dry or live}
case "$mode" in dry|live) ;; *) exit 64 ;; esac
root=$(cd "$(dirname "$0")" && pwd)
shared=/workspace/scratch/comfyart-1138-authorized-replay/reproduction-361578e
output=$(realpath -m "${AURA_OUT:?Provide an unused output folder}")
test ! -e "$output"
git diff --quiet && git diff --cached --quiet
python - "$root/CASE.json" <<'PY'
import json,subprocess,sys
c=json.load(open(sys.argv[1]))
assert subprocess.check_output(['git','rev-parse','HEAD','HEAD^{tree}','HEAD:dist'],text=True).splitlines()==[c[k] for k in ('head','tree','dist')]
PY
alias_test=tests/test_1134_authorized_cover.py
test ! -e "$alias_test" && test ! -L "$alias_test"
mkdir -m 700 -p "$output/home"
ln -s "$root/cover.py" "$alias_test"
trap 'test ! -L "$alias_test" || unlink "$alias_test"' EXIT
qa_python=/workspace/.comfyart-test/bin/python
extra=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages
root_python="$PWD:$PWD/..:$root:$shared:$extra"
args=(-m pytest -q --tb=short -o "cache_dir=$output/cache" --basetemp="$output/pytest" --junitxml="$output/browser.xml")
if [[ "$mode" == dry ]]; then
    dry_test=test_cover_dry
    if [[ -n "${AURA_CONTINUATION_DIR:-}" ]]; then dry_test=test_cover_restore_dry; fi
    cc -shared -fPIC "$shared/loopback.c" -o "$output/loopback.so" -ldl
    env -i HOME="$output/home" PATH="$PATH" PYTHONPATH="$root_python" GATE=1 LD_PRELOAD="$output/loopback.so" \
        AURA_CONTINUATION_DIR="${AURA_CONTINUATION_DIR:-}" POSTER_MODE=dry POSTER_QA_OUT="$output" PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
        "$qa_python" "${args[@]}" "$alias_test::$dry_test" "$alias_test::test_submit_guard" "$alias_test::test_quote_schema" 2>&1 | tee "$output/browser.log"
else
    test "${AURA_LIVE_AUTHORIZED:-}" = yes
    test -r "$root/free-official-price.json" && test ! -e "$root/cover-media-attempted.json"
    test -r "${AURA_DRY_EVIDENCE:?Preflight evidence required}"
    test -r /workspace/.comfyart-private/providers.env
    set -a
    . /workspace/.comfyart-private/providers.env
    set +a
    unset GATE LD_PRELOAD WAVESPEED_BASE_URL COMFYART_LOCAL_LLM_API_KEY COMFYART_LLM_USD_GATE POSTER_PRIOR_MEDIA_USD
    export POSTER_PRIOR_PLANNER_USD="${AURA_CARRIED_PLANNER_USD:-0}"
    export HOME="$output/home" PYTHONPATH="$root_python" POSTER_MODE=live POSTER_QA_OUT="$output"
    export POSTER_CASE_MAX_USD="${AURA_CASE_MAX_USD:?Use the existing approved case maximum}" POSTER_MEDIA_RESERVE_USD="${AURA_MEDIA_QUOTE_USD:?Use the pinned official quote}"
    export PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1
    "$qa_python" "${args[@]}" "$alias_test::test_cover_live" 2>&1 |
        "$qa_python" -u -c 'import os,re,sys
for line in sys.stdin:
    for key in ("WAVESPEED_API_KEY","DEEPSEEK_API_KEY","REPLICATE_API_TOKEN"):
        secret=os.environ.get(key)
        if secret:
            line=line.replace(secret,"[redacted]")
    print(re.sub(r"(https?://[^\s\x27\x22]+?)\?[^\s\x27\x22]+",r"\1?[redacted]",line),end="",flush=True)' |
        tee "$output/browser.log"
fi
