"""Recheck the saved SONA export with the final intent parser, without a model."""

import argparse
import json
from pathlib import Path
from subprocess import check_output

import conftest  # noqa: F401  Supplies the local host stubs used by the repository tests.
from ComfyArt.bot.self_check import check


PINS = [
    "e5e048f5a00d1706808d911a8cd6ef5919e13156",
    "3bf6f963ab18d139c43a1a24c3002b0aa46af0f7",
    "7351364bed6c46eb7be4e45ab30eed365c72a7c1",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    pins = check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins == PINS
    record = json.loads(args.record.read_text(encoding="utf-8"))
    frame = record["frame"]
    board = {frame: (1280, 720)}
    prompt = record["exact_prompt"]
    blocks = record["blocks"]
    accepted = {
        "saved_sona_prompt": check(prompt, blocks, canvas_artboards=board),
        "completed_artboard_wording": check("请导出完成的画板为 PNG。", blocks, canvas_artboards=board),
    }
    for result in accepted.values():
        assert result.applies and result.passed and result.exported_artboards == 1
        assert result.generated == 0 and result.placed_ids == [frame]
    rejected = {
        "acknowledgement_alone": check("禁止生成媒体。导出成功后用一句话汇报。", blocks, canvas_artboards=board),
        "another_named_frame": check(
            f"引用 {frame}。使用 export_artboard 导出画板 shape:unrelated-test 的 1× PNG。禁止生成媒体。",
            blocks, canvas_artboards={**board, "shape:unrelated-test": (1280, 720)},
        ),
        "positive_generation_in_separate_clause": check(
            prompt + "另外请生成一张新图。", blocks, canvas_artboards=board,
        ),
    }
    assert not rejected["acknowledgement_alone"].from_native_export
    assert rejected["another_named_frame"].from_native_export and not rejected["another_named_frame"].passed
    assert not rejected["positive_generation_in_separate_clause"].from_native_export
    assert not rejected["positive_generation_in_separate_clause"].passed
    report = {
        "pins": pins,
        "recorded_live_pins": record["recorded_live_pins"],
        "recorded_png": record["recorded_png"],
        "accepted": {key: value.to_dict() for key, value in accepted.items()},
        "rejected": {key: value.to_dict() for key, value in rejected.items()},
        "provider_posts": 0,
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
