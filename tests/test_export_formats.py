"""#156 (#33): PNG / PDF / PPTX export are original features. Regression tests drive the real ExportDialog export
button and the real pptx.ts (pptxgenjs) once per format against a mock editor, then open the produced files and check
dimensions / page count. Mocks only: no network, no model call, no charge."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from PIL import Image
from conftest import node_ready

ROOT = Path(__file__).resolve().parent.parent
needs_node = pytest.mark.skipif(not node_ready(), reason="COMFYART_SKIP_NODE_TESTS=1 and no node_modules")
EMU = 914400
COLORS = {(3200, 2400): (30, 60, 200), (1600, 1200): (200, 30, 30), (800, 600): (30, 160, 60), (400, 300): (120, 60, 150)}


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    base = tmp_path_factory.mktemp("export")
    fix, out = base / "fix", base / "out"
    fix.mkdir(), out.mkdir()
    for (w, h), c in COLORS.items():
        Image.new("RGB", (w, h), c).save(fix / f"{w}x{h}.png")
        Image.new("RGB", (w, h), c).save(fix / f"{w}x{h}.jpg", quality=90)
    Image.new("RGB", (2400, 400), (35, 69, 103)).save(fix / "2400x400.png")
    Image.new("RGBA", (9, 6), (12, 60, 150, 100)).save(fix / "alpha.png")
    for name, orientation in (("upright", 1), ("turned", 6), ("mirrored", 2)):
        exif = Image.Exif()
        exif[274] = orientation
        Image.new("RGB", (6, 9) if orientation == 6 else (9, 6)).save(fix / f"{name}.jpg", exif=exif)
    bundle = base / "run.mjs"
    # Offline PATH, but keep `node` resolvable. rolldown's shebang is `#!/usr/bin/env node`, and
    # node_ready() is true when node lives outside /usr/bin (nvm, exec-daemon) (#804).
    node = shutil.which("node")
    path = "/usr/bin:/bin:/usr/local/bin"
    if node:
        path = str(Path(node).resolve().parent) + os.pathsep + path
    subprocess.run([str(ROOT / "node_modules/.bin/rolldown"), "-c", "tests/js/export/rolldown.config.mjs"], cwd=ROOT,
                   check=True, capture_output=True, env={"PATH": path, "OUT": str(bundle)})
    proc = subprocess.run(["node", str(bundle)], cwd=out, check=True, capture_output=True, text=True,
                          env={"PATH": path, "OUT_DIR": str(out), "FIXTURES": str(fix),
                               "NODE_PATH": str(ROOT / "node_modules")})
    return json.loads(proc.stdout.strip().splitlines()[-1]), out


@needs_node
def test_export_is_offline(exported):
    data, _ = exported
    assert data["net"] == []
    for fmt in ("png", "png-1x", "pdf", "pdf-2x", "jpeg", "jpeg-1x", "svg", "pptx", "pptx-text", "pptx-gradient", "default"):
        assert data["result"][fmt]["errors"] == [], fmt
        assert data["result"][fmt]["closed"] is True, fmt


@needs_node
def test_png_export_opens_with_scaled_size(exported):
    data, out = exported
    assert data["result"]["png"]["files"] == ["Export_ test_1.png"]
    img = Image.open(out / "png-Export_ test_1.png")
    img.load()
    assert img.format == "PNG" and img.size == (1600, 1200)  # 800x600 frame at the default 2x
    assert img.convert("RGB").getpixel((10, 10)) == COLORS[(1600, 1200)]
    assert {"ids": ["shape:f1"], "format": "png", "scale": 2, "background": False, "pixelRatio": 1} in data["toImageCalls"]


@needs_node
@pytest.mark.parametrize(("fmt", "ext", "image_format"), [("png", "png", "PNG"), ("jpeg", "jpg", "JPEG")])
def test_raster_export_1x_matches_the_frame_size(exported, fmt, ext, image_format):
    data, out = exported
    name = f"Export_ test_1.{ext}"
    assert data["result"][f"{fmt}-1x"]["files"] == [name]
    with Image.open(out / f"{fmt}-1x-{name}") as img:
        assert img.format == image_format and img.size == (800, 600)
    assert {"ids": ["shape:f1"], "format": fmt, "scale": 1,
            "background": fmt == "jpeg", "pixelRatio": 1} in data["toImageCalls"]


@needs_node
@pytest.mark.parametrize(("name", "scale", "expected"), [("pdf", 1, (800, 600)), ("pdf-2x", 2, (1600, 1200))])
def test_pdf_export_is_one_page_with_matching_image_dimensions(exported, name, scale, expected):
    data, out = exported
    assert data["result"][name]["files"] == ["Export_ test_1.pdf"]
    raw = (out / f"{name}-Export_ test_1.pdf").read_bytes()
    assert raw.startswith(b"%PDF-1.4") and raw.rstrip().endswith(b"%%EOF")
    assert re.findall(rb"/Type /Page\b", raw) == [b"/Type /Page"]
    assert b"/Count 1" in raw and f"/MediaBox [0 0 {expected[0]} {expected[1]}]".encode() in raw
    # xref offsets point at the objects they name, so readers can open it
    xref = int(re.search(rb"startxref\n(\d+)", raw).group(1))
    assert raw[xref:xref + 4] == b"xref"
    offsets = [int(m) for m in re.findall(rb"(\d{10}) 00000 n", raw)]
    for n, off in enumerate(offsets, start=1):
        assert raw[off:off + len(f"{n} 0 obj")] == f"{n} 0 obj".encode()
    image = re.search(rb"/Subtype /Image /Width (\d+) /Height (\d+)[^\n]*/DCTDecode /Length (\d+) >>\nstream\n", raw)
    assert image
    width, height, length = map(int, image.groups())
    start = image.end()
    with Image.open(io.BytesIO(raw[start:start + length])) as img:
        assert img.format == "JPEG"
        assert img.size == (width, height) == expected
    assert data["result"][name]["calls"] == [
        {"ids": ["shape:f1"], "format": "jpeg", "scale": scale, "pixelRatio": 1, "background": True},
    ]


@needs_node
def test_pptx_export_one_slide_per_frame(exported):
    data, out = exported
    assert data["result"]["pptx"]["files"] == ["Export_ test_1.pptx"]
    with zipfile.ZipFile(out / "pptx-Export_ test_1.pptx") as z:
        assert z.testzip() is None
        names = z.namelist()
        slides = sorted(n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
        assert len(slides) == 2  # two frames -> two slides
        ns = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main"}
        size = ET.fromstring(z.read("ppt/presentation.xml")).find("p:sldSz", ns)
        cx, cy = int(size.get("cx")), int(size.get("cy"))
        assert abs(cx / EMU - 13.333) < 0.01 and abs(cy / cx - 600 / 800) < 0.001  # 4:3 from the first frame
        media = sorted(n for n in names if n.startswith("ppt/media/") and not n.endswith("/"))
        sizes = sorted(Image.open(io.BytesIO(z.read(n))).size for n in media)
        assert sizes == [(800, 600), (1600, 1200)]
    assert data["result"]["pptx"]["calls"] == [  # sorted top-to-bottom
        {"ids": ["shape:f1"], "format": "png", "scale": 1, "background": True},
        {"ids": ["shape:f2"], "format": "png", "scale": 1, "background": True},
    ]


# --- #169: JPG, SVG, editable-text PPTX, dialog default 2x ---------------------------------------------------------

@needs_node
def test_jpg_export_opens_with_scaled_size_and_background(exported):
    data, out = exported
    assert data["result"]["jpeg"]["files"] == ["Export_ test_1.jpg"]
    img = Image.open(out / "jpeg-Export_ test_1.jpg")
    img.load()
    assert img.format == "JPEG" and img.size == (1600, 1200)
    assert all(abs(a - b) <= 4 for a, b in zip(img.getpixel((10, 10)), COLORS[(1600, 1200)]))
    # JPG has no alpha, so the dialog always asks for the canvas background
    assert {"ids": ["shape:f1"], "format": "jpeg", "scale": 2, "background": True, "pixelRatio": 1} in data["toImageCalls"]


@needs_node
def test_svg_export_is_vector_svg(exported):
    data, out = exported
    assert data["result"]["svg"]["files"] == ["Export_ test_1.svg"]
    root = ET.fromstring((out / "svg-Export_ test_1.svg").read_bytes())
    assert root.tag == "{http://www.w3.org/2000/svg}svg"
    assert (root.get("width"), root.get("height"), root.get("viewBox")) == ("800", "600", "0 0 800 600")
    assert {"ids": ["shape:f1"], "format": "svg", "scale": 2, "background": False} in data["toImageCalls"]


@needs_node
def test_pptx_editable_text_keeps_text_runs(exported):
    data, out = exported
    assert data["result"]["pptx-text"]["files"] == ["Export_ test_1.pptx"]
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    with zipfile.ZipFile(out / "pptx-text-Export_ test_1.pptx") as z:
        assert z.testzip() is None
        names = z.namelist()
        assert [n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)] == ["ppt/slides/slide1.xml", "ppt/slides/slide2.xml"]
        (clip,) = [n for n in names if n.startswith("ppt/media/") and not n.endswith("/")]
        assert Image.open(io.BytesIO(z.read(clip))).size == (2400, 400)
        slide = ET.fromstring(z.read("ppt/slides/slide1.xml"))
        square = ET.fromstring(z.read("ppt/slides/slide2.xml"))
    assert slide.find(".//{*}bg//{*}srgbClr").get("val") == "172A46"
    # The rich title stays centred at (600, 300) in frame coordinates.
    title = slide.find(f".//{{*}}sp/{{*}}spPr/{a}xfrm")
    assert int(title.get("rot")) == 270 * 60000
    off, ext = title.find(f"{a}off"), title.find(f"{a}ext")
    actual = [int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))]
    assert actual == [round(px * 13.333 / 800 * EMU) for px in (400, 250, 400, 100)]
    # The rotated rectangle stays native, centred at (200, 350) without stretching.
    rect_pos = slide.findall(f".//{{*}}sp/{{*}}spPr/{a}xfrm")[1]
    assert int(rect_pos.get("rot")) == 90 * 60000
    off, ext = rect_pos.find(f"{a}off"), rect_pos.find(f"{a}ext")
    assert [int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))] == [
        round(px * 13.333 / 800 * EMU) for px in (100, 300, 200, 100)
    ]
    # The solid frame background stays behind the editable artwork.
    rect, button, _ = square.findall(".//{*}spTree/{*}sp/{*}spPr")
    assert rect.find(f"{a}solidFill/{a}srgbClr").get("val") == "DEFABC"
    pos, size = rect.find(f"{a}xfrm/{a}off"), rect.find(f"{a}xfrm/{a}ext")
    assert abs(int(pos.get("x")) / EMU - 13.333 / 8) < 0.001 and int(pos.get("y")) == 0
    assert int(size.get("cx")) == int(size.get("cy")) == round(13.333 * 0.75 * EMU)
    # The second board is fitted to a different aspect ratio. Its pill stays a native semicircle at both ends.
    pill = button.find(f"{a}prstGeom[@prst='roundRect']/{a}avLst/{a}gd[@name='adj']")
    assert pill is not None and pill.get("fmla") == "val 50000"
    inside = button.find(f"{a}ln")
    assert inside.get("algn") == "in"
    outline, face = square.findall(".//{*}grpSp/{*}sp/{*}spPr")
    assert outline.find(f"{a}noFill") is not None
    assert abs(int(outline.find(f"{a}ln").get("w")) - 2 * int(inside.get("w"))) <= 1
    assert outline.find(f"{a}ln/{a}solidFill/{a}srgbClr").get("val") == "004488"
    assert face.find(f"{a}ln/{a}noFill") is not None
    color = face.find(f"{a}solidFill/{a}srgbClr")
    assert color.get("val") == "EEDDCC" and color.find(f"{a}alpha").get("val") == "50000"
    ids = [n.get("id") for n in square.findall(".//{*}cNvPr")]
    assert len(ids) == len(set(ids))
    group = square.find(f".//{{*}}grpSp/{{*}}grpSpPr/{a}xfrm")
    # One local turn on the editable ellipse group, never on both paint passes.
    assert int(group.get("rot")) == 270 * 60000
    assert all(not int(part.find(f"{a}xfrm").get("rot", "0")) for part in (outline, face))
    assert [int(group.find(f"{a}ext").get(axis)) for axis in ("cx", "cy")] == [
        round(px * 13.333 / 800 * EMU) for px in (120, 68)
    ]
    assert group.find(f"{a}off").attrib == group.find(f"{a}chOff").attrib
    assert group.find(f"{a}ext").attrib == group.find(f"{a}chExt").attrib
    # One raster clipped to the fitted square. No oversize artwork behind white guards.
    (picture,) = square.findall(".//{*}pic/{*}spPr")
    crop = picture.find(f"{a}xfrm")
    assert crop.find(f"{a}off").get("x") == pos.get("x")
    assert int(crop.find(f"{a}off").get("y")) == pytest.approx(int(size.get("cy")) / 6, abs=1)
    assert crop.find(f"{a}ext").get("cx") == size.get("cx")
    assert int(crop.find(f"{a}ext").get("cy")) == pytest.approx(int(size.get("cy")) / 6, abs=1)
    (call,) = [c for c in data["toImageCalls"] if c["ids"] == ["shape:bleed"]]
    assert call["bounds"] == {"x": 0, "y": 2000, "w": 600, "h": 100}
    assert call["padding"] == 0 and not call["background"]
    runs = slide.findall(f".//{a}r")
    # A style boundary inside hello must not create a second capital.
    assert [r.find(f"{a}t").text for r in runs] == ["He", "llo 可编辑文字", " Mixed", "第二段", "ai 设计 · 排版", "next"]
    # A deleted amount must stay struck, without crossing into the next run.
    assert [r.find(f"{a}rPr").get("strike") for r in runs] == [
        "sngStrike", None, "sngStrike", None, "sngStrike", "sngStrike",
    ]
    rpr = runs[0].find(f"{a}rPr")
    assert rpr.get("b") == "1" and rpr.find(f"{a}latin").get("typeface") == "Inter"
    assert rpr.find(f"{a}solidFill/{a}srgbClr").get("val") == "112233"
    assert int(rpr.get("sz")) == round(24 * 13.333 / 800 * 72 * 100)  # 24px on an 800px frame -> ~28.8pt
    # Check the file contract separately from a viewer's automatic spacing between scripts.
    mixed = runs[-2].find(f"{a}rPr")
    for script in ("latin", "ea"):
        assert mixed.find(f"{a}{script}").get("typeface") == "Noto Sans CJK SC"
    # DrawingML stores spacing in hundredths of a point at the slide's scale.
    assert [r.find(f"{a}rPr").get("spc") for r in runs] == [
        str(round(px * 13.333 / 800 * 72 * 100)) for px in (6, 6, 6, 6, -2.5, -2.5)
    ]
    # The editor multiplies the layer and group opacity (both 50%) with each paint.
    assert slide.find(f".//{{*}}spPr/{a}solidFill/{a}srgbClr[@val='FF0000']/{a}alpha[@val='25000']") is not None
    assert slide.find(f".//{a}ln/{a}solidFill/{a}srgbClr[@val='112233']/{a}alpha[@val='10000']") is not None
    # the solid rect stays a native shape, not a picture
    assert [g.get("prst") for g in slide.findall(f".//{a}prstGeom")] == ["rect", "rect", "rect"]
    assert slide.find(".//{http://schemas.openxmlformats.org/presentationml/2006/main}pic") is None
    assert not any(c["ids"] in (["shape:t1"], ["shape:t2"], ["shape:r1"], ["shape:f3"]) for c in data["toImageCalls"])


@needs_node
def test_pptx_one_ppr_per_paragraph_first_child(exported):
    """#176: pptxgenjs 4.0.1 wrote an <a:pPr> before every run; OOXML allows one, as the first child of <a:p>."""
    _, out = exported
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    for fmt in ("pptx", "pptx-text"):
        with zipfile.ZipFile(out / f"{fmt}-Export_ test_1.pptx") as z:
            assert z.testzip() is None
            xmls = [n for n in z.namelist() if re.fullmatch(r"ppt/(slides|slideLayouts|slideMasters)/[^/]+\.xml", n)]
            for n in xmls:
                for p in ET.fromstring(z.read(n)).iter(f"{a}p"):
                    kids = [c.tag for c in p]
                    assert kids.count(f"{a}pPr") <= 1, (fmt, n, kids)
                    if f"{a}pPr" in kids:
                        assert kids[0] == f"{a}pPr", (fmt, n, kids)
            if fmt == "pptx-text":
                slide = ET.fromstring(z.read("ppt/slides/slide1.xml"))
                square = ET.fromstring(z.read("ppt/slides/slide2.xml"))
    paras = [p for p in slide.iter(f"{a}p") if p.find(f"{a}r") is not None]
    # Soft breaks stay in the styled paragraph. A blank paragraph remains a separate line.
    first, blank, last = slide.find(".//{*}txBody").findall(f"{a}p")
    assert [c.tag for c in first if c.tag in (f"{a}r", f"{a}br")] == [
        f"{a}r", f"{a}r", f"{a}br", f"{a}br", f"{a}r",
    ]
    assert blank.find(f"{a}r") is None and blank.find(f"{a}br") is None
    assert last.find(f"{a}r/{a}t").text == "第二段"
    # Both rich-text paragraphs and the plain-text paragraphs preserve their alignment.
    assert [[r.find(f"{a}t").text for r in p.findall(f"{a}r")] for p in paras] == [["He", "llo 可编辑文字", " Mixed"], ["第二段"], ["ai 设计 · 排版"], ["next"]]
    assert [p.find(f"{a}pPr").get("algn") for p in paras] == ["l", "l", "l", "l"]
    # Preserve the canvas baseline pitch in points without forcing mixed-size rich runs into one fixed line.
    pitches = [p.find(f"{a}pPr/{a}lnSpc/{a}spcPts") for p in paras]
    assert pitches[:2] == [None, None]
    assert [int(n.get("val")) if n is not None else None for n in pitches[2:]] == [round(24 * 1.6 * 13.333 / 800 * 72 * 100)] * 2
    # CSS baseline (38.4 + 22 - 5)/2 versus exact spacing's 38.4 - 24/5, in slide EMUs.
    rich, plain = slide.findall(f".//{a}bodyPr")[:2]
    # Auto width keeps only the author's line breaks above. The fixed box can also wrap.
    assert rich.get("wrap") == "none"
    assert plain.get("wrap", "square") == "square"
    assert rich.get("tIns") == "0"
    assert int(plain.get("tIns")) == round(-5.9 * 13.333 / 800 * EMU)
    # Colour and underline alone must not reset the line pitch or first baseline.
    caption_body = square.findall(".//{*}spTree/{*}sp")[-1].find("{*}txBody")
    styles = caption_body.findall(f"{a}p/{a}r/{a}rPr")
    entry_color = styles[1].find(f"{a}solidFill/{a}srgbClr")
    assert entry_color.get("val") == "AA3300"
    assert entry_color.find(f"{a}alpha").get("val") == "50000"
    assert styles[-1].get("u") == "sng"
    assert caption_body.find(f"{a}bodyPr").get("tIns") == plain.get("tIns")
    assert [n.get("val") for n in caption_body.findall(f"{a}p/{a}pPr/{a}lnSpc/{a}spcPts")] == [
        n.get("val") for n in pitches[2:]]
    assert all(plain.get(edge) == "0" for edge in ("lIns", "rIns", "bIns"))
    # mixed-style runs keep their own styles
    r0, r1, r2 = paras[0].findall(f"{a}r")
    r3 = paras[1].find(f"{a}r")
    for r in (r0, r1):
        rpr = r.find(f"{a}rPr")
        assert rpr.get("b") == "1" and rpr.get("i") is None and rpr.get("u") is None
        assert rpr.find(f"{a}solidFill/{a}srgbClr").get("val") == "112233"
        assert rpr.find(f"{a}latin").get("typeface") == "Inter"
    rpr = r2.find(f"{a}rPr")
    assert rpr.get("i") == "1" and rpr.get("u") == "sng"
    assert rpr.find(f"{a}solidFill/{a}srgbClr").get("val") == "AA0000"
    assert rpr.find(f"{a}latin").get("typeface") == "Georgia"
    assert int(rpr.get("sz")) == round(12 * 13.333 / 800 * 72 * 100)
    assert r3.find(f"{a}rPr/{a}solidFill/{a}srgbClr").get("val") == "00AA00"


