import asyncio
import json
import sys
from pathlib import Path

# Run with PYTHONPATH=tests in the pinned ComfyArt checkout.
import conftest
from ComfyArt.bot import plan_quote, self_check


def event(name, identity, payload, *, result=False):
    if result:
        return {
            "type": "tool_result", "name": name, "id": identity,
            "status": "success", "text": json.dumps(payload),
        }
    return {"type": "tool_use", "name": name, "id": identity, "input": payload}


def start(identity, steps, reply=None):
    return [
        event("quote_plan", identity, {"steps": steps}),
        event("quote_plan", identity, reply or {"ok": True, "start": True}, result=True),
    ]


def attempt(job, args, *, canvas=None, refund=False):
    wait = {"id": job, "status": "done", "shapes": [canvas], "placed": True}
    if refund:
        wait = {"id": job, "status": "failed", "charged": False, "refunded": True,
                "generation_succeeded": False, "error": "provider refunded the failed image"}
    return [
        event("generate_image", job, args),
        event("generate_image", job, {"ids": [job]}, result=True),
        event("wait_generation", "wait-" + job, {"ids": [job]}),
        event("wait_generation", "wait-" + job, {"results": [wait]}, result=True),
    ]


def step(args):
    return {"tool": "generate_image", "arguments": args, "model": "test/model"}


async def main(evidence: Path):
    original = json.loads(evidence.read_text())
    blocks = original["transcript"]
    direct_count = self_check.confirmed_plan_count(blocks, "image")
    browser = self_check.check(original["brief"], blocks).to_dict()
    assert direct_count == browser["expected"] == browser["placed"] == 3
    assert browser["self_check"] == original["terminal"][0]["self_check"]["self_check"] == "pass"
    quoted_rows = [len(item["lines"]) for item in original["quotes"]]
    assert quoted_rows == [1, 3] and len(original["starts"]) == 2
    assert [item["role"] for item in original["paid_failures"]] == ["outer-box"]

    same_args = {"prompt": "same artwork", "count": 1}
    retry = (
        start("first", [step(same_args)]) + attempt("shape:failed", same_args, refund=True)
        + start("retry", [step(same_args)]) + attempt("shape:accepted", same_args, canvas="shape:final")
    )
    retry_check = self_check.check("Make one image", retry).to_dict()
    assert retry_check["self_check"] == "pass" and retry_check["placed"] == 1

    board = {"prompt": "direction board", "skill": "youtube-channel-banner", "banner_stage": "board"}
    base = {"prompt": "text-free base", "skill": "youtube-channel-banner", "banner_stage": "base"}
    intermediates = (
        start("board", [step(board)]) + attempt("shape:board-holder", board, canvas="shape:board")
        + start("base", [step(base)]) + attempt("shape:base-holder", base, canvas="shape:base")
    )
    banner_without_compose = self_check.check("Design one image for a YouTube channel", intermediates).to_dict()
    assert banner_without_compose["self_check"] == "pass" and banner_without_compose["placed"] == 2

    raw = [step({"prompt": "valid image"}), step({"prompt": "refused image"})]

    async def price(*_args):
        return 0.10

    def model_for(*_args):
        return ["test/model"]

    def route(_tool, args, **_kwargs):
        if args["prompt"] == "refused image":
            return "", {"param_blocked": {"error": "missing required source"}}
        return "test/model", args

    quote = await plan_quote.build_quote(raw, "en", threshold=0.0, pricer=price, models_for=model_for, router=route)
    assert quote.ask and quote.image_units == 1 and [entry.units for entry in quote.lines] == [1, 0]
    normalized = start("normalized", raw, json.loads(quote.started_result()))
    raw_units = self_check.confirmed_plan_count(normalized, "image")
    assert raw_units == 2
    print(json.dumps({
        "recorded_browser": {
            "source": original["candidate"]["head"], "brief": original["brief"],
            "approved_rows": quoted_rows, "placement_roles": [a["role"] for a in original["generated_canvas_assets"]],
            "refused": original["paid_failures"][0]["role"], "reported": browser,
            "correct_expected_under_packaging_contract": 4,
        },
        "ordinary_refunded_retry": {"approved_counts": [1, 1], "blind_sum": 2, "reported": retry_check},
        "board_and_base_without_assembly": {
            "approved_stage_counts": [1, 1], "terminal_artifact_present": False,
            "reported": banner_without_compose,
        },
        "validated_quote_vs_raw_declared": {
            "valid_row_units": [row.units for row in quote.lines],
            "real_image_units": quote.image_units, "raw_declared_count": raw_units,
        },
        "relative_user_intent": {"text": "帮我做一套包装", "parsed_goal": self_check.parse_goal("帮我做一套包装")},
    }, indent=2, ensure_ascii=False, default=str))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python probe.py <archived packaging evidence.json>")
    asyncio.run(main(Path(sys.argv[1])))
