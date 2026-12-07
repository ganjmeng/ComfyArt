#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Provide exact candidate checkout}")
shared=$(realpath -e "${2:?Provide common loopback fixture directory}")
case_file=$(realpath -e "${3:?Provide frozen CASE.json}")
pin=$(realpath -e "${4:?Provide exact candidate pin}")
out=$(realpath -m "${5:?Provide fresh output directory}")
python_bin=$(command -v "${PHOTO_SPLIT_QA_PYTHON:-python3}")
extra=${PHOTO_SPLIT_TEST_PYTHONPATH:-}
auth_file=$(realpath -e "${PHOTO_SPLIT_DEEPSEEK_AUTH_FILE:?Provide a protected env file for the planner broker}")
[[ ! -e "$out" && -z $(git -C "$checkout" status --porcelain) && ${PHOTO_SPLIT_LIVE_PLANNING_APPROVED:-} == yes ]]
mkdir -m 700 "$out"
tmp=$(mktemp -d /tmp/comfyart-46-planner.XXXXXX)
broker_pid=
trap 'if [[ -n $broker_pid ]]; then kill "$broker_pid" 2>/dev/null || true; wait "$broker_pid" 2>/dev/null || true; fi; rm -r -- "$tmp"' EXIT
mkdir -m 700 "$tmp/home"
cc -Wall -Wextra -shared -fPIC -o "$tmp/loopback.so" "$shared/loopback.c" -ldl
# The broker alone inherits the HTTPS ingress proxy and reads its own credential from disk.
env -i HOME="$tmp/home" PATH="$PATH" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}" \
    PHOTO_SPLIT_DEEPSEEK_AUTH_FILE="$auth_file" "$python_bin" -u "$here/broker.py" "$out" > "$out/broker.log" 2>&1 &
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
    PACKAGING_QA_OUT="$out" PHOTO_SPLIT_CASE="$case_file" PHOTO_SPLIT_PIN="$(cat "$pin")" \
    PHOTO_SPLIT_BROKER="$port" PHOTO_SPLIT_GRANT="$grant" \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$here:$shared${extra:+:$extra}" \
    GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
    --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/smoke.py" 2>&1 | tee "$out/browser.log"
