"""Select the frozen packaging concepts from the actual ask_user card."""

from dataclasses import dataclass
import re

from authority import require


SERUM = "护肤精华油 / Serum（30ml 滴管瓶）"
FROZEN_PALETTE = "琥珀棕 ＋ 暖沙白，延续原品照片"
FROZEN_SCOPE = "1 张 3:4 产品与主包装同框锚图，以及外盒多角度、瓶标与瓶身贴标、开箱内托 3 张 4:3 续图"
OIL_ALTERNATIVE = r"facial oil|face oil|护肤油|面部油|按摩油|香氛油|植物精油"
LABELLED_SERUM = r"\bserum\b"
CONFIRMED_VOLUME = r"\b30\s*(?:ml\b|毫升)"
ADDED_BRAND = r"品牌名|品牌[:：]|\bbrand\b"
VOLUMES = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:ml\b|毫升)", re.I)
PALETTE = (r"琥珀|\bamber\b", r"沙白|砂白|米白|米色|奶白|暖白|象牙白|乳白|奶油白|奶油色|ivory|"
                             r"cream|ecru|beige|off[ -]?white|warm\s+white|sand\s+white")
SCOPE = {
    "anchor": r"主视觉|主图|锚点|hero|anchor",
    "outer-box": r"外盒|外包装|包装盒|盒型|纸盒|outer (?:box|packaging)|carton",
    "label": r"瓶标|瓶贴|贴标|标签|label",
    "inner-tray": r"内托|内衬|承托|开箱|开盒|托盘|tray|insert",
}
EXTRA_SCOPE = r"货架|运输箱|手提袋|感谢卡|变体|多香型|carrying bag|shelf|variant|dieline|刀版"
IDS = {
    "pk_product": "product", "category": "product", "product_type": "product", "product_category": "product",
    "pk_color": "palette", "color": "palette", "palette": "palette",
    "pk_scope": "scope", "scope": "scope", "deliverables": "scope",
}
PROMPTS = {
    "product": r"品类|品牌名|什么产品|产品是什么|what exactly is|product.*category",
    "palette": r"主色|色彩|配色|\bpalette\b|color direction",
    "scope": r"交付|哪些.*图|\bdeliverables\b|\bscope\b",
}


@dataclass(frozen=True)
class Pick:
    role: str
    index: int
    question_id: str
    positions: tuple
    option_ids: tuple
    labels: tuple
    other: str = ""

    def payload(self):
        return {"selected": list(self.option_ids), "other_text": self.other}


def _role(question):
    qid = question["id"].lower().replace("-", "_")
    if qid in IDS:
        return IDS[qid]
    matches = [role for role, rx in PROMPTS.items() if re.search(rx, question["prompt"], re.I)]
    require(len(matches) == 1, "An inquiry question could not be assigned to a unique frozen concept")
    return matches[0]


def _scope_positions(labels, maximum):
    core = {"outer-box", "label", "inner-tray"}
    candidates = []
    for i, label in enumerate(labels):
        if re.search(EXTRA_SCOPE, label, re.I):
            continue
        roles = {role for role, pattern in SCOPE.items() if re.search(pattern, label, re.I)}
        if "anchor" in roles:
            roles = {"anchor"}  # a box shown on a hero is not the dedicated outer-box sheet
        if roles:
            candidates.append((i, roles))
    anchors = [i for i, roles in candidates if roles == {"anchor"}]
    combined = [i for i, roles in candidates if roles == core]
    if combined:
        return tuple(sorted((anchors[:1] if maximum >= 2 else []) + combined[:1]))
    pieces = []
    for role in ("outer-box", "label", "inner-tray"):
        matching = [i for i, roles in candidates if roles == {role}]
        if not matching:
            return ()
        pieces.append(matching[0])
    return tuple(sorted((anchors[:1] if maximum >= 4 else []) + pieces))


def plan_choices(questions, visible_labels):
    require(len(questions) == len(visible_labels) == 3, "Expected three frozen intake questions")
    picks = []
    for index, (question, visible) in enumerate(zip(questions, visible_labels, strict=True)):
        role = _role(question)
        options = question.get("options") or []
        labels = [r["label"] for r in options]
        require([" ".join(s.split()) for s in labels] == [" ".join(s.split()) for s in visible],
                "Visible options differ from the native pending inquiry payload")
        minimum = question.get("min_selections", 1)
        maximum = question.get("max_selections", 1)
        if role == "product":
            matches = [i for i, label in enumerate(labels)
                       if re.search(LABELLED_SERUM, label, re.I)
                       and re.search(CONFIRMED_VOLUME, label, re.I)
                       and not re.search(f"{OIL_ALTERNATIVE}|{ADDED_BRAND}", label, re.I)]
            positions, literal = tuple(matches[:1]), SERUM
        elif role == "palette":
            matches = [i for i, label in enumerate(labels) if all(re.search(term, label, re.I) for term in PALETTE)]
            positions, literal = tuple(matches[:1]), FROZEN_PALETTE
        else:
            positions, literal = _scope_positions(labels, maximum), FROZEN_SCOPE
        other = ""
        if not positions or not minimum <= len(positions) <= maximum:
            require(question.get("allow_other"),
                    f"Native selection cannot express the frozen {role} answer")
            positions, other = (), literal
        picks.append(Pick(role, index, question["id"], positions,
                          tuple(options[i]["id"] for i in positions), tuple(labels[i] for i in positions), other))
    require({p.role for p in picks} == {"product", "palette", "scope"}, "Question roles are not distinct")
    return picks


def require_product_copy(prompt):
    require(re.search(LABELLED_SERUM, prompt, re.I) is not None
            and not re.search(OIL_ALTERNATIVE, prompt, re.I),
            "The anchor quote must preserve the confirmed Serum product category")
    require({float(value) for value in VOLUMES.findall(prompt)} == {30.0},
            "The anchor quote must preserve the confirmed 30 ml capacity")
