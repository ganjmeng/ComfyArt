#!/usr/bin/env bash
# ComfyArt merge gate. Usage: scripts/gate.sh <slug> [--require-node | --allow-missing-node]
#   (worktree = $GATE_ROOT/wt_<slug without '-'>)
# Env: GATE_ROOT (/workspace), GATE_MAIN (/workspace/ComfyArt, node_modules source),
#      GATE_PY (/workspace/ca-venv/bin/python), GATE_PORTS ("9392", e2e mock ports),
#      GATE=1 (caller-side gate mode: a missing node is fatal, same as --require-node)
#      GATE_UNIT_WORKERS (default 4; 0 = serial), GATE_E2E_WORKERS (default 2, hard cap 2; 0 = serial)
# pytest-xdist is optional: if `import xdist` fails, both pools stay serial.
# #724: node-unit = the frontend unit tests that bundle src/ with rolldown and run it in node. The gate prints how
# many of them the selected stages contain, and when node/node_modules is missing it prints SKIPPED <n> and fails:
# a missing node is never a pass. --allow-missing-node is only for a deliberate Python-only local check.
set -u -o pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
. "$HERE/gate_lib.sh"
REQUIRE_NODE=1   # #724: default strict — the gate needs node for tsc + vite build anyway
S=""
for a in "$@"; do
  case "$a" in
    --require-node) REQUIRE_NODE=1 ;;
    --allow-missing-node) REQUIRE_NODE=0 ;;
    -*) echo "gate.sh: unknown option '$a' (usage: gate.sh <slug> [--require-node|--allow-missing-node])" >&2; exit 2 ;;
    *) [ -z "$S" ] || { echo "gate.sh: unexpected argument '$a' (usage: gate.sh <slug> [--require-node|--allow-missing-node])" >&2; exit 2; }; S=$a ;;
  esac
