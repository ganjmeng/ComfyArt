"""One-to-one Chromium rendering and retained scanlines for a vector small mark."""
import argparse
import base64
from hashlib import sha256
from html import escape
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

SIZES = (32, 64)
ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "layout.json").read_bytes())


def digest(raw):
    return sha256(raw).hexdigest()


def edit_paths(raw):
    original = raw.decode()
    edited = original
    for name, pair in CONFIG["paths"].items():
        before, after = (f'id="{name}" d="{pair[state]}"' for state in ("before", "after"))
        assert edited.count(before) == 1, name
        edited = edited.replace(before, after, 1)
    before = {n.attrib.get("id"): n.attrib for n in ET.fromstring(original).findall(".//{*}path")}
    after = {n.attrib.get("id"): n.attrib for n in ET.fromstring(edited).findall(".//{*}path")}
    assert {i for i in before if before[i] != after[i]} == set(CONFIG["paths"])
    assert len(before) == len(after) == 6
    return edited.encode()


def make_html(variants):
    rows = []
    for name, raw in variants.items():
        cells = []
        for side in SIZES:
            if name == "lovart":
                uri = base64.b64encode(raw).decode()
                content = f'<img width="{side}" height="{side}" alt="" src="data:image/png;base64,{uri}">'
            else:
                content = raw.decode().replace('width="2048" height="2048" viewBox=', f'width="{side}" height="{side}" viewBox=', 1)
            cells.append(f'<div class="cell" id="{name}-{side}" style="width:{side}px;height:{side}px">{content}</div>')
        rows.append(f'<section><h2>{escape(name.title())}</h2>{"".join(cells)}</section>')
    return """<!doctype html><meta charset="utf-8"><title>KIGU exact small mark</title>
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
    <style>
      *{box-sizing:border-box} body{margin:0;padding:28px;color:#222;background:#eeede8;font:16px/1.2 sans-serif}
      main{display:flex;gap:48px} section{min-width:120px} h2{font-size:16px;margin:0 0 12px}
      .cell{margin:0 0 14px;background:white} .cell svg,.cell img{display:block}
    </style><main>""" + "".join(rows) + "</main>"


def measure(files):
    notes = {}
    for key, path in files.items():
        side = int(key.split("-")[-1])
        scale = side // 32
        pixels = Image.open(path).convert("L")
        current = []
        for scan in CONFIG["scans"]:
            start, end = (x * scale for x in scan["span_32"])
            scans = []
            for index in scan["at_32"]:
                # Measure every physical line in the same normalized 32px strip.
                for line in range(index * scale, (index + 1) * scale):
                    coordinates = [(p, line) if scan["axis"] == "row" else (line, p) for p in range(start, end)]
                    gray = [pixels.getpixel(xy) for xy in coordinates]
                    binary = "".join("#" if v <= 80 else "." if v >= 235 else "+" for v in gray)
                    scans.append({"line": line, "first_pixel": start, "luma": gray, "ink": binary})
            current.append({"name": scan["name"], "axis": scan["axis"], "scans": scans})
        notes[key] = current
    return notes


