#!/usr/bin/env bash
set -euo pipefail
work=$(cd "$(dirname "$0")" && pwd -P)
guard=$(realpath -e "${1:?Path to the existing shared loopback.c}")
shift
scratch=$(mktemp -d "${KIGU_QA_TMP:-/dev/shm}/kigu-small.XXXXXX")
trap 'rm -r -- "$scratch"' EXIT
cc -shared -fPIC "$guard" -o "$scratch/loopback.so" -ldl
TMPDIR="$scratch" LD_PRELOAD="$scratch/loopback.so" PYTHONDONTWRITEBYTECODE=1 "${KIGU_QA_PYTHON:-python3}" - "$work/replay.py" "$@" <<'PY'
from pathlib import Path
import sys
path = Path(sys.argv.pop(1))
# Read back the saved HTML without depending on file URL navigation. Integer line
# height keeps the PNG clip's origin on a physical pixel at each requested size.
source = path.read_text().replace("page.goto(saved.as_uri())", "page.set_content(saved.read_text())")
source = source.replace("font:16px/1.2 sans-serif", "font:16px/20px sans-serif")
exec(compile(source, str(path), "exec"), {"__file__":str(path), "__name__":"__main__"})
PY
