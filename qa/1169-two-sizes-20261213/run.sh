#!/bin/bash
set -euo pipefail
umask 077
export GIT_ALLOW_PROTOCOL=file GIT_NO_LAZY_FETCH=1
Q=$(cd "$(dirname "$0")" && pwd -P)
S=$(dirname "$Q")
P="$S/comfyart-1166-upscale/ComfyArt"
work=$(mktemp -d /dev/shm/ca1169-4k.XXXXXX)
trap 'rm -r "$work"' EXIT
base=9db927553255a86a232e4efd698da977db7cac9e
head=c5a469babbd7bc63c1463d68ade7e854fa94bea9
fixture="$S/comfyart-1111-packaging-qa/current-publish/qa/product-packaging-native-befc01b/fixture"
cc -shared -fPIC -o "$work/loopback.so" "$fixture/loopback.c" -ldl
run(){
  local label=$1 rev=$2
  local top=$work/$label out="$Q/$label"
  local repo="$top/ComfyArt"
  mkdir -p "$repo" "$top/user" "$out"
  git -C "$P" rev-parse "$rev" "$rev^{tree}" "$rev:dist" > "$out/pins.txt"
  git -C "$P" archive "$rev" api bot dist public src tests scripts timeline licenses __init__.py nodes.py pyproject.toml package.json requirements.txt | tar -xm -C "$repo"
  git -C "$P" archive "$head" tests/test_e2e_to3d_panel_570.py | tar -xm -C "$repo"
  cd "$repo"
  git apply "$Q/test.patch"
  git hash-object tests/test_e2e_to3d_panel_570.py >> "$out/pins.txt"
  st=0
  env -i HOME="$top/user" PATH="$PATH" TMPDIR="$top" LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$repo:$top:$repo/tests:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
    LD_PRELOAD="$work/loopback.so" COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 \
    CAPTURE_REVISION="$rev" TO3D_570_SHOTS="$out" \
    /workspace/.comfyart-test/bin/python -B "$Q/wire-runner.py" -c "$repo/pyproject.toml" -q -p no:cacheprovider --tb=short \
    --confcutdir="$repo" --basetemp="$top/pytest" --junitxml="$out/test.junit.xml" \
    tests/test_e2e_to3d_panel_570.py::test_b_home_upscale_opens_its_panel 2>&1 | tee "$out/test.log" || st=$?
  echo "$st" > "$out/exit.txt"
}
run before "$base" &
a=$!
run after "$head" &
b=$!
wait "$a"
wait "$b"
