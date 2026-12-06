#!/usr/bin/env bash
set -euo pipefail
fixture=$(cd "$(dirname "$0")" && pwd)
run=${STUDIO_GATE_RUN_DIR:?Provide a fresh suite directory}
mkdir -p "$run"
test ! -e "$run/result.txt"
pins="$run/pins.json"
python - "$pins" <<'PY'
from pathlib import Path
from hashlib import sha256
import json
import os
import subprocess
import sys

pins = Path(sys.argv[1])
objects = subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"],text=True).splitlines()
assert objects == [os.environ[key] for key in ("STUDIO_EXACT_HEAD","STUDIO_EXACT_TREE","STUDIO_EXACT_DIST")], objects
paths = subprocess.check_output(["git","ls-files","-z","dist"]).decode().rstrip("\0").split("\0")
for path in paths:
    expected = subprocess.check_output(["git","rev-parse",f"HEAD:{path}"],text=True).strip()
    actual = subprocess.check_output(["git","hash-object",path],text=True).strip()
    assert expected == actual, path
pins.write_text(json.dumps(dict(zip(("head","tree","dist"),objects)),indent=2)+"\n")
manifest = "".join(f"{sha256(Path(path).read_bytes()).hexdigest()}  {path}\n" for path in paths)
(pins.parent/"tracked-dist-sha256.txt").write_text(manifest)
print(f"verified exact source {objects[0]} and {len(paths)} tracked frontend objects")
PY
run_mode() {
    local mode=$1
    local mode_dir="$run/$mode"
    local entry="$run/run-pytest-$mode"
    mkdir -p "$mode_dir"
    cat > "$entry" <<EOF
#!/usr/bin/env bash
exec "${STUDIO_GATE_PYTEST:?Provide an absolute pytest executable}" -o cache_dir="$mode_dir/cache" "\$@"
EOF
    chmod 700 "$entry"
    export STUDIO_QA_OUT="$mode_dir"
    export STUDIO_QA_PYTEST="$entry"
    export STUDIO_QA_PINS="$pins"
    bash "$fixture/run.sh" "$mode"
}
failed=0
modes=(full wrong-existing half-only missing-ref background)
if [[ -n "${STUDIO_GATE_MODES:-}" ]]; then
    read -r -a modes <<< "$STUDIO_GATE_MODES"
fi
for ((index=0; index<${#modes[@]}; index+=2)); do
    pids=()
    batch=()
    for ((j=index; j<index+2 && j<${#modes[@]}; j++)); do
        mode=${modes[j]}
        (run_mode "$mode") > "$run/$mode-console.log" 2>&1 &
        pids+=("$!")
        batch+=("$mode")
    done
    for ((j=0; j<${#pids[@]}; j++)); do
        rc=0
        wait "${pids[j]}" || rc=$?
        printf '%s %d\n' "${batch[j]}" "$rc" | tee -a "$run/result.txt"
        if ((rc!=0)); then
            failed=1
            tail -24 "$run/${batch[j]}-console.log"
        fi
    done
done
exit "$failed"
