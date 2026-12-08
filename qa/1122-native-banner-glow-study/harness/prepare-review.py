"""Build small paired 400 px previews of the native reversible ambient variant."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent.parent


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def thumbnail(path):
    with Image.open(path) as image:
        assert image.size == (2048, 1152)
        return image.convert("RGB").resize((400, 225), Image.Resampling.LANCZOS)


def main():
    baseline, run, output = (Path(arg).resolve() for arg in sys.argv[1:])
    evidence = json.loads((run / "evidence.json").read_text())
    assert evidence["verified"] and evidence["native_reopened_1x_byte_equal"] and evidence["all_prior_shapes_unchanged"]
    native = run / "xingqiong-native-glow-2048x1152.png"
    assert digest(baseline) == evidence["baseline_sha256"] == evidence["restored_sha256"]
    assert digest(native) == evidence["native_sha256"]
    output.mkdir(exist_ok=False)
    sheet = Image.new("RGB", (842, 300), "#16131e")
    draw = ImageDraw.Draw(sheet)
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans"
    title = ImageFont.truetype(font + "-Bold.ttf", 16)
    note = ImageFont.truetype(font + ".ttf", 12)
    values = evidence["luminance_y_prime_p50_p90"]["lower_left_400px_before_after"]
    for index, (path, label) in enumerate(((baseline, "Native banner · baseline"), (native, "Native banner · ambient glow"))):
        x = 14 + index * 414
        draw.text((x, 12), label, fill="#f5e6cf", font=title)
        draw.text((x, 36), f"400 px wide · lower-left Y′ P90 {values[index][1]:.2f}", fill="#c6bcd6", font=note)
        sheet.paste(thumbnail(path), (x, 59))
    sheet.save(output / "baseline-vs-glow-400px.jpg", quality=93, subsampling=0, optimize=True)
    with Image.open(run / "native-glow-reopened.png") as screenshot:
        screenshot.thumbnail((1170, 750), Image.Resampling.LANCZOS)
        screenshot.convert("RGB").save(output / "native-glow-reopened.jpg", quality=88, optimize=True)

    for name in ("evidence.json", "browser.xml"):
        shutil.copyfile(run / name, output / name)
    for name in ("case.json", "run.sh", "fixture/test_ambient_glow.py", "harness/loopback.c",
                 "harness/playwright-replay.py", "harness/prepare-review.py"):
        path = output / name
        path.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / name, path)


if __name__ == "__main__":
    main()
