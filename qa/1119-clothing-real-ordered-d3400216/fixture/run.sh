#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd)
qa_root=$(dirname "$(dirname "$here")")
checkout=$(realpath -e "${CLOTHING_CHECKOUT:-$PWD}")
out=$(realpath -m "${1:?Pass a fresh output directory outside the checkout}")
shared=$(realpath -e "${CLOTHING_LOOPBACK_FIXTURE_DIR:-$qa_root/product-packaging-native-befc01b/fixture}")
archives_root=$(dirname "$qa_root")
references=$(realpath -e "${CLOTHING_REFERENCES:-$archives_root/911/lovart-ai/clothing-swap}")
historical=$(realpath -e "${CLOTHING_HISTORICAL:-$archives_root/911/ours/clothing-swap/main-88cbd358}")
python_bin=$(command -v "${CLOTHING_QA_PYTHON:-python3}")
transport=$(realpath -e "${CLOTHING_QUOTE_TRANSPORT_DIR:?Existing shared QuoteFence directory}")
mode=${CLOTHING_START_MODE:?Use simulate or live explicitly}
[[ "$mode" == simulate ]]
paid_receipt=$(realpath -e "${CLOTHING_PAID_RECEIPT:?The sealed paid #39 receipt}")
paid_digest=${CLOTHING_PAID_RECEIPT_SHA256:?Expected paid receipt SHA-256}
[[ "$paid_digest" =~ ^[a-f0-9]{64}$ ]]
release_helpers=$(realpath -e "${CLOTHING_RELEASE_HELPER_DIR:?Existing ReleasedOneImage directory}")
fence_helpers=$(realpath -e "${CLOTHING_FENCE_DIR:?Existing OneImageFence directory}")
cancel_receipt=$(realpath -e "${CLOTHING_CANCEL_RECEIPT:?Exact native Cancel receipt}")
cancel_digest=${CLOTHING_CANCEL_SHA256:?Expected exact Cancel receipt SHA-256}
[[ "$cancel_digest" =~ ^[a-f0-9]{64}$ ]]
python_path="$checkout:$(dirname "$checkout"):$here:$shared:$transport:$release_helpers:$fence_helpers"
if [[ -n ${CLOTHING_TEST_PYTHONPATH:-} ]]; then
    python_path="$python_path:$CLOTHING_TEST_PYTHONPATH"
fi

cd "$checkout"
case "$out/" in "$checkout/"*) echo 'Output directory must be outside the checkout' >&2; exit 2;; esac
if [[ -e "$out" || -n "$(git status --porcelain)" ]]; then
    echo 'Use a fresh output directory and a clean checkout' >&2
    exit 2
fi
"$python_bin" - "$here/pins.json" <<'PY'
import json
import subprocess
import sys

with open(sys.argv[1]) as source:
    pins = json.load(source)
for component, target in (("head", "HEAD"), ("tree", "HEAD^{tree}"), ("dist", "HEAD:dist")):
    actual = subprocess.check_output(["git", "rev-parse", target], text=True).strip()
    if actual != pins[component]:
        raise SystemExit(f"Unexpected {component}: {actual}. Expected {pins[component]}.")
PY

mkdir -p "$out/home"
network_env=()
case "$mode" in
    simulate)
        cc -Wall -Wextra -shared -fPIC -o "$out/loopback.so" "$shared/loopback.c" -ldl
        network_env=(GATE=1 LD_PRELOAD="$out/loopback.so")
        marker="$out/reserved-start.json"
        ;;
    live)
        auth=$(realpath -e "${CLOTHING_AUTH_FILE:?Protected provider credentials file path}")
        rehearsal=$(realpath -e "${CLOTHING_START_REHEARSAL:?Pinned successful local Start receipt}")
        digest=${CLOTHING_START_REHEARSAL_SHA256:?Expected SHA-256 of local Start receipt}
        [[ "$digest" =~ ^[a-f0-9]{64}$ ]]
        marker="$here/reserved-live-start-$(git rev-parse HEAD).json"
        test ! -e "$marker"
        network_env=(SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}"
                     CLOTHING_START_REHEARSAL="$rehearsal" CLOTHING_START_REHEARSAL_SHA256="$digest")
        ;;
    *) exit 2 ;;
esac
test_alias=tests/test_local_clothing_archive_39.py
ln -s "$here/replay.py" "$test_alias"
trap 'unlink "$test_alias"' EXIT
env -i HOME="$out/home" PATH="$PATH" "${network_env[@]}" \
    PACKAGING_QA_OUT="$out" CLOTHING_REFERENCES="$references" CLOTHING_HISTORICAL="$historical" PYTHONPATH="$python_path" \
    CLOTHING_START_MODE="$mode" CLOTHING_START_MARKER="$marker" \
    CLOTHING_CANCEL_RECEIPT="$cancel_receipt" CLOTHING_CANCEL_SHA256="$cancel_digest" \
    CLOTHING_PAID_RECEIPT="$paid_receipt" CLOTHING_PAID_RECEIPT_SHA256="$paid_digest" \
    PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
    "$python_bin" -m pytest -q -p no:cacheprovider --tb=short --show-capture=no \
    --basetemp="$out/pytest" --junitxml="$out/browser.xml" "$test_alias" 2>&1 | tee "$out/browser.log"
