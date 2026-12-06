"""Read-only provider observation and a one-shot media admission fence for browser QA."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit


LOCAL = {"127.0.0.1", "localhost", "::1"}
SECRET_NAMES = ("WAVESPEED_API_KEY", "DEEPSEEK_API_KEY", "REPLICATE_API_TOKEN", "KIE_API_KEY")
HIDDEN = {"authorization", "proxy_authorization", "api_key", "x_api_key", "token",
          "mcp_token", "resume_token_after", "cookie", "set_cookie"}
SIGNED_URL = re.compile(r"(https?://[^\s\x27\x22?]+)\?[^\s\x27\x22]+")
TASK_ID = re.compile(r"[a-zA-Z0-9_-]+")


def digest(data):
    return sha256(data).hexdigest()


def redact_text(text):
    for name in SECRET_NAMES:
        secret = os.environ.get(name)
        if secret:
            text = text.replace(secret, "[redacted]")
    return SIGNED_URL.sub(r"\1?[redacted]", text)


def portable(value):
    if isinstance(value, dict):
        return {str(k): portable(v) for k, v in value.items()
                if str(k).lower().replace("-", "_") not in HIDDEN}
    if isinstance(value, (tuple, list)):
        return [portable(v) for v in value]
    if isinstance(value, str):
        if len(value) > 20000:
            raw = value.encode()
            return {"bytes": len(raw), "sha256": digest(raw)}
        return redact_text(value)
    return value


def save(path, value, *, create=False):
    with path.open("x" if create else "w", encoding="utf-8") as f:
        json.dump(portable(value), f, ensure_ascii=False, indent=2, default=str)
        f.write("\n")
        if create:
            f.flush()
            os.fsync(f.fileno())


class Rejected(RuntimeError):
    """A request was refused before any outbound network call."""


def require(condition, message):
    if not condition:
        raise Rejected(message)


def reviewed_anchor(decision, sha256):
    require(isinstance(decision, dict) and decision.get("sha256") == sha256,
            "The visual review must refer to the exact placed anchor")
    reason = decision.get("reason")
    require(isinstance(reason, str) and bool(reason.strip()), "Visual review needs a concrete finding")
    require(decision.get("accepted") is True, f"Anchor QA declined the continuation: {reason}")
    return decision


@dataclass(frozen=True)
class QuoteRow:
    role: str
    ratio: str
    prompt: str
    refs: tuple
    usd: float


class Authority:
    """Bind each paid role to a confirmed quote and to known source bytes."""

    def __init__(self, model, roles, original_hash, ledger, receipt, *, usd_limit=None):
        self.model, self.roles, self.original_hash = model, tuple(roles), original_hash
        self.ledger, self.receipt, self.usd_limit = ledger, receipt, usd_limit
        self.product = self.anchor = None
        self.approvals = {}
        self.uploads, self.tasks, self.originals, self.placements = {}, {}, {}, {}
        self.outputs = {}

    def set_product(self, shape, file_hash):
        require(self.product is None and shape.startswith("shape:") and file_hash == self.original_hash,
                "The confirmed product must be the original uploaded canvas image")
        self.product = shape

    def prepare(self, ask_id, rows):
        stage = len(self.approvals)
        require(bool(ask_id) and ask_id not in self.approvals and stage < 2, "Unexpected quote")
        wanted = self.roles[:1] if stage == 0 else self.roles[1:]
        require(tuple(row.role for row in rows) == wanted, "Quote roles do not match the frozen stage")
        require(self.product and (stage == 0 or self.anchor), "Second quote requires the placed anchor")
        refs = (self.product,) if stage == 0 else (self.product, self.anchor)
        ratio = "3:4" if stage == 0 else "4:3"
        require(all(row.refs == refs and row.ratio == ratio and row.prompt and math.isfinite(row.usd)
                    and row.usd >= 0 for row in rows), "Quote reference, ratio, prompt or price is invalid")
        all_rows = [row for group in self.approvals.values() for row in group] + list(rows)
        require(len({row.prompt for row in all_rows}) == len(all_rows), "Approved roles must have distinct prompts")
        require(self.usd_limit is None or sum(row.usd for row in all_rows) <= self.usd_limit,
                "Official media quote exceeds the operator's authorized amount")
        save(self.ledger / f"quote-{stage + 1}.json", {"ask_id": ask_id, "rows": [asdict(r) for r in rows]}, create=True)
        self.approvals[ask_id] = tuple(rows)

    def confirmed(self):
        return [row for ask_id, rows in self.approvals.items() if self.receipt(ask_id) for row in rows]

    def check_upload(self, file_hash):
        roles = {row.role for row in self.confirmed()}
        anchor = self.placements.get(self.roles[0], {}).get("sha256")
        is_original = file_hash == self.original_hash and self.roles[0] in roles
        is_anchor = file_hash == anchor and any(role in roles for role in self.roles[1:])
        require(is_original or is_anchor, "Upload bytes are outside the confirmed original/current anchor")

    def record_upload(self, url, file_hash):
        require(bool(url) and self.uploads.get(url, file_hash) == file_hash, "Provider upload URL changed source bytes")
        self.uploads[url] = file_hash

    def authorize_submit(self, model, body):
        require(model == self.model, "Provider submit model differs from the pinned Sunburst edit")
        rows = [row for row in self.confirmed() if row.prompt == body.get("prompt")]
        require(len(rows) == 1, "Provider prompt has no unique confirmed quote role")
        row, = rows
        require(body.get("aspect_ratio") == row.ratio and body.get("resolution") == "2k"
                and all(body.get(k, 1) == 1 for k in ("count", "n", "num_images")),
                "Provider geometry or count differs from the confirmed single-image row")
        require(not any(body.get(k) for k in ("base", "image", "last_image", "video", "reference_videos")),
                "Unexpected source fields in Sunburst edit submission")
        images = body.get("images")
        require(isinstance(images, list), "Sunburst edit requires ordered images")
        try:
            hashes = [self.uploads.get(url) for url in images]
        except TypeError as exc:
            raise Rejected("Sunburst images must contain upload URLs") from exc
        expected = [self.original_hash]
        if row.role != self.roles[0]:
            expected.append(self.placements[self.roles[0]]["sha256"])
        require(hashes == expected, "Provider images differ from the confirmed ordered reference bytes")
        try:
            save(self.ledger / f"{row.role}-attempt.json", {
                "role": row.role, "model": model, "usd": row.usd, "ratio": row.ratio,
                "refs": row.refs, "reference_sha256": hashes, "prompt_sha256": digest(row.prompt.encode()),
            }, create=True)
        except FileExistsError as exc:
            raise Rejected("This role was already attempted. Preserve the first receipt instead of resubmitting") from exc
        return row.role

    def accepted(self, role, task):
        require(isinstance(task, str) and TASK_ID.fullmatch(task) and task not in self.tasks.values()
                and role not in self.tasks, "Provider response did not identify a unique accepted task")
        self.tasks[role] = task
        save(self.ledger / f"{role}-task.json", {"role": role, "task": task}, create=True)

    def allow_output(self, task, index, url, *, dry=False):
        role = next((role for role, accepted in self.tasks.items() if accepted == task), None)
        u = urlsplit(url)
        require(role is not None and index == 0 and not u.username and not u.password
                and (u.scheme == "https" if not dry else u.hostname in LOCAL),
                "Output URL is not tied to the first file of an accepted task")
        require(self.outputs.get(url, role) == role and role not in self.originals,
                "Provider output was already attributed")
        self.outputs[url] = role
        return role

    def placed(self, role, shape, retrieved_sha):
        require(role in self.originals and role not in self.placements and shape.startswith("shape:")
                and self.originals[role]["sha256"] == retrieved_sha
                and all(row["shape"] != shape for row in self.placements.values()),
                "Placed image must match the original bytes and have its own shape")
        self.placements[role] = {"shape": shape, "sha256": retrieved_sha}
        if role == self.roles[0]:
            self.anchor = shape


if __name__ == "__main__":
    for line in sys.stdin:
        print(redact_text(line), end="", flush=True)
