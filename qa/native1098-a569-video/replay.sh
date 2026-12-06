#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture="$(cd "$(dirname "$0")" && pwd)"
checkout="$(realpath "${1:?Pass the candidate checkout.}")"
expected_sha="${2:?Pass the full candidate commit.}"
expected_tree="${3:?Pass the full candidate tree.}"
expected_dist="${4:?Pass the full candidate dist tree.}"
result="$(realpath -m "${5:?Pass a new evidence directory outside the checkout.}")"
source="$(realpath "${6:?Pass the frozen M21.mp4.}")"
mode="${7:-quote}"
case "$mode" in quote|mock-continue|missing|answer-only|invalid-ref-quote|missing-ref-quote|changed-ref|changed-audio|cancel|missing-both-controls|missing-both-direct) ;; *) exit 2 ;; esac
expected_src=cf9baf6c2691cd806eb41ee449db42a50ec0338c89b86a0e8fe74598bf49eebb
test "$(sha256sum "$source" | cut -d' ' -f1)" = "$expected_src"
case "$result/" in "$checkout/"*) printf 'Use a scratch evidence directory.\n' >&2; exit 2 ;; esac
[ ! -e "$result" ]
mkdir -p "$result"
browser_tmp="$(mktemp -d /tmp/anim1098.XXXXXXXX)"
trap 'rm -rf -- "$browser_tmp"' EXIT
cd "$checkout"
test "$(git rev-parse HEAD)" = "$expected_sha"
test "$(git rev-parse HEAD^{tree})" = "$expected_tree"
test "$(git rev-parse HEAD:dist)" = "$expected_dist"
test -f dist/index.html
git diff --quiet && git diff --cached --quiet
cc -shared -fPIC -O2 "$fixture/loopback.c" -o "$result/loopback.so" -ldl
python="${POSTER_PYTHON:-$(command -v python3)}"
chromium="${POSTER_CHROMIUM:-$(command -v chromium)}"
extra="${POSTER_EXTRA_PYTHONPATH:-}"
test -x "$python" && test -x "$chromium"
env -i PATH="$PATH" TMPDIR="$browser_tmp" \
  PYTHONPATH="$checkout/tests:$checkout:$checkout/..:$fixture${extra:+:$extra}" \
  PYTHONDONTWRITEBYTECODE=1 GATE=1 LD_PRELOAD="$result/loopback.so" \
  POSTER_CHROMIUM="$chromium" ANIM_ARTIFACTS="$result" ANIM_MODE="$mode" ANIM_SOURCE="$source" \
  "$python" "$fixture/playwright-replay.py" -c "$checkout/pyproject.toml" -p conftest \
      -o "cache_dir=$result/pytest-cache" --basetemp="$result/pytest-tmp" \
      -s -q --tb=short "$fixture/test_anim2d_replay.py" --junitxml="$result/browser.xml" \
      2>&1 | tee "$result/browser.log"
