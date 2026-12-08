#!/usr/bin/env bash
set -euo pipefail
umask 077

fixtures=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?ComfyArt checkout}")
out=$(realpath -m "${2:?New evidence directory}")
python=${COMFYART_QA_PYTHON:-/workspace/.comfyart-test/bin/python}
chromium=${COMFYART_QA_CHROMIUM:-/usr/bin/chromium}
extra=${COMFYART_QA_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}
media="$fixtures/media"
media_kind=synthetic_media_gate
if [[ -n ${MOTION_TEMPLATE_MEDIA_DIR:-} ]]; then
  media=$(realpath -e "$MOTION_TEMPLATE_MEDIA_DIR")
  media_kind=pinned_review_assets_originals
  (cd "$media" && sha256sum -c "$fixtures/pinned-templates.SHA256SUMS")
fi
export GIT_NO_LAZY_FETCH=1
cd "$repo"
[[ ! -e "$out" && "$out/" != "$repo/"* ]]
case "$(git rev-parse HEAD:dist)" in
  cc3183c73b6414f593c4800dffbde3998be3e3f0|d4245aa2543af1b0f68efa0e8eaec1b04e57875e) ;;
  *) printf '%s\n' 'The checkout must have the baseline or corrected Motion Poster dist.' >&2; exit 2 ;;
esac
[[ -z $(git status --porcelain) ]]
mkdir "$out"
git rev-parse HEAD 'HEAD^{tree}' HEAD:dist > "$out/pins.txt"
tmp=$(mktemp -d /tmp/ca-motion-templates.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
cc -shared -fPIC "$fixtures/loopback.c" -o "$tmp/loopback.so" -ldl

replay() (
  name=$1
  shift
  mkdir -p "$tmp/$name/home"
  env -i PATH="$PATH" HOME="$tmp/$name/home" TMPDIR="$tmp/$name" LANG=C.UTF-8 \
    GATE=1 COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    LD_PRELOAD="$tmp/loopback.so" POSTER_CHROMIUM="$chromium" MOTION_TEMPLATE_OUT="$out" \
    MOTION_TEMPLATE_MEDIA="$media" MOTION_TEMPLATE_MEDIA_KIND="$media_kind" \
    PYTHONPATH="$fixtures:$repo:$repo/..:$repo/tests:$extra" \
    "$python" -B "$fixtures/playwright-replay.py" -c "$repo/pyproject.toml" -q -p no:cacheprovider \
    --tb=short --color=no --basetemp="$tmp/$name/pytest" --junitxml="$out/$name.xml" "$@" \
    2>&1 | tee "$out/$name.log"
)

replay browser -p conftest "$fixtures/test_motion_templates_plaza.py"
if (( $# > 2 )); then replay adjacent "${@:3}"; fi
