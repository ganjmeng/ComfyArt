"""Project style analysis keeps its provenance in Agent reference context."""

import pytest

from ComfyArt.api.bot_send import parse_refs
from ComfyArt.api.bot_turns import format_ref_lines, refs_from_blocks
from ComfyArt.bot.local_llm import _separate_reference_notes


@pytest.mark.parametrize("source, notes", [
    ("analysis", "Muted colors and soft light."),
    (None, "Style analysis goes in the caption."),
    ("unknown", "Use only the palette."),
])
def test_reference_note_source_in_current_and_historical_refs(source, notes):
    provenance = {} if source is None else {"note_source": source}
    parsed = parse_refs([{"id": "shape:ref", "name": "Sun", "src": "/view/ref.png", "notes": notes, **provenance}])
    restored = refs_from_blocks([
        {"type": "image", "shape": "shape:ref", "name": "Sun", "url": "/view/ref.png", "notes": notes, **provenance},
    ])

    for refs in (parsed, restored):
        assert len(refs) == 1
        assert refs[0]["notes"] == notes
        line, = format_ref_lines(refs)
        assert notes in line and line.startswith('[Attached image 1 "Sun":')
        if source == "analysis":
            assert refs[0]["note_source"] == "analysis"
            assert "Style analysis" in line
            assert "User's intended use" not in line
        else:
            assert "note_source" not in refs[0]
            assert "User's intended use" in line


def test_compacted_reference_note_retains_analysis_source():
    refs = [{"kind": "image", "id": "shape:ref", "src": "/view/ref.png",
             "notes": "Muted colors and soft light.", "note_source": "analysis"}]
    brief = "Create a new poster."
    text = "\n".join([brief, *format_ref_lines(refs)])
    message = {"role": "user", "text": text, "refs": refs}

    (_, record), = _separate_reference_notes([[message]])
    assert record["brief"] == brief
    assert record["images"] == [{"index": 1, "id": "shape:ref", "notes": refs[0]["notes"],
                                 "note_source": "analysis"}]


def test_mixed_attachment_image_notes_keep_numbering_and_source_in_history():
    analysis_note = "Muted colors and soft light."
    use_note = "Use only the lettering."
    refs = parse_refs([
        {"kind": "audio", "id": "shape:voice", "src": "/view/voice.wav"},
        {"id": "shape:style", "src": "/view/style.png", "name": "Style",
         "notes": analysis_note, "note_source": "analysis"},
        {"kind": "video", "id": "shape:clip", "src": "/view/clip.mp4"},
        {"id": "shape:type", "src": "/view/type.png", "name": "Lettering",
         "notes": use_note},
    ])

    audio, style, video, lettering = format_ref_lines(refs, preview_count=3)
    assert audio.startswith("[Attached audio 1:")
    assert style.startswith('[Attached image 1 "Style": shape id shape:style')
    assert "item 2, image-1, preview 1" in style
    assert "Style analysis" in style and analysis_note in style
    assert "User's intended use" not in style
    assert video.startswith("[Attached video 3:") and "item 3, preview 2" in video
    assert lettering.startswith('[Attached image 2 "Lettering": shape id shape:type')
    assert "item 4, image-2, preview 3" in lettering
    assert "User's intended use" in lettering and use_note in lettering
    assert "Style analysis" not in lettering

    brief = "Create a new poster."
    message = {"role": "user", "text": "\n".join([brief, *format_ref_lines(refs)]), "refs": refs}
    (_, record), = _separate_reference_notes([[message]])
    assert record == {
        "brief": brief,
        "images": [
            {"index": 1, "id": "shape:style", "notes": analysis_note, "note_source": "analysis"},
            {"index": 2, "id": "shape:type", "notes": use_note},
        ],
    }
