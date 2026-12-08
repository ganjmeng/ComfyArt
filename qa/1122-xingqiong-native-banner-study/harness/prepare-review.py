"""Make small review sheets from the archived Lovart and native PNG bytes."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent.parent
LOVART_BANNER_DIGEST = "9344f24691552e652cbf7feba5ab50d809df6df1f680587d59dc7455ca05e167"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def preview(image, size):
    with Image.open(image) as source:
        assert source.size == (2048, 1152)
        return source.convert("RGB").resize(size, Image.Resampling.LANCZOS)


def make_review(lovart, native, output):
    panel_size = (400, 225)
    sheet = Image.new("RGB", (842, 301), "#16131e")
    draw = ImageDraw.Draw(sheet)
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans"
    title_font = ImageFont.truetype(font + "-Bold.ttf", 16)
    note_font = ImageFont.truetype(font + ".ttf", 12)
    panels = [
        (lovart, "Lovart · historical paid banner", "Same banner stage · 400 px wide"),
        (native, "ComfyArt · native layout study", "Paid archived assets, editable copy · 400 px wide"),
    ]
    for index, (image, title, note) in enumerate(panels):
        x = 14 + index * 414
        draw.text((x, 12), title, fill="#f5e6cf", font=title_font)
        draw.text((x, 36), note, fill="#c6bcd6", font=note_font)
        sheet.paste(preview(image, panel_size), (x, 60))
    sheet.save(output / "lovart-vs-native-400px.jpg", quality=93, subsampling=0, optimize=True)


def main():
    lovart, run, output = (Path(arg).resolve() for arg in sys.argv[1:])
    receipt = json.loads((run / "evidence.json").read_text())
    assert receipt["verified"] and receipt["native_byte_equal_after_reopened_1x"]
    assert receipt["title_edit_and_restore_verified"] and receipt["supplier_submits"] == 0
    native = run / "xingqiong-banner-native-2048x1152.png"
    assert digest(lovart) == LOVART_BANNER_DIGEST and digest(native) == receipt["native_delivery"]["sha256"]
    output.mkdir(exist_ok=False)
    make_review(lovart, native, output)
    preview(native, (1024, 576)).save(output / "native-banner-preview.jpg", quality=93, optimize=True, subsampling=0)
    with Image.open(run / "native-banner-reopened.png") as screenshot:
        screenshot.thumbnail((1170, 750), Image.Resampling.LANCZOS)
        screenshot.convert("RGB").save(output / "native-banner-reopened.jpg", quality=88, optimize=True)
    for name in ("evidence.json", "browser.xml"):
        shutil.copyfile(run / name, output / name)
    for name in ("case.json", "run.sh", "fixture/test_native_banner.py", "harness/loopback.c",
                 "harness/playwright-replay.py", "harness/prepare-review.py"):
        path = output / name
        path.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / name, path)


if __name__ == "__main__":
    main()
