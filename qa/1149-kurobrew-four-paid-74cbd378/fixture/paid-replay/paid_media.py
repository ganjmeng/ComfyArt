"""Attest persisted real KuroBrew output before any local mock result is served."""
import io
import json
from hashlib import sha256
from pathlib import Path
import re
import sys

from PIL import Image

HEAD = "74cbd378a97faa655e626afdac1e5283ae80e7d4"
ANCHOR = "a0d1a96a004868c64082add25464f0b0432976605b463d1ff7bbef8e2ec37e25"
EDIT = "openai/gpt-image-2.6-flare/edit"
ROLES = {
    "4:5": "01-kettle-hero.png",
    "1:1": "02-grinder-detail.png",
    "16:9": "03-pour-over.png",
    "9:16": "04-grinder-vertical.png",
}
TASK = re.compile(r"[a-f0-9]{32}\Z")


def digest(raw):
    return sha256(raw).hexdigest()


def attestation(archive):
    evidence_raw = (archive / "evidence.json").read_bytes()
    ledger_raw = (archive / "supplier-ledger.jsonl").read_bytes()
    evidence = json.loads(evidence_raw)
    events = [json.loads(row) for row in ledger_raw.splitlines()]
    assert (evidence["pin"], evidence["mode"], evidence["verified"]) == (HEAD, "live", True)
    assert evidence["source"]["sha256"] == ANCHOR
    assert evidence["start"]["status"] == 202 and evidence["start"]["body"]["selected"] == ["start"]
    assert evidence["terminal"][-1]["status"] == "done"
    assert evidence["uploads"] == 1 and evidence["attempts"] == list(ROLES)
    assert evidence["quote"]["ask_id"] == evidence["start"]["ask_id"]
    accepted = [event for event in events if event["kind"] == "generation_accepted"]
    originals = [event for event in events if event["kind"] == "original"]
    assert len(accepted) == len(originals) == len(ROLES)
    assert {event["ratio"]: event["task"] for event in accepted} == evidence["tasks"]
    assert set(evidence["tasks"]) == set(ROLES)
    assert len(set(evidence["tasks"].values())) == len(ROLES)
    supplier = {event["task"]: event for event in originals}
    rows = {}
    assets = {}
    for ratio, name in ROLES.items():
        task = evidence["tasks"][ratio]
        assert TASK.fullmatch(task)
        output = evidence["outputs"][task]
        original = supplier[task]
        accounting = evidence["task_accounting"][ratio]
        assert output["native_file"] == name and output["ratio"] == original["ratio"] == ratio
        assert accounting["task"] == task and accounting["generation_ledger"]["task_id"] == task
        assert accounting["generation_ledger"]["model"] == EDIT
        assert accounting["generation_ledger"]["status"] == "completed"
        assert accounting["usage"]["tool"] == "image_edit" and accounting["usage"]["status"] == "done"
        path = archive / name
        assert path.is_file() and not path.is_symlink()
        raw = path.read_bytes()
        assert len(raw) == output["bytes"] == original["bytes"]
        actual = digest(raw)
        assert actual == output["sha256"] == original["sha256"]
        with Image.open(io.BytesIO(raw)) as image:
            assert image.format == "PNG" and list(image.size) == output["pixels"]
            width, height = image.size
            a, b = map(int, ratio.split(":"))
            assert abs((width / height) / (a / b) - 1) <= 0.015
            image.verify()
        assets[ratio] = raw
        rows[ratio] = {"task": task, "file": name, "sha256": actual, "bytes": len(raw), "pixels": [width, height]}
    assert len({row["sha256"] for row in rows.values()}) == len(ROLES)
    return {"pin": HEAD, "source_sha256": ANCHOR, "model": EDIT, "source_evidence_sha256": digest(evidence_raw),
            "supplier_ledger_sha256": digest(ledger_raw), "rows": rows}, assets


def validate(archive, pin):
    observed, assets = attestation(archive)
    assert observed == pin, "Paid files or their accepted task/role receipts changed"
    return assets


if __name__ == "__main__":
    archive, target = map(Path, sys.argv[1:])
    manifest, _ = attestation(archive)
    with target.open("x") as output:
        json.dump(manifest, output, indent=2)
        output.write("\n")
