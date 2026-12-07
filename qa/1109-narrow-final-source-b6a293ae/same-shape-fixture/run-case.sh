#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd -P)
checkout=$(realpath -e "${1:?Pinned checkout}")
out=$(realpath -m "${2:?Fresh case root}")
case_kind=${3:?legacy, replacement, or control}
env_mode=same-shape-replace
expect_legacy=no
case "$case_kind" in
  legacy) expect_legacy=yes ;;
  replacement) ;;
  control) env_mode=control ;;
  *) exit 2 ;;
esac

anchor=${SONA_ANCHOR_PNG:?Historical paid SONA anchor}
legacy=${SONA_LOVART_PNG:?Historical Lovart anchor}
manifest=${SONA_REPAIR_MANIFEST:?Historical paid SONA specifications manifest}
quote=${SONA_OFFICIAL_CANCELLED_RECEIPT:?Historical cancelled WaveSpeed quote evidence}
test ! -e "$out"
mkdir -m 700 "$out"
python3 - "$checkout" "$out" "$quote" <<'PY'
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

checkout, out, quote = sys.argv[1:]
head, tree, dist = subprocess.check_output(
    ['git', '-C', checkout, 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines()
pins = {'head': head, 'tree': tree, 'dist': dist}
raw = Path(quote).read_bytes()
receipt = json.loads(raw)
receipt['fixture_repin'] = {'loopback_only': True, 'prior_official_pins': receipt['pins'],
                           'prior_official_sha256': sha256(raw).hexdigest()}
receipt['pins'] = pins
Path(out, 'pins.json').write_text(json.dumps(pins, indent=2) + '\n')
Path(out, 'historical-quote-loopback-input.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n')
PY

SONA_PROOF_FAULT="$env_mode" SONA_EXPECT_LEGACY="$expect_legacy" bash "$here/run-raw-replay.sh" \
  "$checkout" "$out/evidence" "$out/pins.json" "$legacy" "$anchor" "$manifest" "$out/historical-quote-loopback-input.json"