@needs_node
def test_export_dialog_defaults_to_2x(exported):
    data, out = exported
    assert data["defaults"] == ["png", 2]  # format and scale chips as the dialog first opens
    filename = "Export_ test_1.png"
    assert data["result"]["default"]["files"] == [filename]
    with Image.open(out / f"default-{filename}") as img:
        assert img.format == "PNG" and img.size == (1600, 1200)
    assert data["result"]["default"]["calls"] == [
        {"ids": ["shape:f1"], "format": "png", "scale": 2, "background": False, "pixelRatio": 1},
    ]


@needs_node
def test_pptx_editable_axis_gradients_and_raster_fallback(exported):
    data, out = exported
    exported_gradient = data["result"]["pptx-gradient"]
    assert exported_gradient["files"] == ["Export_ test_1.pptx"]
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main",
          "p": "http://schemas.openxmlformats.org/presentationml/2006/main"}
    expected = [
        (0, [(0, "112233", 100000), (100000, "AABBCC", 100000)]),
        (5400000, [(0, "112233", 100000), (25000, "445566", 50196), (100000, "AABBCC", 0)]),
    ]
    with zipfile.ZipFile(out / "pptx-gradient-Export_ test_1.pptx") as deck:
        slides = [name for name in deck.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)]
        assert slides == ["ppt/slides/slide1.xml", "ppt/slides/slide2.xml"]
        for name, (angle, stops) in zip(slides, expected):
            slide = ET.fromstring(deck.read(name))
            shapes = slide.findall(".//p:sp/p:spPr", ns)
            if angle == 0:
                shape, extra, veil = shapes
                # The parent supplies the turn. Keep the gradient local.
                assert shape.find("a:xfrm", ns).get("rot") == "5400000"
                assert shape.find("a:gradFill", ns).get("rotWithShape") == "1"
                # Compose stop, layer and parent alpha before rounding to DrawingML units.
                assert [(s.get("pos"), s.find("a:srgbClr/a:alpha", ns).get("val"))
                        for s in veil.findall("a:gradFill/a:gsLst/a:gs", ns)] == [
                    ("0", "980"), ("50000", "31373"), ("100000", "50000"),
                ]
                line = extra.find("a:ln", ns)
            else:
                shape, outline, extra, diagonal = shapes
                # 45° in the SVG unit box becomes atan(200/150) on this slide.
                turn = diagonal.find("a:xfrm", ns)
                assert turn.get("rot") == "16200000"
                assert int(turn.find("a:ext", ns).get("cx")) == round(200 * 13.333 / 400 * 914400)
                ramp = diagonal.find("a:gradFill", ns)
                assert ramp.get("rotWithShape") == "1"
                assert ramp.find("a:lin", ns).attrib == {"ang": "3187806", "scaled": "0"}
                assert [(s.get("pos"), s.find("a:srgbClr", ns).get("val"))
                        for s in ramp.findall("a:gsLst/a:gs", ns)] == [
                    ("14645", "112233"), ("39393", "FF8844"), ("85355", "AABBCC"),
                ]
                assert slide.findall(".//p:grpSp/p:sp/p:spPr", ns) == [outline, extra]
                assert outline.find("a:noFill", ns) is not None
                assert extra.find("a:ln/a:noFill", ns) is not None
                line = outline.find("a:ln", ns)
            assert line.find("a:solidFill/a:srgbClr", ns).get("val") == "172941"
            assert int(line.get("w")) == round((4 if angle == 0 else 8) * 13.333 / 400 * 914400)
            geom = extra.find("a:prstGeom", ns)
            assert geom.get("prst") == ("roundRect" if angle == 0 else "ellipse")
            if angle == 0:
                assert geom.find("a:avLst/a:gd", ns).get("fmla") == "val 25000"
            assert int(extra.find("a:gradFill/a:lin", ns).get("ang")) == angle + 10800000
            assert extra.find("a:solidFill", ns) is None
            assert shape.find("a:prstGeom", ns).get("prst") == "rect"
            fill = shape.find("a:gradFill", ns)
            assert fill is not None
            assert shape.find("a:solidFill", ns) is None
            assert int(fill.find("a:lin", ns).get("ang")) == angle
            actual_stops = []
            for stop in fill.findall("a:gsLst/a:gs", ns):
                color = stop.find("a:srgbClr", ns)
                alpha = color.find("a:alpha", ns)
                actual_stops.append((int(stop.get("pos")), color.get("val"), 100000 if alpha is None else int(alpha.get("val"))))
            assert actual_stops == stops
            assert len(slide.findall(".//p:pic", ns)) == (3 if angle == 0 else 2)
    assert [call["ids"] for call in exported_gradient["calls"]] == [
        ["shape:radial"], ["shape:rotated-parent"], ["shape:turned-outline"], ["shape:inset"], ["shape:translucent"],
    ]


