"""Verify the prerecorded response from both independent preview sizes."""
import re

_WIDTH = re.compile(r"(?m)^[^0-9\r\n]{0,12}(320|390)(?![0-9])")
_FROM_SIDE = re.compile(r"\bfrom\s+(?:the\s+)?(right|left)\b")
_WARM = re.compile(r"\b(?:yellow|orange|gold|golden|peach)\b")


def inspect_answer(answer: str) -> dict:
    lowered = answer.lower()
    sections = list(_WIDTH.finditer(lowered))
    assert [match.group(1) for match in sections] == ["320", "390"], "both widths need distinct answers"
    report = {}
    for i, match in enumerate(sections):
        limit = sections[i + 1].start() if i + 1 < len(sections) else len(lowered)
        section = lowered[match.start():limit]
        side = set(_FROM_SIDE.findall(section))
        assert side == {"right"}, "each preview needs the correct approach direction"
        assert re.search(r"\bblue\b", section), "each preview needs dominant blue"
        accents = sorted(set(_WARM.findall(section)))
        assert accents, "each preview needs at least one visible warm color"
        report[match.group(1)] = {
            "side": "right", "dominant_color": "blue", "warm_accents_reported": accents,
            "one_nonempty_line": len([line for line in section.splitlines() if line.strip()]) == 1,
        }
    return report
