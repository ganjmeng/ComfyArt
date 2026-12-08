"""Check ordered browser receipts for one native video delivery."""


def verify_delivery_receipts(receipts, task):
    """Require one submit and one terminal placement, with any number of running slices."""
    if len(receipts) < 2:
        raise ValueError("Expected a submit receipt followed by terminal delivery")
    submit, *waits = receipts
    if not isinstance(submit, dict):
        raise ValueError("Invalid submit receipt")
    holders = submit.get("ids")
    if submit.get("task_id") != task or not isinstance(holders, list) or len(holders) != 1:
        raise ValueError("Submit receipt must identify this task and one holder")
    [holder] = holders
    if not isinstance(holder, str) or not holder:
        raise ValueError("Missing submit holder")

    states = []
    for index, wait in enumerate(waits):
        state = "done" if index == len(waits) - 1 else "running"
        if not isinstance(wait, dict):
            raise ValueError(f"Invalid wait slice {index}")
        rows = wait.get("results")
        if wait.get("task_id") or wait.get("status") != state or not isinstance(rows, list) or len(rows) != 1:
            raise ValueError(f"Wait slice {index} must report one {state} result")
        [row] = rows
        if not isinstance(row, dict) or row.get("id") != holder or row.get("status") != state:
            raise ValueError(f"Wait slice {index} did not preserve the submitted holder and state")
        states.append(state)
        if state == "running" and (row.get("placed") or row.get("generation_succeeded") or row.get("shapes") or row.get("urls")):
            raise ValueError("A running slice cannot report final placement")

    shapes = row.get("shapes")
    urls = row.get("urls")
    if (row.get("placed") is not True or row.get("generation_succeeded") is not True
            or not isinstance(shapes, list) or len(shapes) != 1 or not isinstance(shapes[0], str) or not shapes[0]
            or not isinstance(urls, list) or len(urls) != 1 or not isinstance(urls[0], str) or not urls[0]):
        raise ValueError("Final slice must report one successfully placed asset")
    return {"task": task, "holder": holder, "wait_states": states, "shape": shapes[0], "url": urls[0]}
