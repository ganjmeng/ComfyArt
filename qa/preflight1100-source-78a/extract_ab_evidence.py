"""Cross-check archived Chromium quotes and provider bytes for selected B."""

import json
import sys
from hashlib import sha256
from pathlib import Path


def read_route(path, expected_source, expected_source_board):
    archive = json.loads(path.read_text())
    assert archive["pins"][0] == expected_source and archive["external_cost_usd"] == 0
    answer = archive["direction_answer"]
    assert answer["status"] == 202 and answer["body"]["selected"] == ["B"]
    boards = dict(zip("ABC", archive["boards"], strict=True))
    quote_args = archive["quote_routes"][-1]["args"]
    [final] = [call["args"] for call in archive["mcp"]
               if call["name"] == "generate_image" and call["args"].get("stage") == 2]
    [quoted_shape] = quote_args["refs"]
    assert final["refs"] == [quoted_shape] and quote_args["ref_modes"] == final["ref_modes"] == ["content"]
    assert boards[expected_source_board]["shape"] == quoted_shape
    provider = archive["provider"]
    assert len(provider["submits"]) == 4
    [upload_url] = provider["submits"][-1][1]["images"]
    upload = provider["uploads"][upload_url]
    producer_board = boards[expected_source_board]
    original_bytes = path.with_name(producer_board["file"]).read_bytes()
    assert sha256(original_bytes).hexdigest() == producer_board["sha256"] == upload["sha256"]
    assert len(original_bytes) == upload["bytes"]
    return {"source": expected_source, "answer_http": answer["status"], "selected_board": "B",
            "quoted_board": expected_source_board, "quoted_shape": quoted_shape, "upload": upload,
            "selected_original_sha256": boards["B"]["sha256"], "provider_posts": len(provider["submits"]),
            "external_cost_usd": archive["external_cost_usd"]}


if __name__ == "__main__":
    changed, nominal, exact = map(Path, sys.argv[1:])
    print(json.dumps({
        "changed_before_quote": read_route(changed, "93f1752eba0ffb91e49ab22fdbc535d03add2746", "A"),
        "nominal_control": read_route(nominal, "78aaa65fe58c47f4094409b9fd74682a6b6d1274", "B"),
        "exact_78a_changed_before_quote": read_route(exact, "78aaa65fe58c47f4094409b9fd74682a6b6d1274", "A"),
    }, indent=2))
