#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Use the clean pinned ComfyArt checkout}")
evidence=$(realpath -e "${2:?Provide the review-assets checkout root}")
output=${3:?Provide an unused evidence directory}
scenario=${4:?Use start, missing, or cancel}
case "$scenario" in start|missing|cancel) ;; *) exit 64 ;; esac

source_archive="${PHOTO_SPLIT_LOVART_ROOT:-$evidence/911/lovart-ai/photo-split-poster}"
paid_archive="$fixture/../originals"
replay_media=$(mktemp -d "${TMPDIR:-/tmp}/photo-split-paid-media.XXXXXX")
trap 'rm -r -- "$replay_media"' EXIT
mkdir -m 700 "$replay_media/originals"
for name in notes.txt turn2-notes.txt; do
    ln -s "$(realpath -e "$source_archive/$name")" "$replay_media/$name"
done
for role in source poster; do
    ln -s "$(realpath -e "$paid_archive/$role.png")" "$replay_media/originals/$role.png"
done

bash "$fixture/run.sh" "$checkout" "$fixture/PIN.json" "$replay_media" \
    "$evidence/qa/product-packaging-native-befc01b/fixture" "$output" "$scenario"
