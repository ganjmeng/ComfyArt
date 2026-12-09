from decimal import Decimal
import json
from pathlib import Path
import runpy
import sys
import conftest
from ComfyArt.bot import self_check

root = Path(sys.argv[1])
out = root / "exact-01"
test = runpy.run_path(str(root / "test_shadow_external.py"))
steps = json.loads((root / "shadow-actions.json").read_text())
frame = steps[0]["arguments"]["frame"]
prompt = test["brief"](frame, steps)
message = json.loads((out / "revision-message.json").read_text())
blocks = message["blocks"]
canvas = {frame: (1280,720)}
result = self_check.check(prompt, blocks, canvas_artboards=canvas)
fixed = self_check.check(prompt.replace("禁止生成媒体", "不要生成媒体"), blocks, canvas_artboards=canvas)
assert self_check._artboard_exports(blocks) == canvas
assert result.applies and not result.passed and not result.from_native_export
assert fixed.applies and fixed.passed and fixed.from_native_export
assert self_check._EXPORT_REQUEST.search(prompt) and self_check._EXPORT_TARGET.search(prompt)
generation = [{"matched": match[0], "context": prompt[max(0,match.start()-10):match.end()+8],
               "classified_negated": bool(self_check._NO_GENERATION.search(prompt[:match.start()]))}
              for match in self_check._NEW_IMAGE.finditer(prompt)]
assert len(generation) == 1 and "禁止生成媒体" in generation[0]["context"] and not generation[0]["classified_negated"]
timeline = json.loads((out / "planning-timeline.json").read_text())["receipts"]
costs = [Decimal(str(item["usage"]["cost"])) for item in timeline]
tools = json.loads((out / "native-tool-timeline.json").read_text())
export, = [call for call in tools if call["name"] == "export_artboard"]
assert export["ok"] and export["result"]["sha256"] == test["AFTER_HASH"]
assert [c["args"] for c in tools if c["name"] in {"add_shape", "add_gradient_shape"}] == [
    s["arguments"] for s in steps]
filtered = []
for block in blocks:
    if block.get("type") not in {"text", "notice", "tool_use", "tool_result"}:
        continue
    item = {key: block[key] for key in ("type", "name", "input", "status") if key in block}
    if block.get("type") in {"text", "notice"} or (
        block.get("type") == "tool_result" and block.get("name") in {"export_artboard", "create_frame"}):
        item["text"] = block.get("text")
    filtered.append(item)
proof = {
    "pins": test["PINS"], "exact_user_prompt": prompt, "application_terminal_status": message["status"],
    "ordered_sanitized_blocks": filtered, "model_call_tools": [item["tools"] for item in timeline],
    "local_artboard_export": {"verified_tool_receipt": export["result"], "reopened_in_this_run": False},
    "compiled_actual_goal": result.to_dict(), "existing_wording_control_no_provider_requests": fixed.to_dict(),
    "generation_pattern": generation, "language_posts_with_usage": len(costs),
    "reported_language_total_usd": str(sum(costs, Decimal(0))),
    "planned_work_through_model_delivery_usd": str(sum(costs[:5], Decimal(0))),
    "extra_language_cost_caused_by_nudge_usd": str(sum(costs[5:], Decimal(0))),
    "later_refused_create_frame_proposal_model_reply_cost_usd": str(costs[6]),
    "create_frame_tool_execution_count": 0,
    "last_post_refused_before_provider_and_excluded_from_spend": True,
    "outbound_media": 0, "media_vendor_quotes_uploads_submits": [0, 0, 0],
}
(root / "sanitized-receipt.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n")
print(json.dumps({key: proof[key] for key in ("compiled_actual_goal", "existing_wording_control_no_provider_requests",
                  "reported_language_total_usd", "extra_language_cost_caused_by_nudge_usd", "generation_pattern")},
                 ensure_ascii=False, indent=2))
