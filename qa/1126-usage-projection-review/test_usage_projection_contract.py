"""Read-only local regression for the public Usage projection contract."""
import copy
import json
from types import SimpleNamespace

import pytest

from ComfyArt.api import providers, wavespeed


def event(id, *, workspace="local", status="done", amount=0.09, provider=False, **extra):
    # Only the backend store can supply linked_admission_id.
    return {
        "id": id, "kind": "paid_call", "status": status, "amount_usd": amount,
        "run_id": f"ws:fixture-task-{id}" if provider else f"run:fixture-agent-{id}",
        "tool": "text_to_image" if provider else "generate_image",
        "reason": "fixture provider quote" if provider else "fixture agent reservation",
        "owner_id": "local", "workspace_id": workspace, "created_at": 1000.0, **extra,
    }


async def page(monkeypatch, events, **params):
    original = copy.deepcopy(events)

    def rows(*, owner_id):
        assert owner_id == "local"
        return events

    monkeypatch.setattr(providers, "ensure_run_store", lambda: SimpleNamespace(list_usage_events=rows))
    result = await wavespeed.usage_list(SimpleNamespace(query=params))
    assert result.status == 200 and events == original  # projection leaves the raw rows intact
    return json.loads(result.text)


async def test_explicit_same_scope_link_projects_one_debit_before_pagination(monkeypatch):
    rows = [event(1), event(2, provider=True, linked_admission_id=1)]
    data = await page(monkeypatch, rows, page="1", page_size="1")
    assert data["total"] == 1 and data["items"][0]["id"] == 2
    assert data["items"][0]["amount_usd"] == 0.09
    assert (await page(monkeypatch, rows, page="2", page_size="1"))["items"] == []


async def test_equally_priced_orphans_keep_distinct_source_rows(monkeypatch):
    rows = [event(1), event(2, provider=True)]
    data = await page(monkeypatch, rows)
    assert data["total"] == 2 and {item["id"] for item in data["items"]} == {1, 2}


async def test_workspace_mismatch_cannot_hide_disconnected_debits(monkeypatch):
    rows = [event(1, workspace="first"), event(2, provider=True, workspace="second", linked_admission_id=1)]
    data = await page(monkeypatch, rows)
    assert data["total"] == 2 and {item["id"] for item in data["items"]} == {1, 2}


async def test_lost_receipt_remains_unknown_under_an_exact_provider_quote(monkeypatch):
    rows = [event(1, status="unknown", amount=None), event(2, provider=True, linked_admission_id=1)]
    data = await page(monkeypatch, rows, include_unknown="1")
    [shown] = data["items"]
    assert data["total"] == 1 and shown["id"] == 1 and shown["amount_usd"] is None
    assert shown["status"] == "unknown"
    assert (await page(monkeypatch, rows))["total"] == 0


async def test_zero_provider_quote_supersedes_positive_linked_estimate(monkeypatch):
    rows = [event(1), event(2, provider=True, amount=0.0, linked_admission_id=1)]
    assert (await page(monkeypatch, rows))["total"] == 0


async def test_equal_distinct_provider_quotes_both_remain_visible(monkeypatch):
    rows = [event(1, provider=True), event(2, provider=True)]
    data = await page(monkeypatch, rows)
    assert data["total"] == 2 and {item["id"] for item in data["items"]} == {1, 2}
