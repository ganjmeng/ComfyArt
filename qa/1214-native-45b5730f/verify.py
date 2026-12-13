"""Verify the retained layout, source, cold-open geometry and exported image."""
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from PIL import Image


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


root = Path(__file__).resolve().parent
out = root / "release"
receipt = json.loads((out / "receipt.json").read_text())
package = root / "dihua-layout-study.zip"
assert (out / "exit.txt").read_text().strip() == "0"
assert len(ET.parse(out / 'test.junit.xml').findall('.//testcase')) == 1
assert digest(package) == receipt["skill_bundle_sha256"] == "48a2db5152a26542bcf78d1938928f13ac2d9ad58562f5220f77e5e1769471be"
with ZipFile(package) as archive:
    assert sorted(archive.namelist()) == ["SKILL.md", "layout.json"]
    for name in archive.namelist():
        assert archive.read(name) == (root / name).read_bytes()
        assert digest(root / name) == receipt["bundle_members"][name]
    plan = json.loads(archive.read("layout.json"))
originals = root.parent / "comfyart-911-20261209-visual-replay/fixture-archive/qa"
photo = originals / "911-identity-case-inputs/yingzao" / plan["source"]["name"]
assert digest(photo) == plan["source"]["sha256"] == receipt["source_sha256"]
assert list(Image.open(photo).size) == plan["source"]["dimensions"]
brief = next(case["brief"] for case in json.loads((originals / "911-visual-cases/CASES.json").read_text())["cases"]
             if case["issue"] == 1214)
assert hashlib.sha256(brief.encode()).hexdigest() == receipt["frozen_brief_sha256"]
cold = receipt["cold_layers"]
assert cold["text"] == [line["text"] for line in plan["text"]]
assert all(line.replace("\n", "") in brief for line in cold["text"])
assert cold["imageAssets"] == [receipt["source_layer"]["asset"]] * 2
assert cold["originalParent"].startswith("page:")
w, h = plan["source"]["dimensions"]
x0,y0,x1,y1 = plan["detail"]["source_xyxy"]
assert cold["crops"] == [
    {"topLeft":{"x":0, "y":0}, "bottomRight":{"x":1, "y":1}},
    {"topLeft":{"x":x0/w, "y":y0/h}, "bottomRight":{"x":x1/w, "y":y1/h}},
]
for style, expected in zip(cold["textStyles"], plan["text"], strict=True):
    for prop in ("x", "y", "width", "font", "color"):
        assert style[prop] == expected[prop]
    assert style["size"] == expected["font_size"]
    assert style["weight"] == expected.get("font_weight", 400)
export = out / "inset.png"
assert receipt["app_delivery"] == receipt["chosen_preview"]
assert digest(export) == receipt["app_delivery"]["sha256"]
assert list(Image.open(export).size) == plan["dimensions"] == [1536, 2048]
assert Image.open(export).format == "PNG"
old = root.parent / "comfyart-1214-original-signage/release/whole.png"
assert digest(old) == plan["existing_poster_sha256"]
m = plan["main_photo"]
box = (m["x"], m["y"], m["x"] + m["width"], m["y"] + m["height"])
assert Image.open(export).convert("RGB").crop(box).tobytes() == Image.open(old).convert("RGB").crop(box).tobytes()
assert receipt["provider_submissions"] == receipt["actual_spend_usd"] == receipt["delivery_uploads"] == 0
assert receipt["lovart_same_brief_confirmed"] is False
assert receipt["live_model"] is False
print("Verified", receipt["installed_skill_id"], digest(export), "1536 × 2048")
