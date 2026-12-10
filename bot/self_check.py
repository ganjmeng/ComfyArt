"""#383: post-run goal self-check. A run may only report "done" when the requested deliverables
were really generated, the count is right and they landed on the canvas. Otherwise the reply
must say what is missing and deliver what exists (never an empty / text-only "done")."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import AbstractSet, Callable, Optional
from urllib.parse import parse_qs, urlsplit

_CN_NUM = {"一": 1, "两": 2, "兩": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_EN_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
           "seven": 7, "eight": 8, "nine": 9, "ten": 10, "a couple of": 2, "several": 3}
_KINDS = {
    "image": (r"[张張]|幅|封面[图圖]|封面|[缩縮]略[图圖]|[图圖](?![层層])|[图圖]片|[图圖]像|海[报報]|插[画畫]|照片",
              r"images?|pictures?|photos?|posters?|illustrations?|renders?|covers?|thumbnails?"),
    "video": (r"个视频|段视频|条视频|视频", r"videos?|clips?|animations?"),
    "text": (r"条文案|段文案|个文案|文案|标语", r"captions?|slogans?|copies|copy|headlines?"),
}
_VIDEO_ACTION = re.compile(
    r"(?:生成|做成|制作|创作|转成|转为|变成|导出|剪|拍|出|做)\s*(?:一?[个段条支份])?\s*(?:视频|短片|动画)"
    r"|动起来"
    r"|\b(?:generate|create|make|render|produce|turn\b.{0,30}\binto|animate\b.{0,30}\binto)\s+"
    r"(?:an?\s+)?(?:[\w-]+\s+){0,2}(?:videos?|clips?|animations?)\b",
    re.I,
)
# 画 in an artboard, canvas, scene or picture frame is part of a noun.
_GEN_VERB = re.compile(
    r"生成|[画畫](?!板|布|面|框)|做|出[图圖]|出一|出[两兩]|出[几幾]|制作|[创創]作|[设設][计計]"
    r"|generate|create|make|draw|render|design|produce|[写寫]", re.I,
)
_ZH_EXPORT = r"[导導]出"
_ZH_ARTBOARD = r"[画畫]板"
_ZH_COUNT = r"(?:\d+|[一两兩二三四五六七八九十]{1,2})"
_ZH_EXPORT_LAYOUT = (
    r"(?:按(?:照)?|依(?:[照据據])?)\s*(?:[\w-]{1,24}的\s*)?"
    r"(?:比例|版式|尺寸|[规規]格)(?:[计計][划劃畫]|方案|要求)?\s*"
)
_EXPORT_REQUEST = re.compile(
    r"(?:^|[，,。.!?；;\n]|[并並]|然[后後]|最[后後]|\b(?:and|then)\s+)\s*"
    r"(?:(?:完成|[调調]整|修改|[编編][辑輯]|[处處]理)[后後]\s*)?"
    r"(?:(?:[请請]|麻[烦煩])?(?:[帮幫]我|[给給]我)\s*|(?:[请請]|麻[烦煩])\s*"
    r"|(?:(?:can|could|would) you\s+)?please\s+|(?:can|could|would) you\s+)?"
    r"(?:(?:使用|[调調]用|用)\s*`?export_artboard`?\s*|(?:use|call)\s+`?export_artboard`?\s+(?:to\s+)?)?"
    rf"(?:(?:{_ZH_EXPORT_LAYOUT})?(?:再\s*)?[先只]?{_ZH_EXPORT}"
    r"(?!\s*(?:成功|完成|失[败敗])\s*(?:之[后後]|以[后後]|[后後时時]|再|[，,。.!?！？；;\n]|$))"
    rf"|(?P<subject>[把将將][^，。！？；\n]{{1,320}}?){_ZH_EXPORT}|(?:only\s+)?export\b)",
    re.I,
)
_EXPORT_TARGET = re.compile(rf"{_ZH_ARTBOARD}|\bartboards?\b|(?<![a-z])pngs?(?![a-z0-9])", re.I)
_ARTBOARD_LABEL = rf"(?:{_ZH_ARTBOARD}|\bartboards?\b)\s*[:：]?\s*"
_SHAPE_ID = r"shape:[A-Za-z0-9_-]+"
_ARTBOARD_ID = rf"`?({_SHAPE_ID})`?"
_EXPORT_ARTBOARD_NOUN = re.compile(_ARTBOARD_LABEL, re.I)
_FIRST_EXPORT_FRAME = re.compile(
    r"(?:[（(]\s*)?"
    r"(?:(?:[,，]\s*)?(?:(?:starting\s+with|including)\s+|(?:包括|其中)\s*"
    r"|with\s+(?=[^,.。;]{1,100}\sfirst\b))"
    rf"(?:{_ARTBOARD_LABEL})?)?{_ARTBOARD_ID}",
    re.I,
)
_NEXT_EXPORT_FRAME = re.compile(
    r"\s*(?:[,，、]\s*(?:and\s+)?|(?:和|[与與]|及|以及|\band\b|&)\s*)"
    rf"(?:{_ARTBOARD_LABEL})?{_ARTBOARD_ID}",
    re.I,
)
_EXPORT_TARGET_END = re.compile(
    r"[，,。.!?！？；;\n]|(?<!\S)(?:as|using|based\s+on|while|keeping|leaving|alongside|"
    r"with\s+(?:(?:an?|the)\s+)?(?:reference|guidance|source))(?=\s|$)"
    rf"|(?:[并並]|同[时時])\s*(?:保留|使用|[参參]考|[参參]照)|使用(?:[参參]考|原始)(?:{_ZH_ARTBOARD}|[图圖])",
    re.I,
)
_EXPORT_SUBJECT_JOIN = re.compile(r"(?:[并並]且?|然[后後]|最[后後]|接[着著]|[随隨][后後]|再)\s*(?=[把将將])")
_NATIVE_PNG_DELIVERY = re.compile(
    rf"(?:交付|\bdeliver\b)[^。.!?！？；;\n]{{0,60}}?(?:{_ZH_ARTBOARD}|\bartboards?\b)"
    r"[^。.!?！？；;\n]{0,36}?(?<![a-z])pngs?(?![a-z0-9])",
    re.I,
)
_APPROVED_ARTBOARD = (
    rf"(?:已?[获獲]批|已批准|已通[过過][审審]核|[审審]核通[过過]|[审審][图圖]通[过過]|[获獲][选選])"
    rf"(?:的)?\s*(?:原生|可[编編][辑輯])?\s*{_ZH_ARTBOARD}"
    r"|\b(?:approved|reviewed)\s+(?:[a-z][\w-]*\s+){0,2}artboards?\b"
)
_APPROVED_ARTBOARD_TARGET = re.compile(_APPROVED_ARTBOARD, re.I)
_APPROVED_ARTBOARD_DELIVERY = re.compile(
    r"^\s*(?:(?:[请請]\s*)?只?交付|(?:please\s+)?(?:only\s+)?deliver\b)"
    rf"[^，,]{{0,60}}?(?:{_APPROVED_ARTBOARD})[^，,]*",
    re.I,
)
_APPROVED_ARTBOARD_COUNT = re.compile(
    rf"(?:({_ZH_COUNT})\s*[个個张張]?\s*的?\s*"
    r"|\b(one|two|three|four|five|six|seven|eight|nine|ten|several)\s+)"
    rf"(?=(?:{_APPROVED_ARTBOARD}))",
    re.I,
)
_DELIVERY_JOIN = re.compile(
    r"(?:[，,]|[并並](?:且)?|然[后後]|[随隨][后後]|再|\b(?:and|then)\s+)\s*"
    r"(?=(?:(?:[请請]|please|only)\s*)?(?:"
    rf"(?:另外?|重新|只)?(?:生成|{_ZH_EXPORT}|交付)|(?:re)?generate\b|export\b|deliver\b))",
    re.I,
)
_ARTBOARD_COUNT = re.compile(
    # Measurements such as “2 个画板像素” and “two artboard pixels” do not count boards.
    rf"({_ZH_COUNT})\s*[张張个個]?\s*(?:可[编編][辑輯]\s*)?{_ZH_ARTBOARD}(?!\s*(?:像素|坐[标標]))"
    r"|\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|several)\s+(?:(?:selected|editable|new)\s+)*"
    r"artboards?\b(?![\s-]+(?:pixels?|coordinates?)\b)",
    re.I,
)
_PNG_COUNT = re.compile(
    rf"({_ZH_COUNT})\s*[张張份个個幅]\s*(?:的\s*)?"
    r"(?:\d+(?:\.\d+)?\s*[×x]\s*)?png(?![a-z0-9])"
    r"|\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|several)\s+"
    r"(?:\d+(?:\.\d+)?\s*[×x]\s*)?pngs?\b",
    re.I,
)
_SENTENCE_END = re.compile(r"[。!?！？；;\n]|(?<!\d)\.|\.(?!\d)")
_DESIGN_ACTION = re.compile(
    r"^\s*(?:(?:[请請]|[帮幫]我)\s*)?(?:[设設][计計]|制作|[创創]作|做|完成)"
    r"|^\s*(?:please\s+)?(?:design|create|make|draw|render|produce|finish)\b",
    re.I,
)
_DESIGN_OUTPUT_COUNT = re.compile(
    rf"({_ZH_COUNT})\s*[张張幅个個份]?\s*(?:(?:[独獨]立|新的?|可[编編][辑輯])\s*)*"
    r"(?:海[报報]|封面|[缩縮]略[图圖]|插[画畫]|[终終]稿|成品|[图圖]像|[图圖]片)"
    r"(?!\s*(?:[图圖]?[层層]|引用|[参參]考|[摆擺]放|位置))"
    r"|(\d+|one|two|three|four|five|six|seven|eight|nine|ten|several)\s+"
    r"(?:(?:new|separate|editable|finished|final)\s+)*(?:images?|posters?|covers?|thumbnails?|illustrations?|renders?)\b"
    r"(?![\s-]+(?:placements?|layers?|references?|sources?|positions?)\b)",
    re.I,
)
_SELECT_ARTBOARDS = re.compile(
    r"^\s*(?:(?:[请請]|[帮幫]我)\s*)?(?:[选選][择擇]|[选選]中)|^\s*(?:please\s+)?(?:select|choose)\b",
    re.I,
)
_OTHER_EXPORT = re.compile(
    r"(?<![a-z])(?:jpe?g|pdf|svg|pptx?|webp|gif)(?![a-z0-9])"
    rf"|整[张張个個][画畫]布|整[页頁]|(?:全部|所有){_ZH_ARTBOARD}|\b(?:entire|whole)\s+(?:canvas|page)\b|\ball artboards\b",
    re.I,
)
_CANVAS_REFERENCE = re.compile(r"(?<![A-Za-z0-9_])(?:shape|asset|page):[A-Za-z0-9_-]+")
_EXPORT_DIMENSIONS = re.compile(r"(?<![\d.])(\d+)\s*[×x]\s*(\d+)(?![\d.])", re.I)
_EXPORT_SCALE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?|\.\d+)\s*[×x](?!\s*\d)", re.I)
_INPUT_ROLE = (
    r"(?:原[图圖]|(?:原始|[参參]考|[输輸]入|源)(?:[图圖](?:片|像)?|素材|文件)"
    r"|附件|\b(?:source|reference|input|attached|original)\b"
    r"(?:\s+(?:images?|photos?|pictures?|assets?|files?)\b)?)"
)
_INPUT_SPEC = rf"(?:{_EXPORT_SCALE.pattern}|(?<![a-z])(?:png|jpe?g|pdf|svg|pptx?|webp|gif)(?![a-z0-9]))"
_INPUT_SPECS = rf"{_INPUT_SPEC}(?:[\s/、]+{_INPUT_SPEC}){{0,3}}"
_INPUT_SPEC_PHRASE = re.compile(
    # Require a source action or an explicit description of the input. In
    # particular, "export the source as JPG" specifies an output format.
    r"(?:(?:使用|用|保留|[导導]入|[参參]考|[参參]照)\s*|\b(?:use|using|keep|keeping|preserve|preserving|import)\s+(?:(?:an?|the)\s+)?)"
    rf"(?:{_INPUT_ROLE}\s*(?:(?:[为為]|是|的|at\b|is\b)\s*)?{_INPUT_SPECS}|{_INPUT_SPECS}\s*{_INPUT_ROLE})"
    rf"|(?:^|[。.!?！？；;\n])\s*(?:the\s+)?{_INPUT_ROLE}\s*(?:[为為]|是|\bis\b)\s*"
    rf"(?:(?:一[张張份个個]|\b(?:an?|one|the)\b)\s*)?{_INPUT_SPECS}",
    re.I,
)
_EXPORT_REFERENCE_TAIL = re.compile(
    rf"(?:[，,]\s*|(?:[并並]|同[时時])\s*)(?:保留|[参參]考|[参參]照|使用)\s*(?:{_INPUT_SPECS}\s*)?(?:原|[参參]考|[输輸]入|源|素材)"
    rf"|\b(?:using|preserving|keeping|based on)\s+(?:(?:an?|the)\s+)?(?:{_INPUT_SPECS}\s*)?{_INPUT_ROLE}",
    re.I,
)
_NEW_IMAGE = re.compile(r"(?<!已)生成(?!的|[过過])|\b(?:re)?generate\b", re.I)
_NO_GENERATION = re.compile(
    r"(?:不(?:要|用|得|必|需要)?|[无無]需|[别別]|勿|禁止|[严嚴]禁)\s*(?:(?:再|重新)\s*)?"
    r"(?:(?:[调調]用|使用)\s*(?:[图圖]片|[图圖]像)?\s*)?$|\b(?:do not|don't|never|without)\s*$",
    re.I,
)
_MEDIA_LIST_ITEM = (
    r"(?:`?[a-z][a-z0-9]*(?:_[a-z0-9]+)+`?|截[图圖]|媒[体體](?:[报報][价價]|上[传傳]|提交)"
    r"|screenshots?|media (?:quotes?|uploads?|submissions?))"
)
_MEDIA_LIST_JOIN = r"(?:或(?:者)?|以及|和|\band\b|\bor\b)"
_NO_GENERATION_LIST = re.compile(
    r"(?:(?:不(?:要|得)?|禁止|[严嚴]禁)(?:[调調]用|使用|[执執]行)|\b(?:do not|don't|never|without)\s+(?:using|use|calling|call))"
    rf"(?:\s*{_MEDIA_LIST_ITEM}\s*(?:[、，,]|{_MEDIA_LIST_JOIN})){{0,5}}"
    rf"\s*{_MEDIA_LIST_ITEM}\s*(?:、|[，,]?\s*{_MEDIA_LIST_JOIN})\s*$",
    re.I,
)
_DONE_CLAIM = re.compile(r"(已完成|全部完成|完成了|完成！|完成。|(?-i:Done)(?!(?-i:[a-z]))|\ball done\b|\bcompleted\b|\bfinished\b)", re.I)
_TEXT_LITERAL = r"""(?:「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|"[^"]*"|(?<![A-Za-z0-9_])'[^']*'(?![A-Za-z0-9_]))"""
_TEXT_LITERALS = re.compile(_TEXT_LITERAL)
_QUOTED_EXPORT_VERB = re.compile(rf"{_ZH_EXPORT}|交付|\b(?:export|deliver)\b", re.I)
_TEXT_EDIT_TOKENS = re.compile(rf"{_TEXT_LITERAL}|(?P<separator>[，,。.!?！？；;\n])")
_TEXT_EDIT_ID = rf"`?(?P<shape_id>{_SHAPE_ID})`?"
_TEXT_EDIT_ZH = re.compile(
    r"\s*(?:[请請]|麻[烦煩])?\s*[把将將]\s*"
    rf"(?:(?:[^「『“‘\"'，,。.!?！？；;\n]{{0,100}}?){_ZH_ARTBOARD}\s*`?(?P<frame_id>{_SHAPE_ID})`?\s*[内內中上]的?\s*)?"
    rf"(?:可[编編][辑輯])?文字(?:[图圖][层層]|形[状狀])?\s*{_TEXT_EDIT_ID}\s*(?:[从從]\s*{_TEXT_LITERAL}\s*)?"
    rf"(?:改成|改[为為]|替[换換]成|替[换換][为為])\s*(?P<new_text>{_TEXT_LITERAL})",
)
_TEXT_EDIT_EN = re.compile(
    r"\s*(?:please\s+)?(?:change|replace|set)\s+(?:the\s+)?(?:editable\s+)?text\s+"
    rf"(?:(?:shape|layer)\s+)?(?:of\s+)?{_TEXT_EDIT_ID}\s*"
    rf"(?:(?:from\s+)?{_TEXT_LITERAL}\s*)?(?:to|with)\s*(?P<new_text>{_TEXT_LITERAL})",
    re.I,
)
_USER_CLAUSE = r"(?:^|[。！？.!?；;\n，,])\s*(?:[请請]\s*|please\s+)?"
_PLANNING_ONLY = re.compile(
    _USER_CLAUSE + r"(?:"
    r"(?:[本这這此](?:[轮輪]|次|回合)|[现現]在|目前)\s*[:：]?\s*(?:[仅僅]|只)(?:需要?|要)?\s*(?:[讨討][论論]|[规規][划劃]|策[划劃]|梳理)"
    r"|(?:this (?:turn|round)|for now|at this stage)\s*[:,]?\s*(?:please\s+)?(?:only|just)"
    r"\s+(?:plan|discuss|compare|outline)\b"
    r"|(?:only|just)\s+(?:plan|discuss|compare|outline)\b[^.!?;\n]{0,64}?\b(?:this (?:turn|round)|for now)\b)",
    re.I,
)
_WAIT_FOR_ANSWER = re.compile(
    _USER_CLAUSE + r"(?:"
    rf"(?:先)?等(?:待)?(?:我|用[户戶])(?:的)?(?:[确確][认認]|[选選][择擇]|回[复覆復]|同意)(?:[后後])?再\s*"
    rf"(?:[开開]始|[执執]行|做|制作|[组組]稿|交付|生成|出[图圖]|{_ZH_EXPORT})"
    r"|wait\s+(?:for my (?:approval|confirmation|choice|reply)|until I (?:approve|confirm|choose|reply))"
    rf"(?=\s*(?:[。.!?！？,，;；\n]|$|[这這]?[张張]?{_ZH_ARTBOARD})|\s+before\b))",
    re.I,
)
# #1072: STEP 0 / material-gate replies ask the user to provide source media
# without quoting or generating. That is a $0 waiting turn, not a missed delivery.
_INPUT_REQUEST = re.compile(
    r"(?:请|麻烦)?(?:将|把)?(?:那?[张幅])?.{0,24}(?:截图|图片|参考图|原图|素材|附件|源视频|原(?:始)?视频|参考视频).{0,20}(?:上传|发我|发给我|发过来|提供|拖进|拖到|放到画布|放到|附上)"
    r"|(?:上传|发我|发给我|提供|拖进|拖到|附上|放到画布).{0,24}(?:截图|图片|参考图|原图|16:9|素材|附件|源视频|原(?:始)?视频|参考视频)"
    r"|需要(?:你提供|一张|一幅).{0,40}(?:截图|图片|参考图|原图|16:9)"
    r"|ask the user to attach"
    r"|(?:please\s+)?(?:upload|attach|provide|send|drop|drag(?:\s+in)?)\b.{0,60}\b(?:image|screenshot|photo|reference|frame|(?:source|original|input|reference)\s+video)s?\b"
    r"|\b(?:need|needed|require|required)\b.{0,40}\b(?:an?\s+)?(?:image|screenshot|photo|reference|frame)s?\b"
    r"|\b(?:need|require)\s+(?:(?:the|an?|your)\s+)?(?:source|original|input|reference)\s+video\b",
    re.I,
)


