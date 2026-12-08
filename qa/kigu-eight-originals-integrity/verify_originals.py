"""Verify the eight unmodified PNGs from the existing Lovart project archive."""
from argparse import ArgumentParser
from hashlib import file_digest
from pathlib import Path
import json

from PIL import Image

parser = ArgumentParser(description=__doc__)
parser.add_argument("originals", type=Path)
parser.add_argument("download_receipt", type=Path)
parser.add_argument("report_dir", type=Path)
args = parser.parse_args()
source = json.loads(args.download_receipt.read_text(encoding="utf-8"))
assert source["project"] == "https://www.lovart.ai/canvas?projectId=2wplut92uozk"
assert source["acquired_files"] == 8
verified = []
for entry in source["assets"]:
    name = "01-moodboard.png" if entry["role"] == "moodboard" else entry["project_asset"]
    assert Path(name).name == name
    file = args.originals / name
    assert file.is_file()
    with file.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    with Image.open(file) as image:
        image.load()
        assert image.format == "PNG"
        assert list(image.size) == entry["dimensions"]
        assert image.mode == entry["mode"]
    assert digest == entry["sha256"]
    assert file.stat().st_size == entry["bytes"]
    verified.append({
        "role": entry["role"], "filename": name, "project_asset": entry["project_asset"],
        "dimensions": entry["dimensions"], "mode": entry["mode"],
        "bytes": entry["bytes"], "sha256": digest,
    })

assert len(verified) == len({entry["filename"] for entry in verified}) == 8
assert source["right_requested_strict_native_png_recovered"] == 0
args.report_dir.mkdir(parents=True, exist_ok=True)
sums = "".join(f"{entry['sha256']}  {entry['filename']}\n" for entry in verified)
(args.report_dir / "SHA256SUMS").write_text(sums, encoding="ascii")
with args.download_receipt.open("rb") as stream:
    receipt_sha = file_digest(stream, "sha256").hexdigest()
data = {
    "project": source["project"], "download_receipt_sha256": receipt_sha, "files_verified": len(verified),
    "assets": verified, "total_bytes": sum(e["bytes"] for e in verified),
    "legacy_generation_credits": source["historic_generation_credits"],
    "current_validation_supplier_calls": 0, "current_validation_credits": 0,
    "right_signed_composite_count": source["right_scope_signed_composite_count"],
    "right_originals_recovered": 0,
}
(args.report_dir / "receipt.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
