#!/usr/bin/env bash
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd -P)
source=$(realpath -e "$1")
revision=$(git -C "$source" rev-parse "$2" 2>/dev/null)
dist=$(git -C "$source" rev-parse "$revision:dist" 2>/dev/null)
out=$(realpath -m "$3")
shift 3
work=$(mktemp -d /dev/shm/local-stage2-chromium.XXXXXX)
trap 'rm -r -- "$work"' EXIT
manual="$root/manual-fixture"
cp "$manual/run-exact.sh" "$work/"
mkdir "$work/fixture"
cp "$root/"{test_external_native.py,local_stage2_host.py} "$work/fixture/"
cp "$manual/fixture"/{loopback.c,playwright-replay.py,run.sh} "$work/fixture/"
sed -i -e 's/test_manual_requote.py/test_external_native.py/g' -e '/MANUAL_QUOTE_OUT=/a\    LOCAL_PINNED_HEAD="${LOCAL_PINNED_HEAD}" LOCAL_PINNED_DIST="${LOCAL_PINNED_DIST}" LOCAL_REQUIRE_REF_CAP="${LOCAL_REQUIRE_REF_CAP:-1}" \\' "$work/fixture/run.sh"
status=0
LOCAL_PINNED_HEAD="$revision" LOCAL_PINNED_DIST="$dist" bash "$work/run-exact.sh" "$source" "$revision" "$work/output" "$@" || status=$?
mkdir -m 700 "$out"
if [[ -f "$work/output/browser.xml" ]]; then cp "$work/output/browser.xml" "$out/"; fi
for scenario in equal cancel raise ref-locked placement-changed provider-503; do
  if [[ -d "$work/output/$scenario" ]]; then
    mkdir "$out/$scenario"
    for artifact in "$work/output/$scenario/"*.json "$work/output/$scenario/"*.png; do
      if [[ -f "$artifact" ]]; then cp "$artifact" "$out/$scenario/"; fi
    done
  fi
done
printf 'External placement Chromium exit %s\n' "$status"
exit "$status"
