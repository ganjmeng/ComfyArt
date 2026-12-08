#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd)
external=${PLACEMENT_COMPAT_EXTERNAL:-/workspace/scratch/comfyart-1222-external-source-proof/quote-confirm-fixture/source}
localrepo=${PLACEMENT_COMPAT_LOCAL:-/workspace/scratch/comfyart-1223-local-placement-authority-audit/ComfyArt}
base=656a5e3007051325d870bd822ac6752e4fb2102f
target="$root/browser-candidate"
stamp=$(mktemp -d /dev/shm/ca-placement-browser-pin.XXXXXX)
trap 'rm -r -- "$stamp"' EXIT
mkdir -p "$target" "$stamp/ComfyArt/bot" "$stamp/ComfyArt/tests"
git -C "$target" init -q
/workspace/.comfyart-test/bin/python - "$target" "$external" "$localrepo" <<'PY'
import pathlib, sys
target, *roots = map(pathlib.Path, sys.argv[1:])
queue = [root / '.git' / 'objects' for root in roots]
stores = []
while queue:
    obj = queue.pop(0).resolve()
    if obj in stores or not obj.is_dir():
        continue
    stores.append(obj)
    pointers = obj / 'info' / 'alternates'
    if pointers.is_file():
        queue.extend(obj / p for p in pointers.read_text().splitlines() if p)
(target / '.git' / 'objects' / 'info' / 'alternates').write_text(''.join(f'{p}\n' for p in stores))
PY
/workspace/.comfyart-test/bin/python "$root/compose.py" "$external" "$localrepo" "$stamp/ComfyArt"
export GIT_INDEX_FILE="$stamp/index"
export GIT_NO_LAZY_FETCH=1
git -C "$target" read-tree "$base" 2>"$stamp/git.log"
paths=(bot/local_llm.py bot/skill_output.py tests/test_meta_ads_creative_director_911.py tests/test_product_packaging_flow.py)
for path in "${paths[@]}"; do
    blob=$(git -C "$target" hash-object -w "$stamp/ComfyArt/$path" 2>>"$stamp/git.log")
    git -C "$target" update-index --cacheinfo 100644,"$blob","$path" 2>>"$stamp/git.log"
done
(
    cd "$stamp/ComfyArt"
    sha256sum --quiet -c "$root/combined-sha256"
)
tree=$(git -C "$target" write-tree 2>>"$stamp/git.log")
export GIT_AUTHOR_NAME=Codex GIT_AUTHOR_EMAIL=codex@openai.com
export GIT_COMMITTER_NAME=Codex GIT_COMMITTER_EMAIL=codex@openai.com
export GIT_AUTHOR_DATE=2026-12-08T15:03:00Z GIT_COMMITTER_DATE=2026-12-08T15:03:00Z
pin=$(git -C "$target" commit-tree "$tree" -p "$base" -m 'Test Local and external placement on a shared source tree' 2>>"$stamp/git.log")
git -C "$target" rev-parse "$pin" "$pin^{tree}" "$pin:dist" > "$root/browser.pins" 2>>"$stamp/git.log"
git -C "$target" diff --check "$base" "$pin" 2>>"$stamp/git.log"
git -C "$target" diff --full-index "$base" "$pin" > "$root/combined-from-656a.patch" 2>>"$stamp/git.log"
cat "$root/browser.pins"
