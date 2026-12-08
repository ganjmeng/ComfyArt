#!/usr/bin/env bash
set -euo pipefail
[[ $# == 3 ]] || { printf 'Usage: bash run.sh SHARED_GIT_REPO CANVAS_GIT_REPO NEW_OUTPUT\n' >&2; exit 2; }
shared=$(realpath -e "$1")
canvas=$(realpath -e "$2")
out=$(realpath -m "$3")
here=$(cd "$(dirname "$0")" && pwd)
source_patch="$here/../source"
export GIT_NO_LAZY_FETCH=1
shared_head=be44c45a91eb30872a75a024288c1dfc70101c4c
canvas_head=a2e613e13a14bb50ecc18eef5dc183a0d9b994e0
base=9db927553255a86a232e4efd698da977db7cac9e
tmp=$(mktemp -d /dev/shm/cq.XXXXXX)
preload=$(mktemp -d /tmp/comfyart-quote-surface.XXXXXX)
trap 'rm -r -- "$tmp" "$preload"' EXIT
repo="$tmp/ComfyArt"
mkdir -m 700 "$repo" "$tmp/home" "$out" "$out/explicit"

git init -q "$repo"
printf '%s/.git/objects\n%s/.git/objects\n' "$shared" "$canvas" > "$repo/.git/objects/info/alternates"
cd "$repo"
git read-tree "$shared_head"
git archive "$shared_head" __init__.py nodes.py api bot timeline src tests public pyproject.toml package.json package-lock.json index.html tsconfig.json vite.config.ts | tar -xf -
if [[ -d "$source_patch" ]]; then
    cp -a "$source_patch/." .
else
    git apply "$here/quote-surface-source.patch"
fi
test "$(sha256sum package-lock.json | cut -d ' ' -f1)" = "$(git show "$base:package-lock.json" | sha256sum | cut -d ' ' -f1)"
mkdir "$tmp/npm-cache"
cp -a "${QA_NPM_CACHE:?Path to the prepopulated npm cache}/_cacache" "$tmp/npm-cache/"
npm ci --offline --cache "$tmp/npm-cache" --no-audit --no-fund > "$out/npm-ci.log" 2>&1
npm run build 2>&1 | tee "$out/build.log"
while IFS= read -r changed; do
    [[ "$changed" == dist/* ]] || git add -- "$changed"
done < <(git diff --name-only "$base" "$canvas_head")
git add -A -- dist
if [[ ${VERIFY_REBUILD:-1} == 1 ]]; then
    before=$(git write-tree)
    npm run build > "$out/rebuild.log" 2>&1
    git add -A -- dist
    test "$(git write-tree)" = "$before"
    printf '%s
' "$before" > "$out/rebuilt.tree"
fi
git diff --cached --check "$shared_head" -- api src tests
tree=$(git write-tree)
GIT_AUTHOR_NAME=Codex GIT_AUTHOR_EMAIL=noreply@openai.com GIT_COMMITTER_NAME=Codex GIT_COMMITTER_EMAIL=noreply@openai.com \
    head=$(git -c user.name=Codex -c user.email=noreply@openai.com commit-tree "$tree" -p "$shared_head" -p "$canvas_head" -m 'test: verify canvas reprice alongside shared scoped confirmation')
git update-ref HEAD "$head"
git rev-parse HEAD 'HEAD^{tree}' HEAD:dist > "$out/candidate.pins"
git diff --binary "$shared_head" "$head" -- api src tests > "$out/quote-surface-source.patch"
git diff --shortstat "$shared_head" "$head" -- dist > "$out/dist.shortstat"
git show -s --format='%H%n%T%n%P%n%aI%n%cI%n%s' HEAD > "$out/commit-metadata.txt"
if [[ ${QA_BUILD_ONLY:-0} == 1 ]]; then exit 0; fi

cp "$here/test_native_explicit_quote_start.py" "$here/test_canvas_quote_request_isolation.py" "$here/test_native_frontend_load_probe.py" "$here/brief.zh.txt" tests/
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
    tests/test_reference_video_1098.py tests/test_explicit_quote_1213.py tests/test_canvas_quote_request_isolation.py \
    2>&1 | tee "$out/targeted.log"
run --basetemp="$tmp/probe" tests/test_native_frontend_load_probe.py 2>&1 | tee "$out/frontend-load.log"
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
