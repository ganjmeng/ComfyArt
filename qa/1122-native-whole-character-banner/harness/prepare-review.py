"""Prepare native, historical and earlier-layout evidence without changing the original exports."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent.parent
PNG = "xingqiong-whole-character-2048x1152.png"
HISTORICAL_SHA = "9344f24691552e652cbf7feba5ab50d809df6df1f680587d59dc7455ca05e167"
BASELINE_SHA = "9b0294f5a15f24cc53d3b3ae3ba9bb9a0a04bb8238daf02956446573751f2b88"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def prepare(lovart, baseline, first, second, output):
    assert digest(lovart) == HISTORICAL_SHA and digest(baseline) == BASELINE_SHA
    reports = [json.loads((run / "evidence.json").read_text()) for run in (first, second)]
    native = first / PNG
    assert native.read_bytes() == (second / PNG).read_bytes()
    for run, report in zip((first, second), reports, strict=True):
        assert report["verified"] and report["native_byte_equal_after_reopened_1x"]
        assert report["native_delivery"]["sha256"] == digest(native)
        [suite] = ET.parse(run / "browser.xml").getroot().findall("testsuite")
        assert suite.attrib["tests"] == "1" and suite.attrib["failures"] == suite.attrib["errors"] == "0"
    assert reports[0]["full_character_geometry"] == reports[1]["full_character_geometry"]
    output.mkdir(exist_ok=False)
    sheet = Image.new("RGB", (1256, 297), "#16131e")
    draw = ImageDraw.Draw(sheet)
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans"
    title_font = ImageFont.truetype(font + "-Bold.ttf", 16)
    note_font = ImageFont.truetype(font + ".ttf", 12)
    for i, (path, title, note) in enumerate([
        (lovart, "Lovart · historical paid banner", "Same banner stage · different pose and environment"),
        (baseline, "ComfyArt · earlier near crop", "Real paid inputs · blade tip outside frame"),
        (native, "ComfyArt · complete character", "Real paid inputs · editable type · full figure and blade tip"),
    ]):
        x = 14 + i * 414
        draw.text((x, 12), title, fill="#f5e6cf", font=title_font)
        draw.text((x, 36), note, fill="#c6bcd6", font=note_font)
        with Image.open(path) as image:
            assert image.size == (2048, 1152)
            sheet.paste(image.convert("RGB").resize((400, 225), Image.Resampling.LANCZOS), (x, 58))
    sheet.save(output / "lovart-near-crop-whole-character.jpg", quality=92, subsampling=0, optimize=True)
    with Image.open(first / "native-banner-reopened.png") as screenshot:
        screenshot.thumbnail((1170, 750), Image.Resampling.LANCZOS)
        screenshot.convert("RGB").save(output / "reopened-whole-character.jpg", quality=90, optimize=True)
    shutil.copyfile(native, output / PNG)
    (output / "fixture").mkdir()
    shutil.copyfile(first / "project-snapshot.json", output / "fixture/project-snapshot.json")
    for label, run in zip(("first", "second"), (first, second), strict=True):
        shutil.copyfile(run / "browser.xml", output / f"browser-{label}.xml")
        shutil.copyfile(run / "evidence.json", output / f"browser-{label}-evidence.json")
    receipt = reports[0] | {"independent_chromium_runs": 2, "same_png_both_runs": True,
                           "historical_lovart_sha256": HISTORICAL_SHA, "previous_near_crop_sha256": BASELINE_SHA,
                           "joint_banner_quality_status": "hold"}
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    for name in ("case.json", "run.sh", "fixture/test_native_banner.py", "harness/loopback.c",
                 "harness/playwright-replay.py", "harness/prepare-review.py"):
        dest = output / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, dest)


if __name__ == "__main__":
    prepare(*(Path(value).resolve() for value in sys.argv[1:]))