@needs_node
def test_editable_pptx_rejects_unreadable_originals_and_allows_retry(exported):
    data, out = exported
    for case in ("http", "invalid"):
        failed = data["result"][case]
        assert failed["errors"] and not failed["closed"] and not failed["files"]
    valid = data["result"]["valid"]
    assert valid["closed"] and not valid["errors"]
    with zipfile.ZipFile(out / ("valid-" + valid["files"][0])) as deck:
        media, = (p for p in deck.namelist() if p.startswith("ppt/media/") and not p.endswith("/"))
        with Image.open(io.BytesIO(deck.read(media))) as photo:
            assert photo.size == (400, 300) and photo.getpixel((0, 0)) == COLORS[photo.size]


@needs_node
def test_editable_slide_decodes_only_incompatible_pictures(exported):
    data, out = exported
    for key, original in (
        ("avif", "alpha.png"), ("relabel", "400x300.png"),
        ("turned", "alpha.png"), ("mirrored", "alpha.png"), ("upright", "upright.jpg"),
    ):
        result = data["result"][key]
        assert result["closed"] and not result["errors"] and not result["calls"]
        with zipfile.ZipFile(out / (key + "-" + result["files"][0])) as deck:
            media, = (p for p in deck.namelist() if p.startswith("ppt/media/") and not p.endswith("/"))
            assert media.endswith(".jpeg" if original.endswith(".jpg") else ".png")
            assert deck.read(media) == (out.parent / "fix" / original).read_bytes()
            slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
            assert len(slide.findall(".//{*}pic")) == 1


