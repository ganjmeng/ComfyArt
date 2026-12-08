"""Verify frozen receipts and original media in the evidence archive."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
from typing import BinaryIO


CASE_DIR = Path(__file__).resolve().parent
PNG_IHDR = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
JPEG_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
HISTORIC_MEDIA_DIR = re.compile(r"(?:[1-9][0-9]*|pr-[1-9][0-9]*-[0-9a-f]{7,40})")


def evidence_file(name, *, media=False):
    path = (CASE_DIR / name).resolve()
    qa_root = CASE_DIR.parent
    if path.is_relative_to(qa_root):
        return path
    archive_root = qa_root.parent
    if media and path.is_relative_to(archive_root):
        parts = path.relative_to(archive_root).parts
        if len(parts) > 1 and HISTORIC_MEDIA_DIR.fullmatch(parts[0]):
            return path
    scope = "qa and historical issue or PR media folders" if media else "qa"
    raise ValueError(f"Evidence path escapes {scope}: {name}")


def jpeg_pixels(stream: BinaryIO):
    if stream.read(2) != b"\xff\xd8":
        raise ValueError("missing JPEG start of image")
    while stream.read(1) == b"\xff":
        marker = stream.read(1)
        while marker == b"\xff":
            marker = stream.read(1)
        if marker in (b"", b"\x00", b"\xd8", b"\xd9", b"\xda"):
            break
        if marker == b"\x01":  # The temporary marker has no segment payload.
            continue
        length_bytes = stream.read(2)
        if len(length_bytes) != 2:
            break
        length = int.from_bytes(length_bytes, "big")
        if length < 2:
            break
        if marker[0] in JPEG_SOF:
            frame = stream.read(6) if length >= 8 else b""
            if len(frame) == 6:
                _, height, width, components = struct.unpack(">BHHB", frame)
                if width and height and components and length == 8 + 3 * components:
                    descriptors = stream.read(3 * components)
                    if len(descriptors) == 3 * components:
                        return [width, height]
            break
        stream.seek(length - 2, 1)
    raise ValueError("missing or invalid JPEG frame header")


def check_evidence(evidence):
    if not evidence["receipts"] and not evidence["files"]:
        raise ValueError("no receipt or media entries")

    for receipt in evidence["receipts"]:
        if not receipt["checks"]:
            raise ValueError(f"{receipt['path']}: no receipt fields to verify")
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
            if "jpegPixels" in original:
                try:
                    pixels = jpeg_pixels(stream)
                except ValueError as error:
                    raise ValueError(f"{original['path']}: {error}") from error
                if pixels != original["jpegPixels"]:
                    raise ValueError(f"{original['path']}: expected JPEG pixels {original['jpegPixels']}, found {pixels}")
                stream.seek(0)
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != original["sha256"]:
            raise ValueError(f"{original['path']}: SHA-256 mismatch ({digest})")


def main():
    manifest = json.loads((CASE_DIR / "CASES.json").read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    case_names = [case["skill"] for case in manifest["cases"]]
    expected_count = manifest.get("expectedCaseCount")
    if type(expected_count) is not int or expected_count < 1:
        parser.error("expectedCaseCount must be a positive integer")
    if len(case_names) != expected_count:
        parser.error(f"expected {expected_count} frozen cases, found {len(case_names)}")
    if len(case_names) != len(set(case_names)):
        parser.error("duplicate skill in CASES.json")
    evidence = {case["skill"]: case["evidence"] for case in manifest["cases"] if "evidence" in case}
    parser.add_argument("skills", nargs="*", metavar="skill", help="default: all manifest cases")
    names = parser.parse_args().skills or case_names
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
