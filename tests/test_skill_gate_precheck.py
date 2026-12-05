"""Pre-check helpers of scripts/gate_lib.sh (gate hardening)."""
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "scripts" / "gate_lib.sh"
ROOT = Path(__file__).resolve().parents[1]


def _run(fn: str, *args: str, env=None):
    q = " ".join(f"'{a}'" for a in args)
    return subprocess.run(["bash", "-c", f". '{LIB}'; {fn} {q}"], capture_output=True, text=True, env=env)


def test_rejects_hyphen_worktree(tmp_path):
    d = tmp_path / "wt_foo-bar"; d.mkdir()
    r = _run("gate_check_wt_name", str(d))
    assert r.returncode == 1 and "contains '-'" in r.stderr and "use e.g. wt_foobar " in r.stderr
    q = tmp_path / "qa-711h"; q.mkdir()
    assert "use e.g. wt_qa711h " in _run("gate_check_wt_name", str(q)).stderr
    ok = tmp_path / "wt_foobar"; ok.mkdir()
    assert _run("gate_check_wt_name", str(ok)).returncode == 0


def test_node_modules_exists_fails(tmp_path):
    assert _run("gate_check_no_node_modules", str(tmp_path)).returncode == 0
    (tmp_path / "node_modules").mkdir()
    r = _run("gate_check_no_node_modules", str(tmp_path))
    assert r.returncode == 1 and "already exists" in r.stderr


def test_busy_port_detected():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(1)
    port = s.getsockname()[1]
    try:
        r = _run("gate_check_ports_free", str(port))
        assert r.returncode == 1 and "busy" in r.stderr
    finally:
        s.close()
    assert _run("gate_check_ports_free", str(port)).returncode == 0


def test_running_pytest_detected():
    # Real default pattern (no GATE_PYTEST_PATTERN override): a process whose cmdline is "python ... -m pytest".
    import os, sys, time
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "-m", "pytest"])
    try:
        time.sleep(0.2)
        env = {k: v for k, v in os.environ.items() if k != "GATE_PYTEST_PATTERN"}
        r = _run("gate_check_no_pytest", env=env)
        assert r.returncode == 1 and "another pytest" in r.stderr and str(p.pid) in r.stderr
    finally:
        p.kill()


def test_log_error_lines(tmp_path):
    good = tmp_path / "g.log"; good.write_text("....\n12 passed in 1.0s\n")
    assert _run("gate_check_log_errors", str(good)).returncode == 0
    bad = tmp_path / "b.log"; bad.write_text("ERROR tests/test_x.py - ImportError\n1 error in 0.1s\n")
    r = _run("gate_check_log_errors", str(bad))
    assert r.returncode == 1 and "error lines" in r.stderr


GATE = LIB.parent / "gate.sh"


def _gate_env(tmp_path, wt):
    import os
    return {**os.environ, "GATE_WT": str(wt), "GATE_MAIN": str(tmp_path / "main"),
            "GATE_PY": "/bin/false", "PATH": os.environ["PATH"]}


def test_rejected_worktree_keeps_sentinel_node_modules(tmp_path):
    wt = tmp_path / "wt_sent"; (wt / "node_modules").mkdir(parents=True)
    (wt / "node_modules" / "SENTINEL").write_text("keep")
    r = subprocess.run(["bash", str(GATE), "sent"], capture_output=True, text=True, env=_gate_env(tmp_path, wt))
    assert r.returncode == 2 and "already exists" in r.stderr
    assert (wt / "node_modules" / "SENTINEL").read_text() == "keep"
    assert not (wt / ".gate_owned").exists()


