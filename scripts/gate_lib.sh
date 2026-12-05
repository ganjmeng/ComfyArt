# shellcheck shell=bash
# Pre-check helpers for scripts/gate.sh. Sourced by gate.sh and tests/test_skill_gate_precheck.py.

gate_die() { echo "GATE_FAIL: $*" >&2; return 1; }

# Reject worktree dirs whose basename has a hyphen (breaks python imports of the checkout).
gate_check_wt_name() {
  local base sug; base=$(basename "$1"); sug=${base//-/}
  case "$sug" in wt_*) ;; *) sug="wt_$sug";; esac
  case "$base" in *-*) gate_die "worktree name '$base' contains '-'; use e.g. $sug (hyphens break imports)"; return 1;; esac
  [ -d "$1" ] || { gate_die "worktree dir $1 not found"; return 1; }
}

# Fail if node_modules already exists in the target worktree.
gate_check_no_node_modules() {
  if [ -e "$1/node_modules" ] || [ -L "$1/node_modules" ]; then
    gate_die "$1/node_modules already exists; remove it (rm -rf $1/node_modules) and rerun"; return 1
  fi
}

# The gate owns the destination directory. Copy its contents to preserve links within the package tree.
gate_copy_node_modules() {
  local source=$1 destination=$2
  if cp -al "$source/." "$destination" 2>/dev/null; then
    return 0
  fi
  # Clear partial entries without giving up ownership of the destination directory.
  find "$destination/." ! -name . -prune -exec rm -rf -- {} + || return 1
  echo "node_modules: hard links unavailable, copying dependencies"
  cp -a "$source/." "$destination"
}

# Fail if another pytest process is running (excluding ourselves).
gate_check_no_pytest() {
  local pids; pids=$(pgrep -f "${GATE_PYTEST_PATTERN:-python.* -m pytest}" | grep -vx "$$" || true)
  if [ -n "$pids" ]; then
    gate_die "another pytest is running (pids: $(echo $pids)); wait or kill it before running the gate"; return 1
  fi
}

# Fail if any listed TCP port is busy on 127.0.0.1.
gate_check_ports_free() {
  local p busy=""
  for p in "$@"; do
    if (exec 3<>"/dev/tcp/127.0.0.1/$p") 2>/dev/null; then busy="$busy $p"; fi
  done
  [ -z "$busy" ] || { gate_die "e2e port(s) busy:$busy; stop the old server (ss -ltnp | grep <port>)"; return 1; }
}

# Count "error" lines in a pytest log, ignoring pytest summary words like "0 errors" not present
# and test names. Prints matching lines; returns 1 if any.
gate_check_log_errors() {
  local hits
  hits=$(grep -nE '(^|[^A-Za-z_])(error|ERROR)([^A-Za-z_]|$)' "$1" | grep -vE '^[0-9]+:(PASSED|SKIPPED) ' || true)
  if [ -n "$hits" ]; then echo "$hits" | head -20 >&2; gate_die "error lines found in $1"; return 1; fi
}

# Tail of a failed --co log without pytest's own "N/M tests collected, K error" summary line
# (that partial N would contradict collected=COLLECTION_ERROR).
gate_collect_err_tail() {
  tail -20 "$1" | grep -vE '^[0-9]+(/[0-9]+)? tests? (collected|selected)'
  return 0
}

# --- #724: node-unit tests (tests/js/*.ts run through rolldown + node) ---
# Same readiness condition as tests/conftest.py node_ready(): a `node` binary and node_modules/.bin/rolldown.
# Without both, the frontend unit tests skip silently, so the gate must never count that run as green.
gate_node_ready() {
  local wt=${1:?usage: gate_node_ready <worktree>}
  command -v node >/dev/null 2>&1 || {
    gate_die "node-unit: node not found in PATH; install Node so the frontend unit tests can run"; return 1; }
  [ -x "$wt/node_modules/.bin/rolldown" ] || {
    gate_die "node-unit: $wt/node_modules/.bin/rolldown missing; run npm ci so the frontend unit tests can run"; return 1; }
  return 0
}

# True when the report written by tests/conftest.py says its node_ready() was true.
gate_node_unit_ready() {
  local json=${1:-}
  [ -n "$json" ] && [ -f "$json" ] || return 1
  grep -q '"ready"[[:space:]]*:[[:space:]]*true' "$json"
}

