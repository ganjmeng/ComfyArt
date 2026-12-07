#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Provide the exact clean integrated ComfyArt checkout}")
pin=$(realpath -e "${2:?Provide exact head/tree/dist JSON}")
out=$(realpath -m "${3:?Provide a fresh local output directory}")
archive=$(realpath -e "${STACK_QA_REVIEW_ROOT:?Provide the existing review-assets checkout}")
photo_split=$(realpath -e "${STACK_QA_PHOTO_SPLIT_ARCHIVE:?Provide the full frozen #46 archive, including notes}")
python_bin=$(command -v "${STACK_QA_PYTHON:-python3}")
chromium=$(command -v "${STACK_QA_CHROMIUM:-chromium}")
extra=${STACK_QA_PYTHONPATH:-}
qa=$archive/qa
shared=$qa/product-packaging-native-befc01b/fixture
crayon=$qa/pr1132-f612bcb6
reference_paths="$qa/project-reference-preparation-bca5e579/fixture:$qa/1132-current-main-9db92755/fixture"
recovery_paths="$qa/1194-realtime-screenshot-cc4c874c/fixture:$qa/1194-recovered-history-fa84b472/fixture:$qa/1192-photo-split-native-66b4b414"
cd "$checkout"
[[ ! -e "$out" && -z $(git status --porcelain) ]]
case "$out/" in "$checkout/"*) exit 2;; esac
"$python_bin" - "$pin" <<'PY'
import json, subprocess, sys
with open(sys.argv[1]) as file:
    expected = json.load(file)
actual = subprocess.check_output(['git','rev-parse','HEAD','HEAD^{tree}','HEAD:dist'], text=True).splitlines()
if actual != [expected[key] for key in ('head', 'tree', 'dist')]:
    raise SystemExit('Checkout does not match the combined test pin')
PY
mkdir -m 700 "$out"
cc -Wall -Wextra -shared -fPIC -o "$out/loopback.so" "$shared/loopback.c" -ldl
trap 'rm -f -- "$out/loopback.so"' EXIT

run_case() (
    case_name=$1
    test_file=$2
    dependencies=$3
    scratch=$(mktemp -d "${STACK_QA_TMP_ROOT:-/tmp}/comfyart-combined-qa.XXXXXX") || exit 2
    trap 'rm -r -- "$scratch"' EXIT
    mkdir -m 700 "$scratch/home" "$out/$case_name" || exit 2
    env -i HOME="$scratch/home" PATH="$PATH" TMPDIR="$scratch" GATE=1 LD_PRELOAD="$out/loopback.so" \
        PACKAGING_QA_OUT="$out/$case_name" CRAYON_ARCHIVE="$crayon" REFERENCE_PANEL_PIN="$pin" \
        PHOTO_SPLIT_ARCHIVE="$photo_split" PHOTO_SPLIT_PIN="$(cat "$pin")" PHOTO_SPLIT_CHROMIUM="$chromium" \
        PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$shared:$dependencies${extra:+:$extra}" \
        GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
        "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
        --basetemp="$scratch/pytest" --junitxml="$out/$case_name/browser.xml" "$here/$test_file" 2>&1 |
        tee "$out/$case_name/browser.log"
)

selection=${STACK_QA_ONLY:-both}
result=0
case "$selection" in
    both|reference) run_case reference reference_desktop.py "$reference_paths" || result=1;;
    recovery) ;;
    *) exit 64;;
esac
if [[ "$selection" == both || "$selection" == recovery ]]; then
    run_case recovery recovery_tabs.py "$recovery_paths" || result=1
fi
[[ -z $(git status --porcelain) ]] || exit 2
exit "$result"
