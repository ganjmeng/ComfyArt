#!/usr/bin/env bash
set -euo pipefail
umask 077

archive="$(cd "$(dirname "$0")" && pwd)"
checkout="${1:?Pass a pinned checkout.}"
mode="${2:?Pass 4 or 6 seconds.}"
shift 2
case "$mode" in
  4) ;;
  6) set -- -k test_animation_full_package "$@" ;;
  *) printf 'Expected 4 or 6 seconds.\n' >&2; exit 2 ;;
esac

python="${POSTER_PYTHON:-$(command -v python3)}"
chromium="${POSTER_CHROMIUM:-$(command -v chromium)}"
python="$(realpath "$python" --no-symlinks)"
chromium="$(realpath "$chromium")"
python_extra="${POSTER_EXTRA_PYTHONPATH:-}"
test -x "$python" && test -x "$chromium"
cd "$checkout"
case "$(git rev-parse HEAD)" in
  218d965033bba321ce753c3409d9cbe2d51454ed) tree=1d8de268bb32b4a8e0964f6e1f88fbdb130a888d ;;
  5c1552afaaed910171957c255cc7322f53a6867d) tree=59ab1981d0c1fd8d658a5176aeacd1ce6a965f42 ;;
  fe87574a16dcd02151bc74118fd7eb66b86941a2) tree=6c9de0eb8360fc779cf71460054dee529c1bdbcd ;;
  *) printf 'Unexpected revision for this replay.\n' >&2; exit 2 ;;
esac
test "$(git rev-parse HEAD^{tree})" = "$tree"
test "$(git rev-parse HEAD:dist)" = b71839828cf2ca18b1b480c53ac42d7f19a06246
git diff --quiet && git diff --cached --quiet

sources=(test_exact_issue_brief.py test_reference_refusal.py test_managed_browser_receipts.py)
links=(tests/test_local_1138_bundle_exact.py tests/test_local_1138_refusal_exact.py tests/test_local_1156_receipt_exact.py)
for link in "${links[@]}"; do test ! -e "$link" && test ! -L "$link"; done
cleanup() {
  for i in "${!links[@]}"; do
    if test -L "${links[i]}" && test "$(readlink "${links[i]}")" = "$archive/${sources[i]}"; then
      unlink "${links[i]}"
    fi
  done
}
trap cleanup EXIT

result="${POSTER_ARTIFACTS:-$(mktemp -d "${TMPDIR:-/tmp}/comfyart-1138-replay.XXXXXXXX")}"
mkdir -p "$result"
result="$(realpath "$result")"
test ! -e "$result/pytest-tmp" && test ! -L "$result/pytest-tmp"
cc -shared -fPIC -O2 "$archive/loopback.c" -o "$result/loopback.so" -ldl
for i in "${!links[@]}"; do ln -s "$archive/${sources[i]}" "${links[i]}"; done
printf 'Replay evidence: %s\n' "$result"
env -i PATH="$PATH" PYTHONPATH="$PWD:$PWD/..:$archive${python_extra:+:$python_extra}" \
  PYTHONDONTWRITEBYTECODE=1 GATE=1 LD_PRELOAD="$result/loopback.so" \
  POSTER_SECONDS="$mode" POSTER_CHROMIUM="$chromium" POSTER_ARTIFACTS="$result" \
  "$python" "$archive/playwright-replay.py" --basetemp="$result/pytest-tmp" \
  -s -q --tb=short "${links[@]}" "$@" --junitxml="$result/browser.xml" \
  2>&1 | tee "$result/browser.log"
