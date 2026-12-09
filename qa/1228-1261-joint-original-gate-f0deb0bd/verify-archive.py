"""Attest the original combined Gate archive and its bucket receipts."""
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import runpy
import subprocess
import sys
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
SCRATCH = PARENT.parent
BASELINE = SCRATCH / "comfyart-1226-native-export-revision-compact-official" / "review-assets-receipt.json"
NORMALIZER = SCRATCH / "comfyart-gate-47959896505-47961383666" / "attest.py"
TEXT_E2E = "tests/test_e2e_update_shapes_text.py::test_skill_native_text_update_preflights_the_whole_batch"
EXPECTED = {"UNIT": {"passed": 7028, "failed": 0, "skipped": 26, "collected": 7054},
            "E2E": {"passed": 220, "failed": 0, "skipped": 0, "collected": 220}}
BUCKET = {
    "UNIT": ("pure", "pw", "serial"),
    "E2E": ("pure", "serial"),
}


def git(*args):
    return subprocess.run(
        ["git", f"--git-dir={PARENT / 'objects.git'}", *args],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
    ).stdout


def summarize(log):
    summaries = re.findall(r'^\s*=*\s*((?:\d+ (?:passed|failed|skipped|deselected)(?:, )?)+) in ', log, re.M)
    assert len(summaries) == 1, summaries
    report = dict.fromkeys(("passed", "failed", "skipped"), 0)
    for number, name in re.findall(r'(\d+) (passed|failed|skipped)', summaries[0]):
        report[name] += int(number)
    return report


