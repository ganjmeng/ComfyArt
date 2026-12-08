import pytest

from delivery_receipts import verify_delivery_receipts


TASK = "fixture-task"
HOLDER = "shape:holder"
SUBMIT = {"task_id": TASK, "ids": [HOLDER]}
RUNNING = {"status": "running", "results": [{"id": HOLDER, "status": "running"}]}
DONE = {"status": "done", "results": [{"id": HOLDER, "status": "done", "placed": True, "generation_succeeded": True,
                                        "shapes": ["shape:result"], "urls": ["/api/view?filename=recorded.mp4"]}]}


@pytest.mark.parametrize("running_count", [0, 1, 2, 8])
def test_accepts_any_number_of_running_slices(running_count):
    result = verify_delivery_receipts([SUBMIT, *([RUNNING] * running_count), DONE], TASK)
    assert result["wait_states"] == ["running"] * running_count + ["done"]
    assert result["shape"] == "shape:result"


@pytest.mark.parametrize("receipts", [
    [SUBMIT, RUNNING],
    [SUBMIT, DONE, DONE],
    [SUBMIT, DONE, RUNNING],
    [SUBMIT, SUBMIT, DONE],
    [None, DONE],
    [SUBMIT, None, DONE],
    [SUBMIT, {"status": "running", "results": [None]}, DONE],
    [SUBMIT, {"status": "running", "results": [{"id": "shape:other", "status": "running"}]}, DONE],
    [SUBMIT, {"status": "running", "results": [{**RUNNING["results"][0], "placed": True}]}, DONE],
    [SUBMIT, {"status": "done", "results": [{**DONE["results"][0], "shapes": []}]}],
])
def test_rejects_incomplete_duplicate_and_wrong_holder_evidence(receipts):
    with pytest.raises(ValueError):
        verify_delivery_receipts(receipts, TASK)
