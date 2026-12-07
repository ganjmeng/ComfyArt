"""Expose the exact-pixel vendor capability and this candidate's public routing gap."""

import json
from pathlib import Path

from ComfyArt.api import wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.skill_size import accepts_exact_pixels, provider_submit

EDIT = "bytedance/seedream-v4.5/edit"
DEFAULT = "openai/gpt-image-2.6-flare/edit"


def test_reference_job_has_an_exact_size_provider_but_current_public_route_uses_default():
    catalog = json.loads(Path("tests/fixtures/wavespeed_catalog_subset.json").read_bytes())
    schema = catalog[EDIT]["api_schema"]["api_schemas"][0]["request_schema"]
    assert EDIT in {entry["id"] for entry in wavespeed.load_config()["features"]["image_edit"]["models"]}
    assert accepts_exact_pixels(schema, 2048, 2048, EDIT)
    assert provider_submit(schema, 2048, 2048, EDIT) == {"size": "2048*2048"}
    assert schema["properties"]["images"]["maxItems"] >= 1
    reference = {"skill": "before-after", "model": EDIT, "refs": ["shape:mock-after"],
                 "ref_modes": ["content"], "size_lock": True, "ratio": "1:1", "width": 2048, "height": 2048}
    assert canvas.unregistered_model("generate_image", reference) == EDIT
    effective = canvas.select_model("generate_image", {key: value for key, value in reference.items() if key != "model"},
                                    catalog=catalog)
    assert effective["edit_model"] == effective["model"] == DEFAULT
    properties = canvas.SPECS["edit_image"]["inputSchema"]["properties"]
    assert set(properties) == {"id", "prompt", "model"}
    command = next(line for line in Path("src/botCommands.ts").read_text().splitlines()
                   if line.strip().startswith("edit_image: (editor, args, onError)"))
    assert "actions.quickEdit" in command and "args.model" not in command