def test_unowned_interrupted_run_keeps_sentinel(tmp_path):
    # Stale marker from another run (not ours): gate must refuse and must not clean anything.
    import signal, time
    wt = tmp_path / "wt_unowned"; wt.mkdir()
    (wt / ".gate_owned").write_text("999999")
    (wt / "dist").mkdir(); (wt / "dist" / "SENTINEL").write_text("keep")
    r = subprocess.run(["bash", str(GATE), "unowned"], capture_output=True, text=True, env=_gate_env(tmp_path, wt))
    assert r.returncode == 2 and ".gate_owned exists" in r.stderr
    assert (wt / "dist" / "SENTINEL").exists() and (wt / ".gate_owned").read_text() == "999999"
    # Interrupt (SIGTERM) a run that is rejected before owning: sentinel node_modules survives.
    wt2 = tmp_path / "wt_intr"; (wt2 / "node_modules").mkdir(parents=True)
    (wt2 / "node_modules" / "SENTINEL").write_text("keep")
    p = subprocess.Popen(["bash", str(GATE), "intr"], env=_gate_env(tmp_path, wt2),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    time.sleep(0.05); p.send_signal(signal.SIGTERM); p.wait(10)
    assert (wt2 / "node_modules" / "SENTINEL").read_text() == "keep"
    assert not (wt2 / ".gate_owned").exists()


def test_collection_error_prints_no_count(tmp_path):
    # A broken collection must report COLLECTION_ERROR, never a misleading collected=N.
    src = (LIB.parent / "gate.sh").read_text()
    assert "collected=COLLECTION_ERROR" in src
    i_err, i_cnt = src.index("collected=COLLECTION_ERROR"), src.index('collected=${cnt:-?}')
    assert i_err < i_cnt and "return" in src[i_err:i_cnt]


def test_concurrency_checks_run_before_unit():
    src = (LIB.parent / "gate.sh").read_text()
    unit = src.index('stage UNIT')
    assert src.index("gate_check_no_pytest") < unit and src.index("gate_check_ports_free") < unit
    assert src.index("gate_check_no_pytest", unit) < src.index('stage E2E')


def test_collection_error_tail_drops_pytest_count_line(tmp_path):
    log = tmp_path / "u.collect.log"
    log.write_text("ERROR tests/test_bad.py - SyntaxError\n"
                   "345/3075 tests collected (2730 deselected), 1 error in 2.10s\n"
                   "1 test collected, 1 error in 0.1s\n")
    r = _run("gate_collect_err_tail", str(log))
    assert r.returncode == 0
    assert "SyntaxError" in r.stdout and "collected" not in r.stdout
    assert "gate_collect_err_tail" in (LIB.parent / "gate.sh").read_text()


# --- #712: UNIT runs the whole unit suite; only gate_skip tests (with reason + issue) drop out ---
def _bash_commands(src: str) -> list[str]:
    """Join backslash continuations and drop comments, so a pytest invocation is one string."""
    cmds, buf = [], ""
    for ln in src.splitlines():
        if ln.strip().startswith("#"):
            continue
        buf += ln
        if ln.rstrip().endswith("\\"):
            buf = buf[:-1] + " "
            continue
        cmds.append(buf)
        buf = ""
    if buf:
        cmds.append(buf)
    return cmds


def test_gate_unit_stage_runs_all_unit_tests():
    sh = (ROOT / "scripts" / "gate.sh").read_text()
    assert 'stage UNIT "not e2e"' in sh
    # Every pytest selection drops gate_skip. The redundant per-stage --co is gone;
    # only the node-missing preflight still collects with --co.
    pytest_cmds = [c for c in _bash_commands(sh) if "-m pytest" in c]
    assert pytest_cmds and all('-m "not gate_skip"' in c for c in pytest_cmds), pytest_cmds
    # `--continue-on-collection-errors` contains the letters "--co"; count the flag itself.
    assert len([c for c in pytest_cmds if " --co " in c]) == 1


def test_gate_skip_marker_registered():
    assert "gate_skip(reason)" in (ROOT / "pyproject.toml").read_text()


def test_every_gate_skip_names_reason_and_issue():
    """#712: every remaining gate_skip names a reason and an issue.

    #731/#802 cleared the marks on the failures that were fixed, so an empty set is valid.
    """
    import re
    hits = []
    for p in (ROOT / "tests").glob("test_*.py"):
        for m in re.finditer(r"@pytest\.mark\.gate_skip\((.*?)\)\n", p.read_text()):
            hits.append((p.name, m.group(1)))
    for name, args in hits:
        assert 'reason="' in args and re.search(r"#\d+", args), (name, args)


# --- #712 no-spend: gate stages unset paid keys and block outbound network ---
def test_gate_stages_unset_paid_keys_and_enable_guard():
    sh = (ROOT / "scripts" / "gate.sh").read_text()
    # #712 no-spend: every pytest invocation unsets the paid keys and runs with GATE=1.
    # The per-stage --co is gone, so this is the preflight plus the stage runner (buckets share it).
    cmds = [c for c in _bash_commands(sh) if "-m pytest" in c]
    assert len(cmds) >= 2, cmds
    for c in cmds:
        assert "-u WAVESPEED_API_KEY" in c and "-u KIE_API_KEY" in c and "GATE=1" in c, c
    assert "duration=" in sh
    for marker in ("TSC_OK", "BUILD_OK(local, not committed)", "GATE_EXIT=$RC"):
        assert marker in sh


def test_gate_guard_blocks_outbound_allows_localhost():
    code = (
        "import os, socket, sys; os.environ['WAVESPEED_API_KEY']='x'; os.environ['GATE']='1';"
        "sys.path.insert(0, 'tests'); import conftest;"
        "assert 'WAVESPEED_API_KEY' not in os.environ;"
        "s=socket.socket(); s.settimeout(1)\n"
        "try:\n s.connect(('8.8.8.8', 443)); print('OPEN')\n"
        "except conftest.GateNetworkBlocked: print('BLOCKED')\n"
        "try:\n socket.getaddrinfo('api.wavespeed.ai', 443); print('DNS')\n"
        "except conftest.GateNetworkBlocked: print('DNSBLOCKED')\n"
        "srv=socket.socket(); srv.bind(('127.0.0.1',0)); srv.listen(1);"
        "c=socket.socket(); c.connect(srv.getsockname()); print('LOCAL')"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.stdout.split() == ["BLOCKED", "DNSBLOCKED", "LOCAL"], out.stderr[-800:]


# Real kie.ai host as used by scripts/kie_wash_phase3.py (API_BASE).
GATE_UPSTREAM_HOSTS = ("api.wavespeed.ai", "api.replicate.com", "api.kie.ai", "api.deepseek.com")


def test_gate_http_blocks_all_real_upstreams_allows_localhost():
    """#870 B1: urllib + aiohttp requests to real upstreams raise GateNetworkBlocked; localhost stays open."""
    hosts = ",".join(GATE_UPSTREAM_HOSTS)
    code = (
        "import os, sys, asyncio, urllib.request, socket, aiohttp\n"
        "os.environ['GATE']='1'\n"
        "sys.path.insert(0, 'tests'); import conftest\n"
        "from conftest import GateNetworkBlocked\n"
        f"hosts = '{hosts}'.split(',')\n"
        "for host in hosts:\n"
        "    url = f'https://{host}/'\n"
        "    try:\n"
        "        urllib.request.urlopen(url, timeout=2)\n"
        "        print(f'URLLIB_OPEN:{host}')\n"
        "    except GateNetworkBlocked:\n"
        "        print(f'URLLIB_BLOCKED:{host}')\n"
        "    except Exception as e:\n"
        "        print(f'URLLIB_OTHER:{host}:{type(e).__name__}')\n"
        "async def aio():\n"
        "    out = []\n"
        "    async with aiohttp.ClientSession() as s:\n"
        "        for host in hosts:\n"
        "            try:\n"
        "                await s.get(f'https://{host}/', timeout=aiohttp.ClientTimeout(total=2))\n"
        "                out.append(f'AIO_OPEN:{host}')\n"
        "            except GateNetworkBlocked:\n"
        "                out.append(f'AIO_BLOCKED:{host}')\n"
        "            except Exception as e:\n"
        "                out.append(f'AIO_OTHER:{host}:{type(e).__name__}')\n"
        "    return out\n"
        "print(' '.join(asyncio.run(aio())))\n"
        "srv=socket.socket(); srv.bind(('127.0.0.1',0)); srv.listen(1); port=srv.getsockname()[1]\n"
        "try:\n"
        "    urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=0.3)\n"
        "except GateNetworkBlocked:\n"
        "    print('LOCAL_BLOCKED')\n"
        "except Exception:\n"
        "    print('LOCAL_OK')\n"
        "else:\n"
        "    print('LOCAL_OK')\n"
        "srv.close()\n"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    tokens = out.stdout.split()
    expected = [f"URLLIB_BLOCKED:{h}" for h in GATE_UPSTREAM_HOSTS]
    expected += [f"AIO_BLOCKED:{h}" for h in GATE_UPSTREAM_HOSTS]
    expected += ["LOCAL_OK"]
    assert tokens == expected, (tokens, out.stderr[-800:])


# --- #724: node-unit tests are counted, and a missing node/node_modules is never a pass ---
def _free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    return port


def _stub_py(tmp_path, total: int = 22, *, xdist: bool = False, log=None):
    """Fake GATE_PY.

    The xdist probe (`python -c "import xdist"`) fails closed unless xdist=True, so the
    historical gate tests stay on the serial one-process path. A stage run (no --co)
    still writes the node-unit report, because the gate no longer does a separate collect.
    """
    p = tmp_path / "stubpy"
    xdist_arm = "exit 0 ;;" if xdist else "exit 1 ;;"
    log_line = f'printf "%s\\n" "$*" >> "{log}"' if log else ":"
    p.write_text(f'''#!/usr/bin/env bash
{log_line}
case "$*" in
  *import\\ xdist*) {xdist_arm}
  *--co*)
    printf '%s\\n' '{{"ready": true, "total": {total}, "collected": {total}, "items": []}}' > "$GATE_NODE_UNIT_JSON"
    echo "{total} tests collected in 0.01s" ;;
  *)
    printf '%s\\n' '{{"ready": true, "total": {total}, "collected": {total}, "items": []}}' > "$GATE_NODE_UNIT_JSON"
    echo "{total} tests collected"
    echo "{total} passed in 0.01s" ;;
esac
''')
    p.chmod(0o755)
    return p


def _gate_env_724(tmp_path, wt, py, *, path=None, extra=None):
    """Env for a real gate.sh run against a throwaway worktree: no inherited GATE flag, no real pytest pre-check."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("GATE", "GATE_PORTS", "GATE_PYTEST_PATTERN", "COMFYART_SKIP_NODE_TESTS",
                        "GATE_UNIT_WORKERS", "GATE_E2E_WORKERS")}
    env.update({"GATE_WT": str(wt), "GATE_MAIN": str(tmp_path / "main"), "GATE_PY": str(py),
                "GATE_PORTS": str(_free_port()), "GATE_PYTEST_PATTERN": "comfyart-no-such-pytest-724"})
    (tmp_path / "main").mkdir(exist_ok=True)
    if path:
        env["PATH"] = path
    if extra:
        env.update(extra)
    return env


def _fake_npx(tmp_path):
    """PATH with a no-op npx so tsc/vite build do not run for real in the gate.sh tests."""
    import shutil
    binp = tmp_path / "bin"; binp.mkdir(exist_ok=True)
    npx = binp / "npx"
    npx.write_text("#!/bin/sh\nexit 0\n"); npx.chmod(0o755)
    return str(binp) + os.pathsep + os.environ["PATH"], shutil


def test_gate_node_ready_needs_node_modules_rolldown(tmp_path):
    r = _run("gate_node_ready", str(tmp_path))
    assert r.returncode == 1 and "rolldown" in r.stderr and "npm ci" in r.stderr


def test_gate_node_ready_accepts_node_and_rolldown(tmp_path):
    import shutil
    if not shutil.which("node"):
        pytest.skip("node is not installed here")
    b = tmp_path / "node_modules" / ".bin" / "rolldown"
    b.parent.mkdir(parents=True); b.write_text("#!/bin/sh\n"); b.chmod(0o755)
    assert _run("gate_node_ready", str(tmp_path)).returncode == 0


def test_gate_node_unit_total_reads_report(tmp_path):
    j = tmp_path / "node-unit.json"
    assert _run("gate_node_unit_total", str(j)).returncode == 1
    j.write_text('{"ready": true, "total": 22, "items": ["tests/x.py::t"]}')
    r = _run("gate_node_unit_total", str(j))
    assert r.returncode == 0 and r.stdout.strip() == "22"


def test_gate_node_unit_ready_reads_report(tmp_path):
    j = tmp_path / "node-unit.json"
    assert _run("gate_node_unit_ready", str(j)).returncode == 1
    j.write_text('{"ready": false, "total": 22, "items": []}')
    assert _run("gate_node_unit_ready", str(j)).returncode == 1
    j.write_text('{"ready": true, "total": 22, "items": []}')
    assert _run("gate_node_unit_ready", str(j)).returncode == 0


def test_conftest_writes_node_unit_report(tmp_path):
    """conftest counts the node tests of the *selected* collection (#724) and reports 0 for a Python-only file."""
    import json
    for target, want in (("tests/test_skill_modal_541.py", 6), ("tests/test_brand_399.py", 0)):
        rep = tmp_path / (want and "node.json" or "py.json")
        env = {k: v for k, v in os.environ.items() if k != "WAVESPEED_API_KEY"}
        env["GATE_NODE_UNIT_JSON"] = str(rep)
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--co", target],
                           cwd=ROOT, capture_output=True, text=True, env=env)
        assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
        data = json.loads(rep.read_text())
        assert data["total"] == want and data["ready"] is True, (target, data)


def test_gate_without_node_modules_fails_loudly(tmp_path):
    """Removing node_modules must never be a green gate: loud SKIPPED + count + non-zero exit."""
    wt = tmp_path / "wt_nonode"; wt.mkdir()
    py = _stub_py(tmp_path, 22)
    r = subprocess.run(["bash", str(GATE), "nonode"], capture_output=True, text=True,
                       env=_gate_env_724(tmp_path, wt, py))
    assert r.returncode == 1, (r.returncode, r.stdout, r.stderr)
    assert "node-unit: SKIPPED 22 tests" in r.stdout, r.stdout
    assert "GATE_FAIL: node-unit" in r.stdout, r.stdout
    assert "GATE_EXIT=1" in r.stdout, r.stdout


def test_gate_allow_missing_node_is_loud_but_not_fatal(tmp_path):
    """--allow-missing-node is the deliberate Python-only local mode: SKIPPED is printed, the parse of the count stays."""
    wt = tmp_path / "wt_allow"; wt.mkdir()
    py = _stub_py(tmp_path, 22)
    path, _ = _fake_npx(tmp_path)
    r = subprocess.run(["bash", str(GATE), "allow", "--allow-missing-node"], capture_output=True, text=True,
                       env=_gate_env_724(tmp_path, wt, py, path=path))
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    assert "node-unit: SKIPPED 22 tests" in r.stdout and "GATE_EXIT=0" in r.stdout, r.stdout


def test_gate_env_gate_1_forces_strict_even_with_allow(tmp_path):
    """GATE=1 in the caller env is strict (#724): a missing node is fatal even with --allow-missing-node."""
    wt = tmp_path / "wt_strict"; wt.mkdir()
    py = _stub_py(tmp_path, 22)
    r = subprocess.run(["bash", str(GATE), "strict", "--allow-missing-node"], capture_output=True, text=True,
                       env=_gate_env_724(tmp_path, wt, py, extra={"GATE": "1"}))
    assert r.returncode == 1, (r.returncode, r.stdout, r.stderr)
    assert "node-unit: SKIPPED 22 tests" in r.stdout and "GATE_EXIT=1" in r.stdout, r.stdout


def test_gate_prints_node_unit_count_when_node_ready(tmp_path):
    """When node is available the gate prints how many node unit tests the UNIT stage selected."""
    import shutil
    if not shutil.which("node"):
        pytest.skip("node is not installed here")
    wt = tmp_path / "wt_ready"; wt.mkdir()
    ro = tmp_path / "main" / "node_modules" / ".bin" / "rolldown"
    ro.parent.mkdir(parents=True); ro.write_text("#!/bin/sh\nexit 0\n"); ro.chmod(0o755)
    py = _stub_py(tmp_path, 22)
    path, _ = _fake_npx(tmp_path)
    r = subprocess.run(["bash", str(GATE), "ready"], capture_output=True, text=True,
                       env=_gate_env_724(tmp_path, wt, py, path=path))
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    assert "UNIT: collected=22" in r.stdout, r.stdout
    assert "UNIT node-unit: 22 tests" in r.stdout, r.stdout
    assert "GATE_EXIT=0" in r.stdout, r.stdout


def test_gate_dependency_staging_uses_hardlinks_on_the_same_filesystem(tmp_path):
    source = tmp_path / "main" / "node_modules"
    destination = tmp_path / "worktree" / "node_modules"
    source.mkdir(parents=True)
    destination.mkdir(parents=True)
    module = source / "module.js"
    module.write_text("export default 42")
    result = _run("gate_copy_node_modules", str(source), str(destination))
    assert result.returncode == 0, result.stderr
    assert (destination / module.name).samefile(module)


def test_gate_dependency_fallback_retains_owned_directory_and_clears_partial_links(tmp_path):
    import shutil

    source = tmp_path / "source"
    destination = tmp_path / "node_modules"
    external = tmp_path / "external"
    for directory in (source, destination, external):
        directory.mkdir()
    (source / "module.js").write_text("export default 42")
    (source / ".package-lock.json").write_text("{}")
    sentinel = external / "sentinel"
    sentinel.write_text("keep")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_cp = bin_dir / "cp"
    fake_cp.write_text(f"""#!/usr/bin/env bash
set -eu
if [ "$1" = "-al" ]; then
    target=${{@: -1}}
    mkdir "$target/.partial-directory"
    touch "$target/.partial-directory/file"
    ln "$2/module.js" "$target/partial-hardlink"
    ln -s "$GATE_EXTERNAL_DIR" "$target/.partial-link"
    ln -s ./missing "$target/.partial-dangling-link"
    touch "$GATE_EXTERNAL_DIR/partials-created"
    exit 1
fi
exec "{shutil.which("cp")}" "$@"
""")
    fake_cp.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "GATE_EXTERNAL_DIR": str(external)}

    # Keep a descriptor open so a removed directory's inode cannot be reused during the test.
    original = os.open(destination, os.O_RDONLY)
    try:
        result = _run("gate_copy_node_modules", str(source), str(destination), env=env)
        assert result.returncode == 0, result.stderr
        assert os.path.samestat(os.fstat(original), destination.stat())
    finally:
        os.close(original)
    assert (external / "partials-created").is_file()
    assert {entry.name for entry in destination.iterdir()} == {"module.js", ".package-lock.json"}
    assert (destination / "module.js").read_text() == "export default 42"
    assert not (destination / "module.js").samefile(source / "module.js")
    assert (source / "module.js").read_text() == "export default 42"
    assert sentinel.read_text() == "keep"


@pytest.mark.parametrize("copy_succeeds", [True, False])
def test_gate_dependency_staging_fallback(tmp_path, copy_succeeds):
    wt = tmp_path / "wt_staging"
    sentinel = wt / "dist" / "keep.txt"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text("unmodified")
    source = tmp_path / "main" / "node_modules"
    command = source / "rolldown.sh"
    (source / ".bin").mkdir(parents=True)
    command.write_text("#!/bin/sh\nexit 0\n")
    command.chmod(0o755)
    (source / ".bin" / "rolldown").symlink_to("../rolldown.sh")
    path, shutil = _fake_npx(tmp_path)
    if not shutil.which("node"):
        pytest.skip("node is not installed here")
    fake_cp = tmp_path / "bin" / "cp"
    if copy_succeeds:
        fallback = f'exec "{shutil.which("cp")}" "$@"'
    else:
        fallback = 'touch "${@: -1}/partial-copy"\necho "copy blocked" >&2\nexit 1'
    fake_cp.write_text(f"""#!/usr/bin/env bash
if [ "$1" = "-al" ]; then
    echo "simulated invalid cross-device link" >&2
    touch "${{@: -1}}/partial"
    exit 1
fi
test ! -e "${{@: -1}}/partial" || exit 9
{fallback}
""")
    fake_cp.chmod(0o755)
    (tmp_path / "bin" / "npx").write_text(
        '#!/bin/sh\ntest -L node_modules/.bin/rolldown && node_modules/.bin/rolldown\n'
    )
    py = _stub_py(tmp_path, 22)
    args = ["bash", str(GATE), "staging"]
    if not copy_succeeds:
        subprocess.run(["git", "init", "-q", str(wt)], check=True)
        args.append("--allow-missing-node")
    result = subprocess.run(args, capture_output=True, text=True, env=_gate_env_724(tmp_path, wt, py, path=path))
    assert "hard links unavailable, copying dependencies" in result.stdout
    assert "simulated invalid cross-device link" not in result.stderr
    assert "node-unit: SKIPPED" not in result.stdout
    assert not (wt / "node_modules").exists()
    assert not (wt / ".gate_owned").exists()
    assert command.is_file() and sentinel.read_text() == "unmodified"
    if copy_succeeds:
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert "UNIT node-unit: 22 tests" in result.stdout
    else:
        assert result.returncode == 1, (result.stdout, result.stderr)
        assert "copy blocked" in result.stderr
        assert "GATE_FAIL: cannot stage Node dependencies" in result.stdout
        assert "TSC_OK" not in result.stdout and "UNIT:" not in result.stdout


def test_gate_node_unit_preflight_runs_before_tsc():
    sh = (ROOT / "scripts" / "gate.sh").read_text()
    assert sh.index("gate_node_ready") < sh.index("npx tsc")
    assert "node-unit: SKIPPED" in sh and "--allow-missing-node" in sh and "--require-node" in sh
    assert "-u COMFYART_SKIP_NODE_TESTS" in sh  # an inherited skip flag cannot fake a green gate


def test_resolve_workers_defaults_caps_and_serial():
    assert _run("gate_resolve_workers", "4", "0", "", "1").stdout == "4"
    assert _run("gate_resolve_workers", "4", "0", "0", "1").stdout == "0"
    assert _run("gate_resolve_workers", "4", "0", "8", "1").stdout == "8"
    assert _run("gate_resolve_workers", "2", "2", "", "1").stdout == "2"
    assert _run("gate_resolve_workers", "2", "2", "8", "1").stdout == "2"  # hard cap
    assert _run("gate_resolve_workers", "2", "2", "1", "1").stdout == "1"
    assert _run("gate_resolve_workers", "4", "0", "3", "0").stdout == "0"  # no xdist
    assert _run("gate_resolve_workers", "4", "0", "nope", "1").stdout == "4"
    assert _run("gate_xdist_args", "0").stdout.strip() == ""
    assert _run("gate_xdist_args", "4").stdout.strip() == "-n 4 --dist loadfile"


def test_port_and_playwright_classification(tmp_path):
    d = tmp_path / "tests"
    d.mkdir()
    (d / "test_port.py").write_text('URL = "http://127.0.0.1:9392"\n')
    (d / "test_sibling.py").write_text("app.listen(8392)\n")
    (d / "test_pw.py").write_text("import playwright.sync_api as pw\n")
    (d / "test_both.py").write_text('import playwright\nPORT = 5210\n')
    (d / "test_pure.py").write_text("def test_ok():\n    assert 19392 == 19392\n")
    (d / "test_prefix.py").write_text("x = 193920\n")  # must not match 9392
    ports = _run("gate_list_port_files", str(d), "9392", "8392", "5210", "8766").stdout.split()
    pws = _run("gate_list_playwright_files", str(d)).stdout.split()
    names = {Path(p).name for p in ports}
    assert names == {"test_port.py", "test_sibling.py", "test_both.py"}
    assert {Path(p).name for p in pws} == {"test_pw.py", "test_both.py"}
    assert "test_pure.py" not in names and "test_prefix.py" not in names


def test_quiet_browser_file_is_serial():
    out = _run("gate_list_quiet_browser_files", str(ROOT / "tests")).stdout.split()
    assert [Path(p).name for p in out] == ["test_e2e_auto_chain_707.py"]
    missing = _run("gate_list_quiet_browser_files", str(ROOT / "tests" / "nope"))
    assert missing.returncode == 0 and missing.stdout == ""


def test_repo_fixed_port_and_shared_path_audit():
    """9392 is the manual mock server, not a pytest file. The strictPort fixtures are one file each.
    Shared screenshot dirs the gate must not split across workers are single-owner; --dist loadfile
    then keeps that file on one worker.
    """
    out = _run("gate_list_port_files", str(ROOT / "tests"), "9392", "8392", "5210", "8766", "5174")
    names = sorted(Path(p).name for p in out.stdout.split())
    # This file embeds the port literals (the classifier fixtures below), so it is serial too.
    # That is conservative: the tests still run, once, outside the worker pool.
    assert names == [
        "test_skill_gate_precheck.py",
        "test_svg826_canvas_tip.py",
        "test_ui_controls_batch.py",
    ], names
    assert "9392" not in (ROOT / "tests" / "test_mock_pricing.py").read_text()
    # mock_wavespeed_server.py binds 9392/8392 but is not collected (python_files = test_*.py).
    assert "9392" in (ROOT / "tests" / "mock_wavespeed_server.py").read_text()
    for frag, owner in (
        ("docs/qa/707-local-canvas", "test_e2e_skill_canvas_707.py"),
        (".tmp-svg826-public", "test_svg826_canvas_tip.py"),
        ("tmp-940-shots", "test_user_bubble_chips_940.py"),
    ):
        owners = [p.name for p in (ROOT / "tests").glob("test_*.py")
                  if p.name != "test_skill_gate_precheck.py" and frag in p.read_text()]
        assert owners == [owner], (frag, owners)


def test_gate_workers_zero_is_one_serial_pytest(tmp_path):
    """GATE_*_WORKERS=0 (even if xdist imports) is one serial pytest per stage: no -n, no bucket split."""
    wt = tmp_path / "wt_serial"
    (wt / "tests").mkdir(parents=True)
    (wt / "tests" / "test_pw.py").write_text("import playwright\n")
    (wt / "tests" / "test_port.py").write_text("PORT = 9392\n")
    log = tmp_path / "argv.log"
    py = _stub_py(tmp_path, 3, xdist=True, log=log)
    path, _ = _fake_npx(tmp_path)
    env = _gate_env_724(tmp_path, wt, py, path=path, extra={
        "GATE_UNIT_WORKERS": "0", "GATE_E2E_WORKERS": "0"})
    r = subprocess.run(["bash", str(GATE), "serial", "--allow-missing-node"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    lines = [ln for ln in log.read_text().splitlines() if "--co" not in ln and "import xdist" not in ln]
    unit = [ln for ln in lines if "-k not e2e" in ln]
    e2e = [ln for ln in lines if "-k not e2e" not in ln]
    assert len(unit) == 1 and "-n " not in unit[0] and "--ignore" not in unit[0], unit
    assert len(e2e) == 1 and "-n " not in e2e[0], e2e
    assert "UNIT: collected=3" in r.stdout and "E2E: collected=3" in r.stdout, r.stdout
    assert "GATE_EXIT=0" in r.stdout


def test_gate_xdist_splits_unit_playwright_and_serial_ports(tmp_path):
    """With xdist: pure unit is -n 4, Playwright-in-UNIT is -n 2 (never 4), fixed ports are serial.
    E2E_WORKERS above the cap still runs at 2. A file that is both Playwright and a fixed port is serial only.
    """
    wt = tmp_path / "wt_split"
    (wt / "tests").mkdir(parents=True)
    (wt / "tests" / "test_pure.py").write_text("def test_ok():\n    assert True\n")
    (wt / "tests" / "test_pw.py").write_text("import playwright.sync_api as pw\n")
    (wt / "tests" / "test_port.py").write_text('URL = "http://127.0.0.1:9392"\n')
    (wt / "tests" / "test_both.py").write_text("import playwright\nPORT = 8766\n")
    log = tmp_path / "argv.log"
    py = _stub_py(tmp_path, 1, xdist=True, log=log)
    path, _ = _fake_npx(tmp_path)
    env = _gate_env_724(tmp_path, wt, py, path=path, extra={"GATE_E2E_WORKERS": "9"})
    r = subprocess.run(["bash", str(GATE), "split", "--allow-missing-node"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    lines = [ln for ln in log.read_text().splitlines() if "--co" not in ln and "import xdist" not in ln]
    unit = [ln for ln in lines if "-k not e2e" in ln]
    e2e = [ln for ln in lines if "-k not e2e" not in ln]
    # The pure bucket is the one that passes the tests directory plus --ignore.
    pure = [ln for ln in unit if "--ignore=" in ln]
    pw = [ln for ln in unit if "test_pw.py" in ln and "--ignore=" not in ln]
    serial = [ln for ln in unit if "test_port.py" in ln and "--ignore=" not in ln]
    assert len(pure) == 1 and "-n 4" in pure[0] and "--dist loadfile" in pure[0], pure
    assert "--ignore=tests/test_pw.py" in pure[0]
    assert "--ignore=tests/test_port.py" in pure[0] and "--ignore=tests/test_both.py" in pure[0]
    assert len(pw) == 1 and "-n 2" in pw[0] and "-n 4" not in pw[0] and "-n 9" not in pw[0], pw
    assert len(serial) == 1 and "-n " not in serial[0], serial
    assert "test_both.py" in serial[0] and "test_pw.py" not in serial[0]
    # E2E keeps Playwright in the capped pool and peels only the fixed-port files.
    e2e_main = [ln for ln in e2e if "--ignore=" in ln]
    e2e_serial = [ln for ln in e2e if "--ignore=" not in ln]
    assert len(e2e_main) == 1 and "-n 2" in e2e_main[0] and "-n 9" not in e2e_main[0], e2e
    assert "--ignore=tests/test_pw.py" not in e2e_main[0]
    assert "--ignore=tests/test_port.py" in e2e_main[0] and "--ignore=tests/test_both.py" in e2e_main[0]
    assert len(e2e_serial) == 1 and "-n " not in e2e_serial[0], e2e_serial
    # 3 UNIT buckets × collected 1, 2 E2E buckets × collected 1. No test dropped from a bucket.
    assert "UNIT: collected=3" in r.stdout and "E2E: collected=2" in r.stdout, r.stdout
    assert "GATE_EXIT=0" in r.stdout


def test_gate_without_xdist_ignores_worker_override(tmp_path):
    wt = tmp_path / "wt_nox"
    (wt / "tests").mkdir(parents=True)
    (wt / "tests" / "test_pw.py").write_text("import playwright\n")
    log = tmp_path / "argv.log"
    py = _stub_py(tmp_path, 4, xdist=False, log=log)
    path, _ = _fake_npx(tmp_path)
    env = _gate_env_724(tmp_path, wt, py, path=path, extra={"GATE_UNIT_WORKERS": "4", "GATE_E2E_WORKERS": "2"})
    r = subprocess.run(["bash", str(GATE), "nox", "--allow-missing-node"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    lines = [ln for ln in log.read_text().splitlines() if "--co" not in ln and "import xdist" not in ln]
    assert lines and all("-n " not in ln for ln in lines), lines
    assert "UNIT: collected=4" in r.stdout


def test_gate_collection_error_skips_count_and_duration(tmp_path):
    import shutil
    if not shutil.which("node"):
        pytest.skip("node is not installed here")
    wt = tmp_path / "wt_colerr"
    wt.mkdir()
    ro = tmp_path / "main" / "node_modules" / ".bin" / "rolldown"
    ro.parent.mkdir(parents=True)
    ro.write_text("#!/bin/sh\nexit 0\n")
    ro.chmod(0o755)
    py = tmp_path / "stubpy"
    py.write_text(
        "#!/usr/bin/env bash\n"
        "case \"$*\" in\n"
        "  *import\\ xdist*) exit 1 ;;\n"
        "esac\n"
        "echo '______ ERROR collecting tests/test_bad.py ______'\n"
        "echo 'Interrupted: 1 error during collection'\n"
        "exit 2\n"
    )
    py.chmod(0o755)
    path, _ = _fake_npx(tmp_path)
    r = subprocess.run(["bash", str(GATE), "colerr"], capture_output=True, text=True,
                       env=_gate_env_724(tmp_path, wt, py, path=path))
    assert r.returncode == 1, (r.returncode, r.stdout, r.stderr)
    assert "UNIT: collected=COLLECTION_ERROR" in r.stdout, r.stdout
    assert "UNIT: duration=" not in r.stdout
    assert "UNIT node-unit:" not in r.stdout
    assert "UNIT: collected=22" not in r.stdout
    assert "GATE_EXIT=1" in r.stdout


def test_node_unit_helpers_sum_bucket_reports(tmp_path):
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    a.write_text('{"ready": true, "total": 4, "collected": 10, "items": []}')
    b.write_text('{"ready": true, "total": 2, "collected": 3, "items": []}')
    assert _run("gate_node_unit_total_sum", str(a), str(b)).stdout == "6"
    assert _run("gate_collected_from_json", str(a), str(b)).stdout == "13"
    assert _run("gate_node_unit_ready_all", str(a), str(b)).returncode == 0
    b.write_text('{"ready": false, "total": 2, "collected": 3, "items": []}')
    assert _run("gate_node_unit_ready_all", str(a), str(b)).returncode == 1
    missing = tmp_path / "nope.json"
    assert _run("gate_node_unit_total_sum", str(a), str(missing)).returncode == 1


def test_collection_failed_detects_pytest_signature(tmp_path):
    log = tmp_path / "c.log"
    log.write_text("......\n12 passed in 1.0s\n")
    assert _run("gate_collection_failed", str(log)).returncode == 1
    log.write_text("______ ERROR collecting tests/test_bad.py ______\n"
                   "Interrupted: 1 error during collection\n")
    assert _run("gate_collection_failed", str(log)).returncode == 0


def test_conftest_xdist_worker_does_not_publish_shared_report(tmp_path):
    """A worker must not write GATE_NODE_UNIT_JSON; the controller publishes one full report."""
    plug = tmp_path / "workerplug.py"
    plug.write_text(
        "def pytest_configure(config):\n"
        "    config.workerinput = {'workerid': 'gw0'}\n"
    )
    rep = tmp_path / "node.json"
    env = {k: v for k, v in os.environ.items() if k != "WAVESPEED_API_KEY"}
    env.update({"GATE_NODE_UNIT_JSON": str(rep), "GATE": "1", "COMFYART_SKIP_NODE_TESTS": "1",
                "PYTHONPATH": str(tmp_path) + os.pathsep + env.get("PYTHONPATH", "")})
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "workerplug",
         "--co", "tests/test_mock_pricing.py"],
        cwd=ROOT, capture_output=True, text=True, env=env,
    )
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    assert not rep.exists(), rep.read_text() if rep.exists() else ""
    shards = list(tmp_path.glob("node.json.*"))
    assert shards, "worker should still record a private report"
    import json
    data = json.loads(shards[0].read_text())
    assert data["collected"] == 4 and data["total"] == 0


def test_conftest_xdist_report_matches_serial_and_is_not_multiplied(tmp_path):
    pytest.importorskip("xdist")
    import json
    target = "tests/test_mock_pricing.py"

    def collect(args, rep):
        env = {k: v for k, v in os.environ.items() if k != "WAVESPEED_API_KEY"}
        env.update({"GATE_NODE_UNIT_JSON": str(rep), "GATE": "1"})
        r = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args, target],
            cwd=ROOT, capture_output=True, text=True, env=env, timeout=180,
        )
        assert r.returncode == 0, r.stdout[-1200:] + r.stderr[-1200:]
        return json.loads(rep.read_text()), r.stdout

    serial, _ = collect([], tmp_path / "serial.json")
    para, out = collect(["-n", "2", "--dist", "loadfile"], tmp_path / "para.json")
    assert para["total"] == serial["total"] == 0
    assert para["collected"] == serial["collected"] == 4
    assert para["ready"] is serial["ready"] is True
    # One controller line, not one per worker (that would sum to 8 in the gate).
    lines = [ln for ln in out.splitlines() if ln.strip().endswith("tests collected") or ln.strip().endswith("test collected")]
    assert lines == ["4 tests collected"], lines
