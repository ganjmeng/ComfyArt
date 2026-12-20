"""A later visual check needs the same constraints as the design step."""
import json

from ComfyArt.bot.agent_loop import compress
from ComfyArt.bot.run_budget import messages_tokens, resolve_policy


def step(uid, name, args, data):
    call = {"id": uid, "function": {"name": name, "arguments": json.dumps(args)}}
    return [{"role": "assistant", "tool_calls": [call]},
            {"role": "tool", "tool_call_id": uid, "content": json.dumps(data)}]


def test_design_survives_compression_as_tool_data_only():
    rule = "Leave the binding edge unprinted."
    read = step("read", "skill", {"id": "atlas", "action": "read"}, {
        "id": "atlas", "design_review": {"path": "DESIGN.md", "text": "Grid. " * 40 + rule},
    })
    old = step("other", "skill", {"id": "map", "action": "read", "path": "DESIGN.md"},
               {"id": "map", "path": "DESIGN.md", "content": "Other brief"})
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})
    messages = [{"role": "user", "content": "Prepare the foldout"}] + read + old
    indices = []
    for i in range(2):
        messages += step(f"work{i}", "get_canvas", {}, {"note": "field note " * 2000})
        messages += step(f"view{i}", "view_canvas", {}, {"width": 860})
        messages, changed = compress(messages, window=4600, policy=policy, summary_indices=indices,
                                     active_skill="atlas")
        assert changed and messages_tokens(messages) <= 2760
        assert [m for m in messages if rule in str(m.get("content"))] == [read[1]]
        assert messages[messages.index(read[1]) - 1] == read[0]
        assert old[1] not in messages
    save = step("edit", "skill", {"action": "save", "id": "atlas"}, {"saved": "atlas"})
    result, _ = compress(messages + save + step("more", "get_canvas", {}, {"note": "fold " * 4000})
                         + step("done", "view_canvas", {}, {"width": 860}), window=4600,
                         policy=policy, summary_indices=indices, active_skill="atlas")
    assert read[1] not in result