def main():
    metadata = json.load(sys.stdin)
    archive_path = Path(sys.argv[1]).resolve()
    inputs = {**metadata, "archive_path": str(archive_path)}
    pins = json.loads((PARENT / "pins.json").read_text())
    assert all(pins[k] == metadata[k] for k in ("source", "tree", "dist", "variant"))
    assert pins["wrapper"] == metadata["wrapper"]
    assert pins["workflow_ref"] == metadata["workflow_ref"]
    assert pins["workflow_path"] == metadata["workflow_path"]
    assert metadata["workflow_conclusion"] == metadata["job_conclusion"] == "success"
    assert metadata["official_dist_pin_utc"]
    assert all(value == metadata["dist"] for value in metadata["official_env_dist_values"])
    assert len(metadata["official_env_dist_values"]) > 0
    assert git("rev-list", "--parents", "-n", "1", pins["source"]).decode().split() == [pins["source"], pins["parent"]]
    assert git("rev-list", "--parents", "-n", "1", pins["wrapper"]).decode().split() == [pins["wrapper"], pins["source"]]
    assert git("rev-parse", pins["wrapper"] + "^{tree}").decode().strip() == pins["wrapper_tree"]
    assert git("rev-parse", pins["source"] + "^{tree}").decode().strip() == pins["tree"]
    assert git("rev-parse", pins["source"] + ":dist").decode().strip() == pins["dist"]
    assert git("rev-parse", pins["wrapper"] + ":" + pins["workflow_path"]).decode().strip() == pins["workflow_blob"]
    workflow = git("show", pins["wrapper"] + ":" + pins["workflow_path"]).decode()
    assert pins["dist"] in workflow
    assert workflow.count("sudo unshare --net") == 1
    assert all(token in workflow for token in (
        "ip link set lo up", "ip route show default", "ip -6 route show default", "env -i",
        'test "$(git rev-parse HEAD:dist)" = "$GATE_DIST"', "scripts/gate.sh", "--require-node",
    ))
    for stage in ("Install Python and Node dependencies", "Verify checkout and run the original gate offline", "Upload gate evidence"):
        assert metadata["job_steps"][stage] == "success"

    checked = runpy.run_path(str(NORMALIZER))["attest"](inputs)
    assert checked["outcomes"] == EXPECTED
    assert checked["gate_exit"] == 0 and checked["node_tests"] == 470
    assert checked["baseline"]["matched"] == 0 and checked["baseline"]["new"] == []
    assert checked["tsc_passed"] and checked["build_passed"]
    reports = {}
    identified_e2e = False
    with ZipFile(archive_path) as z:
        entries = z.infolist()
        names = {PurePosixPath(entry.filename).name: entry for entry in entries}
        assert len(names) == len(entries) == 25
        assert all(not PurePosixPath(entry.filename).is_absolute() and ".." not in PurePosixPath(entry.filename).parts
                   for entry in entries)
        assert z.testzip() is None
        stdout = z.read(names["stdout.log"]).decode()
        for stage, buckets in BUCKET.items():
            reports[stage] = {}
            assert f'{metadata["variant"]} {stage}: exit=0' in stdout
            totals = dict.fromkeys(("passed", "failed", "skipped", "collected", "node_tests"), 0)
            for bucket in buckets:
                name = f"{stage}.node-unit.{bucket}.json"
                receipt = json.loads(z.read(names[name]))
                assert receipt["ready"] is True and receipt["total"] == len(receipt["items"])
                workers = sorted(candidate for candidate in names if re.fullmatch(re.escape(name) + r"\.gw\d+", candidate))
                for worker in workers:
                    assert json.loads(z.read(names[worker])) == receipt
                counts = summarize(z.read(names[f"{stage}.{bucket}.log"]).decode())
                assert sum(counts.values()) == receipt["collected"]
                report = counts | {"collected": receipt["collected"], "node_tests": receipt["total"],
                                   "xdist_worker_receipts": len(workers)}
                reports[stage][bucket] = report
                for key in totals:
                    totals[key] += report[key]
                if stage == "E2E" and TEXT_E2E in receipt["items"]:
                    identified_e2e = True
            assert {key: totals[key] for key in EXPECTED[stage]} == EXPECTED[stage]
            if stage == "UNIT":
                assert totals["node_tests"] == checked["node_tests"]
    expected_workers = {"UNIT": {"pure": 4, "pw": 2, "serial": 0},
                        "E2E": {"pure": 2, "serial": 0}}
    assert {stage: {bucket: stats["xdist_worker_receipts"] for bucket, stats in reports[stage].items()}
            for stage in BUCKET} == expected_workers

    baseline = json.loads(BASELINE.read_text())
    assert baseline["run_id"] == pins["baseline_run"] and baseline["gate_exit"] == 0
    assert baseline["source"] == "eeb3887955d1370b2a067c03f43f5b38f7113c69"
    assert EXPECTED["UNIT"]["passed"] - baseline["unit"]["passed"] == 46
    assert EXPECTED["E2E"]["passed"] - baseline["e2e"]["passed"] == 1
    assert baseline["node_tests"] == checked["node_tests"]
    archive = checked["archive"]
    report = {
        "scope": "Shared native text editing and native export intent",
        "run_id": metadata["run_id"],
        "job_url": checked["job_url"],
        "workflow_ref": pins["workflow_ref"],
        "workflow_commit": pins["wrapper"],
        "workflow_blob": pins["workflow_blob"],
        "workflow_conclusion": metadata["workflow_conclusion"],
        "source": pins["source"],
        "parent": pins["parent"],
        "tree": pins["tree"],
        "dist": pins["dist"],
        "runner_dist_pin_verified": True,
        "official_dist_pin_utc": metadata["official_dist_pin_utc"],
        "runtime_environment": checked["runtime"]["environment"],
        "gate_exit": checked["gate_exit"],
        "gate_network_scope": "loopback only, clean environment, no default routes",
        "unit": checked["outcomes"]["UNIT"],
        "e2e": checked["outcomes"]["E2E"],
        "node_tests": checked["node_tests"],
        "types_passed": checked["tsc_passed"],
        "build_passed": checked["build_passed"],
        "bucket_receipts": reports,
        "local_e2e_selection": {
            "node": TEXT_E2E,
            "hosted_bucket_report_lists_node": identified_e2e,
            "hosted_e2e_passed_delta_from_baseline": 1,
        },
        "baseline": {"run_id": baseline["run_id"], "source": baseline["source"], "unit_passed_delta": 46,
                     "e2e_passed_delta": 1, "node_unit_delta": 0},
        "historical_baseline_matched": checked["baseline"]["matched"],
        "new_failures": checked["baseline"]["new"],
        "archive": {key: archive[key] for key in ("artifact_id", "bytes", "sha256", "sha256_verified", "zip_crc_verified")}
        | {"entries_crc_verified": 25, "url": metadata["artifact_url"]},
    }
    output = json.dumps(report, indent=2) + "\n"
    assert not any(value in output for value in ("/workspace/", "/dev/shm/", "oaiusercontent.com"))
    (HERE / "gate.receipt.json").write_text(output)
    print(output, end="")


if __name__ == "__main__":
    main()