done
[ "${GATE:-0}" = 1 ] && REQUIRE_NODE=1   # #724: GATE=1 in the caller env is strict even with --allow-missing-node
S=${S:?usage: gate.sh <slug> [--require-node|--allow-missing-node]}
ROOT=${GATE_ROOT:-/workspace}; MAIN=${GATE_MAIN:-$ROOT/ComfyArt}; PY=${GATE_PY:-$ROOT/ca-venv/bin/python}
W=${GATE_WT:-$ROOT/wt_${S//-/}}
LOGDIR=$(mktemp -d "/tmp/gate_${S//-/}_XXXX"); RC=0
NODE_MODULES_OWNED=0
STAGING_COMPLETE=0
XDIST=0
gate_xdist_available "$PY" && XDIST=1
# Pure unit tests can use the wider pool. Playwright and the E2E stage share the capped pool
# so a 15 GiB / 0-swap host never starts more than two headless Chromium processes.
UNIT_WORKERS=$(gate_resolve_workers 4 0 "${GATE_UNIT_WORKERS-}" "$XDIST")
E2E_WORKERS=$(gate_resolve_workers 2 2 "${GATE_E2E_WORKERS-}" "$XDIST")
# Fixed listeners: mock WaveSpeed (9392 + sibling 8392), confirm-fixture vite (5210),
# svg826 vite (8766), provider-admin vite (5174), plus whatever GATE_PORTS guards.
SERIAL_PORTS="9392 8392 5210 8766 5174 ${GATE_PORTS:-9392}"
fail() { RC=1; echo "$S GATE_FAIL: $*"; }
archive() {
  [ "$RC" = 0 ] && return
  local a="$LOGDIR.failure.tar.gz"; tar -czf "$a" -C "$LOGDIR" . 2>/dev/null
  echo "$S FAILURE_LOGS: $a (tracebacks in $LOGDIR)"
}
cleanup() {
  # Only touch the worktree if this run owns it (marker written after pre-checks passed).
  if [ -f "$W/.gate_owned" ] && [ "$(cat "$W/.gate_owned" 2>/dev/null)" = "$$" ]; then
    if cd "$W"; then
      if [ "$STAGING_COMPLETE" = 1 ]; then
        git checkout -q -- dist 2>/dev/null
        git clean -fdq dist
      fi
      if [ "$NODE_MODULES_OWNED" = 1 ]; then
        rm -rf node_modules
      fi
      rm -f .gate_owned
      git status --porcelain | head -2
    fi
  fi
  archive; echo "$S GATE_EXIT=$RC"; exit $RC; }
trap cleanup EXIT
trap 'RC=130; exit 130' INT TERM

gate_check_wt_name "$W" || { RC=2; exit 2; }
gate_check_no_node_modules "$W" || { RC=2; exit 2; }
[ -e "$W/.gate_owned" ] && { echo "GATE_FAIL: $W/.gate_owned exists (another gate run, or stale marker: remove it)" >&2; RC=2; exit 2; }
# concurrency pre-checks before ANY pytest stage (repeated before E2E)
gate_check_no_pytest || { RC=2; exit 2; }
# shellcheck disable=SC2086
gate_check_ports_free ${GATE_PORTS:-9392} || { RC=2; exit 2; }
cd "$W" || { fail "cannot enter worktree $W"; exit 1; }
if ! (set -C; printf '%s\n' "$$" > .gate_owned); then
  gate_die "$W/.gate_owned could not be acquired"
  RC=2; exit 2
fi
if [ -d "$MAIN/node_modules" ]; then
  mkdir node_modules || { fail "cannot reserve $W/node_modules for dependency staging"; exit 1; }
  NODE_MODULES_OWNED=1
  if ! gate_copy_node_modules "$MAIN/node_modules" "$W/node_modules"; then
    fail "cannot stage Node dependencies from $MAIN/node_modules into $W/node_modules"
    exit 1
  fi
fi
STAGING_COMPLETE=1

# --- #724: node-unit preflight — count the frontend unit tests and never skip them silently ---
NODE_READY=0
NODE_SKIP_ENV=""
if gate_node_ready "$W" 2>"$LOGDIR/node-ready.err"; then
  NODE_READY=1
else
  cat "$LOGDIR/node-ready.err" >&2
  # Count what cannot run: collect with the node tests forced to skip; conftest writes the report. An unrelated
  # import error must not cost the SKIPPED count, hence --continue-on-collection-errors.
  env -u WAVESPEED_API_KEY -u KIE_API_KEY GATE=1 COMFYART_SKIP_NODE_TESTS=1 \
    GATE_NODE_UNIT_JSON="$LOGDIR/node-unit.json" \
    "$PY" -m pytest -q -p no:cacheprovider --co --continue-on-collection-errors \
    tests -k "not e2e" -m "not gate_skip" >"$LOGDIR/node-unit.collect.log" 2>&1
  NODE_UNIT_N=$(gate_node_unit_total "$LOGDIR/node-unit.json") || NODE_UNIT_N="?"
  echo "$S node-unit: SKIPPED $NODE_UNIT_N tests (node/node_modules missing; npm ci in $MAIN)"
  if [ "$REQUIRE_NODE" = 1 ]; then
    fail "node-unit: $NODE_UNIT_N node tests cannot run; install node + npm ci (or --allow-missing-node for a Python-only check)"
    exit 1
  fi
  NODE_SKIP_ENV="COMFYART_SKIP_NODE_TESTS=1"
fi

npx tsc --noEmit -p . >"$LOGDIR/tsc.log" 2>&1 && echo "$S TSC_OK" || fail "tsc (see $LOGDIR/tsc.log)"

stage() { # name, -k expr  (#712: every stage also drops @pytest.mark.gate_skip tests; each carries a reason + issue)
  local n=$1 k=$2
  local t0=$SECONDS
  local log="$LOGDIR/$n.log"
  local collect_ec=0 collect_log="" ec=0 jsons="" bucket_rc=0
  : >"$log"
  # One pytest process per bucket. Collection is part of that process (conftest writes the
  # node-unit report + a "N tests collected" line); there is no second --co pass.
  # shellcheck disable=SC2086
  _run_one() {
    local label=$1 wn=$2 json=$3
    shift 3
    local sub="$LOGDIR/$n.$label.log" xargs
    xargs=$(gate_xdist_args "$wn")
    env -u WAVESPEED_API_KEY -u KIE_API_KEY -u COMFYART_SKIP_NODE_TESTS GATE=1 no_proxy='*' \
      ${NODE_SKIP_ENV:-} GATE_NODE_UNIT_JSON="$json" \
      "$PY" -m pytest -q -rs -p no:cacheprovider $xargs "$@" -k "$k" -m "not gate_skip" >"$sub" 2>&1
    local subec=$?
    cat "$sub" >>"$log"
    if gate_collection_failed "$sub" || [ "$subec" -eq 4 ]; then
      collect_ec=$subec
      collect_log=$sub
      return 2
    fi
    if [ "$subec" -ne 0 ] && [ "$subec" -ne 5 ]; then
      [ "$ec" -eq 0 ] && ec=$subec
    fi
    jsons="$jsons $json"
    return 0
  }
  local primary=$UNIT_WORKERS
  [ "$n" = E2E ] && primary=$E2E_WORKERS
  if [ "$primary" -eq 0 ]; then
    # Serial fallback (no xdist, or workers=0): one process, no extra collection split.
    _run_one all 0 "$LOGDIR/$n.node-unit.json" tests || bucket_rc=$?
  else
    local -A serial_set=()
    local f
    while IFS= read -r f; do
      [ -n "$f" ] || continue
      serial_set["$f"]=1
    done < <(gate_list_port_files tests $SERIAL_PORTS; gate_list_quiet_browser_files tests)
    local -a pw_files=() serial_files=() ignores=()
    # UNIT only: Playwright files must not ride the wide pool (that would be 4 Chromiums).
    if [ "$n" = UNIT ]; then
      while IFS= read -r f; do
        [ -n "$f" ] || continue
        [ -n "${serial_set[$f]:-}" ] && continue
        pw_files+=("$f")
        ignores+=(--ignore="$f")
      done < <(gate_list_playwright_files tests)
    fi
    if [ "${#serial_set[@]}" -gt 0 ]; then
      while IFS= read -r f; do
        [ -n "$f" ] || continue
        serial_files+=("$f")
        ignores+=(--ignore="$f")
      done < <(printf '%s\n' "${!serial_set[@]}" | sort)
    fi
    bucket_rc=0
    _run_one pure "$primary" "$LOGDIR/$n.node-unit.pure.json" tests "${ignores[@]}" || bucket_rc=$?
    if [ "$bucket_rc" -ne 2 ] && [ "$n" = UNIT ] && [ "${#pw_files[@]}" -gt 0 ]; then
      bucket_rc=0
      _run_one pw "$E2E_WORKERS" "$LOGDIR/$n.node-unit.pw.json" "${pw_files[@]}" || bucket_rc=$?
    fi
    if [ "$bucket_rc" -ne 2 ] && [ "${#serial_files[@]}" -gt 0 ]; then
      bucket_rc=0
      _run_one serial 0 "$LOGDIR/$n.node-unit.serial.json" "${serial_files[@]}" || bucket_rc=$?
    fi
  fi
  if [ "$bucket_rc" -eq 2 ]; then   # no count on a broken collection (pytest's partial N would mislead)
    echo "$S $n: collected=COLLECTION_ERROR collect_exit=$collect_ec"; gate_collect_err_tail "$collect_log"
    fail "$n collection exit $collect_ec"; return
  fi
  local cnt=""
  # shellcheck disable=SC2086
  if [ -n "${jsons# }" ]; then
    cnt=$(gate_collected_from_json $jsons) || cnt=""
  fi
  if [ -z "$cnt" ]; then
    cnt=$(gate_collected_count "$log") || cnt=""
  fi
  if [ -z "$cnt" ] || [ "$cnt" = 0 ]; then
    echo "$S $n: collected=COLLECTION_ERROR collect_exit=5"
    fail "$n collected no tests"
    return
  fi
  echo "$S $n: collected=${cnt:-?} collect_exit=0"
  if [ "$n" = UNIT ] && [ "$NODE_READY" = 1 ]; then
    local nn
    # shellcheck disable=SC2086
    if nn=$(gate_node_unit_total_sum $jsons) && [ "$nn" -gt 0 ]; then
      # shellcheck disable=SC2086
      gate_node_unit_ready_all $jsons || fail "$n node-unit: conftest reports node not ready; $nn node tests would skip"
      echo "$S $n node-unit: $nn tests (node $(node -v 2>/dev/null || echo '?'))"
    else
      fail "$n node-unit: no node tests counted although node is ready (report $LOGDIR/$n.node-unit*.json)"
    fi
  fi
  echo "$S $n: duration=$((SECONDS - t0))s"
  grep -E "^FAILED|^ERROR|passed|failed" "$log" | sed "s/^/$S $n: /"
  echo "$S $n: exit=$ec"
  [ "$ec" = 0 ] || fail "$n pytest exit $ec"
  gate_check_log_errors "$log" || fail "$n has error lines"
}
stage UNIT "not e2e"  # #712: the whole unit suite, not only names containing "skill"
npx vite build >"$LOGDIR/build.log" 2>&1 && echo "$S BUILD_OK(local, not committed)" || fail "vite build"
gate_check_no_pytest || { fail "pytest already running"; exit; }
# shellcheck disable=SC2086
gate_check_ports_free ${GATE_PORTS:-9392} || { fail "ports busy"; exit; }
stage E2E "(skill and e2e) or 650 or creator or (e2e and 712)"
