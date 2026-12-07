#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Provide exact candidate checkout}")
shared=$(realpath -e "${2:?Provide common loopback fixture directory}")
case_file=$(realpath -e "${3:?Provide frozen CASE.json}")
pin=$(realpath -e "${4:?Provide exact candidate pin}")
out=$(realpath -m "${5:?Provide fresh output directory}")
python_bin=$(command -v "${PORTRAIT_PROBE_QA_PYTHON:-python3}")
extra=${PORTRAIT_PROBE_TEST_PYTHONPATH:-}
auth_file=$(realpath -e "${PORTRAIT_PROBE_PROVIDER_STORE:?Provide a protected env file for both providers}")
[[ ! -e "$out" && -z $(git -C "$checkout" status --porcelain) && ${PORTRAIT_PROBE_OFFICIAL_PLANNING:-} == yes ]]
mkdir -m 700 "$out"
tmp=$(mktemp -d /tmp/comfyart-31-quote.XXXXXX)
broker_pid=
trap 'if [[ -n $broker_pid ]]; then kill "$broker_pid" 2>/dev/null || true; wait "$broker_pid" 2>/dev/null || true; fi; rm -r -- "$tmp"' EXIT
mkdir -m 700 "$tmp/home"
cc -Wall -Wextra -shared -fPIC -o "$tmp/loopback.so" "$shared/loopback.c" -ldl
# The broker alone inherits the HTTPS ingress proxy and reads its own credential from disk.
env -i HOME="$tmp/home" PATH="$PATH" PORTRAIT_PROBE_PAID="${PORTRAIT_PROBE_PAID:-no}" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}" \
    "$python_bin" -u "$here/broker.py" "$out" "$auth_file" "$case_file" > "$out/broker.log" 2>&1 &
broker_pid=$!
for _ in {1..40}; do
    [[ -s "$out/broker.sock-info" ]] && break
    kill -0 "$broker_pid"
    sleep .1
done
read -r port grant < "$out/broker.sock-info"
unlink "$out/broker.sock-info"
cd "$checkout"
env -i HOME="$tmp/home" PATH="$PATH" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
    PACKAGING_QA_OUT="$out" PORTRAIT_PROBE_PAID="${PORTRAIT_PROBE_PAID:-no}" PORTRAIT_PROBE_CASE="$case_file" PORTRAIT_PROBE_SOURCE="${PORTRAIT_PROBE_SOURCE:?Provide frozen portrait PNG}" PORTRAIT_PROBE_PIN="$(cat "$pin")" \
    PORTRAIT_PROBE_BROKER="$port" PORTRAIT_PROBE_GRANT="$grant" \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$here:$shared${extra:+:$extra}" \
    GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
    --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/probe.py" 2>&1 | tee "$out/browser.log"
