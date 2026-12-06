#!/usr/bin/env bash
set -euo pipefail
umask 077
mode=${1:?Use dry or live}
case "$mode" in dry|live) ;; *) exit 64 ;; esac
root=$(cd "$(dirname "$0")" && pwd)
output=$(realpath -m "${POSTER_QA_OUT:?Provide a fresh output folder for this attempt}")
test ! -e "$output"
test -r "${POSTER_PAID_STILL_DIR:?Use the original paid still run}/verified-still-lineage.json"
for phase in HEAD 'HEAD^{tree}' 'HEAD:dist'; do
  test -n "$(git rev-parse "$phase")"
done
git diff --quiet && git diff --cached --quiet
python - "$root/CASE.json" <<'PY'
import json,subprocess,sys
c=json.load(open(sys.argv[1]))
assert subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"],text=True).splitlines()==[c[k] for k in ("head","tree","dist")]
PY
alias_test=tests/test_1138_authorized_video_recovery.py
test ! -e "$alias_test" && test ! -L "$alias_test"
mkdir -m 700 -p "$output/home"
ln -s "$root/recover.py" "$alias_test"
trap 'test ! -L "$alias_test" || unlink "$alias_test"' EXIT
qa_python=/workspace/.comfyart-test/bin/python
extra=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages
root_python="$PWD:$PWD/..:$root:$extra"
if [[ "$mode" == dry ]]; then
    cc -shared -fPIC "$root/loopback.c" -o "$output/loopback.so" -ldl
    env -i HOME="$output/home" PATH="$PATH" PYTHONPATH="$root_python" GATE=1 LD_PRELOAD="$output/loopback.so" \
        POSTER_MODE=dry POSTER_PAID_STILL_DIR="$POSTER_PAID_STILL_DIR" POSTER_SECONDS="${POSTER_SECONDS:-6}" POSTER_QA_OUT="$output" PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
        "$qa_python" -m pytest -q --tb=short "$alias_test::test_recovery_preflight" \
        -o "cache_dir=$output/cache" --basetemp="$output/pytest" --junitxml="$output/browser.xml" 2>&1 | tee "$output/browser.log"
else
    test "${POSTER_LIVE_AUTHORIZED:-}" = yes
    test -r /workspace/.comfyart-private/providers.env
    set -a
    . /workspace/.comfyart-private/providers.env
    set +a
    unset GATE LD_PRELOAD WAVESPEED_BASE_URL COMFYART_LOCAL_LLM_API_KEY COMFYART_LLM_USD_GATE
    export HOME="$output/home" PYTHONPATH="$root_python" POSTER_MODE=live POSTER_QA_OUT="$output"
    export PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1
    "$qa_python" -m pytest -q --tb=short "$alias_test::test_recovery_live" \
        -o "cache_dir=$output/cache" --basetemp="$output/pytest" 2>&1 |
        "$qa_python" -u -c 'import os,re,sys
for line in sys.stdin:
    for key in ("WAVESPEED_API_KEY","DEEPSEEK_API_KEY","REPLICATE_API_TOKEN"):
        secret=os.environ.get(key)
        if secret:
            line=line.replace(secret,"[redacted]")
    print(re.sub(r"(https?://[^\s\x27\x22]+?)\?[^\s\x27\x22]+",r"\1?[redacted]",line),end="",flush=True)' |
        tee "$output/browser.log"
fi
