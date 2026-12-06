#!/usr/bin/env bash
set -euo pipefail

video=${1:?Path to the unmodified provider original}
out=${2:?Empty directory for inspected frames}
compare=$(dirname "$0")/compare-media.py
test ! -e "$out/ffprobe.json"
mkdir -p "$out"
ffprobe -v error -show_streams -show_format -of json "$video" > "$out/ffprobe.json"
ffmpeg -nostdin -hide_banner -loglevel error -i "$video" -frames:v 1 "$out/start.png"
ffmpeg -nostdin -hide_banner -loglevel error -ss 3 -i "$video" -frames:v 1 "$out/middle.png"
ffmpeg -nostdin -hide_banner -loglevel error -ss 5.8 -i "$video" -frames:v 1 "$out/near-end.png"
python "$compare" "$out/frames.png" \
    --tile 'Start' "$out/start.png" \
    --tile '3 seconds' "$out/middle.png" \
    --tile 'Near loop boundary' "$out/near-end.png"
