"""Freeze a paid After and its release fixture in a fresh replay directory."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import shutil
import sys

from PIL import Image

MODEL = "bytedance/seedream-v4.5"
TIER = {"size": "2048*2048"}
PIXELS = [2048, 2048]
SYNTHETIC = '''    with BytesIO() as buffer:
        Image.new("RGB", (2048, 2048), (183, 149, 106)).save(buffer, format="JPEG", quality=80)
        jpeg = buffer.getvalue()
'''
ARCHIVED = '''    from replay_payload import archived_jpeg
    jpeg, upstream_mime = archived_jpeg(Path(__file__).parent)
'''


def stage(variant, paid, destination, expected_digest):
    fixture = variant / "release-fixture"
    scenario_data = (variant / "scenario.json").read_bytes()
    quote_data = (variant / "official-01/evidence.json").read_bytes()
    paid_data = (paid / "evidence.json").read_bytes()
    scenario, quote, receipt = (json.loads(data) for data in (scenario_data, quote_data, paid_data))
    assert scenario["model"] == MODEL and scenario["tier"] == TIER and scenario["stage"] == 1
    assert receipt["verified"] and receipt["mode"] == "live-once" and receipt["physical_dimensions_match"]
    assert receipt["scenario_sha256"] == sha256(scenario_data).hexdigest()
    assert receipt["official_quote_sha256"] == sha256(quote_data).hexdigest()
    for key in ("pins", "stage", "role", "model", "tier", "prompt_sha256", "brief_sha256", "intake_answers"):
        assert receipt[key] == scenario[key] == quote[key]
    assert receipt["requested_pixels"] == receipt["delivered_pixels"] == scenario["pixels"] == PIXELS
    assert receipt["native_starts"] == receipt["supplier_submits"] == receipt["canvas_images"] == 1
    assert receipt["supplier_uploads"] == receipt["source_count"] == receipt["stage_two_quotes"] == 0
    media = receipt["supplier_fixture"]
    assert media["filename"] == "supplier-original.jpg" and media["format"] == "JPEG"
    assert media["content_type"] == "image/jpeg" and media["upstream_content_type"] in {"image/jpeg", "application/octet-stream"}
    raw = (paid / media["filename"]).read_bytes()
    assert sha256(raw).hexdigest() == expected_digest == media["sha256"] == receipt["canvas_sha256"]
    assert len(raw) == media["bytes"] and raw == (paid / "canvas-original.jpg").read_bytes()
    with Image.open(BytesIO(raw)) as image:
        assert image.format == "JPEG" and list(image.size) == media["pixels"] == PIXELS
        image.verify()
    fixture_source = (fixture / "test_after_once.py").read_text()
    assert fixture_source.count(SYNTHETIC) == 1 and fixture_source.count('body=jpeg, content_type="image/jpeg"') == 1
    replay_source = fixture_source.replace(SYNTHETIC, ARCHIVED).replace('body=jpeg, content_type="image/jpeg"', 'body=jpeg, content_type=upstream_mime')
    destination.mkdir(mode=0o700)
    for name in ("case_fixture.py", "quote_only.py", "released_one_image.py", "seedream_receipt.py"):
        shutil.copyfile(fixture / name, destination / name)
    (destination / "isolated_release.py").write_text(replay_source)
    (destination / "scenario.json").write_bytes(scenario_data)
    (destination / "official-quote.json").write_bytes(quote_data)
    (destination / "paid-evidence.json").write_bytes(paid_data)
    (destination / "archived-supplier-original.jpg").write_bytes(raw)
    (destination / "archived-media.json").write_text(json.dumps({
        "model": MODEL, "stage": 1, "scenario_sha256": receipt["scenario_sha256"],
        "official_quote_sha256": receipt["official_quote_sha256"], "source_archive": str(paid),
        "original_release_fixture_sha256": sha256((fixture / "test_after_once.py").read_bytes()).hexdigest(),
        "supplier": media,
    }, indent=2) + "\n")


if __name__ == "__main__":
    variant, paid, destination, expected = sys.argv[1:]
    stage(Path(variant), Path(paid), Path(destination), expected)
