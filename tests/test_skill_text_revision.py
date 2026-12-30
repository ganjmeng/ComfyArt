import json

from ComfyArt.bot.local_llm import _accept_skill_read, _skill_read_key


def test_guard_requires_fresh_first_page_only_for_the_changed_resource():
    cache = {}

    def read(skill_id, path, offset, revision):
        key = _skill_read_key("skill", dict(action="read", id=skill_id, path=path, offset=offset))
        page = dict(id=skill_id, path=path, offset=offset, text_revision=revision)
        return _accept_skill_read(cache, key, json.dumps(page))

    assert read("left", "layout", 0, "a")
    assert read("left", "layout", 12, "a")
    assert read("left", "type", 0, "b")
    assert read("right", "layout", 0, "c")
    assert not read("left", "layout", 24, "d")
    assert not read("left", "layout", 12, "d")
    assert read("left", "layout", 0, "d")
    assert read("left", "layout", 12, "d")
    assert not read("left", "type", 12, "e")
    assert not read("right", "layout", 12, "f")


def test_guard_restart_progress_tracks_the_new_boundaries():
    from ComfyArt.bot.run_budget import ProgressTracker, StepObservation

    tracker = ProgressTracker()
    for step, (edition, offset, size) in enumerate([("a", 0, 4), ("b", 0, 3), ("b", 3, 3), ("b", 6, 2)], 1):
        args = dict(action="read", id="kit", offset=offset)
        end = offset + size
        page = dict(id="kit", content="x" * size, text_revision=edition, offset=offset,
                    total_chars=8, has_more=end < 8, next_offset=end if end < 8 else None)
        obs = StepObservation("skill", _skill_read_key("skill", args), json.dumps(page))
        assert tracker.observe(step, [obs]) is None
        assert tracker.same_tool_run == 0