@dataclass
class Goal:
    kind: str
    count: int


@dataclass(frozen=True)
class ArtboardState:
    size: tuple[int, int]
    content_revision: Optional[str] = None
    saved_png: Optional[tuple[str, str]] = field(default=None, compare=False)


ReviewFrames = dict[tuple[str, str], str]


@dataclass(frozen=True)
class TextReplacement:
    text: str
    frame_id: Optional[str] = None


@dataclass
class SelfCheck:
    goal: Optional[Goal]
    generated: int = 0
    placed: int = 0
    failures: list = field(default_factory=list)
    placed_ids: list = field(default_factory=list)
    cancelled: bool = False      # the user declined the paid confirm: nothing to check against
    canvas_checked: bool = False  # placed shapes were verified against a live get_canvas read
    # A tool asked the user for input instead of generating (status needs_input, submitted false, e.g.
    # portrait-studio without a reference photo) and no generation was attempted this turn: the turn
    # waits for the user, nothing to check yet.
    awaiting_input: bool = False
    # #1067: paid jobs submitted this turn (ids returned by generate_image & co.) whose
    # wait_generation never reported a terminal result, e.g. the run hit budget:exhausted
    # between submit and wait. They are in flight, not missing, and must not be re-generated.
    pending: int = 0
    pending_ids: list = field(default_factory=list)
    # None denotes a generation check. Zero denotes an attempted export with no valid receipt.
    exported_artboards: Optional[int] = None
    artboard_exports: dict[str, ArtboardState] = field(default_factory=dict, repr=False)
    stale_export_ids: list[str] = field(default_factory=list)
    unavailable_export_ids: list[str] = field(default_factory=list)
    text_replacements: dict[str, TextReplacement] = field(default_factory=dict, repr=False)
    unverified_text_ids: list[str] = field(default_factory=list)
    planning_only: bool = False  # the user explicitly limited this turn to planning
    approved_export: Optional[SelfCheck] = field(default=None, repr=False)

    @property
    def from_native_export(self) -> bool:
        return self.exported_artboards is not None

    @property
    def has_native_export(self) -> bool:
        return self.from_native_export or self.approved_export is not None

    @property
    def export_frame_ids(self) -> list[str]:
        export = self.approved_export or self
        return list(export.artboard_exports)

    @property
    def deliverable_count(self) -> int:
        return self.generated if self.exported_artboards is None else self.exported_artboards

    @property
    def applies(self) -> bool:
        return self.goal is not None and not self.cancelled and not self.awaiting_input

    @property
    def primary_passed(self) -> bool:
        if not self.goal:
            return True
        return (self.deliverable_count >= self.goal.count and self.placed >= self.goal.count
                and not self.unverified_text_ids)

    @property
    def passed(self) -> bool:
        return self.primary_passed and (self.approved_export is None or self.approved_export.passed)

    @property
    def missing(self) -> int:
        if not self.goal:
            return 0
        return max(0, self.goal.count - min(self.deliverable_count, self.placed) - self.pending)

    @property
    def in_flight(self) -> bool:
        """Not passed yet, but every outstanding deliverable is already submitted and generating."""
        return (bool(self.goal) and not self.passed and self.pending > 0 and self.missing == 0
                and (self.approved_export is None or self.approved_export.passed))

    def to_dict(self) -> dict:
        if self.planning_only:
            return {"self_check": "skip", "reason": "planning_only"}
        if self.cancelled:
            return {"self_check": "skip", "reason": "user_cancelled"}
        if self.awaiting_input:
            return {"self_check": "skip", "reason": "awaiting_input"}
        if not self.goal:
            return {"self_check": "skip"}
        out = {"self_check": "pass" if self.passed else "pending" if self.in_flight else "fail",
               "kind": self.goal.kind,
               "expected": self.goal.count, "generated": self.generated, "placed": self.placed,
               "missing": self.missing, "placed_ids": list(self.placed_ids)}
        if self.exported_artboards is not None:
            out["exported_artboards"] = self.exported_artboards
        if self.approved_export is not None:
            out["approved_export"] = self.approved_export.to_dict()
        if self.stale_export_ids:
            out["stale_export_ids"] = list(self.stale_export_ids)
        if self.unavailable_export_ids:
            out["unavailable_export_ids"] = list(self.unavailable_export_ids)
        if self.unverified_text_ids:
            out["unverified_text_ids"] = list(self.unverified_text_ids)
        if self.pending:
            out["pending"] = self.pending
            out["pending_ids"] = list(self.pending_ids)
        return out


