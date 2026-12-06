import json

import pytest

from authority import Authority, QuoteRow, Rejected, portable, reviewed_anchor, save


def test_followup_requires_positive_visual_review_of_the_placed_file():
    review = {"sha256": "actual-placed-anchor", "accepted": True, "reason": "Label and reference match"}
    assert reviewed_anchor(review, "actual-placed-anchor") == review
    with pytest.raises(Rejected, match="exact placed anchor"):
        reviewed_anchor(review, "another-anchor")
    with pytest.raises(Rejected, match="declined"):
        reviewed_anchor({**review, "accepted": False, "reason": "Facial Oil copy"}, "actual-placed-anchor")
    with pytest.raises(Rejected, match="concrete finding"):
        reviewed_anchor({**review, "reason": ""}, "actual-placed-anchor")


MODEL = "openai/gpt-image-2.6-sunburst/edit"
ROLES = ("anchor", "outer-box", "label", "inner-tray")
PRODUCT, ANCHOR = "shape:product", "shape:current-anchor"


@pytest.fixture
def case(tmp_path):
    starts = set()
    authority = Authority(MODEL, ROLES, "original-sha", tmp_path, starts.__contains__, usd_limit=1.0)
    authority.set_product(PRODUCT, "original-sha")
    return authority, starts


def row(role, refs, ratio, usd=.12):
    return QuoteRow(role, ratio, role + " exact prompt", refs, usd)


def body(role, ratio, refs, **extras):
    return {"prompt": role + " exact prompt", "aspect_ratio": ratio, "resolution": "2k", "images": refs, **extras}


def place_anchor(authority, starts):
    authority.prepare("ask-one", [row("anchor", (PRODUCT,), "3:4")])
    starts.add("ask-one")
    authority.check_upload("original-sha")
    authority.record_upload("product-upload", "original-sha")
    assert authority.authorize_submit(MODEL, body("anchor", "3:4", ["product-upload"])) == "anchor"
    authority.accepted("anchor", "task-anchor")
    authority.originals["anchor"] = {"sha256": "current-anchor-sha"}
    authority.placed("anchor", ANCHOR, "current-anchor-sha")


def prepare_extensions(authority):
    authority.prepare("ask-two", [row(role, (PRODUCT, ANCHOR), "4:3") for role in ROLES[1:]])


def test_two_approved_stages_feed_distinct_durable_rows(case):
    authority, starts = case
    place_anchor(authority, starts)
    prepare_extensions(authority)
    starts.add("ask-two")
    for image in ("original-sha", "current-anchor-sha"):
        authority.check_upload(image)
    authority.record_upload("anchor-upload", "current-anchor-sha")
    # Parallel model calls may arrive in another order. The confirmed prompt identifies the role.
    for role in ("inner-tray", "outer-box", "label"):
        assert authority.authorize_submit(MODEL, body(role, "4:3", ["product-upload", "anchor-upload"])) == role
        authority.accepted(role, f"task-{role}")
    assert {p.name for p in authority.ledger.glob("*-attempt.json")} == {f"{r}-attempt.json" for r in ROLES}
    packet = json.loads((authority.ledger / "outer-box-attempt.json").read_text())
    assert packet["reference_sha256"] == ["original-sha", "current-anchor-sha"]


def test_start_and_placement_cannot_be_guessed(case):
    authority, starts = case
    authority.prepare("ask-one", [row("anchor", (PRODUCT,), "3:4")])
    with pytest.raises(Rejected, match="confirmed"):
        authority.check_upload("original-sha")
    with pytest.raises(Rejected, match="confirmed"):
        authority.authorize_submit(MODEL, body("anchor", "3:4", ["product-upload"]))
    starts.add("ask-one")
    with pytest.raises(Rejected, match="placed"):
        prepare_extensions(authority)
    with pytest.raises(Rejected, match="confirmed"):
        authority.check_upload("current-anchor-sha")
    assert list(authority.ledger.glob("*-attempt.json")) == []


@pytest.mark.parametrize("defect", [
    "prior-anchor", "reverse-order", "sibling-extra", "other-model",
    "other-ratio", "extra-count", "changed-prompt", "before-start",
])
def test_wrong_route_or_source_is_refused_before_any_attempt(case, defect):
    authority, starts = case
    place_anchor(authority, starts)
    prepare_extensions(authority)
    if defect != "before-start":
        starts.add("ask-two")
    authority.record_upload("anchor-upload", "current-anchor-sha")
    authority.record_upload("prior-upload", "prior-anchor-sha")
    model, payload = MODEL, body("outer-box", "4:3", ["product-upload", "anchor-upload"])
    if defect == "prior-anchor":
        payload["images"][1] = "prior-upload"
    elif defect == "reverse-order":
        payload["images"].reverse()
    elif defect == "sibling-extra":
        payload["images"].append("prior-upload")
    elif defect == "other-model":
        model = "another/provider/edit"
    elif defect == "other-ratio":
        payload["aspect_ratio"] = "3:4"
    elif defect == "extra-count":
        payload["count"] = 2
    elif defect == "changed-prompt":
        payload["prompt"] = "different approved row"
    with pytest.raises(Rejected):
        authority.authorize_submit(model, payload)
    assert not (authority.ledger / "outer-box-attempt.json").exists()


def test_unknown_submission_is_not_repeated_and_download_stays_tied_to_accepted_task(case):
    authority, starts = case
    authority.prepare("ask-one", [row("anchor", (PRODUCT,), "3:4")])
    starts.add("ask-one")
    authority.record_upload("product-upload", "original-sha")
    request = body("anchor", "3:4", ["product-upload"])
    authority.authorize_submit(MODEL, request)
    with pytest.raises(Rejected, match="already attempted"):
        authority.authorize_submit(MODEL, request)
    with pytest.raises(Rejected, match="accepted"):
        authority.allow_output("unseen-task", 0, "https://cdn.example.invalid/media")
    authority.accepted("anchor", "task-anchor")
    assert authority.allow_output("task-anchor", 0, "https://cdn.example.invalid/media") == "anchor"
    with pytest.raises(Rejected, match="accepted"):
        authority.allow_output("task-anchor", 0, "http://cdn.example.invalid/media")


def test_evidence_redacts_provider_headers_keys_and_urls(monkeypatch, tmp_path):
    marker = "a-synthetic-marker-used-only-for-redaction"
    monkeypatch.setenv("WAVESPEED_API_KEY", marker)
    packet = {"headers": {"Authorization": "Bearer " + marker, "Cookie": "private-cookie"},
              "note": "body " + marker, "external": "https://media.invalid/image.png?signature=not-public",
              "asset": "/api/view?filename=placed.png&type=output"}
    assert portable(packet) == {"headers": {}, "note": "body [redacted]",
                                "external": "https://media.invalid/image.png?[redacted]", "asset": packet["asset"]}
    path = tmp_path / "event.json"
    save(path, packet, create=True)
    evidence = path.read_text()
    assert not any(s in evidence for s in (marker, "not-public", "private-cookie", "Authorization"))
