#!/usr/bin/env bash
set -euo pipefail
umask 077
qa=$(cd "$(dirname "$0")" && pwd)
checkout=${TAOBAO_CHECKOUT:-/workspace/scratch/comfyart-1090-main-sync/note/ComfyArt}
gate=${LOOPBACK_GATE:-/workspace/scratch/comfyart-1090-main-sync/loopback.so}
head=d98f10c0e048f7ee17833ebfdccff72ab182a441
tree=64a459bbe16c9cce99f6f6381111855685494dfd
dist=a79837f97bd94487a14e86078a8b657502aa991e
extra=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages
out="$(realpath -m "${1:?Supply an independent output directory}")"
cd "$checkout"
[[ $(git rev-parse HEAD) == "$head" && $(git rev-parse HEAD^{tree}) == "$tree" && $(git rev-parse HEAD:dist) == "$dist" ]]
[[ -z $(git status --porcelain) ]]
test -r "$gate"
mkdir -p "$out"
tmp=$(mktemp -d /tmp/comfyart-1089.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
env -i HOME="$HOME" PATH="$PATH" XDG_CONFIG_HOME="$tmp/config" XDG_CACHE_HOME="$tmp/cache" PYTHONPATH="$PWD:$PWD/..:$PWD/tests:$qa:$extra" GIT_NO_LAZY_FETCH=1 TMPDIR="$tmp" LD_PRELOAD="$gate" COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 TAOBAO_HEAD="$head" TAOBAO_SOURCE="$tree" TAOBAO_DIST="$dist" TAOBAO_OUT="$out" TAOBAO_PATH=hero /workspace/.comfyart-test/bin/python -m pytest -c "$PWD/pyproject.toml" -p conftest -p no:cacheprovider -s -q --tb=short --basetemp "$out/pytest-tmp" --junitxml "$out/browser.xml" "$qa/browser_replay.py" 2>&1 | tee "$out/browser.log"
[[ $(git rev-parse HEAD) == "$head" && -z $(git status --porcelain) ]]