@needs_node
def test_pptx_rejects_mixed_revisions_and_retries_the_current_deck(exported):
    data, out = exported
    for name in ("changed-text", "changed-image"):
        result = data["result"][name]
        assert result["errors"] and not result["closed"] and not result["files"]
    retry = data["result"]["retry"]
    assert retry["closed"] and not retry["errors"] and len(retry["files"]) == 1
    with zipfile.ZipFile(out / ("retry-" + retry["files"][0])) as deck:
        slide = ET.fromstring(deck.read("ppt/slides/slide2.xml"))
        assert [node.text for node in slide.findall(".//{*}t")] == ["11:45"]


@needs_node
def test_editable_slide_keeps_hsl_paints_and_nested_opacity(exported):
    data, out = exported
    result = data["result"]["hsl"]
    assert result["closed"] and not result["errors"] and not result["calls"]
    with zipfile.ZipFile(out / ("hsl-" + result["files"][0])) as deck:
        slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
    assert slide.find(".//{*}bgPr/{*}solidFill/{*}srgbClr").get("val") == "00FF00"
    assert slide.find(".//{*}pic") is None
    for path, ink, alpha in (("rPr", "8000FF", "40000"), ("spPr", "00FFFF", "20000"), ("ln", "FF0000", "10000")):
        colors = slide.findall(f".//{{*}}{path}/{{*}}solidFill/{{*}}srgbClr")
        assert colors and all(c.get("val") == ink and c.find("{*}alpha").get("val") == alpha for c in colors)


