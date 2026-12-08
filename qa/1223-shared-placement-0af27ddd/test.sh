#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd)
external=${PLACEMENT_COMPAT_EXTERNAL:-/workspace/scratch/comfyart-1222-external-source-proof/quote-confirm-fixture/source}
localrepo=${PLACEMENT_COMPAT_LOCAL:-/workspace/scratch/comfyart-1223-local-placement-authority-audit/ComfyArt}
stamp=$(mktemp -d /dev/shm/ca-shared-placement.XXXXXX)
trap 'rm -r -- "$stamp"' EXIT
app="$stamp/ComfyArt"
mkdir "$app" "$stamp/home"
export GIT_NO_LAZY_FETCH=1
git -C "$external" archive 656a5e3007051325d870bd822ac6752e4fb2102f __init__.py nodes.py api bot src tests timeline public scripts package.json pyproject.toml 2>"$stamp/git.log" | tar -x -C "$app"
cd "$app"
/workspace/.comfyart-test/bin/python "$root/compose.py" "$external" "$localrepo" "$app"
sha256sum bot/local_llm.py bot/skill_output.py tests/test_meta_ads_creative_director_911.py tests/test_product_packaging_flow.py > "$root/combined-sha256"
cc -shared -fPIC -O2 "$root/fixture/loopback.c" -o "$stamp/loopback.so" -ldl
cp "$root/fixture/test_local_stage_authority.py" tests/
run_pytest() {
    local suite="$1"
    shift
    mkdir -p "$root/$suite"
    env -i PATH="$PATH" HOME="$stamp/home" TMPDIR="$stamp" LANG=C.UTF-8 GATE=1 COMFYART_SKIP_KEY_CHECK=1 \
        COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 LD_PRELOAD="$stamp/loopback.so" \
        PLACEMENT_AUDIT_OUT="$root/$suite" PLACEMENT_AUDIT_EXPECT_DONE=1 \
        PYTHONPATH="$stamp:$app/tests:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
        /workspace/.comfyart-test/bin/python -B -m pytest -q -p no:cacheprovider --tb=short --color=no \
        --basetemp="$stamp/pytest-$suite" --junitxml="$root/$suite/results.xml" "$@" 2>&1 | tee "$root/$suite/results.log"
}
run_pytest local tests/test_local_stage_authority.py tests/test_meta_ads_creative_director_911.py tests/test_product_packaging_flow.py tests/test_quote_resubmit_1144.py tests/test_requote_and_void_1027.py
run_pytest external tests/test_plan_quote_235.py tests/test_external_content_quote.py tests/test_external_meta_placement.py tests/test_local_placement_refs.py tests/test_local_placement_price.py tests/test_quote_resubmit_1144.py
