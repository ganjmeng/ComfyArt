"""Build a frozen A/A/A → A studio comparison from four unmodified original files."""

import argparse
import json
from pathlib import Path
import sys

archived_util = Path(__file__).resolve().parents[2] / "1104-ai-model-live-b1b0037" / "fixture"
sys.path.insert(0, str(archived_util))
from compare import build_sheet, describe  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence_checkout", type=Path)
    parser.add_argument("new_original", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    studio = args.evidence_checkout / "911" / "lovart-ai" / "studio-model"
    historical = args.evidence_checkout / "911" / "ours" / "studio-model" / "main-dbed74e1-optC-color" / "original.png"
    paths = [studio / "input" / "garment-input.png", studio / "result-original.png", historical, args.new_original]
    labels = ["Frozen garment", "Lovart / paid default A", "ComfyArt / historical paid C", "ComfyArt / native paid A"]
    metrics = [describe(path) for path in paths]
    args.output.mkdir(parents=True, exist_ok=True)
    build_sheet(paths, labels, metrics, args.output / "paid-original-comparison.jpg")
    properties = [{"width": row["width"], "height": row["height"], "sha256": row["sha256"]} for row in metrics]
    (args.output / "originals.json").write_text(json.dumps(dict(zip(labels, properties)), indent=2) + "\n")


if __name__ == "__main__":
    main()
