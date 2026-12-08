#!/usr/bin/env bash
set -euo pipefail
umask 077
bundle=$(cd -- "$(dirname -- "$0")" && pwd)
base=${COMFYART_REPO:?Set the #1122 eadf source checkout}
fixture="$bundle/../fixture"
python=${COMFYART_TEST_PYTHON:?Set the QA Python executable}
alpha=${SPLASH_LAYOUT_ALPHA:?Set the archived transparent anchor PNG}
background=${SPLASH_LAYOUT_BACKGROUND:?Set the archived HiDream PNG}
stage=$(mktemp -d /dev/shm/comfyart-splash-replay.XXXXXX)
trap 'rm -r -- "$stage"' EXIT
export GIT_NO_LAZY_FETCH=1
app="$stage/ComfyArt"
out="${1:-$bundle/native-joined}"
mkdir "$stage/home" "$out"
git clone --shared --no-checkout "$base" "$app" > "$out/checkout.log" 2>&1
git -C "$app" index-pack --stdin < "$bundle/candidate.pack" >> "$out/checkout.log"
candidate=$(sed -n '1p' "$bundle/candidate.pins")
git -C "$app" checkout --detach "$candidate" >> "$out/checkout.log" 2>&1
git -C "$app" rev-parse HEAD 'HEAD^{tree}' HEAD:dist HEAD^ > "$out/candidate.pins"
cmp "$bundle/candidate.pins" "$out/candidate.pins"
ln -s "${COMFYART_NODE_DEPS:-$base/node_modules}" "$app/node_modules"
cp "$fixture/test_splash_native_character_crop.py" "$app/tests/test_splash_native_character_crop_fixture.py"
cc -shared -fPIC -O2 "$fixture/loopback.c" -o "$stage/guard.so" -ldl
cd "$app"
qa_imports="$app/tests:$app:$stage${COMFYART_TEST_DEPS:+:$COMFYART_TEST_DEPS}"
env -i PATH="$PATH" HOME="$stage/home" TMPDIR="$stage" GATE=1 LD_PRELOAD="$stage/guard.so" \
    LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
    SPLASH_LAYOUT_OUT="$out" SPLASH_LAYOUT_BACKGROUND="$background" SPLASH_LAYOUT_ALPHA="$alpha" \
    EXPECTED_TOOLBAR_RATIO=1 PYTHONPATH="$qa_imports" \
    "$python" -B -m pytest -c "$app/pyproject.toml" -q -p no:cacheprovider --tb=short \
    --basetemp="$stage/pytest" --junitxml="$out/browser.xml" \
    tests/test_splash_native_character_crop_fixture.py tests/test_export_formats.py 2>&1 | tee "$out/browser.log"