def test_tracked_inline_alpha_protects_time_without_flattening_other_layers(exported):
    data, out = exported
    result = data["result"]["tracked"]
    assert result["closed"] and not result["errors"]
    assert [call["ids"] for call in result["calls"]] == [["shape:doors"]]
    with zipfile.ZipFile(out / ("tracked-" + result["files"][0])) as deck:
        slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
    assert len(slide.findall(".//{*}pic")) == 1
    assert [t.text for t in slide.findall(".//{*}t")].count("18:00") == 1
    assert slide.find(".//{*}rPr/{*}solidFill/{*}srgbClr/{*}alpha").get("val") == "50000"


@needs_node
def test_inline_sizes_resolve_before_slide_scaling(exported):
    data, out = exported
    result = data["result"]["units"]
    assert result["closed"] and not result["errors"]
    assert [c["ids"] for c in result["calls"]] == [["shape:root-size"]]
    with zipfile.ZipFile(out / ("units-" + result["files"][0])) as deck:
        slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
    runs = slide.findall(".//{*}r")
    assert "".join(r.findtext("{*}t") for r in runs) == "ABCDEABCDE"
    # 800 px on a 13.333 inch slide. Each row ends with an inherited size.
    assert [int(r.find("{*}rPr").get("sz")) for r in runs] == [
        4320, 3600, 2880, 2400, 2880, 5760, 4800, 2880, 2400, 3840,
    ]
