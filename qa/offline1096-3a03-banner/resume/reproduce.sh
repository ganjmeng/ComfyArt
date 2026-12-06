#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 3 ]]; then
    printf '%s\n' 'Usage: reproduce.sh LOCAL_GIT_REPOSITORY FULL_COMMIT NEW_OUTPUT_DIRECTORY' >&2
    exit 2
fi
source_repo=$1
revision=$2
output=$3
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
python_exec=${PYTEST_PYTHON:-python3}

mkdir -p "$output"
mkdir "$output/ComfyArt"
git -C "$source_repo" archive "$revision" -- api bot tests timeline src/locales \
    __init__.py nodes.py pyproject.toml package.json | tar -xf - -C "$output/ComfyArt"
cp "$script_dir/test_banner_resume_audit_1096.py" "$output/ComfyArt/tests/"
cd "$output/ComfyArt"

fixture_env=(PATH="$PATH" LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1)
if [[ -n ${LOOPBACK_GUARD:-} ]]; then
    fixture_env+=(LD_PRELOAD="$LOOPBACK_GUARD")
fi
env -i "${fixture_env[@]}" "$python_exec" -m pytest -qs -p no:cacheprovider tests/test_banner_resume_audit_1096.py \
    2>&1 | tee ../http-resume.log