def _num(tok: str) -> int:
    tok = tok.strip().lower()
    if tok.isdigit():
        return int(tok)
    if tok in _EN_NUM:
        return _EN_NUM[tok]
    if tok in _CN_NUM:
        return _CN_NUM[tok]
    if len(tok) == 2 and tok[0] == "十" and tok[1] in _CN_NUM:
        return 10 + _CN_NUM[tok[1]]
    return 0


def parse_goal(text: str) -> Optional[Goal]:
    """Deliverable kind + count from the user's request. None for chat / Q&A (no check)."""
    t = text or ""
    if not _GEN_VERB.search(t):
        return None
    has_image = bool(re.search(_KINDS["image"][0], t) or re.search(rf"\b(?:{_KINDS['image'][1]})\b", t, re.I))
    has_video = bool(re.search(_KINDS["video"][0], t) or re.search(rf"\b(?:{_KINDS['video'][1]})\b", t, re.I))
    video_action = bool(_VIDEO_ACTION.search(t))
    for kind, (zh, en) in _KINDS.items():
        if kind == "video" and has_image and not video_action:
            continue  # e.g. "为一段视频做封面图" / "thumbnail for one video": deliverable is the image
        m = re.search(rf"({_ZH_COUNT})\s*[张張幅个個段条條组組]?\s*(?:{zh})", t)
        if m and _num(m.group(1)):
            return Goal(kind, _num(m.group(1)))
        m = re.search(rf"\b(\d+|a couple of|an?|one|two|three|four|five|six|seven|eight|nine|ten|several)\s+"
                      rf"(?:[\w-]+\s+){{0,3}}?(?:{en})\b", t, re.I)
        if m and _num(m.group(1)):
            return Goal(kind, _num(m.group(1)))
    if has_video and has_image:
        # "让选中的图动起来做成视频" -> video; "为一期原创视频做封面图" -> image
        return Goal("video", 1) if video_action else Goal("image", 1)
    if has_video:
        return Goal("video", 1)
    if has_image:
        return Goal("image", 1)
    return None


