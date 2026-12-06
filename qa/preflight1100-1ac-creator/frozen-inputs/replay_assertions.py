"""Assertions for the YEBAI LAB loopback replay, shared by frozen and avatar paths."""

import json
from pathlib import Path

FIXTURE = json.loads(Path(__file__).with_name("fixed-inputs.json").read_text(encoding="utf-8"))
FROZEN = FIXTURE["lovart"]
BRIEF = FROZEN["brief"]
ANSWERS = [
    {key: {"selected": answer["selected"]} for key, answer in card["answers"].items()}
    for card in FROZEN["intake"]
]


def _submissions(wire):
    return [row["body"] for row in wire if row["event"] == "submit"]


def assert_frozen_stop(*, boards, wire, direction, checked, approved_quotes, final_shapes):
    """Use originals downloaded from the app and the current open Ask card state."""
    assert set(boards) == set(FROZEN["boards"]), boards
    assert {tuple(board["pixels"]) for board in boards.values()} == {tuple(FROZEN["board_pixels"])}
    assert len({board["shape"] for board in boards.values()}) == len(boards), boards
    assert len({board["sha256"] for board in boards.values()}) == len(boards), boards
    submits = _submissions(wire)
    assert [row.get("aspect_ratio") for row in submits] == [FROZEN["board_ratio"]] * len(boards), submits
    assert all(not row.get("images") for row in submits), submits
    assert not any(event["event"] == "upload" for event in wire), wire
    assert direction["preselect"] is False and not direction.get("selected") and not checked, direction
    assert direction["min_selections"] == direction["max_selections"] == 1, direction
    assert [(opt["id"], opt["image_url"]) for opt in direction["options"]] == [
        (letter, boards[letter]["url"]) for letter in FROZEN["boards"]
    ], direction
    assert len(approved_quotes) == 1 and approved_quotes[0] and not final_shapes, (approved_quotes, final_shapes)


def assert_avatar(*, selected, boards, approved_quotes, generate_args, final, wire, uploads,
                  wire_after_recovery, shapes_after_recovery):
    """Check the approved avatar's actual MCP args, provider upload and restored shapes."""
    selected_board = boards[selected]
    assert len(approved_quotes) == 2 and all(approved_quotes), approved_quotes
    assert len(set(approved_quotes)) == len(approved_quotes), approved_quotes
    assert (generate_args["stage"], generate_args["count"], generate_args["ratio"]) == (2, 1, "1:1"), generate_args
    assert generate_args["refs"] == [selected_board["shape"]], generate_args
    assert generate_args["ref_modes"] == ["content"], generate_args
    assert tuple(final["pixels"]) == tuple(FIXTURE["synthetic_continuation"]["pixels"]), final
    assert final["shape"] not in {board["shape"] for board in boards.values()}, final

    submits = _submissions(wire)
    assert len(submits) == len(boards) + 1, submits
    avatar = submits[-1]
    assert avatar["aspect_ratio"] == "1:1", avatar
    [uploaded_url] = avatar["images"]
    assert uploads[uploaded_url] == {"sha256": selected_board["sha256"], "bytes": selected_board["bytes"]}, uploads
    assert _submissions(wire_after_recovery) == submits, wire_after_recovery
    expected_shapes = {board["shape"] for board in boards.values()} | {final["shape"]}
    assert len(shapes_after_recovery) == len(expected_shapes) and set(shapes_after_recovery) == expected_shapes
