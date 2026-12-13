#!/usr/bin/env bash
set -euo pipefail
umask 077
export GIT_ALLOW_PROTOCOL=file GIT_NO_LAZY_FETCH=1
root=$(cd "$(dirname "$0")" && pwd -P)
scratch=$(dirname "$(dirname "$root")")
objects="$root/../objects.git"
head=${1:?Expected a local git commit}
out="$root/${2:?Expected a fresh run name}"
mkdir "$out"
work=$(mktemp -d /dev/shm/ca-1268-browser.XXXXXX)
trap 'rm -r -- "$work"' EXIT
repo="$work/ComfyArt"
mkdir "$repo" "$work/user"
git --git-dir="$objects" rev-parse "$head^{commit}" "$head^{tree}" "$head:dist" >"$out/pins.txt" 2>"$work/git.err"
git --git-dir="$objects" archive "$head" api bot dist public src tests scripts timeline licenses __init__.py nodes.py pyproject.toml package.json requirements.txt 2>>"$work/git.err" | tar -xm -C "$repo"
cp "$root/test_reference_jpeg_1268.py" "$repo/tests/"
fixture="$scratch/comfyart-1111-packaging-qa/current-publish/qa/product-packaging-native-befc01b/fixture"
cc -shared -fPIC -o "$work/loopback.so" "$fixture/loopback.c" -ldl
src="$scratch/comfyart-1214-45b5730f-editorial/reference.jpg"
sha256sum "$root/run.sh" "$root/test_reference_jpeg_1268.py" "$src" | sed 's@ .*/@  @' > "$out/inputs.sha256"
cd "$repo"
env -i LD_PRELOAD="$work/loopback.so" HOME="$work/user" PATH="$PATH" TMPDIR="$work" \
  LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 \
  PYTHONPATH="$repo:$repo/tests:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  JPEG_SRC="$src" JPEG_OUT="$out" \
  /workspace/.comfyart-test/bin/python -B -m pytest -c "$repo/pyproject.toml" -q -p no:cacheprovider --tb=short \
    --basetemp="$work/pytest" --junitxml="$out/test.junit.xml" tests/test_reference_jpeg_1268.py 2>&1 | tee "$out/test.log"
