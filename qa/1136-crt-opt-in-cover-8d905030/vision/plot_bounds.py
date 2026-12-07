"""Render a quantitative crop of the frozen art and the localization boxes."""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from PIL import Image

art, response, destination = map(Path, sys.argv[1:4])
scores = json.loads(response.read_text())
with Image.open(art) as image:
    preview = image.convert("RGB").resize((1024, 768), Image.Resampling.LANCZOS)

fig, ax = plt.subplots(figsize=(9.6, 4.5), constrained_layout=True)
ax.imshow(preview)
boxes = [
    (scores["bbox"], "#ffbf45", "-", f"Full image (IoU {scores['iou']:.3f})"),
    (scores["reference_bbox"], "#82eaff", "--", "Frozen cell-matrix bounds"),
]
if len(sys.argv) == 5:
    refined = json.loads(Path(sys.argv[4]).read_text())
    boxes.insert(1, (refined["bbox"], "#8efa6b", "-.", f"Focused view (IoU {refined['iou']:.3f})"))
for box, color, style, name in boxes:
    x, y, right, bottom = [edge * (1024, 768)[i % 2] for i, edge in enumerate(box)]
    ax.add_patch(Rectangle((x, y), right-x, bottom-y, ec=color, lw=2, ls=style, fc="none", label=name))
ax.set(xlim=(15, 674), ylim=(657, 445), xlabel="Preview x (pixels)", ylabel="Preview y (pixels)")
ax.legend(loc="upper center", bbox_to_anchor=(.5, 1.18), ncol=len(boxes), frameon=False)
fig.savefig(destination, dpi=120)
