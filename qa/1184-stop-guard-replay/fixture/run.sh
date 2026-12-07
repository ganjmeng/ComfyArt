#!/usr/bin/env bash
set -euo pipefail
umask 077

diagnostic=$(cd -- "$(dirname -- "$0")" && pwd)
exact=$(realpath -e "${1:?Provide the clean #1184 ComfyArt checkout}")
baseline=$(realpath -e "${2:?Provide a clean main ComfyArt checkout at 9db92755}")
out=$(realpath -m "${3:?Provide a new evidence directory}")
python=$(command -v "${REPLAY_PYTHON:-python3}")
compiler=$(command -v "${CC:-cc}")
target=tests/test_paid_gen_guard.py::test_s8_replay_claude_code_fifth_paid_submit_is_zero

rounds=${4:-10}
[[ "$rounds" =~ ^(10|11|12|13|14|15)$ ]]
[[ ! -e "$out" ]]
[[ $(git -C "$exact" rev-parse HEAD) == abaf51b3d5249b2e5c5f28650cbf7c10a2a41015 ]]
[[ $(git -C "$baseline" rev-parse HEAD) == 9db927553255a86a232e4efd698da977db7cac9e ]]
[[ -z $(git -C "$exact" status --porcelain) && -z $(git -C "$baseline" status --porcelain) ]]
mkdir -p "$out"

scratch_root=${TMPDIR:-/tmp}
guard_tmp=$(mktemp -d "$scratch_root/ca1184-loopback-XXXXXX")
trap 'rm -r -- "$guard_tmp"' EXIT
network_guard=$guard_tmp/loopback.so
"$compiler" -Wall -Wextra -shared -fPIC -o "$network_guard" "$diagnostic/loopback.c" -ldl

for source_tree in "$exact" "$baseline"; do
  git -C "$source_tree" rev-parse HEAD 'HEAD^{tree}' HEAD:dist
done > "$out/pins.txt"
(cd -- "$diagnostic" && sha256sum loopback.c paid_cap_interleave.py run.sh) > "$out/harness-sha256.txt"
"$python" -B -c 'import platform, pytest, xdist; print(platform.python_version(), pytest.__version__, xdist.__version__)' > "$out/tool-versions.txt"
df -Pk -- "$out" > "$out/disk-before.txt"

run_case() (
  checkout=$1
  label=$2
  trace=$3
  shift 3
  task_tmp=$(mktemp -d "$scratch_root/ca1184-guard-XXXXXX")
  trap 'rm -r -- "$task_tmp"' EXIT
  mkdir -p "$task_tmp/home"
  printf '%s %s\n' "$label" "$task_tmp" >> "$out/cleanup-paths.txt"
  cd "$checkout"
  env -i HOME="$task_tmp/home" TMPDIR="$task_tmp" PATH="$PATH" LANG=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$checkout:$checkout/..:$diagnostic" \
    GATE=1 COMFYART_SKIP_NODE_TESTS=1 LD_PRELOAD="$network_guard" COMFYART_PAID_CAP_TRACE="$trace" \
    "$python" -m pytest -q -p no:cacheprovider --color=no --tb=short \
      --basetemp="$task_tmp/pytest" --junitxml="$out/$label.xml" "$@" | tee "$out/$label.log"
)

# Keep scheduling evidence from the two ordinary fixtures separate from the forced order.
for ((round=1;round<=rounds;round++)); do
  printf -v label 'ordinary-%02d' "$round"
  status=0
  run_case "$exact" "$label" '' -n 4 --dist loadfile "$target" \
    tests/test_mcp_paid_guard_730.py tests/test_external_agent_238.py tests/test_quote_resubmit_1144.py || status=$?
  printf '%s %s\n' "$label" "$status" >> "$out/exit-status.txt"
done

for label in controlled-baseline controlled-exact; do
  checkout=$exact
  if [[ $label == controlled-baseline ]]; then checkout=$baseline; fi
  status=0
  run_case "$checkout" "$label" "$out/$label.jsonl" -p paid_cap_interleave "$target" || status=$?
  printf '%s %s\n' "$label" "$status" >> "$out/exit-status.txt"
done

df -Pk -- "$out" > "$out/disk-after.txt"
while read -r _ task_tmp; do [[ ! -e "$task_tmp" ]]; done < "$out/cleanup-paths.txt"
[[ -z $(git -C "$exact" status --porcelain) && -z $(git -C "$baseline" status --porcelain) ]]
