"""Verify frozen receipts and original media in the evidence archive."""

import argparse
import hashlib
import json
from pathlib import Path
import struct


CASE_DIR = Path(__file__).resolve().parent
PNG_IHDR = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"


def evidence_file(name, *, media=False):
    path = (CASE_DIR / name).resolve()
    qa_root = CASE_DIR.parent
    if path.is_relative_to(qa_root):
        return path
    if media and path.is_relative_to(qa_root.parent / "911"):
        return path
    scope = "qa and 911" if media else "qa"
    raise ValueError(f"Evidence path escapes {scope}: {name}")


def check_evidence(evidence):
    for receipt in evidence["receipts"]:
        path = evidence_file(receipt["path"])
        record = json.loads(path.read_text(encoding="utf-8"))
        for field, expected in receipt["checks"].items():
            value = record
            for part in field.split("."):
                value = value[int(part)] if isinstance(value, list) else value[part]
            if json.dumps(value, sort_keys=True) != json.dumps(expected, sort_keys=True):
                raise ValueError(f"{receipt['path']} {field}: expected {expected!r}, found {value!r}")

    for original in evidence["files"]:
        file = evidence_file(original["path"], media=True)
        with file.open("rb") as stream:
            if "pngPixels" in original:
                header = stream.read(len(PNG_IHDR) + 8)
                if len(header) != len(PNG_IHDR) + 8 or not header.startswith(PNG_IHDR):
                    raise ValueError(f"{original['path']}: missing PNG image header")
                pixels = list(struct.unpack(">II", header[len(PNG_IHDR):]))
                if pixels != original["pngPixels"]:
                    raise ValueError(f"{original['path']}: expected PNG pixels {original['pngPixels']}, found {pixels}")
                stream.seek(0)
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != original["sha256"]:
            raise ValueError(f"{original['path']}: SHA-256 mismatch ({digest})")


def main():
    manifest = json.loads((CASE_DIR / "CASES.json").read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    case_names = [case["skill"] for case in manifest["cases"]]
    if len(case_names) != len(set(case_names)):
        parser.error("duplicate skill in CASES.json")
    evidence = {case["skill"]: case["evidence"] for case in manifest["cases"] if "evidence" in case}
    parser.add_argument("skills", nargs="*", metavar="skill", help="default: all supported evidence")
    names = parser.parse_args().skills or list(evidence)
    unknown = set(names) - evidence.keys()
    if unknown:
        parser.error(f"no verifiable evidence for {', '.join(sorted(unknown))}")
    if not names:
        parser.error("no verifiable evidence in CASES.json")

    failed = False
    for name in names:
        try:
            check_evidence(evidence[name])
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            print(f"FAIL {name}: {error}")
            failed = True
        else:
            print(f"PASS {name}: receipt fields and media hashes match")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
