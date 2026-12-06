from copy import deepcopy
import json
from pathlib import Path

import pytest

from authority import Rejected
from intake import FROZEN_PALETTE, FROZEN_SCOPE, SERUM, plan_choices, require_product_copy


def observed(case=0):
    return json.loads(Path(__file__).with_name(f"observed-aqua-{case}.json").read_text())


def render(card):
    return [[o["label"] for o in question["options"]] for question in card]


def test_observed_card_uses_exact_serum_and_explicit_product_parts():
    card = observed()
    product, palette, scope = plan_choices(card, render(card))
    assert (product.question_id, product.option_ids, product.other) == ("category", (), SERUM)
    assert (palette.question_id, palette.option_ids) == ("color", ("A",))
    assert (scope.question_id, scope.option_ids) == ("scope", ("A", "B", "C", "D"))
    assert not any("货架" in text for text in scope.labels)


def test_semantic_answer_accepts_exact_serum_under_another_visible_letter():
    card = observed()
    card[0]["options"][1]["label"] = "护肤精华 / Serum（30ml）"
    product, _, _ = plan_choices(card, render(card))
    assert product.option_ids == ("B",) and not product.other


@pytest.mark.parametrize("label", ["面部精华油 / 品牌名「MOKA」", "Serum", "Serum（100ml）",
                                  "Serum（30ml）/ 品牌名「MOKA」"])
def test_product_choice_preserves_exact_type_volume_and_neutral_brand(label):
    card = observed(1)
    card[0]["options"][1]["label"] = label
    product, _, _ = plan_choices(card, render(card))
    assert product.payload() == {"selected": [], "other_text": SERUM}


def test_aqua_1_accepts_warm_amber_ivory_and_the_closed_multi_select_scope():
    card = observed(1)
    assert card[2]["allow_other"] is False and "placeholder" not in card[2]
    product, palette, scope = plan_choices(card, render(card))
    assert product.other == SERUM and palette.option_ids == ("A",)
    assert scope.option_ids == ("A", "B", "C", "D") and not scope.other


@pytest.mark.parametrize("label", ["暖琥珀 + 米白", "Amber brown and warm ivory", "琥珀棕 / 暖沙白"])
def test_palette_selects_both_frozen_colors_under_real_synonyms(label):
    card = observed(1)
    card[1]["allow_other"] = False
    card[1]["options"][0]["label"] = label
    _, palette, _ = plan_choices(card, render(card))
    assert palette.option_ids == ("A",) and not palette.other


def test_literal_fallback_is_used_only_when_allowed():
    card = observed(1)
    card[1]["options"][0]["label"] = "玫红 + 深墨绿"
    _, palette, _ = plan_choices(card, render(card))
    assert palette.payload() == {"selected": [], "other_text": FROZEN_PALETTE}
    card[1]["allow_other"] = False
    with pytest.raises(Rejected, match="frozen palette"):
        plan_choices(card, render(card))


def test_native_text_only_role_allows_the_frozen_literal():
    card = observed(1)
    card[0].update(options=[], min_selections=0, max_selections=0, allow_other=True)
    product, _, _ = plan_choices(card, render(card))
    assert product.payload() == {"selected": [], "other_text": SERUM}


def test_anchor_quote_locks_confirmed_copy_before_provider_start():
    require_product_copy('Write "Amber Serum / 30 ml" on the front panel and bottle label.')
    with pytest.raises(Rejected, match="Serum"):
        require_product_copy('Write "FACIAL OIL / 30 ml".')
    with pytest.raises(Rejected, match="30 ml"):
        require_product_copy('Write "Amber Serum / 100 ml".')


def test_combined_original_card_remains_aaa():
    card = deepcopy(observed())
    card[0]["id"], card[1]["id"], card[2]["id"] = "pk_product", "pk_color", "pk_scope"
    card[0]["options"][0]["label"] = "护肤精华油 / Serum（30ml 滴管瓶）"
    card[2]["options"] = [{"id": "A", "label": "核心三件：外盒 ＋ 瓶标 ＋ 内托"},
                          {"id": "B", "label": "扩展：手提袋"}]
    selections = plan_choices(card, render(card))
    assert [pick.payload() for pick in selections] == [{"selected": ["A"], "other_text": ""}] * 3


def test_missing_inner_tray_or_dom_mismatch_never_confirms():
    card = observed()
    tampered = render(card)
    tampered[2][2] = "任意未确认用途"
    with pytest.raises(Rejected, match="Visible options"):
        plan_choices(card, tampered)
    card[2]["options"].pop(3)
    assert plan_choices(card, render(card))[2].other == FROZEN_SCOPE
    card[2]["allow_other"] = False
    with pytest.raises(Rejected, match="frozen scope"):
        plan_choices(card, render(card))
