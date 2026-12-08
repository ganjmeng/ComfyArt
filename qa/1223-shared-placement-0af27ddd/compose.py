"""Assemble a disposable compatibility tree from both exact candidates."""
import hashlib
from pathlib import Path
import re
import subprocess
import sys

external, local, app = map(Path, sys.argv[1:])
external_pin = "656a5e3007051325d870bd822ac6752e4fb2102f"
old_pin = "b9cce65e605a0b3cd7f5713fdb0a620db4639a17"
local_pin = "2d1b43ad7e84f2761e96c96e3f485001d664bac6"
files = (
    "bot/local_llm.py", "bot/skill_output.py",
    "tests/test_meta_ads_creative_director_911.py", "tests/test_product_packaging_flow.py",
)

def git_blob(repo, revision, path):
    return subprocess.check_output(
        ["git", "-C", repo, "show", f"{revision}:{path}"], stderr=subprocess.DEVNULL
    )

def replace_once(text, before, after):
    assert text.count(before) == 1, before
    return text.replace(before, after, 1)

def step_with_video(outside, local_block):
    return replace_once(
        outside,
        "placement_ratio=placement_ratio)",
        "placement_ratio_for=placement_ratio_for, placement_active_skill=placement_active_skill)",
    ) + "                quoted_placements.update(quote_item[\"placement_skills\"])\n"

def local_resolution(match):
    incoming, _, scope = match.groups()
    if "def _prepared_plan_steps" in incoming:
        return replace_once(scope,
            "def _prepared_plan_steps(self, raw_steps, turn, run, *, placement_ratio_for, placement_active_skill: str) -> list:",
            "def _prepared_plan_steps(self, raw_steps, turn, run, *, active_skill=\"\", video_catalog=None,\n"
            "                             placement_ratio_for, placement_active_skill: str) -> list:")
    if '"refuse": video_refusal' in incoming:
        return incoming + scope
    if "explicit_confirmation = " in incoming:
        return scope
    if "active_skill = _resolve_active_skill" in incoming:
        return incoming + "            quoted_placements = set()\n"
    if "raw_steps =" in incoming:
        return step_with_video(incoming, scope)
    if "missing_video_source = any" in incoming:
        return replace_once(incoming, "                quote = await self._quote_steps(steps, lang, **quote_options)\n", scope)
    if "if missing_video_source and quote" in incoming:
        return (
            '                if not placement_admits(quoted_placements):\n'
            '                    quote_error, decision = placement_changed, "error"\n'
            + incoming.replace("                if missing_video_source", "                elif missing_video_source")
        )
    if 'if name == "generate_video" and it.get("refuse")' in incoming:
        return incoming + "                continue\n" + scope
    raise AssertionError(incoming)

def apply_hunks(path, merge_text):
    hunk = r"^<<<<<<< external\n(.*?)^\|{7} draft\n(.*?)^=======\n(.*?)^>>>>>>> local\n"
    if path == "bot/local_llm.py":
        merge_text, count = re.subn(hunk, local_resolution, merge_text, flags=re.MULTILINE | re.DOTALL)
        assert count == 8, count
        # The aggregate already excludes synthetic failures by default. Only Start is completed.
        merge_text = re.sub(r", count_done=(?:False|quote_error != placement_changed)", "", merge_text)
        merge_text = re.sub(r",\n +count_done=quote_error != placement_changed", "", merge_text)
        merge_text = replace_once(merge_text,
            'if it["name"] == QUOTE_TOOL and not it.get("deferred") and chunks[i] is None), None)\n',
            'if it["name"] == QUOTE_TOOL and not it.get("deferred") and chunks[i] is None), None)\n'
            '        explicit_confirmation = quote_item is not None and quote_item["args"].get("require_confirmation") is True\n')
    elif path == "bot/skill_output.py":
        merge_text, count = re.subn(hunk, lambda m: m.group(3), merge_text, flags=re.MULTILINE | re.DOTALL)
        assert count == 3, count
        merge_text, count = re.subn(
            r"^def explicit_placement_ratio\(skill: str, user_text: object\).*?(?=^def _agent_plan_ratio_selection)",
            "", merge_text, flags=re.MULTILINE | re.DOTALL,
        )
        assert count == 1 and merge_text.count("def explicit_placement_ratio(") == 1
    elif path == "tests/test_product_packaging_flow.py":
        merge_text, count = re.subn(hunk, lambda m: m.group(1), merge_text, flags=re.MULTILINE | re.DOTALL)
        assert count == 1, count
        combined_contract = hashlib.sha256((app / "bot/skill_output.py").read_bytes()).hexdigest()
        merge_text, count = re.subn(
            r'("bot/skill_output.py": ")[0-9a-f]{64}(")', rf"\g<1>{combined_contract}\2", merge_text
        )
        assert count == 1, count
    assert "<<<<<<<" not in merge_text and "count_done=" not in merge_text, path
    return merge_text

for name in files:
    scratch = app.parent
    for kind, repo, sha in (
        ("external", external, external_pin), ("draft", local, old_pin), ("local", local, local_pin),
    ):
        (scratch / kind).write_bytes(git_blob(repo, sha, name))
    merged = subprocess.run(
        ["git", "merge-file", "-p", "--zdiff3", "-L", "external", "-L", "draft", "-L", "local",
         scratch / "external", scratch / "draft", scratch / "local"],
        capture_output=True, text=True,
    )
    assert 0 <= merged.returncode < 128, merged.stderr
    result = apply_hunks(name, merged.stdout)
    compile(result, name, "exec")
    (app / name).write_text(result)
