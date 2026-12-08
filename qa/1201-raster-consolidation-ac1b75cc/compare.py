"""Verify and summarize the archived native export receipts."""
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NATIVE = ROOT / "native"
HEADS = {
    "main": "9db927553255a86a232e4efd698da977db7cac9e",
    "pr1202": "873c63426a876828dde18b9aa5f834bbb4743191",
    "pr1212": "5bd017504d88df8bb453dc0c319dd6b51cd15076",
}
RUN_FILES = {
    "default_dialog_png_2x": "default-dialog-2x.png",
    "direct_context_png": "direct-context-png.png",
    "clipboard_png": "clipboard.png",
    "pdf_1x": "pdf-dialog-1x.pdf",
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


rows = {}
for tag, head in HEADS.items():
    directory = NATIVE / tag
    data = json.loads((directory / "receipt.json").read_text())
    assert data["head"] == head
    assert data["provider_calls"] == 0
    assert data["default_dialog_png_2x"]["dimensions"] == ([1280, 960] if tag == "main" else [640, 480])
    assert data["direct_context_png"]["dimensions"] == data["clipboard_png"]["dimensions"] == [640, 480]
    pdf = data["pdf_1x"]
    assert pdf["media_box_points"] == pdf["xobject_dictionary_pixels"] == [320, 240]
    assert pdf["embedded_jpeg"]["dimensions"] == ([320, 240] if tag == "pr1212" else [640, 480])
    assert pdf["poppler_render_72dpi"]["dimensions"] == [320, 240]
    original = pdf["embedded_jpeg"]["samples_rgb"][:2]
    rendered = pdf["poppler_render_72dpi"]["samples_rgb"][:2]
    matches = all(
        max(abs(a - b) for a, b in zip(source, target, strict=True)) <= 6
        for source, target in zip(original, rendered, strict=True)
    )
    assert matches == (tag == "pr1212")
    assert digest(directory / "pdf-image.jpeg") == pdf["embedded_jpeg"]["sha256"]
    for key, name in RUN_FILES.items():
        assert digest(directory / name) == data[key]["sha256"], (tag, name)
    rows[tag] = {
        "head": head,
        "tree": data["tree"],
        "dist": data["dist"],
        "default_dialog_png_2x": data["default_dialog_png_2x"],
        "direct_context_png": data["direct_context_png"],
        "clipboard_png": data["clipboard_png"],
        "pdf_1x": pdf,
        "pdf_render_sha256": digest(directory / "pdf-render.png"),
        "pdf_known_color_regions_match": matches,
        "provider_calls": data["provider_calls"],
    }

for field in ("direct_context_png", "clipboard_png"):
    assert len({row[field]["sha256"] for row in rows.values()}) == 1, field
assert rows["pr1202"]["default_dialog_png_2x"]["sha256"] == rows["pr1212"]["default_dialog_png_2x"]["sha256"]
assert rows["main"]["pdf_1x"]["sha256"] == rows["pr1202"]["pdf_1x"]["sha256"]
assert rows["main"]["pdf_render_sha256"] == rows["pr1202"]["pdf_render_sha256"]
print(json.dumps(rows, indent=2))