# Tool results that mean a generation was attempted this turn (paid tools + their wait_generation).
_ATTEMPT_TOOLS = frozenset({"wait_generation"})


def _attempt_tools() -> frozenset:
    from .guide import PAID_TOOLS
    return _ATTEMPT_TOOLS | PAID_TOOLS


def _quoted_or_generated(blocks: list[dict]) -> bool:
    """True when this turn already called quote_plan or a paid generate tool."""
    from .guide import PAID_TOOLS
    from .local_llm import _tool_base
    paid = set(PAID_TOOLS) | {"quote_plan", "wait_generation"}
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        if _tool_base(str(b.get("name") or "")) in paid:
            return True
    return False


def _has_delivery_attempt(blocks: list[dict]) -> bool:
    """Keep checking after a quote, an export, or any potential canvas write."""
    from .local_llm import _NON_CANVAS_WRITE_TOOLS, _tool_base

    for block in blocks or []:
        if not isinstance(block, dict) or block.get("type") not in ("tool_use", "tool_result"):
            continue
        name = _tool_base(str(block.get("name") or ""))
        if name and (name not in _NON_CANVAS_WRITE_TOOLS or name == "confirm_plan"):
            return True
    return False


def _latest_ask_answered(blocks: list[dict]) -> bool:
    """An earlier answer or a skipped choice does not resolve the newest question."""
    from .local_llm import _json_obj, _tool_base

    asks = [b for b in blocks or [] if isinstance(b, dict) and
            _tool_base(str(b.get("name") or "")) == "ask_user" and b.get("type") in ("tool_use", "tool_result")]
    latest_use = next((b for b in reversed(asks) if b["type"] == "tool_use"), None)
    for block in reversed(asks):
        if block is latest_use:
            break
        if latest_use is not None and block.get("id") != latest_use.get("id"):
            continue
        result = _json_obj(str(block.get("text") or "")) or {}
        return block.get("status") == "success" and result.get("status") == "answered" and not result.get("skipped")
    return False


def _asks_for_required_input(blocks: list[dict]) -> bool:
    """Assistant text (or an ask_user prompt) is requesting the user to provide input material."""
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        chunks = []
        if b.get("type") == "text":
            chunks.append(str(b.get("text") or ""))
        name = str(b.get("name") or "")
        if b.get("type") == "tool_use" and name.endswith("ask_user"):
            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            chunks.append(str(inp.get("prompt") or ""))
            for q in inp.get("questions") or []:
                if isinstance(q, dict):
                    chunks.append(str(q.get("prompt") or ""))
        for chunk in chunks:
            if chunk and _INPUT_REQUEST.search(chunk):
                return True
    return False


