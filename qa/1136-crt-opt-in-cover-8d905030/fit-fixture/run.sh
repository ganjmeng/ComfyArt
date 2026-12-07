#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Set the clean combined ComfyArt checkout}")
output=$(realpath -m "${2:?Set a new evidence directory}")
archive=$(realpath -e "${CRT_ARCHIVE:?Set the archived native CRT fixture root}")
shared=$(realpath -e "${CRT_SHARED_FIXTURE:?Set the existing one-still loopback fixture root}")
lovart=$(realpath -e "${CRT_LOVART_ORIGINAL:?Provide the frozen Lovart PNG}")
python_bin=$(command -v "${CRT_PYTHON:-python3}")
extra=${CRT_EXTRA_PYTHONPATH:-}
[[ ! -e "$output" ]]
cd "$checkout"
[[ -z $(git status --porcelain) ]]
case "$output/" in "$checkout/"*) exit 64;; esac
mkdir -m 700 "$output"
scratch=$(mktemp -d "${CRT_TMP_ROOT:-/tmp}/comfyart-crt-shared-fit.XXXXXX")
trap 'rm -r -- "$scratch"' EXIT
mkdir -m 700 "$scratch/home"
cc -shared -fPIC "$shared/loopback.c" -o "$scratch/loopback.so" -ldl
env -i HOME="$scratch/home" PATH="$PATH" TMPDIR="$scratch" \
    GATE=1 LD_PRELOAD="$scratch/loopback.so" POSTER_QA_OUT="$output" POSTER_MODE=dry \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$archive:$shared${extra:+:$extra}" \
    CRT_ARCHIVE="$archive" CRT_LOVART_ORIGINAL="$lovart" CRT_COMBINED_PIN="$fixture/PIN.json" STILL_OFFLINE_CASE=replay \
    GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short \
    --basetemp="$scratch/pytest" --junitxml="$output/browser.xml" "$fixture/test_native_fit.py::test_native_paid_replay" \
    2>&1 | tee "$output/browser.log"
[[ -z $(git status --porcelain) ]]
