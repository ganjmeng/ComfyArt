"""Reproduce the five nearest archived Lovart card identities and bounded literal search."""
import hashlib
import json
from pathlib import Path
import sys


SOURCE_SHA = "429105ab9399535394b31013759c8e5e5683f6da647d62b2ccdb856b5ff40b24"
IDS = {
    "2teb665h9szk": "1213",
    "2qapfgd34fsw": "1213",
    "2pv4e5kg0fsw": "1214",
    "2pacb1eevqww": "1214",
    "2uvfbra4r280": "1215",
}
LITERALS = ["今日续命", "今日續命", "立面之間", "迪化街", "大稻埕", "dihua", "dadaocheng", "thread & wool"]


def replay(path):
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    assert sha == SOURCE_SHA
    cards = json.loads(raw)["cards"]
    assert len(cards) == 671
    texts = [json.dumps(card, ensure_ascii=False).casefold() for card in cards]
    hits = {term: sum(term.casefold() in text for text in texts) for term in LITERALS}
    evidence = {}
    for index, item in enumerate(cards):
        key = item["itemId"]
        if key not in IDS:
            continue
        card = item["card"].get("en") or item["card"]["zh"]
        content = card["content"]
        preset = content.get("skillPreset") or {}
        localized = preset.get("i18n_title") or {}
        questions = content["template"]["questions"]
        [input_required] = [question["required"] for question in questions if question["key"] == "user_image"]
        evidence[key] = {
            "issue": int(IDS[key]), "index": index, "title": localized.get("en") or card["title"],
            "skill_asset": card["extra"]["skillAssetId"], "version_asset": card["extra"]["versionAssetId"],
            "image_required_by_archived_form": input_required,
            "highlight_dimensions": [[highlight["width"], highlight["height"]] for highlight in content["highlights"]],
            "highlight_filenames": [highlight["url"].rsplit("/", 1)[1] for highlight in content["highlights"]],
            "matches_shared_brief": False,
        }
    assert evidence.keys() == IDS.keys() and not any(hits.values())
    git_blob = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
    return {"collection_bytes": len(raw), "collection_sha256": sha, "collection_git_blob": git_blob,
            "cards_scanned": len(cards), "scope": "frozen_feed_card_metadata_only", "literal_card_hits": hits,
            "related_cards": evidence, "same_case_originals_recovered": 0, "provider_quotes": 0, "provider_submits": 0}


if __name__ == "__main__":
    [archive] = sys.argv[1:]
    print(json.dumps(replay(Path(archive)), ensure_ascii=False, indent=2))
