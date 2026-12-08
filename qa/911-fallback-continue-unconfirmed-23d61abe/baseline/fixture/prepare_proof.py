"""Keep original receipts and compact the authentic Chromium screenshots for review."""

from pathlib import Path
import shutil
import sys

from PIL import Image


source, output = map(Path, sys.argv[1:])
for name in ("browser.log", "browser.xml"):
    shutil.copyfile(source / name, output / name)
for run in sorted(source.iterdir()):
    if not run.is_dir():
        continue
    target = output / run.name
    target.mkdir()
    for item in sorted(run.iterdir()):
        if item.suffix == ".json" or item.name in ("local-pasteback.png", "source-fixture.png"):
            shutil.copyfile(item, target / item.name)
        elif item.suffix == ".png" and item.stem in ("03-before-continue", "04-continue-quote", "05-after-continue", "diagnostic"):
            with Image.open(item) as shot:
                shot.thumbnail((1120, 700), Image.Resampling.LANCZOS)
                shot.convert("RGB").save(target / (item.stem + ".jpg"), quality=89, optimize=True)
