"""#1182 confirmed roles, resume and exact canvas settlement."""
import json

from ComfyArt.bot import delivery_plan, self_check
from ComfyArt.bot.plan_quote import canon_key, Line
from ComfyArt.bot.agent_loop import RunContext


def line(label, prompt, **args):
    key = canon_key("generate_image", {"prompt": prompt, **args})
    return Line(label + " · Sunburst", "5", .05, False, False, key,
                units=args.get("count", 1))


def submit(plan, quoted_line, holder):
    row = delivery_plan.matching_row(plan, {quoted_line.key})
    assert row is not None
    delivery_plan.record_submission(row, {"ids": [holder]})


def receipt(holder, shape):
    return {"id": holder, "status": "done", "generation_succeeded": True, "placed": True,
            "shapes": [shape]}


def settle(plan, *receipts):
    delivery_plan.record_wait(plan, {"results": list(receipts)})


def packaging():
    plan = {}
    anchor = line("主视觉", "anchor")
    outer = line("外盒", "outer box", refs=["shape:product", "shape:anchor"])
    label = line("瓶标", "bottle label", refs=["shape:product", "shape:anchor"])
    tray = line("内托", "inner tray", refs=["shape:product", "shape:anchor"])

    delivery_plan.confirm(plan, "approval-1", [anchor])
    submit(plan, anchor, "job-anchor")
    settle(plan, receipt("job-anchor", "shape:anchor"))
    delivery_plan.confirm(plan, "approval-2", [outer, label, tray])
    submit(plan, label, "job-label")
    submit(plan, tray, "job-tray")
    settle(plan, receipt("job-label", "shape:label"), receipt("job-tray", "shape:tray"))
    return plan, outer


def check(plan, canvas=None):
    return self_check.check("用这张产品图做一套包装。", [], canvas, confirmed=plan)


def test_missing_approved_outer_box_is_named():
    plan, _ = packaging()
    # A direction board or repeated wait must not cover an unsubmitted role.
    settle(plan, receipt("job-direction", "shape:direction"), receipt("job-label", "shape:label"))
    actual = check(plan)
    assert actual.to_dict() == {
        "self_check": "fail", "kind": "image", "expected": 4, "generated": 3, "placed": 3, "missing": 1,
        "placed_ids": ["shape:anchor", "shape:label", "shape:tray"], "missing_labels": ["外盒"],
    }
    assert "缺少外盒" in self_check.missing_note(actual, "zh")


def test_retry_after_failed_approved_box_keeps_original_goal_and_checkpoints():
    plan, outer = packaging()
    submit(plan, outer, "job-box-old")
    settle(plan, {"id": "job-box-old", "status": "error", "error": "refunded", "refunded": True})

    # Restore just the approval state; bounded conversation blocks may be gone.
    ctx = RunContext.__new__(RunContext)
    ctx.load_persisted_counters({"delivery_plan": json.loads(json.dumps(plan))})
    plan = ctx.delivery_plan
    retry = line("外盒", "revised outer box prompt", refs=["shape:product", "shape:anchor"])
    # A provider can accept the submit and then fail generation. There is no
    # submit failure flag on the newly approved card in this case.
    delivery_plan.confirm(plan, "retry-approval", [retry])
    delivery_plan.confirm(plan, "retry-approval", [retry])
    submit(plan, retry, "job-box-new")
    pending = check(plan).to_dict()
    assert (pending["expected"], pending["placed"], pending["pending"], pending["self_check"]) == (4, 3, 1, "pending")
    settle(plan, receipt("job-box-new", "shape:box"), receipt("job-box-new", "shape:box"))
    completed = check(plan)
    assert (completed.goal.count, completed.generated, completed.placed, completed.passed) == (4, 4, 4, True)
    actual = check(plan, {"shape:anchor", "shape:label", "shape:tray"})
    assert (actual.generated, actual.placed, actual.missing_labels) == (4, 3, ["外盒"])


def test_new_quote_for_unplaced_counted_batch_keeps_its_remaining_roles():
    plan = {}
    quote = line("三张照片", "one composition", count=3)
    delivery_plan.confirm(plan, "first", [quote])
    submit(plan, quote, "job")
    settle(plan, {**receipt("job", "shape:first"), "delivered": 1})
    retry = line("三张照片", "one composition", count=2, edit_model="backup")
    delivery_plan.confirm(plan, "retry", [retry], retry=True)
    assert check(plan).to_dict()["expected"] == 3
    submit(plan, retry, "job-new")
    settle(plan, {**receipt("job-new", "shape:second"), "shapes": ["shape:second", "shape:third"]})
    assert check(plan).passed


def test_final_banner_composition_is_bound_to_the_confirmed_base():
    plan = {}
    board = line("方向板", "three design directions", skill="youtube-channel-banner", banner_stage="board")
    base = line("横幅精确排版", "text-free base", skill="youtube-channel-banner", banner_stage="base")
    delivery_plan.confirm(plan, "board", [board])
    submit(plan, board, "job-board")
    settle(plan, receipt("job-board", "shape:board"))
    delivery_plan.confirm(plan, "base", [base])
    submit(plan, base, "job-base")
    settle(plan, {**receipt("job-base", "shape:base"), "urls": ["/api/view?filename=base.png"]})
    delivery_plan.record_composition(plan, {"status": "done", "source_id": "shape:board", "id": "shape:wrong"})
    assert check(plan).to_dict()["placed_ids"] == []
    delivery_plan.record_composition(plan, {"status": "done", "source_id": "shape:base", "id": "shape:final"})
    actual = check(plan, {"shape:board", "shape:base", "shape:final"})
    assert actual.passed and actual.placed_ids == ["shape:final"]


def test_preview_does_not_substitute_for_confirmed_final():
    plan = {}
    preview = line("分镜预览", "preview", skill="universal-multi-angle-grid", multi_angle_stage="preview")
    final = line("定稿", "finish", skill="universal-multi-angle-grid", multi_angle_stage="final", composition_id="1")
    delivery_plan.confirm(plan, "preview", [preview])
    submit(plan, preview, "job-preview")
    settle(plan, receipt("job-preview", "shape:preview"))
    assert check(plan).passed
    delivery_plan.confirm(plan, "final", [final])
    assert check(plan).to_dict()["missing_labels"] == ["定稿"]
    assert not check(plan).passed


def test_unquoted_work_counts_only_for_the_explicit_remainder():
    plan = {}
    normal = line("普通图片", "ordinary")
    unquoted = delivery_plan.unquoted_row(plan, normal.key)
    delivery_plan.record_submission(unquoted, {"ids": ["job-ordinary"]}, unquoted=plan)
    settle(plan, receipt("job-ordinary", "shape:ordinary"))
    paid = line("确认的图", "approved")
    delivery_plan.confirm(plan, "approval", [paid])
    missing = self_check.check("生成两张图", [], confirmed=plan)
    assert (missing.placed, missing.missing_labels) == (1, ["确认的图"])
    submit(plan, paid, "job-approved")
    settle(plan, receipt("job-approved", "shape:approved"))
    done = self_check.check("生成两张图", [], confirmed=plan)
    assert done.passed and set(done.placed_ids) == {"shape:ordinary", "shape:approved"}


def test_unknown_holder_does_not_make_a_revised_role_a_known_retry():
    plan = {}
    old = line("外盒", "original box")
    delivery_plan.confirm(plan, "first", [old])
    submit(plan, old, "unresolved-job")
    settle(plan, {"id": "unresolved-job", "status": "unknown id"})
    revised = line("外盒", "different box")
    delivery_plan.confirm(plan, "different-approval", [revised])
    assert check(plan).goal.count == 2
