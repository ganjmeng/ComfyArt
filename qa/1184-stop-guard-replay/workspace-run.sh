#!/usr/bin/env bash
set -euo pipefail
umask 077

exact=/workspace/scratch/comfyart-1110-paid-cap-fix/ComfyArt
baseline=/workspace/scratch/comfyart-1138-quote-source/baseline/ComfyArt
python=/workspace/.comfyart-test/bin/python
network_guard=/workspace/scratch/comfyart-1090-main-sync/loopback.so
diagnostic=/workspace/scratch/comfyart-1110-paid-cap
target=tests/test_paid_gen_guard.py::test_s8_replay_claude_code_fifth_paid_submit_is_zero

out=$(realpath -m "${1:?Provide a new evidence directory}")
rounds=${2:-10}
[[ "$rounds" =~ ^(10|11|12|13|14|15)$ ]]
[[ ! -e "$out" && -r "$network_guard" ]]
[[ $(git -C "$exact" rev-parse HEAD) == abaf51b3d5249b2e5c5f28650cbf7c10a2a41015 ]]
[[ $(git -C "$baseline" rev-parse HEAD) == 9db927553255a86a232e4efd698da977db7cac9e ]]
[[ -z $(git -C "$exact" status --porcelain) && -z $(git -C "$baseline" status --porcelain) ]]
mkdir -p "$out"

for source_tree in "$exact" "$baseline"; do
  git -C "$source_tree" rev-parse HEAD 'HEAD^{tree}' HEAD:dist
done > "$out/pins.txt"
sha256sum "$network_guard" "$diagnostic/paid_cap_interleave.py" > "$out/harness-sha256.txt"
"$python" -B -c 'import platform, pytest, xdist; print(platform.python_version(), pytest.__version__, xdist.__version__)' > "$out/tool-versions.txt"
df -Pk /workspace > "$out/disk-before.txt"

run_case() (
  checkout=$1
  label=$2
  trace=$3
  shift 3
  task_tmp=$(mktemp -d /tmp/ca1184-guard-XXXXXX)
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

df -Pk /workspace > "$out/disk-after.txt"
while read -r _ task_tmp; do [[ ! -e "$task_tmp" ]]; done < "$out/cleanup-paths.txt"
[[ -z $(git -C "$exact" status --porcelain) && -z $(git -C "$baseline" status --porcelain) ]]
