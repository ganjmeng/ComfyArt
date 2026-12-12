import json
from pathlib import Path

from ComfyArt.bot.self_check import check

FRAME = "shape:comparison"
REQUEST = {"id": FRAME, "width": 2048, "height": 1152}
RECEIPT = {
    **REQUEST,
    "status": "done",
    "format": "png",
    "sha256": "a" * 64,
    "url": "/api/view?filename=final.png&subfolder=comfyart&type=input",
}
BLOCKS = [
    {"type": "tool_use", "name": "export_artboard", "id": "export-one", "input": REQUEST},
    {"type": "tool_result", "name": "export_artboard", "id": "export-one", "status": "success", "text": json.dumps(RECEIPT)},
]
PROMPTS = [
    "把现有文字下移 2 个画板像素。完成后导出当前画板 2048×1152 的 1× PNG。",
    "保持 3 个画板坐标不变。完成后导出此画板 1× PNG。",
    "Move the existing label down two artboard pixels, then export this artboard as a 1× PNG.",
    "把现有文字下移 2 个画板像素。完成后导出三张画板的 1× PNG。",
    "Move the label down two artboard pixels, then export three artboards as 1× PNGs.",
    "导出两张画板的 1× PNG。",
    "Export two artboards as 1× PNGs.",
]

def test_record_counts():
    rows = []
    for p in PROMPTS:
        sc = check(p, BLOCKS, canvas_artboards={FRAME: (2048, 1152)})
        rows.append({
            "prompt": p,
            "passed": sc.passed,
            "count": sc.goal.count if sc.goal else None,
            "placed": sc.placed,
            "missing": sc.missing,
            "from_native_export": getattr(sc, "from_native_export", None),
        })
    out = Path("/workspace/qa-1239/logs") / (Path.cwd().parent.name + "-counts.json")
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    assert rows
