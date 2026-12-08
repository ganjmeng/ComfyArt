#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 3 ]]; then
    echo 'Usage: replay-video.sh EXTERNAL_CHECKOUT LOCAL_CHECKOUT OUTPUT_DIR' >&2
    exit 2
fi

root=$(cd "$(dirname "$0")" && pwd -P)
external=$(realpath -e "$1")
localrepo=$(realpath -e "$2")
target=$(realpath -m "$3")
runner_root=${PLACEMENT_REPLAY_FIXTURES:-"$root/chromium-fixtures/local"}
mkdir -p "$target"
temp_dir=$(mktemp -d /dev/shm/ca-placement-video.XXXXXX)
trap 'rm -r -- "$temp_dir"' EXIT
mkdir "$temp_dir/ComfyArt" "$temp_dir/home"
export GIT_NO_LAZY_FETCH=1

git -C "$external" archive 656a5e3007051325d870bd822ac6752e4fb2102f __init__.py nodes.py api bot dist src tests timeline public scripts package.json pyproject.toml 2>"$temp_dir/archive.log" | tar -x -C "$temp_dir/ComfyArt"
cd "$temp_dir/ComfyArt"
python=${PLACEMENT_QA_PYTHON:-/workspace/.comfyart-test/bin/python}
pythonpath=${PLACEMENT_QA_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}
"$python" "$root/compose.py" "$external" "$localrepo" "$PWD"
sha256sum -c "$root/combined-sha256"
cc -shared -fPIC -O2 "$runner_root/loopback.c" -o "$temp_dir/loopback.so" -ldl

env -i PATH="$PATH" HOME="$temp_dir/home" TMPDIR="$temp_dir" LANG=C.UTF-8 GATE=1 \
    COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 LD_PRELOAD="$temp_dir/loopback.so" \
    POSTER_CHROMIUM="${PLACEMENT_QA_CHROMIUM:-/usr/bin/chromium}" PYTHONPATH="$temp_dir:$PWD/tests:$pythonpath" \
    "$python" -B "$runner_root/playwright-replay.py" -q -p no:cacheprovider --tb=short --color=no \
    --basetemp="$temp_dir/pytest" --junitxml="$target/results.xml" \
    tests/test_reference_video_1098.py tests/test_e2e_reference_video_1098.py 2>&1 | tee "$target/results.log"
