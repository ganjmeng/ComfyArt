from pathlib import Path
import subprocess
root = Path(__file__).resolve().parent
base = root.parent / "comfyart-1166-upscale"
name = 'tests/test_e2e_to3d_panel_570.py'
f=Path(name)
s=f.read_text().replace('import asyncio\n','import asyncio\nimport io\n').replace('import pytest','import pytest\nfrom PIL import Image, ImageDraw')
s=s.replace('@pytest.mark.parametrize(("resolution", "edge"),', '''def _landscape_png():
    image = Image.new("RGB", (1024, 768), (232, 222, 205))
    ImageDraw.Draw(image).rectangle((320, 192, 704, 576), fill=(80, 130, 200))
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


@pytest.mark.parametrize("source", [SOURCE, _landscape_png()], ids=["square", "landscape"])
@pytest.mark.parametrize(("resolution", "edge"),''')
s=s.replace('(app_url, mock_ws, resolution, edge)', '(app_url, mock_ws, resolution, edge, source)')
s=s.replace('        await _launch(pg, "upscale", SOURCE)  # 512×512, so 4× and 4K describe different choices.', '''        with Image.open(io.BytesIO(source)) as img:
            w, h = img.size
        await _launch(pg, "upscale", source)''')
s=s.replace('        assert await menu.locator(".ca-menu__item").all_inner_texts() == ["2K 2048×2048", "4K 4096×4096", "8K 8192×8192"]\n        selected = f"{resolution.upper()} {edge}×{edge}"','''        expected = ["2K 2048×2048", "4K 4096×4096", "8K 8192×8192"] if w == h else [
            "2K 2048×1536", "4K 4096×3072", "8K 8192×6144",
        ]
        assert await menu.locator(".ca-menu__item").all_inner_texts() == expected
        selected = f"{resolution.upper()} {edge}×{edge * h // w}"''')
s=s.replace('        await _shot(pg, f"upscale-{resolution}-zh-light")','''        suffix = "" if w == h else "-landscape"
        await _shot(pg, f"upscale-{resolution}{suffix}-zh-light")''')
f.write_text(s)
wire=(base/'wire-runner.py').read_text().replace("import json", "import json\nimport io\nimport hashlib\nfrom PIL import Image")
wire=wire.replace('        result = {','''        source = item.callspec.params["source"]
        with Image.open(io.BytesIO(source)) as image:
            w, h = image.size
        edge = item.callspec.params["edge"]
        result = {''')
wire=wire.replace('"source_pixels": [512, 512],','''"source_pixels": [w, h],
            "source_sha256": hashlib.sha256(source).hexdigest(),
            "selected_dimensions": [edge, edge * h // w],''')
wire=wire.replace('(output / f"{resolution}-wire.json")','(output / f"{resolution}-{w}x{h}-wire.json")')
(root/'wire-runner.py').write_text(wire)
