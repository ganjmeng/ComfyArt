"""Small no-upload adaptation of #42 cover.py's proven one-submit audit."""
import asyncio
from copy import deepcopy
import json
from urllib.parse import urlsplit

import aiohttp

from ComfyArt.bot.plan_quote import price_source
import replay as shared


def capture_quotes(monkeypatch):
    provider = shared.LocalLlmProvider
    original_quote, original_price = provider._quote_steps, provider._price_one
    audit = shared.LiveAudit(monkeypatch)
    prices = []

    async def record_price(instance, model, inputs):
        answer = await original_price(instance, model, inputs)
        amount, source, reason = price_source(answer)
        prices.append({"model": model, "inputs": dict(inputs), "usd": amount, "source": source, "reason": reason})
        return answer

    async def record_quote(instance, steps, lang, **kwargs):
        start = len(prices)
        result = await original_quote(instance, steps, lang, **kwargs)
        if result is not None:
            authority = prices[start:]
            model = authority[0]["model"] if len(authority) == 1 else None
            receipt = {
                "steps": deepcopy(steps), "authority": authority, "total_usd": result.total,
                "state": result.price_state, "currency": result.currency,
                "rows": [{"role": shared.TOOL_ROLES.get(line.key[0], line.key[0]), "text": line.text,
                          "model": model, "usd": line.amount, "price_source": line.source, "units": line.units,
                          "unpriced": line.unpriced} for line in result.lines],
            }
            audit.quotes.append(receipt)
            shared.journal("prepared_quote", receipt)
        return result

    monkeypatch.setattr(provider, "_price_one", record_price)
    monkeypatch.setattr(provider, "_quote_steps", record_quote)
    return audit


RAW_REQUEST = aiohttp.ClientSession._request


def install_write_guard(monkeypatch, audit, *, head, attempt_path, validate):
    observed = aiohttp.ClientSession._request
    approved = None
    submissions = []

    def authorize(value):
        nonlocal approved
        assert approved is None
        approved = dict(value)

    async def guard(session, method, url, *args, **kwargs):
        parsed = urlsplit(str(url))
        if parsed.hostname != "api.wavespeed.ai" or method.upper() != "POST" or parsed.path == "/api/v3/model/price":
            return await observed(session, method, url, *args, **kwargs)
        assert parsed.scheme == "https" and parsed.port in (None, 443)
        assert approved and audit.approved and "still" in audit.approved
        assert not submissions and not attempt_path.exists(), "A previous attempt must be reconciled before any new submission."
        model = parsed.path.removeprefix("/api/v3/")
        body = shared.wire_body(kwargs)
        validate(model, body, approved)
        row = audit.approved["still"]
        assert row["model"] == approved["model"] == model
        assert row["units"] == approved["units"] == 1 and row["usd"] == approved["usd"] > 0
        assert row["usd"] + audit.llm_cost_usd + audit.unresolved_llm_usd <= shared.AUTH_MAX
        item = {"head": head, "approval": approved, "model": model, "usd": row["usd"], "payload": body}
        with attempt_path.open("x") as latch:
            json.dump(shared.portable(item), latch, ensure_ascii=False, indent=2)
        submissions.append(item)
        kwargs["allow_redirects"] = False
        response = await RAW_REQUEST(session, method, url, *args, **kwargs)
        event = {"role": "still", "http": response.status, "model": model}
        if response.ok:
            task, status = shared.wave_task(await response.json(content_type=None))
            if task:
                audit.tasks["still"] = task
            event.update(task_id=task, status=status)
        else:
            event["status"] = "unknown_or_rejected"
        shared.journal("provider_submit", event)
        return response

    monkeypatch.setattr(aiohttp.ClientSession, "_request", guard)
    return authorize, submissions


async def await_approval(path, challenge):
    for _ in range(500):
        if path.is_file():
            assert json.loads(path.read_text()) == challenge, "The approval does not match the pending native quote."
            return
        await asyncio.sleep(0.5)
    raise AssertionError("The exact quote was left unapproved; no media submitted.")