def _local_export_url(url: object) -> bool:
    if not isinstance(url, str) or not url.startswith("/api/view?"):
        return False
    try:
        parts = urlsplit(url)
        query = parse_qs(parts.query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
    except ValueError:
        return False
    if parts.path != "/api/view" or parts.fragment or set(query) != {"filename", "subfolder", "type"}:
        return False
    if query["subfolder"] != ["comfyart"] or query["type"] != ["input"] or len(query["filename"]) != 1:
        return False
    name = query["filename"][0]
    return name.lower().endswith(".png") and not name.startswith(".") and not any(
        char in "/\\" or ord(char) < 32 or ord(char) == 127 for char in name
    )


def valid_content_revision(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _artboard_exports(
    blocks: list[dict], *, approved_only: bool = False, current_review: Optional[ReviewFrames] = None,
    ordinary_frames: AbstractSet[str] = frozenset(),
) -> Optional[dict[str, ArtboardState]]:
    """Match verified PNG receipts to the latest explicit export for each frame."""
    from .local_llm import _json_obj, _tool_base

    attempted = False
    requests: dict[str, tuple[str, int, int, bool]] = {}
    latest: dict[str, str] = {}
    exported: dict[str, ArtboardState] = {}
    for b in blocks:
        if not isinstance(b, dict) or _tool_base(str(b.get("name") or "")) != "export_artboard":
            continue
        kind = b.get("type")
        if kind not in ("tool_use", "tool_result"):
            continue
        attempted = True
        cid = b.get("id") if isinstance(b.get("id"), str) else ""
        if kind == "tool_use":
            args = b.get("input") if isinstance(b.get("input"), dict) else {}
            frame, w, h = args.get("id"), args.get("width"), args.get("height")
            if not isinstance(frame, str) or not frame.startswith("shape:") or len(frame) <= len("shape:"):
                continue
            needs_review = approved_only and frame not in ordinary_frames
            if needs_review:
                # The protected MCP route validates the answered binding, frame and saved bytes.
                # A result for a normal export, including a preview of the chosen frame, cannot attest to that.
                binding = args.get("reviewed_artboard")
                if (not isinstance(binding, dict) or binding.keys() != {"ask_id", "question_id"}
                        or not all(isinstance(value, str) and value for value in binding.values())):
                    continue
                if (current_review is not None
                        and current_review.get((binding["ask_id"], binding["question_id"])) != frame):
                    continue
            latest[frame] = cid
            exported.pop(frame, None)
            if cid and type(w) is int and type(h) is int and w > 0 and h > 0:
                requests[cid] = (frame, w, h, needs_review)
            continue
        if cid not in requests:
            continue
        frame, w, h, needs_review = requests.pop(cid)
        if b.get("status") != "success":
            continue
        data = _json_obj(str(b.get("text") or "")) or {}
        revision = data.get("content_revision")
        if (latest.get(frame) == cid and data.get("id") == frame and data.get("status") == "done"
                and data.get("format") == "png" and type(data.get("width")) is int and type(data.get("height")) is int
                and (data["width"], data["height"]) == (w, h)
                and (valid_content_revision(revision) or not needs_review and "content_revision" not in data)
                and isinstance(data.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", data["sha256"])
                and _local_export_url(data.get("url"))):
            exported[frame] = ArtboardState((w, h), revision, (data["url"], data["sha256"]))
    return exported if attempted else None


def _named_export_frames(text: str) -> set[str]:
    """Read explicit frame IDs from the target list of each export instruction."""
    frames = set()
    for directive in _EXPORT_REQUEST.finditer(text):
        subject = directive.group("subject")
        # A Chinese 把/将 instruction can include an earlier reference action.
        target = _EXPORT_SUBJECT_JOIN.split(subject)[-1] if subject else text[directive.end():]
        frames.update(_named_frames_in_target(target))
    return frames


def _named_frames_in_target(target: str) -> set[str]:
    separator = _EXPORT_TARGET_END.search(target)
    end = separator.start() if separator else len(target)
    noun = _EXPORT_ARTBOARD_NOUN.search(target, 0, end)
    # Start at the target noun. A later source artboard is not a list item.
    item = _FIRST_EXPORT_FRAME.match(target, noun.end()) if noun else None
    frames = set()
    while item:
        frames.add(item.group(1))
        item = _NEXT_EXPORT_FRAME.match(target, item.end())
    return frames


def _delivery_ids(frame_ids: list[str], required: set[str], count: int) -> list[str]:
    if not required:
        return frame_ids
    named = [frame for frame in frame_ids if frame in required]
    unlisted = [frame for frame in frame_ids if frame not in required]
    return named + unlisted[:count - len(required)]


def _export_clauses(text: str) -> list[str]:
    """Keep delivery wording separate from the source and edit instructions."""
    clauses = []
    for sentence in _SENTENCE_END.split(text):
        directives = list(_EXPORT_REQUEST.finditer(sentence))
        for index, directive in enumerate(directives):
            subject = _EXPORT_SUBJECT_JOIN.split(directive.group("subject") or "")[-1]
            end = directives[index + 1].start() if index + 1 < len(directives) else len(sentence)
            suffix = _EXPORT_REFERENCE_TAIL.split(sentence[directive.end():end], maxsplit=1)[0]
            clauses.append(f"{subject} {suffix}")
        if approved_delivery := _APPROVED_ARTBOARD_DELIVERY.match(sentence):
            clauses.append(_EXPORT_REFERENCE_TAIL.split(approved_delivery.group(), maxsplit=1)[0])
        else:
            clauses.extend(_EXPORT_REFERENCE_TAIL.split(match.group(), maxsplit=1)[0]
                           for match in _NATIVE_PNG_DELIVERY.finditer(sentence)
                           if not _APPROVED_ARTBOARD_TARGET.search(match.group()))
    return clauses


def _export_counts(clause: str, *patterns: re.Pattern) -> list[int]:
    return [_num(match.group(1) or match.group(2)) for pattern in patterns for match in pattern.finditer(clause)]


def _requested_text_replacements(text: str) -> tuple[dict[str, TextReplacement], str]:
    """Extract direct replacements and keep their quoted copy out of export parsing."""
    replacements = {}
    clauses = []
    start = 0
    separators = [token.start() for token in _TEXT_EDIT_TOKENS.finditer(text) if token.lastgroup == "separator"]
    for end in [*separators, len(text)]:
        clause = text[start:end]
        if match := _TEXT_EDIT_ZH.match(clause) or _TEXT_EDIT_EN.match(clause):
            replacements[match["shape_id"]] = TextReplacement(match["new_text"][1:-1], match.groupdict().get("frame_id"))
            clause = _TEXT_LITERALS.sub(" ", match[0]) + clause[match.end():]
        clauses.append(clause + text[end:end + 1])
        start = end + 1
    return replacements, "".join(clauses)


def _specified_native_exports(
    raw: str, clauses: list[tuple[str, str]], required: set[str], blocks: list[dict],
    review_frames: Optional[Callable[[], Optional[ReviewFrames]]] = None,
) -> tuple[Optional[Goal], dict[str, ArtboardState], set[str]]:
    approved_clauses = [raw_clause for raw_clause, clause in clauses if _APPROVED_ARTBOARD_TARGET.search(clause)]
    approved_only = bool(approved_clauses)
    request = _EXPORT_DIMENSIONS.sub(" ", _CANVAS_REFERENCE.sub(" ", raw))
    output_specs = _INPUT_SPEC_PHRASE.sub(" ", request)
    if _OTHER_EXPORT.search(output_specs) or any(float(scale) != 1 for scale in _EXPORT_SCALE.findall(output_specs)):
        return None, {}, set()
    counts = [count for _, clause in clauses
              for count in _export_counts(_EXPORT_DIMENSIONS.sub(" ", clause), _ARTBOARD_COUNT, _PNG_COUNT,
                                          _APPROVED_ARTBOARD_COUNT)]
    if 0 in counts:
        return None, {}, set()
    # A separately requested design still needs its own outputs. Source and
    # editing clauses cannot impose an image count on an export-only turn.
    designs = []
    for sentence in _SENTENCE_END.split(request):
        for clause in re.split(r"[，,]", sentence):
            if action := _DESIGN_ACTION.match(clause):
                target = clause[action.end():].lstrip()
                for pattern in (_ARTBOARD_COUNT, _DESIGN_OUTPUT_COUNT):
                    if item := pattern.match(target):
                        designs.append(_num(item.group(1) or item.group(2)))
            elif not counts and (action := _SELECT_ARTBOARDS.match(clause)):
                if item := _ARTBOARD_COUNT.match(clause[action.end():].lstrip()):
                    designs.append(_num(item.group(1) or item.group(2)))
    reviewed_frames = set()
    ordinary_frames_allowed = approved_only
    for clause in approved_clauses:
        reviews = list(_APPROVED_ARTBOARD_TARGET.finditer(clause))
        noun = _EXPORT_ARTBOARD_NOUN.search(clause)
        targets = [_named_frames_in_target(clause[review.start():]) for review in reviews]
        reviewed_frames.update(*targets)
        # Do not relax approval for coordinated targets or an anonymous review.
        ordinary_frames_allowed &= (len(reviews) == 1 and noun is not None
                                    and reviews[0].start() <= noun.start() < reviews[0].end()
                                    and bool(targets[0]))
    required = required | reviewed_frames
    if ordinary_frames_allowed:
        required.update(*(_named_frames_in_target(clause) for clause, _ in clauses))
    ordinary_frames = required - reviewed_frames if ordinary_frames_allowed else frozenset()
    expected = max(1, len(required), *counts, *designs)
    current_review = review_frames() if approved_only and review_frames else None
    exports = _artboard_exports(blocks, approved_only=approved_only, current_review=current_review,
                                ordinary_frames=ordinary_frames) or {}
    dimensions: set[tuple[int, int]] = set()
    named_sizes: dict[str, set[tuple[int, int]]] = {}
    for raw_clause, clause in clauses:
        sizes = {(int(w), int(h)) for w, h in _EXPORT_DIMENSIONS.findall(clause)}
        dimensions.update(sizes)
        # One explicit size can apply to the named targets in its own
        # instruction. Multiple sizes in one clause are not positional.
        if len(sizes) == 1:
            for frame in _named_frames_in_target(raw_clause) & required:
                named_sizes.setdefault(frame, set()).update(sizes)
    shared_size = dimensions if len(dimensions) == 1 else set()
    exports = {frame: state for frame, state in exports.items()
               if not (sizes := named_sizes.get(frame, shared_size)) or sizes == {state.size}}
    return Goal("image", expected), exports, required


def _mixed_delivery_scopes(raw: str) -> tuple[Optional[Goal], list[tuple[str, str]]]:
    """Find an affirmative generation instruction and its separate approved export clauses."""
    phrases = [phrase for sentence in _SENTENCE_END.split(_TEXT_LITERALS.sub(" ", raw))
               for phrase in _DELIVERY_JOIN.split(sentence)]
    approved = [(clause, target) for phrase in phrases for clause in _export_clauses(phrase)
                if _APPROVED_ARTBOARD_TARGET.search(target := _CANVAS_REFERENCE.sub(" ", clause))]
    if not approved:
        return None, []
    for phrase in phrases:
        if _EXPORT_REQUEST.match(phrase) or _APPROVED_ARTBOARD_DELIVERY.match(phrase):
            continue
        source = _CANVAS_REFERENCE.sub(" ", phrase)
        for match in _NEW_IMAGE.finditer(source):
            prefix = source[:match.start()]
            if _NO_GENERATION.search(prefix) or _NO_GENERATION_LIST.search(prefix):
                continue
            if goal := parse_goal(source[match.start():]):
                return goal, approved
    return None, []


def _native_exports(
    goal_text: str, goal: Optional[Goal], blocks: list[dict],
    review_frames: Optional[Callable[[], Optional[ReviewFrames]]] = None,
) -> tuple[Optional[Goal], dict[str, ArtboardState], set[str]]:
    from .local_llm import _json_obj, _tool_base

    raw = goal_text or ""
    # Canvas IDs are opaque. Their incidental digits and letters cannot set dimensions or scale.
    text = _CANVAS_REFERENCE.sub(" ", raw)
    if _quoted_or_generated(blocks) or any(
        not (_NO_GENERATION.search(prefix) or _NO_GENERATION_LIST.search(prefix))
        for prefix in (text[:match.start()] for match in _NEW_IMAGE.finditer(text))
    ):
        return None, {}, set()
    raw_clauses = _export_clauses(raw)
    clauses = [(raw_clause, clause) for raw_clause in raw_clauses
               if _EXPORT_TARGET.search(clause := _CANVAS_REFERENCE.sub(" ", raw_clause))]
    if clauses:
        return _specified_native_exports(raw, clauses, _named_export_frames(raw), blocks, review_frames)

    exports = _artboard_exports(blocks) if goal and goal.kind == "image" else None
    if not exports:
        return None, {}, set()
    # An ordinary design request can deliver a board authored in this run. Exporting a pre-existing
    # board by itself only counts when the user requested that export.
    authored = {
        data.get("id") for block in blocks if isinstance(block, dict) and block.get("type") == "tool_result"
        and block.get("status") == "success" and _tool_base(str(block.get("name") or "")) == "create_frame"
        and (data := _json_obj(str(block.get("text") or ""))) and isinstance(data.get("id"), str)
    }
    current = {frame: size for frame, size in exports.items() if frame in authored}
    return (goal, current, set()) if current else (None, {}, set())


def _check_native_exports(
    native_goal: Goal, exports: dict[str, ArtboardState], required: set[str],
    text_replacements: dict[str, TextReplacement], canvas_artboards: Optional[dict[str, tuple[int, int]]],
    canvas_export_revisions: Optional[dict[str, ArtboardState]], verified_text_ids: Optional[set[str]],
    unavailable_export_ids: Optional[set[str]],
) -> SelfCheck:
    live_sizes = canvas_artboards or {}
    live_revisions = canvas_export_revisions or {}
    live_ids = []
    stale_ids = []
    unavailable_ids = []
    missing_files = unavailable_export_ids or set()
    for frame, exported_state in exports.items():
        if exported_state.content_revision is None:
            # Old clients and saved runs carry only a dimension receipt.
            if canvas_export_revisions is None and live_sizes.get(frame) == exported_state.size:
                live_ids.append(frame)
            continue
        current = live_revisions.get(frame)
        if current == exported_state:
            (unavailable_ids if frame in missing_files else live_ids).append(frame)
        elif current and current.size == exported_state.size:
            stale_ids.append(frame)
    exported = _delivery_ids(list(exports), required, native_goal.count)
    verified = verified_text_ids or set()
    sc = SelfCheck(native_goal, exported_artboards=len(exported),
                   canvas_checked=canvas_artboards is not None or canvas_export_revisions is not None,
                   artboard_exports=exports,
                   stale_export_ids=_delivery_ids(stale_ids, required, native_goal.count),
                   unavailable_export_ids=_delivery_ids(unavailable_ids, required, native_goal.count),
                   text_replacements=text_replacements,
                   unverified_text_ids=[sid for sid in text_replacements if sid not in verified])
    sc.placed_ids = _delivery_ids(live_ids, required, native_goal.count)
    sc.placed = len(sc.placed_ids)
    return sc


def check(goal_text: str, blocks: list[dict], canvas_ids: Optional[set] = None, *,
          canvas_artboards: Optional[dict[str, tuple[int, int]]] = None,
          canvas_export_revisions: Optional[dict[str, ArtboardState]] = None,
          verified_text_ids: Optional[set[str]] = None,
          unavailable_export_ids: Optional[set[str]] = None,
          review_frames: Optional[Callable[[], Optional[ReviewFrames]]] = None) -> SelfCheck:
    """Count successful generations and shapes placed on the canvas (from tool results). When
    `canvas_ids` is given, a placed shape must also still exist on the canvas."""
    from .local_llm import _SHAPE_TYPE, _json_obj, _shape_ids, _tool_base, turn_result_from_blocks
    planning_only = _PLANNING_ONLY.search(goal_text or "")
    waiting = not planning_only and _WAIT_FOR_ANSWER.search(goal_text or "")
    if (planning_only or waiting) and not _has_delivery_attempt(blocks):
        if planning_only:
            return SelfCheck(None, planning_only=True)
        if not _latest_ask_answered(blocks):
            return SelfCheck(None, awaiting_input=True)
    goal = parse_goal(goal_text)
    text_replacements, export_intent = _requested_text_replacements(goal_text or "")
    # Quoted copy can mention an export, but should not create another export instruction.
    export_intent = _TEXT_LITERALS.sub(lambda literal: _QUOTED_EXPORT_VERB.sub(" ", literal[0]), export_intent)
    export_goal = parse_goal(export_intent) if text_replacements else goal
    mixed_goal, mixed_clauses = _mixed_delivery_scopes(export_intent)
    approved_export = None
    if mixed_goal:
        approved_text = " ".join(clause for clause, _ in mixed_clauses)
        named = set().union(*(_named_frames_in_target(clause) for clause, _ in mixed_clauses))
        native_goal, exports, required = _specified_native_exports(approved_text, mixed_clauses, named,
                                                                   blocks, review_frames)
    else:
        native_goal, exports, required = _native_exports(export_intent, export_goal, blocks or [], review_frames)
    if native_goal:
        approved_export = _check_native_exports(native_goal, exports, required, text_replacements, canvas_artboards,
                                               canvas_export_revisions, verified_text_ids, unavailable_export_ids)
        if mixed_goal is None:
            return approved_export
        goal = mixed_goal
    if goal:
        planned = confirmed_plan_count(blocks, goal.kind)
        if planned > goal.count:
            # #1067: a confirmed quote_plan is the turn's deliverable list (agent_plan skills ask
            # "设计一套…" with no number; the plan then fixes 3 boards).
            goal = Goal(goal.kind, planned)
    sc = SelfCheck(goal, approved_export=approved_export)
    if not goal:
        return sc
    generated = 0
    text_out = 0
    asked_input = attempted = False
    attempt_tools = _attempt_tools()
    submitted: list[str] = []   # job/shape ids from paid submits of the goal kind, in order
    for b in blocks or []:
        if not isinstance(b, dict) or b.get("type") != "tool_result":
            continue
        name = _tool_base(str(b.get("name") or ""))
        data = _json_obj(str(b.get("text") or ""))
        if (name != "wait_generation" and name in attempt_tools and _SHAPE_TYPE.get(name) == goal.kind
                and b.get("status") not in ("error", "cancelled") and isinstance(data, dict)
                and not data.get("cancelled") and data.get("status") not in ("error", "declined", "cancelled")):
            for sid in data.get("ids") or []:
                if sid and str(sid) not in submitted:
                    submitted.append(str(sid))
        if name == "wait_generation":
            results = data.get("results") if isinstance(data, dict) else None
            if not isinstance(results, list) and b.get("status") in ("error", "cancelled"):
                submitted.clear()  # the wait itself failed: nothing is known to be in flight
            for r in results if isinstance(results, list) else []:
                if not isinstance(r, dict) or r.get("status") == "running":
                    continue
                rid = str(r.get("id") or "")
                done_ids = [rid] if rid else []
                done_ids += [str(x) for x in _shape_ids(r.get("shapes"))]
                hit = [i for i in dict.fromkeys(done_ids) if i in submitted]
                if hit:
                    for i in hit:
                        submitted.remove(i)
                elif submitted:
                    submitted.pop(0)  # a terminal result without a matching id settles the oldest job
        if isinstance(data, dict) and name != "wait_generation" and \
                (data.get("cancelled") is True or data.get("status") == "declined"):
            sc.cancelled = True
        if isinstance(data, dict) and data.get("status") == "needs_input" and data.get("submitted") is False:
            asked_input = True
            continue
        if name in attempt_tools:
            attempted = True  # a generation was submitted (or errored) this turn: the check applies
        if b.get("status") in ("error", "cancelled"):
            continue
        if not isinstance(data, dict):
            continue
        if name == "wait_generation":
            for r in data.get("results") or []:
                if isinstance(r, dict) and not r.get("error") and not r.get("cancelled") and \
                        r.get("status") not in ("error", "declined", "cancelled", "running"):
                    generated += max(1, len(_shape_ids(r.get("shapes"))))  # one job may hold N outputs
        elif name == "add_text" and goal.kind == "text" and data.get("id"):
            text_out += 1
    rec = turn_result_from_blocks(blocks) or {"shapes": [], "failures": []}
    want = {"image": {"image"}, "video": {"video"}, "text": {"text"}}[goal.kind]
    # portrait_studio_redo is in _SHAPE_TYPE as "image", so a redo's wait_generation
    # node is already typed as an image here. Do not count a generic "shape" as an
    # image (other skills / no skill must still fail when nothing is on the canvas).
    ids = [s["id"] for s in rec["shapes"] if s.get("type") in want]
    if canvas_ids is not None:
        ids = [i for i in ids if i in canvas_ids]
        sc.canvas_checked = True
    sc.placed_ids = ids
    sc.placed = len(ids)
    sc.generated = text_out if goal.kind == "text" else generated
    sc.failures = rec["failures"]
    # Waiting for the user only when nothing was submitted this turn; a submit that produced too few
    # results, or a generation call that errored, still fails the check.
    sc.awaiting_input = asked_input and not attempted
    # #1072: a $0 waiting turn that only asks the user to upload/provide required
    # input (0 quote_plan, 0 generate_*) must not report "要 1 张图，已生成 0 张".
    if not sc.awaiting_input and not attempted and not _quoted_or_generated(blocks) and _asks_for_required_input(blocks):
        sc.awaiting_input = True
    still = [i for i in submitted if i not in ids]
    sc.pending_ids = still
    sc.pending = len(still)
    return sc


def confirmed_plan_count(blocks: list[dict], kind: str) -> int:
    """#1067: paid steps of the goal kind in the turn's last confirmed quote_plan (0 when none).

    The plan is confirmed when its tool_result reports start/ok without a cancel. Steps are the
    tool_use ``steps[].tool`` entries that produce the goal kind (generate_image -> image)."""
    from .local_llm import _SHAPE_TYPE, _json_obj, _tool_base
    uses: dict[str, dict] = {}
    count = 0
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "tool_use" and _tool_base(str(b.get("name") or "")) == "quote_plan":
            uses[str(b.get("id") or "")] = b.get("input") if isinstance(b.get("input"), dict) else {}
            continue
        if b.get("type") != "tool_result" or _tool_base(str(b.get("name") or "")) != "quote_plan":
            continue
        if b.get("status") in ("error", "cancelled"):
            continue
        data = _json_obj(str(b.get("text") or ""))
        if not isinstance(data, dict) or data.get("cancelled") or data.get("start") is False \
                or not (data.get("start") or data.get("ok")):
            continue
        plan = uses.get(str(b.get("id") or "")) or (list(uses.values())[-1] if uses else {})
        n = 0
        for step in plan.get("steps") or []:
            if not isinstance(step, dict):
                continue
            if _SHAPE_TYPE.get(_tool_base(str(step.get("tool") or ""))) != kind:
                continue
            args = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
            try:
                n += max(1, int(args.get("count") or 1))
            except (TypeError, ValueError):
                n += 1
        count = n or count
    return count


_MISSING_TEXT = {
    "zh": "目标核对未通过：要 {exp} {unit}{kind}，已生成 {gen} {unit}，画布上 {placed} {unit}，缺 {miss} {unit}。已生成的部分保留在画布上。",
    "en": "Goal check failed: {exp} {kind} requested, {gen} generated, {placed} on the canvas, {miss} missing. "
          "What was generated is kept on the canvas.",
}
_KIND_LABEL = {"zh": {"image": "图", "video": "视频", "text": "文案"},
               "en": {"image": "image(s)", "video": "video(s)", "text": "text item(s)"}}
_FAIL_TEXT = {"zh": "失败原因：{r}", "en": "Failure reason: {r}"}


_PENDING_TEXT = {
    "zh": "目标核对：要 {exp} {unit}{kind}，已提交 {sub} {unit}，其中 {pending} {unit}仍在生成，生成好后会自动出现在画布上，不会重复扣费。",
    "en": "Goal check: {exp} {kind} requested, {sub} submitted, {pending} still generating; they will appear on "
          "the canvas when ready, with no extra charge.",
}
_PENDING_SUFFIX = {"zh": "另有 {pending} {unit}已提交仍在生成。", "en": "{pending} more submitted and still generating."}


def missing_note(sc: SelfCheck, lang: str) -> str:
    notes = [] if sc.primary_passed else [_primary_missing_note(sc, lang)]
    if sc.approved_export is not None and not sc.approved_export.passed:
        notes.append(_primary_missing_note(sc.approved_export, lang))
    return " ".join(notes) if notes else _primary_missing_note(sc, lang)


def _primary_missing_note(sc: SelfCheck, lang: str) -> str:
    lk = "zh" if lang == "zh" else "en"
    assert sc.goal
    if sc.from_native_export:
        if lk == "zh":
            text_note = "未核实指定的文字修改。" if sc.unverified_text_ids else ""
            if text_note and not sc.missing:
                return f"已核实 {sc.placed} 张 PNG。" + text_note
            note = f"画板导出核对未通过。已核实 {sc.placed} 张，仍缺 {sc.missing} 张。"
            return note + text_note + ("请重新导出已修改的画板。" if sc.stale_export_ids else "")
        text_note = " The requested text changes could not be verified." if sc.unverified_text_ids else ""
        if text_note and not sc.missing:
            return f"Verified {sc.placed} PNG exports." + text_note
        note = f"Artboard export check incomplete. Verified {sc.placed}, still missing {sc.missing}."
        return note + text_note + (" Export the changed artboards again." if sc.stale_export_ids else "")
    unit = {"image": "张", "video": "段", "text": "条"}[sc.goal.kind]
    if sc.in_flight:
        return _PENDING_TEXT[lk].format(exp=sc.goal.count, kind=_KIND_LABEL[lk][sc.goal.kind], unit=unit,
                                        sub=min(sc.generated, sc.placed) + sc.pending, pending=sc.pending)
    text = _MISSING_TEXT[lk].format(exp=sc.goal.count, kind=_KIND_LABEL[lk][sc.goal.kind], unit=unit,
                                    gen=sc.generated, placed=sc.placed, miss=sc.missing)
    if sc.pending:
        text += " " + _PENDING_SUFFIX[lk].format(pending=sc.pending, unit=unit)
    if sc.failures:
        text += " " + _FAIL_TEXT[lk].format(r="; ".join(str(f.get("reason") or "") for f in sc.failures[:3]))
    return text


_STEP_LIST = (("已完成：", "已做步骤："), ("Done so far:", "Steps taken:"))


def scrub_done_claims(text: str) -> str:
    """Remove '完成 / Done' claims from a reply whose goal check failed (no 完成 / Done may remain)."""
    for a, b in _STEP_LIST:
        text = text.replace(a, b)
    text = _DONE_CLAIM.sub(lambda m: "尚未全部交付" if re.search(r"[\u4e00-\u9fff]", m.group(0))
                           else "not fully delivered", text)
    # truthful negations ("仍未完成" / "not done") stay; any other 完成 is a claim
    return re.sub(r"(?<![未没])完成", "交付", text)


def apply_to_blocks(goal_text: str, blocks: list[dict], lang: str,
                    canvas_ids: Optional[set] = None, *, note: bool = True) -> tuple[list[dict], dict]:
    """Turn-level gate (all providers): on fail, rewrite done-claims and append the missing note
    (note=False when the turn error already carries it)."""
    sc = check(goal_text, blocks, canvas_ids)
    if not sc.applies or sc.passed:
        return blocks, sc.to_dict()
    if sc.in_flight:
        out = list(blocks)
        if note:
            out.append({"type": "notice", "level": "info", "text": missing_note(sc, lang),
                        "self_check": sc.to_dict()})
        return out, sc.to_dict()
    out = [({**b, "text": scrub_done_claims(str(b.get("text") or ""))} if b.get("type") == "text" else b)
           for b in blocks]
    if note:
        out.append({"type": "notice", "level": "warn", "text": missing_note(sc, lang),
                    "self_check": sc.to_dict()})
    return out, sc.to_dict()
