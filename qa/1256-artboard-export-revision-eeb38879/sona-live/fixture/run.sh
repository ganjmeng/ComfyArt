#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Reviewed clean checkout}")
out=$(realpath -m "${2:?New evidence directory}")
binding=$(realpath -e "${3:?Existing private text-model binding file}")
pins=$(realpath -e "${4:?Approved exact candidate pins JSON}")
head=$(jq -er '.head | select(test("^[0-9a-f]{40}$"))' "$pins")
tree=$(jq -er '.tree | select(test("^[0-9a-f]{40}$"))' "$pins")
dist=$(jq -er '.dist | select(test("^[0-9a-f]{40}$"))' "$pins")
test "$head" != 4c944162808d5c4616efaa30483625fc325f29fd
fixture=$(realpath -e "${SONA_FIXTURE:-$here/support}")
baseline=$(realpath -e "${SONA_BASELINE_OVERRIDE:-$here/../../comfyart-1226-sona-inset/run-04-neutral}")
photo=$(realpath -e "${SONA_PHOTO_OVERRIDE:-$here/../../comfyart-911-20261208-exact-stage-boundaries/fixture-archive/qa/1109-sona-native-b53bd57/paid/supplier-anchor.png}")
export GIT_NO_LAZY_FETCH=1
test "$(git -C "$checkout" rev-parse HEAD 'HEAD^{tree}' HEAD:dist | paste -sd' ' -)" = "$head $tree $dist"
test -z "$(git -C "$checkout" --no-optional-locks status --porcelain 2>/dev/null)"
guard="$here/live-attempt-$head.lock"
test ! -e "$guard"
mkdir -m 700 "$out"
scratch=$(mktemp -d /dev/shm/sn.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
mkdir -m 700 "$scratch/home" "$scratch/proof"
cd "$checkout"
set +e
env -i HOME="$scratch/home" PATH="$PATH" TMPDIR="$scratch" LANG=C.UTF-8 \
  HTTPS_PROXY="${HTTPS_PROXY:-}" SSL_CERT_FILE="${SSL_CERT_FILE:-${CODEX_PROXY_CERT:-}}" \
  PACKAGING_QA_OUT="$scratch/proof" SONA_BASELINE="$baseline" SONA_REVISION_BASELINE="$baseline" SONA_PAID="$photo" \
  SONA_PROVIDER_BINDINGS="$binding" SONA_ONE_LIVE_ATTEMPT="$guard" SONA_CANDIDATE_PINS="$pins" \
  PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$fixture:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  COMFYART_SKIP_NODE_TESTS=1 COMFYART_SKIP_KEY_CHECK=1 COMFYART_LLM_MAX_TOKENS_CHAT=2048 COMFYART_LLM_MAX_ATTEMPTS=1 \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
  /workspace/.comfyart-test/bin/python -B -m pytest -c pyproject.toml -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_shadow_external.py" 2>&1 | tee "$out/browser.log"
status=${PIPESTATUS[0]}
set -e
for file in "$scratch/proof/"*; do
  test -f "$file" || continue
  case "$(basename "$file")" in
    before-1x.png|after-1x.png|cold-toolbar-1x.png) continue ;;
  esac
  cp -- "$file" "$out/"
done
exit "$status"
