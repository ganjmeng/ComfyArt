"""Verify the saved poster, native layers, ZIP and paired source in a downloaded copy."""
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile
from PIL import Image

base = Path(__file__).resolve().parent

def digest(data):
    return sha256(data).hexdigest()

def file_hash(name):
    return digest((base / name).read_bytes())

def load(name):
    return json.loads((base / name).read_text())

layout = load("layout.json")
brief = (base / "brief-zh.txt").read_text().rstrip("\n")
instructions = (base / "SKILL.md").read_text().split("---", 2)[2].strip()
with ZipFile(base / "dihua-editorial.zip") as archive:
    assert sorted(archive.namelist()) == ["SKILL.md", "layout.json"]
    for name in archive.namelist():
        assert archive.read(name) == (base / name).read_bytes()
source = Image.open(base / "reference.jpg")
assert source.format == "JPEG" and list(source.size) == layout["source"]["dimensions"]
assert file_hash("reference.jpg") == "395aae432cfebaedbf8677feb87cdaad4e2966de45d6aebc28ae2534fa3b7a75"
assert file_hash("brief-zh.txt") == "621ec5b66ac288c55a9ff60ecabb32b1b64884c42d07d8179fbc5dbf4eb2471a"
assert file_hash("dihua-editorial.zip") == "01725bbf2b8ec531da14566e1de682e8804bb9f6b1739075ae207014ce9029e0"
poster = Image.open(base / "release/poster.png")
assert poster.format == "PNG" and list(poster.size) == layout["dimensions"] == [1536, 2048]
assert file_hash("release/poster.png") == "08d35e6797d30223803a97c3fe0e7cbcff363b4ca8720f4b7d40d76f0816a6a3"
region = poster.convert("RGB").crop((0, 896, 1536, 2048))
assert layout["main_photo"] == {"x":0, "y":896, "width":1536, "height":1152}
assert file_hash("reference.jpg") == layout["source"]["sha256"]
ids = []
for run in ("release", "repeat"):
    result = load(run + "/receipt.json")
    assert (base / run / "exit.txt").read_text().strip() == "0"
    cases = ElementTree.parse(base / run / "test.junit.xml").findall(".//testcase")
    assert len(cases) == 1 and all(case.find(kind) is None for case in cases for kind in ("failure","skipped","error"))
    assert result["installed_skill_id"] == "dihua-editorial"
    assert result["source_sha256"] == file_hash("reference.jpg")
    assert result["frozen_brief_sha256"] == digest(brief.encode())
    assert result["skill_bundle_sha256"] == file_hash("dihua-editorial.zip")
    assert result["installed_instructions_sha256"] == digest(instructions.encode())
    assert result["installed_layout_sha256"] == file_hash("layout.json")
    assert result["app_delivery"] == result["chosen_preview"]
    assert result["app_delivery"]["sha256"] == file_hash("release/poster.png")
    assert result["measurements"]["main_photo_rgb_sha256"] == digest(region.tobytes())
    assert result["measurements"] == load(run + "/geometry.json")
    assert result["measurements"]["source_jpeg_sha256"] == file_hash("reference.jpg")
    assert result["measurements"]["lovart_output_sha256"] == "a220041d52e114467491223f7e47fd4f126cc29c19ce2a48afb66210f6f0d436"
    assert result["previous_sign_detail_control"]["sha256"] == "0c5e58b8fd84865fea1a24dd8eee1a84ddbd0ab317be84b85ff5a3a9fcfd6825"
    assert result["actual_spend_usd"] == result["provider_submissions"] == result["delivery_uploads"] == 0
    ids.append(result["app_delivery"]["id"])
    cold = result["cold_layers"]
    assert cold["imageAssets"] == [result["source_layer"]["asset"]]
    assert cold["originalParent"].startswith("page:")
    assert cold["photo"] == layout["main_photo"]
    assert cold["crops"] == [{"topLeft":{"x":0,"y":0},"bottomRight":{"x":1,"y":1}}]
    assert cold["text"] == [row["text"] for row in layout["text"]]
    assert all(line.replace("\n","") in brief for line in cold["text"])
    for style, item in zip(cold["textStyles"], layout["text"], strict=True):
        assert style["size"] == item["font_size"] and style["weight"] == item["font_weight"]
        assert all(style[key] == item[key] for key in ("color","font","x","y","width"))
assert ids[0] != ids[1]
records = load("repeat/native-records.json")
assert records[ids[1]]["type"] == "frame"
children = [row for row in records.values() if row.get("parentId") == ids[1]]
assert len(records) == 10 and len(children) == 7 and all(row["isLocked"] is False for row in children)
text = sorted((row for row in children if row["type"] == "ca-text"), key=lambda row: row["y"])
assert len(text) == 4 and [row["props"]["text"] for row in text] == cold["text"]
photo, = [row for row in children if row["type"] == "image"]
assert photo["props"]["assetId"] == records[result["source_layer"]["id"]]["props"]["assetId"] == result["source_layer"]["asset"]
assert photo["props"]["crop"] == cold["crops"][0]
print("Source bytes", source.format, "asset metadata", records[photo["props"]["assetId"]]["props"]["mimeType"])
print("Verified two cold reopens, four editable text layers and one 1536 × 2048 PNG", file_hash("release/poster.png"))
