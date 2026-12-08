#!/usr/bin/env bash
set -euo pipefail
[[ $# == 3 ]] || { printf 'Usage: bash run-narrow.sh SHARED_GIT_REPO CANVAS_GIT_REPO NEW_OUTPUT\n' >&2; exit 2; }
shared=$(realpath -e "$1")
canvas=$(realpath -e "$2")
out=$(realpath -m "$3")
here=$(cd "$(dirname "$0")" && pwd)
export GIT_NO_LAZY_FETCH=1
confirm=29f8d4340bae224355ae14cdd70702c52ab0653c
canvas_head=a2e613e13a14bb50ecc18eef5dc183a0d9b994e0
base=9db927553255a86a232e4efd698da977db7cac9e
tmp=$(mktemp -d /dev/shm/nq.XXXXXX)
preload=$(mktemp -d /tmp/nq.XXXXXX)
trap 'rm -r -- "$tmp" "$preload"' EXIT
repo="$tmp/ComfyArt"
mkdir -m 700 "$repo" "$tmp/home" "$out" "$out/explicit"

git init -q "$repo"
printf '%s/.git/objects\n%s/.git/objects\n' "$shared" "$canvas" > "$repo/.git/objects/info/alternates"
cd "$repo"
git read-tree "$canvas_head"
git archive "$canvas_head" __init__.py nodes.py api bot timeline src tests dist pyproject.toml package.json | tar -xf -
git diff "$base" "$confirm" -- bot tests > "$out/narrow-explicit-confirm.patch"
git apply "$out/narrow-explicit-confirm.patch"
git add -- bot/local_llm.py bot/plan_quote.py tests/test_explicit_quote_1213.py
git diff --cached --check "$canvas_head" -- bot tests
tree=$(git write-tree)
head=$(git -c user.name=Codex -c user.email=noreply@openai.com commit-tree "$tree" \
    -p "$canvas_head" -p "$confirm" -m 'test: verify shared confirmation using the exact canvas reprice build')
git update-ref HEAD "$head"
test "$(git rev-parse HEAD:dist)" = "$(git rev-parse "$canvas_head:dist")"
git rev-parse HEAD 'HEAD^{tree}' HEAD:dist > "$out/candidate.pins"
git show -s --format='%H%n%T%n%P%n%aI%n%cI%n%s' HEAD > "$out/commit-metadata.txt"

cp "$here/test_native_explicit_quote_start.py" "$here/test_canvas_quote_request_isolation.py" "$here/brief.zh.txt" tests/
cc -shared -fPIC -O2 "$here/loopback.c" -o "$preload/loopback.so" -ldl
python=${COMFYART_QA_PYTHON:-/workspace/.comfyart-test/bin/python}
chromium=${COMFYART_QA_CHROMIUM:-/usr/bin/chromium}
extra=${COMFYART_QA_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}
run() {
    env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LANG=C.UTF-8 GATE=1 \
        COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
        LD_PRELOAD="$preload/loopback.so" POSTER_CHROMIUM="$chromium" EXPLICIT_QUOTE_OUT="$out/explicit" \
        CROSS_QUOTE_RECEIPT="$out/canvas-concurrent.json" \
        PYTHONPATH="$repo:$repo/..:$repo/tests${extra:+:$extra}" \
        "$python" -B "$here/playwright-replay.py" -c pyproject.toml \
        -q -p no:cacheprovider --tb=short --color=no "$@"
}
run --basetemp="$tmp/unit" --junitxml="$out/targeted.xml" tests/test_wavespeed.py tests/test_product_packaging_flow.py \
    tests/test_explicit_quote_1213.py tests/test_canvas_quote_request_isolation.py 2>&1 | tee "$out/targeted.log"
run --basetemp="$tmp/browser" --junitxml="$out/native.xml" \
    'tests/test_e2e_comment_edit.py::test_canvas_cost_changes_before_confirmation' \
    tests/test_native_explicit_quote_start.py 2>&1 | tee "$out/native.log"
for proof in "$tmp/browser"/test_canvas_cost_changes_bef*/requote-receipt.json; do
    if [[ -f "$proof" ]]; then
        dest="$out/canvas-$(basename "$(dirname "$proof")")"
        mkdir "$dest"
        cp "$proof" "$(dirname "$proof")/"{old-visible-quote,new-price-no-submit}.jpg "$dest/"
    fi
done