def compose_zoom(files, dest):
    labels = list(dict.fromkeys(key.rsplit("-", 1)[0] for key in files))
    width, height = 226, 457
    sheet = Image.new("RGB", (width * len(labels), height), "#e7e6e1")
    d = ImageDraw.Draw(sheet)
    font_dir = Path("/usr/share/fonts/truetype/dejavu")
    font = ImageFont.truetype(str(font_dir / "DejaVuSans-Bold.ttf"), 13)
    small = ImageFont.truetype(str(font_dir / "DejaVuSans.ttf"), 11)
    labels_display = {"baseline":"Existing vector", "adapted":"Small vector", "lovart":"Lovart archived"}
    for col, name in enumerate(labels):
        x = col * width + 17
        d.text((x, 10), labels_display[name], fill="#222", font=font)
        for i, side in enumerate(SIZES):
            y = 31 + i * 211
            preview = Image.open(files[f"{name}-{side}"]).convert("RGB")
            enlarged = preview.resize((192, 192), Image.Resampling.NEAREST)
            sheet.paste(enlarged, (x, y + 14))
            d.text((x, y), f"{side}px · enlarged {192 // side}×", fill="#41413c", font=small)
        # Bracket the upright scan rows at their native phase.
        d.line((x+8*6, 45+7*6, x+8*6, 45+10*6), fill="#08778d", width=1)
        d.line((x+13*6, 45+7*6, x+13*6, 45+10*6), fill="#08778d", width=1)
    sheet.save(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--lovart", type=Path)
    parser.add_argument("--chromium", default="/usr/bin/chromium")
    args = parser.parse_args()
    baseline = args.baseline.read_bytes()
    assert digest(baseline) == CONFIG["baseline_sha256"]
    variants = {"baseline": baseline, "adapted": edit_paths(baseline)}
    if args.lovart:
        variants["lovart"] = args.lovart.read_bytes()
        assert digest(variants["lovart"]) == CONFIG["lovart_sha256"]

    out = args.output.resolve()
    out.mkdir()
    (out / "baseline-editable.svg").write_bytes(baseline)
    (out / "adapted-editable.svg").write_bytes(variants["adapted"])
    files = {f"{label}-{side}":out/f"{label}-{side}.png" for label in variants for side in SIZES}
    screenshots = [{}, {}]
    context_details = {}
    with TemporaryDirectory(prefix="kigu-small-chromium-") as tmp:
        saved = Path(tmp, "comparison.html")
        saved.write_text(make_html(variants))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=args.chromium, args=["--disable-background-networking"])
            for iteration in range(2):
                context = browser.new_context(viewport={"width": 620, "height": 270}, device_scale_factor=1, offline=True)
                page = context.new_page()
                context.route("http://**", lambda r: r.abort())
                context.route("https://**", lambda r: r.abort())
                page.goto(saved.as_uri())
                page.evaluate("async () => { await document.fonts.ready; await Promise.all(Array.from(document.images, item => item.decode())); }")
                assert page.evaluate("devicePixelRatio") == 1
                for key, output in files.items():
                    section, side = key.split("-")
                    cell = page.locator(f"#{key}")
                    node_name = "img" if section == "lovart" else "svg"
                    bounds = cell.locator(node_name).bounding_box()
                    assert bounds["width"] == bounds["height"] == int(side)
                    if section == "lovart":
                        assert cell.locator("img").evaluate("i => [i.naturalWidth, i.naturalHeight]") == [2048, 2048]
                    else:
                        assert cell.locator("svg path").count() == 6
                        assert cell.locator("svg text,svg image,svg foreignObject").count() == 0
                    raw = cell.screenshot(animations="disabled", scale="css")
                    assert Image.open(BytesIO(raw)).size == (int(side), int(side))
                    screenshots[iteration][key] = digest(raw)
                    if iteration == 0:
                        output.write_bytes(raw)
                if iteration == 1:
                    page.screenshot(path=out/"browser-reopened.png", animations="disabled",scale="css")
                context.close()
            context_details = {"version":browser.version, "device_pixel_ratio":1, "file_reopens":1,
                               "independent_browser_contexts":2, "background_network_blocked":True}
            browser.close()
    assert screenshots[0] == screenshots[1]
    assert digest(args.baseline.read_bytes()) == CONFIG["baseline_sha256"]
    if args.lovart:
        assert digest(args.lovart.read_bytes()) == CONFIG["lovart_sha256"]
    (out / "receipt.json").write_text(json.dumps({
        "scope":"offline small-size adaptation of an archival editable vector",
        "source_sha256":{key:digest(value) for key,value in variants.items()},
        "output_sha256":screenshots[0],
        "independent_reopen_pngs_identical":True,
        "modified_editable_paths":list(CONFIG["paths"]),
        "chromium":context_details,
        "provider_calls":0,
        "scanlines":measure(files),
    }, ensure_ascii=False, indent=2)+"\n")
    compose_zoom(files, out/"scanline-comparison.png")


if __name__ == "__main__":
    main()
