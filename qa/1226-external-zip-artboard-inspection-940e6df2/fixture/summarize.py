"""Produce a credential-free compact QA report, preserving missing usage as unknown."""
from decimal import Decimal
from pathlib import Path
import json
import sys


root = Path(sys.argv[1])
events = json.loads((root / "provider-http.json").read_text())
posts = [entry for entry in events if entry["method"] == "POST"]
answer = root / "agent-answer.json"
proof = root / "proof.json"
timeline = root / "native-tool-timeline.json"
usage = [entry.get("usage") for entry in posts if entry.get("http") == 200]
reported = [Decimal(str(item["cost"])) for item in usage
            if isinstance(item, dict) and item.get("cost") is not None]


def tokens(field):
    counts = [int(item[field]) for item in usage if isinstance(item, dict) and item.get(field) is not None]
    return sum(counts) if counts else None


summary = {
    "transport": events[0]["transport"],
    "language_posts_started": len(posts),
    "language_http_statuses": [entry.get("http") for entry in posts],
    "language_cost_usd_from_supplier_usage": str(sum(reported, Decimal(0))) if reported else None,
    "reported_usage_count": len(reported),
    "prompt_tokens_from_supplier_usage": tokens("prompt_tokens"),
    "completion_tokens_from_supplier_usage": tokens("completion_tokens"),
    "final_model_request_images": posts[-1].get("images") if posts else [],
    "read_only_tool_path": [entry["name"] for entry in json.loads(timeline.read_text())] if timeline.exists() else [],
    "answer": json.loads(answer.read_text()) if answer.exists() else None,
    "assertions": json.loads(proof.read_text()) if proof.exists() else None,
}
(root / "review-receipt.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
print(json.dumps(summary, ensure_ascii=False, indent=2))