# Total written by tests/conftest.py when GATE_NODE_UNIT_JSON is set.
# Prints the number; returns 1 with no output when the report is missing/unreadable.
gate_node_unit_total() {
  local json=${1:-} total
  [ -n "$json" ] && [ -f "$json" ] || return 1
  total=$(sed -n 's/.*"total"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$json" | head -1)
  [ -n "$total" ] || return 1
  printf '%s' "$total"
}

# Sum node-unit totals across the bucket reports of one stage. Every named file must be readable.
gate_node_unit_total_sum() {
  local f n t=0
  [ "$#" -gt 0 ] || return 1
  for f in "$@"; do
    [ -n "$f" ] || continue
    n=$(gate_node_unit_total "$f") || return 1
    t=$((t + n))
  done
  printf '%s' "$t"
}

# True only when every named report says node_ready() was true.
gate_node_unit_ready_all() {
  local f any=0
  [ "$#" -gt 0 ] || return 1
  for f in "$@"; do
    [ -n "$f" ] || continue
    [ -f "$f" ] || return 1
    any=1
    gate_node_unit_ready "$f" || return 1
  done
  [ "$any" = 1 ]
}

# Sum the "collected" fields conftest writes next to the node-unit total (selected tests, after -k/-m).
gate_collected_from_json() {
  local f n t=0 any=0
  [ "$#" -gt 0 ] || return 1
  for f in "$@"; do
    [ -n "$f" ] && [ -f "$f" ] || return 1
    n=$(sed -n 's/.*"collected"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$f" | head -1)
    [ -n "$n" ] || return 1
    t=$((t + n))
    any=1
  done
  [ "$any" = 1 ] || return 1
  printf '%s' "$t"
}

# Fallback count from pytest/conftest lines "N tests collected" (or "N/M tests collected"). Sums every match.
gate_collected_count() {
  local log=${1:-} nums
  [ -n "$log" ] && [ -f "$log" ] || return 1
  nums=$(grep -E '^[0-9]+(/[0-9]+)? tests? (collected|selected)' "$log" | grep -oE '^[0-9]+' || true)
  [ -n "$nums" ] || return 1
  printf '%s\n' "$nums" | awk '{t+=$1} END {print t}'
}

# True when the log shows collection itself failed (pytest exit 2), not a later test failure.
gate_collection_failed() {
  local log=${1:-}
  [ -n "$log" ] && [ -f "$log" ] || return 1
  grep -qE 'ERROR collecting |Interrupted:.*during collection|errors during collection|ImportError while loading conftest|^INTERNALERROR' "$log"
}

# --- pytest-xdist: optional. Missing xdist or a worker count of 0 is serial. ---
# True (return 0) when this interpreter can import pytest-xdist.
gate_xdist_available() {
  local py=${1:?usage: gate_xdist_available <python>}
  "$py" -c "import xdist" >/dev/null 2>&1
}

# gate_resolve_workers DEFAULT CAP ENV HAS_XDIST
# CAP 0 means no cap. HAS_XDIST is 0 or 1. Empty ENV selects DEFAULT.
# A non-numeric ENV falls back to DEFAULT. 0 forces serial. No xdist forces 0.
# When CAP > 0 the result is never larger than CAP (E2E / Playwright stay at 2).
gate_resolve_workers() {
  local default=${1:?} cap=${2:?} envv=${3-} has=${4:?} n
  if [ "$has" != 1 ]; then
    printf '0'
    return 0
  fi
  if [ -z "$envv" ]; then
    n=$default
  else
    case "$envv" in
      *[!0-9]*) n=$default ;;
      *) n=$envv ;;
    esac
  fi
  if [ "$cap" -gt 0 ] && [ "$n" -gt "$cap" ]; then
    n=$cap
  fi
  printf '%s' "$n"
}

# Args for pytest, or nothing when N is 0 (serial). loadfile keeps a file on one worker
# so a module-scoped fixture (fixed port, shared screenshot dir) cannot split across processes.
gate_xdist_args() {
  local n=${1:?}
  if [ "$n" -le 0 ]; then
    return 0
  fi
  printf '%s\n' "-n $n --dist loadfile"
}

# test_*.py files under DIR whose source mentions any of the given ports as a whole number.
# Non-numeric port tokens are ignored. Missing DIR prints nothing.
gate_list_port_files() {
  local dir=${1:?} re="" p f
  shift
  [ -d "$dir" ] || return 0
  for p in "$@"; do
    case "$p" in
      ''|*[!0-9]*) continue ;;
    esac
    case "|$re|" in
      *"|$p|"*) continue ;;
    esac
    re="${re:+$re|}$p"
  done
  [ -n "$re" ] || return 0
  for f in "$dir"/test_*.py; do
    [ -f "$f" ] || continue
    if grep -qE "(^|[^0-9])($re)([^0-9]|$)" "$f"; then
      printf '%s\n' "$f"
    fi
  done
}

# Live-page tests that must finish inside mcp_commands' 20s command budget.
# test_e2e_auto_chain_707.py passes in a few seconds alone and misses that budget when a
# second headless Chromium is on the same host, so the gate runs it in the serial bucket.
gate_list_quiet_browser_files() {
  local dir=${1:?} name f
  [ -d "$dir" ] || return 0
  for name in test_e2e_auto_chain_707.py; do
    f="$dir/$name"
    [ -f "$f" ] && printf '%s\n' "$f"
  done
}

# test_*.py files that reference playwright (Chromium). Routed off the wide unit worker pool.
gate_list_playwright_files() {
  local dir=${1:?} f
  [ -d "$dir" ] || return 0
  for f in "$dir"/test_*.py; do
    [ -f "$f" ] || continue
    if grep -q 'playwright' "$f"; then
      printf '%s\n' "$f"
    fi
  done
}
