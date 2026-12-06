"""Verify frozen browser receipts and original media in the evidence archive."""

import argparse
import hashlib
import json
from pathlib import Path


CASE_DIR = Path(__file__).resolve().parent


def evidence_file(name):
    path = (CASE_DIR / name).resolve()
    if not path.is_relative_to(CASE_DIR.parent):
        raise ValueError(f"Evidence path escapes qa: {name}")
    return path


def check_replay(case):
    replay = case["replay"]
    receipt = json.loads(evidence_file(replay["receipt"]).read_text(encoding="utf-8"))
    for field, expected in replay["checks"].items():
        value = receipt
        for part in field.split("."):
            value = value[int(part)] if isinstance(value, list) else value[part]
        if json.dumps(value, sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise ValueError(f"{field}: expected {expected!r}, found {value!r}")

    for original in replay["files"]:
        file = evidence_file(original["path"])
        with file.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != original["sha256"]:
            raise ValueError(f"{original['path']}: SHA-256 mismatch ({digest})")


def main():
    manifest = json.loads((CASE_DIR / "CASES.json").read_text(encoding="utf-8"))
    replays = {case["skill"]: case for case in manifest["cases"] if "replay" in case}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skills", nargs="*", metavar="skill", help="default: all archived replays")
    names = parser.parse_args().skills or list(replays)
    unknown = set(names) - replays.keys()
    if unknown:
        parser.error(f"no archived replay for {', '.join(sorted(unknown))}")
    if not names:
        parser.error("no archived replays in CASES.json")

    failed = False
    for name in names:
        try:
            check_replay(replays[name])
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            print(f"FAIL {name}: {error}")
            failed = True
        else:
            print(f"PASS {name}: receipt fields and media hashes match")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
