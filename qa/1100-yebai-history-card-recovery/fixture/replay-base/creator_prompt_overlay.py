"""Read and verify the exact prompt-only YEBAI stage-one QA variant."""

from hashlib import sha256
import json
from pathlib import Path

CORRECTED_PLAN_SHA256 = "acfeebfc6c7e88aef6f9da3ab26c6a2c669c2611e22ecbcb879b1a792f077345"
CORRECTED_PROMPT_SHA256 = [
    "f93faec85fc463540aabf8ef4171e4fdb19289a4cefe87bec17bb05929f1b6ee",
    "7e77a307a890eef7c42cb7d02f144819aba5ee4dc8851432d63c73ed018452b4",
    "40a268417d13febdd99f164999e0514d8d4cc102a7a927202ad405eee51381fe",
]


def load_corrected_plan(path, *, model, tier, labels, original):
    payload = Path(path).read_bytes()
    digest = sha256(payload).hexdigest()
    assert digest == CORRECTED_PLAN_SHA256
    plan = json.loads(payload)
    assert plan["model"] == model and plan["tier"] == tier
    assert plan["sourceCount"] == 0 and plan["stop"] == "unselected_direction"
    arguments = []
    for row, direction, label, baseline, prompt_hash in zip(
        plan["rows"], "ABC", labels, original, CORRECTED_PROMPT_SHA256, strict=True
    ):
        assert row["direction"] == direction and row["role"] == label
        revised = row["arguments"]
        assert set(revised) == set(baseline) == {"skill", "stage", "ratio", "count", "prompt"}
        assert all(value == baseline[key] for key, value in revised.items() if key != "prompt")
        assert sha256(revised["prompt"].encode()).hexdigest() == row["prompt_sha256"] == prompt_hash
        # Use the shared tool's public selector for the dimension-controlled comparison.
        arguments.append({**revised, "model": model})
    return digest, arguments, CORRECTED_PROMPT_SHA256.copy()
