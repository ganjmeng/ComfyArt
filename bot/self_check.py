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
    "image": (r"张|幅|封面图|封面|缩略图|图|图片|图像|海[报報]|插画|照片",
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
_GEN_VERB = re.compile(r"生成|画|做|出图|出一|出两|出几|制作|创作|设计|generate|create|make|draw|render|design|produce|写", re.I)
_ZH_EXPORT = r"[导導匯]出"
_ZH_PROOFREAD = r"(?:[复複覆]核|校[对對])"
_ZH_ARTBOARD = r"[画畫]板"
_ZH_COUNT = r"(?:\d+|[一两兩二三四五六七八九十]{1,2})"
_ZH_EXPORT_LAYOUT = (
    r"(?:按(?:照)?|依(?:[照据據])?)\s*(?:[\w-]{1,24}的\s*)?"
    r"(?:比例|版式|尺寸|[规規]格)(?:[计計][划劃畫]|方案|要求)?\s*"
)
_EXPORT_REQUEST = re.compile(
    r"(?:^|[，,。.!?；;\n]|[并並]|然[后後]|最[后後]|\b(?:and|then)\s+)\s*"
    rf"(?:(?:完成|[调調]整|修改|[编編][辑輯]|[处處]理|[审審][图圖]|[检檢]查|核[对對]|{_ZH_PROOFREAD})[后後]\s*)?"
    r"(?:(?:[请請]|麻[烦煩])?(?:[帮幫]我|[给給]我)\s*|(?:[请請]|麻[烦煩])\s*"
    r"|(?:(?:can|could|would) you\s+)?please\s+|(?:can|could|would) you\s+)?"
    r"(?:(?:使用|[调調]用|用)\s*`?export_artboard`?\s*|(?:use|call)\s+`?export_artboard`?\s+(?:to\s+)?)?"
    rf"(?:(?:{_ZH_EXPORT_LAYOUT})?(?:再\s*)?[先只]?(?:[单單][独獨]\s*)?{_ZH_EXPORT}"
    r"(?!\s*(?:成功|完成|失[败敗])\s*(?:之[后後]|以[后後]|[后後时時]|再|[，,。.!?！？；;\n]|$))"
    rf"|(?P<subject>[把将將][^，。！？；\n]{{1,320}}?){_ZH_EXPORT}|(?:only\s+)?export\b)",
    re.I,
)
_EXPORT_TARGET = re.compile(rf"{_ZH_ARTBOARD}|\bartboards?\b|(?<![a-z])pngs?(?![a-z0-9])", re.I)
_ARTBOARD_LABEL = rf"(?:{_ZH_ARTBOARD}|\bartboards?\b)\s*[:：]?\s*"
_SHAPE_ID = r"shape:[A-Za-z0-9_-]+"
_ARTBOARD_ID = rf"`?({_SHAPE_ID})`?"
_TEXT_LITERAL = r"""(?:«[^«»]*»|「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|"[^"]*"|(?<![A-Za-z0-9_])'[^']*'(?![A-Za-z0-9_]))"""
_TEXT_LITERALS = re.compile(_TEXT_LITERAL)
# A quoted example or an old spelling in a brief is not a required title.
_TITLE_ASSIGNMENT = re.compile(
    r"(?:^|[，,。.!?！？；;\n])\s*(?:(?:补充描述|Additional Details)[:：]\s*)?"
    r"(?:[请請]?\s*(?:[主副]?[标標][题題]|文案)\s*(?:[写寫]成?|[为為]|是|[:：])"
    r"|(?:the\s+)?(?:title|headline|subtitle)\s*(?:reads|is|:))\s*$", re.I,
)
_TITLE_END = re.compile(r"[ \t]*(?:[。！？.!?；;\n]|$|[，,](?!\s*(?:或|或者|还可以|or\b|alternatively\b)))", re.I)
_TEXT_EDIT_TOKENS = re.compile(rf"{_TEXT_LITERAL}|(?P<separator>[，,。.!?！？；;\n])")
_TEXT_EDIT_ID = rf"`?(?P<shape_id>{_SHAPE_ID})`?"
_TEXT_EDIT_ZH = re.compile(
    r"\s*(?:[请請]|麻[烦煩])?\s*[把将將]\s*"
    rf"(?:(?:[^«「『“‘\"'，,。.!?！？；;\n]{{0,100}}?){_ZH_ARTBOARD}\s*`?(?P<frame_id>{_SHAPE_ID})`?\s*[内內中上]的?\s*)?"
    rf"(?:可[编編][辑輯])?文字(?:[图圖][层層]|形[状狀])?\s*{_TEXT_EDIT_ID}\s*(?:[从從]\s*{_TEXT_LITERAL}\s*)?"
    rf"(?:改成|改[为為]|替[换換]成|替[换換][为為])\s*(?P<new_text>{_TEXT_LITERAL})",
)
_TEXT_EDIT_EN = re.compile(
    r"\s*(?:please\s+)?(?:change|replace|set)\s+(?:the\s+)?(?:editable\s+)?text\s+"
    rf"(?:(?:shape|layer)\s+)?(?:of\s+)?{_TEXT_EDIT_ID}\s*"
    rf"(?:(?:from\s+)?{_TEXT_LITERAL}\s*)?(?:to|with)\s*(?P<new_text>{_TEXT_LITERAL})",
    re.I,
)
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
_APPROVED_ARTBOARD = (
    r"(?:已?[获獲]批|已批准|已通[过過][审審]核|[审審]核通[过過]|[审審][图圖]通[过過]|[获獲][选選])(?:的)?\s*(?:原生|可[编編][辑輯])?\s*[画畫]板"
    r"|\b(?:approved|reviewed)\s+(?:[a-z][\w-]*\s+){0,2}artboards?\b"
)
_APPROVED_ARTBOARD_TARGET = re.compile(_APPROVED_ARTBOARD, re.I)
_APPROVED_ARTBOARD_DELIVERY = re.compile(
    r"^\s*(?:(?:[请請]\s*)?只?交付|(?:please\s+)?(?:only\s+)?deliver\b)"
    rf"[^，,]{{0,60}}?(?:{_APPROVED_ARTBOARD})[^，,]*",
    re.I,
)
_APPROVED_ARTBOARD_COUNT = re.compile(
    r"(?:(\d+|[一两兩二三四五六七八九十]{1,2})\s*(?:[个個]|[张張])?\s*(?:的)?\s*"
    r"|\b(one|two|three|four|five|six|seven|eight|nine|ten|several)\s+)"
    rf"(?=(?:{_APPROVED_ARTBOARD}))",
    re.I,
)
_NATIVE_PNG_DELIVERY = re.compile(
    rf"(?:交付|\bdeliver\b)[^。.!?！？；;\n]{{0,60}}?(?:{_ZH_ARTBOARD}|\bartboards?\b)"
    r"[^。.!?！？；;\n]{0,36}?(?<![a-z])pngs?(?![a-z0-9])",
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
_LAYOUT_NOUN = re.compile(r"海报|封面|缩略图|\b(?:poster|cover|thumbnail)\b", re.I)
_DESIGN_OUTPUT_COUNT = re.compile(
    rf"({_ZH_COUNT})\s*[张張幅个個份]?\s*(?:(?:[独獨]立|新的?|可[编編][辑輯])\s*)*"
    r"(?:海[报報]|封面|[缩縮]略[图圖]|插[画畫]|[终終]稿|成品|[图圖]像|[图圖]片)"
    r"(?!\s*(?:[图圖]?[层層]|引用|[参參]考|[摆擺]放|位置))"
    r"|\b(\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|several)\s+"
    r"(?:(?:new|separate|editable|finished|final)\s+)*(?:images?|posters?|covers?|thumbnails?|illustrations?|renders?)\b"
    r"(?![\s-]+(?:placements?|layers?|references?|sources?|positions?)\b)",
    re.I,
)
_SELECT_ARTBOARDS = re.compile(
    r"^\s*(?:(?:[请請]|[帮幫]我)\s*)?(?:[选選][择擇]|[选選]中)|^\s*(?:please\s+)?(?:select|choose)\b",
    re.I,
)
_EXPORT_SCOPE = rf"整[张張个個][画畫]布|整[页頁]|(?:全部|所有){_ZH_ARTBOARD}|\b(?:entire|whole)\s+(?:canvas|page)\b|\ball artboards\b"
_INSPECT_SCOPE = re.compile(
    rf"(?:核[对對]|[检檢]查|查看|\b(?:check|inspect|review)\s+(?:the\s+)?)\s*(?:{_EXPORT_SCOPE})",
    re.I,
)
_OTHER_EXPORT = re.compile(
    r"(?<![a-z])(?:jpe?g|pdf|svg|pptx?|webp|gif)(?![a-z0-9])"
    rf"|{_EXPORT_SCOPE}",
    re.I,
)
_CANVAS_REFERENCE = re.compile(r"(?<![A-Za-z0-9_])(?:shape|asset|page):[A-Za-z0-9_-]+")
_EXPORT_DIMENSIONS = re.compile(r"(?<![\d.])(\d+)\s*[×x]\s*(\d+)(?![\d.])", re.I)
_GEN_GEOMETRY = re.compile(
    r"(?<![\d.])\d+(?:\s*(?:[×x]|\bby\b)\s*|\s+[:：]\s*|[:：])\d+(?![\d.])"
    r"(?:\s*(?:(?:px|pixels?)\b|像素))?",
    re.I,
)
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
_WAIT_FOR_EXPORT = re.compile(
    r"(?:^|[。！？.!?；;\n，,])\s*(?:请|請|please\s+)?\s*(?:"
    rf"(?:先)?等(?:待)?(?:我|用户|用戶)(?:的)?(?:确认|確認|选择|選擇|回复|回覆|同意|{_ZH_PROOFREAD})(?:后|後)?再\s*(?:开始|開始|执行|執行|导出|導出|匯出)"
    r"|wait\s+(?:for my (?:approval|confirmation|choice|reply)|until I (?:approve|confirm|choose|reply))"
    r"(?=\s*(?:[.!?,;\n]|$)|\s+before\b))", re.I,
)
_NEW_IMAGE = re.compile(r"(?<!已)生成(?!的|[过過])|\b(?:re)?generate\b", re.I)
# A source already on the canvas is not a request for another generation.
_PLACED_SOURCE = re.compile(
    r"生成(?:[实實]景照|照片|素材|[图圖]片|[图圖]像|(?:源|背景|[参參]考)[图圖])\s*已[经經]?\s*"
    r"(?:(?:通过|透過)\s*Reference\s*)?(?:放到|放入|放在|置入|添加到)了?[画畫]布", re.I,
)
_NO_GENERATION = re.compile(
    r"(?:不(?:要|用|得|必|需要|能)?|[无無]需|[别別]|勿|禁止|[严嚴]禁)\s*(?:(?:再|重新|另[外行]?)\s*)?"
    r"(?:(?:[调調]用|使用)\s*(?:[图圖]片|[图圖]像)?\s*)?$|\b(?:do not|don't|never|without)\s*$",
    re.I,
)
_MEDIA_LIST_ITEM = (
    r"(?:`?[a-z][a-z0-9]*(?:_[a-z0-9]+)+`?|截[图圖]|媒[体體](?:[报報][价價]|上[传傳]|提交)"
    r"|screenshots?|media (?:quotes?|uploads?|submissions?))"
)
_MEDIA_LIST_JOIN = r"(?:或(?:者)?|以及|和|\band\b|\bor\b)"
# In "do not redraw or generate", both verbs share the negation.
# Stop at clause boundaries so "do not redraw, generate a new image" stays actionable.
_COORDINATED_ACTION = re.compile(
    r"(?:(?:重[绘繪]|付[费費])\s*(?:或(?:者)?|以及|和)\s*(?=(?:再|重新)?\s*$)"
    r"|\bredraw\s+(?:or|and)\b\s*$)", re.I,
)
_NO_GENERATION_LIST = re.compile(
    r"(?:(?:不(?:要|得)?|禁止|[严嚴]禁)(?:[调調]用|使用|[执執]行)|\b(?:do not|don't|never|without)\s+(?:using|use|calling|call))"
    rf"(?:\s*{_MEDIA_LIST_ITEM}\s*(?:[、，,]|{_MEDIA_LIST_JOIN})){{0,5}}"
    rf"\s*{_MEDIA_LIST_ITEM}\s*(?:、|[，,]?\s*{_MEDIA_LIST_JOIN})\s*$",
    re.I,
)
_DONE_CLAIM = re.compile(r"(已完成|全部完成|完成了|完成！|完成。|(?-i:Done)(?!(?-i:[a-z]))|\ball done\b|\bcompleted\b|\bfinished\b)", re.I)
# #1072: STEP 0 / material-gate replies ask the user to provide a reference image
# without quoting or generating. That is a $0 waiting turn, not a missed delivery.
_INPUT_REQUEST = re.compile(
    r"(?:请|麻烦)?(?:将|把)?(?:那?[张幅])?.{0,24}(?:截图|图片|参考图|原图|素材|附件).{0,20}(?:上传|发我|发给我|发过来|提供|拖进|拖到|放到画布|放到|附上)"
    r"|(?:上传|发我|发给我|提供|拖进|拖到|附上|放到画布).{0,24}(?:截图|图片|参考图|原图|16:9|素材|附件)"
    r"|需要(?:你提供|一张|一幅).{0,40}(?:截图|图片|参考图|原图|16:9)"
    r"|ask the user to attach"
    r"|(?:please\s+)?(?:upload|attach|provide|send|drop|drag(?:\s+in)?)\b.{0,60}\b(?:image|screenshot|photo|reference|frame)s?\b"
    r"|\b(?:need|needed|require|required)\b.{0,40}\b(?:an?\s+)?(?:image|screenshot|photo|reference|frame)s?\b",
    re.I,
)


@dataclass
class Goal:
    kind: str
    count: int
    reviewed: bool = False
    layout_layers: dict[str, dict[str, str]] = field(default_factory=dict, repr=False)
    motif_frame: Optional[str] = None
    authored_frame: Optional[str] = None


@dataclass(frozen=True)
class ArtboardState:
    size: tuple[int, int]
    content_revision: Optional[str] = None
    saved_png: Optional[tuple[str, str]] = field(default=None, compare=False)
    export_call: str = field(default="", compare=False, repr=False)
    has_motif_layer: Optional[bool] = field(default=None, compare=False)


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
    text_replacements: dict[str, TextReplacement] = field(default_factory=dict, repr=False)
    unverified_text_ids: list[str] = field(default_factory=list)
    stale_export_ids: list[str] = field(default_factory=list)
    unavailable_export_ids: list[str] = field(default_factory=list)
    failed_placement_ids: list[str] = field(default_factory=list)
    failed_text_frame_ids: list[str] = field(default_factory=list)
    missing_preview_ids: list[str] = field(default_factory=list)
    missing_motif_frame: Optional[str] = None
    by_kind: dict = field(default_factory=dict)
    attempted: bool = False
    missing_from_canvas: bool = False

    @property
    def from_native_export(self) -> bool:
        return self.exported_artboards is not None

    @property
    def export_frame_ids(self) -> list[str]:
        return list(self.artboard_exports)

    @property
    def deliverable_count(self) -> int:
        return self.generated if self.exported_artboards is None else self.exported_artboards

    @property
    def applies(self) -> bool:
        return self.goal is not None and not self.cancelled and not self.awaiting_input

    @property
    def passed(self) -> bool:
        if not self.goal:
            return True
        return (self.deliverable_count >= self.goal.count and self.placed >= self.goal.count
                and not self.unverified_text_ids)

    @property
    def missing(self) -> int:
        if not self.goal:
            return 0
        return max(0, self.goal.count - min(self.deliverable_count, self.placed) - self.pending)

    @property
    def in_flight(self) -> bool:
        """Not passed yet, but every outstanding deliverable is already submitted and generating."""
        return bool(self.goal) and not self.passed and self.pending > 0 and self.missing == 0

    def to_dict(self) -> dict:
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
        if self.by_kind:
            out["by_kind"] = self.by_kind
        if self.exported_artboards is not None:
            out["exported_artboards"] = self.exported_artboards
        if self.unverified_text_ids:
            out["unverified_text_ids"] = list(self.unverified_text_ids)
        if self.stale_export_ids:
            out["stale_export_ids"] = list(self.stale_export_ids)
        if self.unavailable_export_ids:
            out["unavailable_export_ids"] = list(self.unavailable_export_ids)
        if self.missing_preview_ids:
            out["missing_preview_ids"] = self.missing_preview_ids
        if self.missing_motif_frame:
            out["missing_motif_frame"] = self.missing_motif_frame
        if self.failed_text_frame_ids:
            out["failed_text_frame_ids"] = list(self.failed_text_frame_ids)
        if self.failed_placement_ids:
            out["failed_placement_ids"] = list(self.failed_placement_ids)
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


# A missing input is not an output. Remove just that phrase before both
# count and kind inference so a separate image request still wins.
_MISSING_VISUAL_INPUT = re.compile(
    r"(?:没有|沒有|无|無|未提供)\s*(?:现成的?|現成的?)?\s*(?:线框图|線框圖|参考图|參考圖|原图|原圖)"
    r"|\b(?:no|without)\s+(?:existing\s+)?(?:reference|source)\s+(?:images?|photos?)\b",
    re.I,
)


# Only strip counted references introduced as inputs. "Generate three reference
# images" is itself a delivery request.
_REFERENCE_INPUT = re.compile(
    rf"(?:对照|對照|基于|基於|使用|用|根据|根據)\s*(?:这|這)?\s*{_ZH_COUNT}\s*[张張幅]\s*"
    r"(?:参考|參考)(?:[图圖]片?|照片)?"
    r"|\b(?:using|use|based on|compare|against|with)\s+(?:(?:these|the)\s+)?"
    r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+reference (?:images?|photos?)\b",
    re.I,
)
_REVIEW_TASK = re.compile(r"[检檢]查|核[对對]|[审審][图圖]|比[对對]|对照|對照|\b(?:check|review|compare)\b", re.I)


# An explicit, standalone HTML deliverable takes precedence over incidental
# mentions of graphics (e.g. a design review app), not counted media requests.
_HTML_ONLY = re.compile(
    r"(?:仅|只)(?:交付|输出|生成|提供)(?:离线|操作|交互式?|独立|完整|单文件|[可的\s])*HTML(?:\s*(?:文件|网页|页面))?"
    r"|\b(?:only\s+(?:deliver|output)|(?:deliver|output)\s+only)\s+(?:(?:an?|offline|standalone|interactive)\s+)*HTML(?:\s+(?:file|page))?",
    re.I,
)


_REVIEW_ONLY = re.compile(
    r"(?:^|[，,。！？.!?；;：:\n])\s*(?:[请請]\s*|please\s+)?(?:[只仅僅](?:需|要)?\s*(?:[审審][图圖]|[评評][审審]|[审審]核|[检檢]查|核[对對])"
    r"|\b(?:review only|only review|critique only|only critique)\b)", re.I,
)
_ORIGINAL_BRIEF = re.compile(r"(?:^|[，,。！？.!?；;\n])\s*(?:原[简簡][报報](?:如下)?|\boriginal brief)\s*[:：。\n]", re.I)
_RESUME_REQUEST = re.compile(
    r"(?:^|[。！？.!?；;\n])\s*(?:原[简簡][报報][结結]束|本[轮輪次]|当前任务|當前任務"
    r"|(?:end of (?:original )?brief|current (?:request|task)|this turn)\b)", re.I,
)
# In a review, canvas/design nouns and writing feedback do not imply making media.
_REVIEW_ACTION = re.compile(
    r"生成|(?<![插漫图动])画(?!布|板|面|像|风|质|稿|中)|做|出图|出一|出两|出几|制作|创作|设计(?!稿|图|方案|风格|\s*(?:[，,。！？.!?；;]|$))"
    r"|\b(?:generate|create|make|draw|render|produce|design(?=\s+\w))\b", re.I,
)


def _delivery_scope(text: str) -> str:
    """Exclude a labelled reference brief, keeping any explicit return to the current task."""
    marker = _ORIGINAL_BRIEF.search(text)
    if marker and _REVIEW_ONLY.search(text, 0, marker.start()):
        resume = _RESUME_REQUEST.search(text, marker.end() - 1)
        return text[:marker.start()] + (text[resume.start():] if resume else "")
    return text


def _requests_generation(text: str) -> bool:
    if not _REVIEW_ONLY.search(text):
        if not _REVIEW_TASK.search(text):
            return bool(_GEN_VERB.search(text))
        # A review may still ask for copy, e.g. "检查后写两条文案".
        if any(not _NO_GENERATION.search(text[:m.start()]) for m in re.finditer(
                rf"写\s*(?:{_ZH_COUNT}\s*)?(?:条|个)?(?:文案|标语)", text)):
            return True
    return any(not _NO_GENERATION.search(text[:verb.start()]) for verb in _REVIEW_ACTION.finditer(text))


def parse_goal(text: str) -> Optional[Goal]:
    """Deliverable kind + count from the user's request. None for chat / Q&A (no check)."""
    # Keep surrounding count words and nouns separate when removing geometry.
    t = _GEN_GEOMETRY.sub(" ", _delivery_scope(text or ""))
    t = _MISSING_VISUAL_INPUT.sub(" ", t)
    requested = _requests_generation(t)
    t = _REFERENCE_INPUT.sub(" ", t)
    html_only = _HTML_ONLY.search(t)
    if not requested and not html_only:
        return None
    has_image = bool(re.search(_KINDS["image"][0], t) or re.search(rf"\b(?:{_KINDS['image'][1]})\b", t, re.I))
    has_video = bool(re.search(_KINDS["video"][0], t) or re.search(rf"\b(?:{_KINDS['video'][1]})\b", t, re.I))
    video_action = bool(_VIDEO_ACTION.search(t))
    for kind, (zh, en) in _KINDS.items():
        if kind == "video" and has_image and not video_action:
            continue  # e.g. "为一段视频做封面图" / "thumbnail for one video": deliverable is the image
        m = re.search(rf"(\d+|[一两兩二三四五六七八九十]{{1,2}})\s*(?:[张張]|幅|个|段|条|组)?\s*(?:{zh})", t)
        if m and _num(m.group(1)):
            return Goal(kind, _num(m.group(1)))
        m = re.search(rf"\b(\d+|a couple of|an?|one|two|three|four|five|six|seven|eight|nine|ten|several)\s+"
                      rf"(?:[\w-]+\s+){{0,3}}?(?:{en})\b", t, re.I)
        if m and _num(m.group(1)):
            return Goal(kind, _num(m.group(1)))
    if html_only and not video_action and re.match(r"\s*(?:$|[。.,，;；!！])", t[html_only.end():]):
        return Goal("html", 1)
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


_PREVIEW_FIRST = re.compile(
    r"(?:^|[。！？.!?；;\n，,：:])\s*(?:[请請]|please\s+)?"
    r"(?:先(?:[给給]我看|看|展示|[给給]我)?[预預][览覽]|show (?:me )?(?:a |the )?preview\b|preview first\b)",
    re.I,
)
PREVIEW_HOLD = {
    "zh": "尚未导出。请展示画板预览，等待用户确认后再导出。",
    "en": "No file exported. Show the artboard preview and wait for approval before exporting.",
}


def deferred_preview_export(text: str) -> Optional[str]:
    """Return the deferred export target only for an explicit preview and export-specific wait."""
    text = _TEXT_LITERALS.sub(" ", _delivery_scope(text or ""))
    if _PREVIEW_FIRST.search(text):
        for match in _WAIT_FOR_EXPORT.finditer(text):
            tail = text[match.end():]
            before = re.match(r"\s+before\s+export(?:ing)?\b", tail, re.I)
            if before or match[0].endswith(("导出", "導出", "匯出")):
                target = _SENTENCE_END.split(tail[before.end():] if before else tail, maxsplit=1)[0]
                return target.strip() or "artboard"
    return None


def _missing_previews(blocks: list[dict]) -> Optional[list[str]]:
    """Unseen artboards after edits, or None if the turn cannot be verified as a draft."""
    from .local_llm import _NON_CANVAS_WRITE_TOOLS, _json_obj, _tool_base

    # A preview covers exactly one board. Track child ownership from successful
    # receipts in this turn so a retouch need not replay every other board.
    owners: dict[str, Optional[str]] = {}
    edited: dict[str, int] = {}
    previews = set()
    pending = {}

    def valid_id(value):
        return isinstance(value, str) and re.fullmatch(_SHAPE_ID, value)

    def invalidate(frame):
        if frame is not None:
            edited[frame] = index
            previews.discard(frame)

    for index, block in enumerate(blocks):
        if not isinstance(block, dict):
            continue
        name = _tool_base(str(block.get("name") or ""))
        key = (name, block.get("id"))
        if block.get("type") == "tool_use":
            pending[key] = (index, block.get("input") or {})
            continue
        if block.get("type") != "tool_result":
            continue
        started, args = pending.pop(key, (-1, {}))
        text = block.get("text") or ""
        if block.get("status") != "success" or not isinstance(args, dict):
            return None
        if name == "export_artboard" and text in PREVIEW_HOLD.values():
            continue
        if name in _NON_CANVAS_WRITE_TOOLS and name not in {"view_canvas", "confirm_plan"}:
            continue
        info = _json_obj(text) or {}
        if name == "view_canvas":
            target = info.get("id")
            if (valid_id(target) and target in edited and started > edited[target]
                    and args.get("ids") == [target] and "crop" not in args and "crop" not in info
                    and all(type(info.get(k)) is int and info[k] > 0 for k in ("width", "height"))):
                previews.add(target)
        elif started < 0:
            return None
        elif name == "create_frame":
            frame = info.get("id")
            children = args.get("children", [])
            if not valid_id(frame) or frame in owners or not isinstance(children, list):
                return None
            invalidate(frame)
            for child in children:
                if not valid_id(child) or child in edited:
                    return None
                if child in owners:
                    invalidate(owners[child])
                owners[child] = frame
        elif name in {"place_image", "add_shape", "add_gradient_shape", "add_text"}:
            frame = args.get("frame")
            items = args.get("items")
            children = info.get("shapes") if items is not None else [info.get("id")]
            if ((frame is not None and (not valid_id(frame) or frame in owners))
                    or not isinstance(children, list) or not children
                    or (items is not None and (not isinstance(items, list) or len(items) != len(children)))):
                return None
            for child in children:
                if not valid_id(child) or child in owners or child in edited or child == frame:
                    return None
                owners[child] = frame
            invalidate(frame)
        elif name in {"style_text", "update_shapes", "delete_shapes"}:
            deleting = name == "delete_shapes"
            if deleting:
                ids = args.get("ids")
                if not isinstance(ids, list):
                    return None
                updates = [{"id": child} for child in ids]
            else:
                updates = [args] if name == "style_text" else args.get("updates")
            if not isinstance(updates, list) or not updates or not all(isinstance(u, dict) for u in updates):
                return None
            if info.get("deleted" if deleting else "updated") != [u.get("id") for u in updates]:
                return None
            for update in updates:
                child = update.get("id")
                if not valid_id(child):
                    return None
                if child in edited and name == "update_shapes" and "frame" not in update:
                    invalidate(child)
                    continue
                if child not in owners:
                    return None
                invalidate(owners[child])
                if deleting:
                    del owners[child]
                elif "frame" in update:
                    destination = update["frame"]
                    if not valid_id(destination) or destination not in edited:
                        return None
                    owners[child] = destination
                    invalidate(destination)
        else:
            return None
    if pending or not edited or None in owners.values():
        return None
    return [frame for frame in edited if frame not in previews]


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


ReviewFrames = dict[tuple[str, str], str]
ReviewReader = Callable[[], Optional[ReviewFrames]]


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
            exported[frame] = ArtboardState((w, h), revision, (data["url"], data["sha256"]), cid)
    return exported if attempted else None


def _named_frames_in_target(target: str) -> list[str]:
    separator = _EXPORT_TARGET_END.search(target)
    end = separator.start() if separator else len(target)
    noun = _EXPORT_ARTBOARD_NOUN.search(target, 0, end)
    # Start at the target noun. A later source artboard is not a list item.
    item = _FIRST_EXPORT_FRAME.match(target, noun.end()) if noun else _FIRST_EXPORT_FRAME.match(target.lstrip())
    frames = []
    while item:
        frames.append(item.group(1))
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
    return [_num((match.group(1) or match.group(2)).replace("兩", "两")) for pattern in patterns for match in pattern.finditer(clause)]


def _literal_copy(quoted: str) -> str:
    """Discard paired French delimiter spacing without rewriting the copy itself."""
    text = quoted[1:-1]
    if quoted.startswith("«") and len(text) >= 2 and text[0] == text[-1] and text[0] in " \u00a0\u202f":
        return text[1:-1]
    return text


def _requested_text_replacements(text: str) -> tuple[dict[str, TextReplacement], str]:
    """Extract direct replacements and keep their quoted copy out of export parsing."""
    replacements = {}
    clauses = []
    start = 0
    separators = [token.start() for token in _TEXT_EDIT_TOKENS.finditer(text) if token.lastgroup == "separator"]
    for end in [*separators, len(text)]:
        clause = text[start:end]
        if match := _TEXT_EDIT_ZH.match(clause) or _TEXT_EDIT_EN.match(clause):
            replacements[match["shape_id"]] = TextReplacement(_literal_copy(match["new_text"]), match.groupdict().get("frame_id"))
            clause = _TEXT_LITERALS.sub(" ", match[0]) + clause[match.end():]
        clauses.append(clause + text[end:end + 1])
        start = end + 1
    return replacements, "".join(clauses)


def _same_layout_export(text: str, clauses: list[str], goal: Goal) -> bool:
    """Allow 'design a poster and export the poster' only for one matching design."""
    if len(clauses) != 1 or goal.count != 1:
        return False
    normalized = text.lower().translate(str.maketrans("報縮圖", "报缩图"))
    directive = _EXPORT_REQUEST.search(normalized)
    if not directive:
        return False
    brief = normalized[:directive.start()]
    target = normalized[directive.end():].strip(" \t\n.。!！").removeprefix("the ")
    if re.search(r"\b(?:illustrations?|renders?|posters|covers|thumbnails)\b|插[画畫]", brief):
        return False
    return (_LAYOUT_NOUN.fullmatch(target) is not None and _LAYOUT_NOUN.findall(brief) == [target]
            and len(_DESIGN_OUTPUT_COUNT.findall(brief)) <= 1)


def _composed_frames(blocks: list[dict], candidates: set[str]) -> dict[str, dict[str, str]]:
    """Recognize an image and editable text placed on a previously empty board before export."""
    from .local_llm import _json_obj, _tool_base

    empty, seen, composed = set(), set(), {}
    pending = {}
    additions = {frame: {} for frame in candidates}
    for b in blocks:
        if not isinstance(b, dict):
            continue
        name = _tool_base(str(b.get("name") or ""))
        kind, cid = b.get("type"), b.get("id")
        if kind == "tool_use":
            args = b.get("input") if isinstance(b.get("input"), dict) else {}
            if name == "export_artboard":
                frame = args.get("id")
                if isinstance(frame, str) and frame in candidates:
                    if set(additions[frame].values()) == {"image", "ca-text"}:
                        composed[frame] = additions[frame].copy()
            elif name in ("place_image", "add_text") and isinstance(cid, str) and cid:
                frame = args.get("frame")
                if isinstance(frame, str) and frame in empty:
                    pending[cid] = (name, frame)
            continue
        if kind != "tool_result" or b.get("status") != "success":
            continue
        if name == "get_canvas":
            data = _json_obj(str(b.get("text") or "")) or {}
            shapes = data.get("shapes")
            if not data.get("page") or data.get("truncated") or not isinstance(shapes, list):
                continue
            occupied = {s["frame"] for s in shapes if isinstance(s, dict) and isinstance(s.get("frame"), str)}
            for shape in shapes:
                if isinstance(shape, dict) and shape.get("type") == "frame":
                    frame = shape.get("id")
                    if isinstance(frame, str) and frame in candidates and frame not in seen:
                        seen.add(frame)
                        if frame not in occupied:
                            empty.add(frame)
        elif isinstance(cid, str) and cid in pending:
            tool, frame = pending.pop(cid)
            child = (_json_obj(str(b.get("text") or "")) or {}).get("id")
            if tool == name and isinstance(child, str) and child.startswith("shape:"):
                additions[frame][child] = "image" if name == "place_image" else "ca-text"
    return composed


def _authored_native_frame(text: str, blocks: list[dict], goal: Goal,
                           exports: dict[str, ArtboardState]) -> Optional[str]:
    """Only enforce fresh composition requirements on a single new native board."""
    from .local_llm import _json_obj, _tool_base
    from .skill_output import _explicit_native_request, own_user_text

    if len(exports) != 1 or goal.count != 1 or goal.reviewed:
        return None
    brief = _TEXT_LITERALS.sub(" ", own_user_text(text).partition("\n[Attached ")[0])
    if not _explicit_native_request(brief):
        return None
    frame = next(iter(exports))
    if re.fullmatch(_SHAPE_ID, frame) and any(
        isinstance(b, dict) and b.get("type") == "tool_result" and b.get("status") == "success"
        and _tool_base(str(b.get("name") or "")) == "create_frame"
        and (_json_obj(str(b.get("text") or "")) or {}).get("id") == frame for b in blocks
    ):
        return frame
    return None


def _requests_motif(text: str) -> bool:
    from .skill_output import own_user_text

    brief = _TEXT_LITERALS.sub(" ", own_user_text(text).partition("\n[Attached ")[0])
    return any(_MOTIF.search(part) and not _MOTIF_EXCLUSION.search(part)
               for part in re.split(r"[。！？.!?，,；;\n]", brief))


_MOTIF = re.compile(
    r"(?:用|画|加入|需要|包含|添加|绘制|设计|制作).{0,32}几何(?:图案|图形|主体|主视觉|纹样)"
    r"|\b(?:with|add|draw|include|using|use|compose|create|build|through|via)\b.{0,48}"
    r"\bgeometric\s+(?:motif|pattern|illustration|symbol|rhythm|figure)s?\b", re.I,
)
_MOTIF_EXCLUSION = re.compile(
    r"不|勿|别|禁|无需|没有|去掉|避免|可选|例如|"
    r"\b(?:no|not|never|without|avoid|skip|remove|optional|example|don't|don’t|except|exclude|if|unless)\b", re.I,
)


def _source_crop(args: dict) -> tuple[float, float, float, float] | None:
    crop = args.get("crop")
    if not isinstance(crop, dict):
        return None
    left, top, right, bottom = (crop.get(k) for k in ("left", "top", "right", "bottom"))
    if (all(type(v) in (int, float) for v in (left, top, right, bottom))
            and 0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        return left, top, right, bottom
    return None


def _same_placement(first: dict, retry: dict) -> bool:
    # A sheet can supply both the backdrop and the product at the same center.
    # Allow small adjustments, but each valid selection must retain the other's center.
    # Invalid or legacy crops can still be corrected using the destination alone.
    a, b = _source_crop(first), _source_crop(retry)
    if a and b:
        for lo, hi in ((0, 2), (1, 3)):
            if not (a[lo] < (b[lo] + b[hi]) / 2 < a[hi] and b[lo] < (a[lo] + a[hi]) / 2 < b[hi]):
                return False
    # One source can supply a background strip and a separate product photo.
    # Permit corrected dimensions, but require both centers to remain in the overlapping area.
    for axis, dim in (("x", "width"), ("y", "height")):
        x, w = first.get(axis), first.get(dim)
        y, h = retry.get(axis), retry.get(dim)
        if all(type(n) in (int, float) for n in (x, w, y, h)) and min(w, h) > 0:
            if abs((2 * x + w) - (2 * y + h)) > min(w, h):
                return False
    return True


def _placement_failed(block: dict, data: dict) -> bool:
    # A transport-level success can still carry an MCP tool error.
    return (block.get("status") in ("error", "failed", "cancelled")
            or str(block.get("text") or "").lstrip().startswith(("[tool error]", "[error]"))
            or bool(data.get("error")) or data.get("status") in ("error", "failed", "cancelled"))


def _failed_text_frames(text: str, blocks: list[dict], exports: dict[str, ArtboardState],
                        replacements: dict[str, TextReplacement], verified_ids: Optional[set[str]],
                        authored_frame: Optional[str]) -> set[str]:
    """Check quoted insertions after errors and explicit titles even after successful placement."""
    from .local_llm import _json_obj, _tool_base

    from .skill_output import own_user_text

    if not exports:
        return set()
    brief = own_user_text(text).partition("\n[Attached ")[0]
    literals = set()
    titles = set()
    required = []
    start = 0
    for match in _TEXT_LITERALS.finditer(brief):
        copy = _literal_copy(match[0])
        if copy.strip():
            literals.add(copy)
            if _TITLE_ASSIGNMENT.search(brief, start, match.start()):
                titles.add(copy)
                # A standalone assignment is unambiguous. Do not pick between alternatives
                # such as 'Title: "A" or "B"', or promote a quoted example to a command.
                if authored_frame and _TITLE_END.match(brief, match.end()):
                    required.append(copy)
        start = match.end()
    if not literals:
        return set()

    pending = {}
    exported = set()
    failures = {}
    # A missing or misspelled title produces no exact add_text receipt at all.
    candidates = {(authored_frame, copy): [] for copy in required}
    edits = {}
    for index, block in enumerate(blocks):
        if not isinstance(block, dict):
            continue
        name = _tool_base(str(block.get("name") or ""))
        cid = block.get("id")
        if not isinstance(cid, str) or not cid:
            continue
        if block.get("type") == "tool_use":
            args = block.get("input") if isinstance(block.get("input"), dict) else {}
            if name == "export_artboard":
                frame = args.get("id")
                if isinstance(frame, str) and frame in exports and exports[frame].export_call == cid:
                    exported.add(frame)
            elif name == "update_shapes" and required and isinstance(args.get("updates"), list):
                edits[cid] = args["updates"]
            elif name == "add_text":
                frame, copy = args.get("frame"), args.get("text")
                # A successful page-level insertion does not put the title in the PNG.
                # With one delivery target we can ask for live membership without
                # assuming placement or choosing between multiple artboards.
                if frame is None and len(exports) == 1 and isinstance(copy, str) and copy in titles:
                    frame = next(iter(exports))
                if isinstance(frame, str) and frame in exports and isinstance(copy, str) and copy in literals:
                    pending[cid] = ((frame, copy), index)
        elif block.get("type") == "tool_result" and name == "update_shapes" and cid in edits:
            updates = edits.pop(cid)
            data = _json_obj(str(block.get("text") or "")) or {}
            updated = data.get("updated")
            if (authored_frame in exported or block.get("status") != "success"
                    or _placement_failed(block, data) or not isinstance(updated, list)):
                continue
            # Let the agent fix a typo in place. The live read still verifies the
            # exact plain text and frame membership of each candidate.
            for item in updates:
                if not isinstance(item, dict):
                    continue
                child, copy = item.get("id"), item.get("text")
                if (isinstance(child, str) and re.fullmatch(_SHAPE_ID, child) and child in updated
                        and isinstance(copy, str) and (authored_frame, copy) in candidates):
                    candidates[authored_frame, copy].append(child)
        elif block.get("type") == "tool_result" and name == "add_text" and cid in pending:
            key, start = pending.pop(cid)
            data = _json_obj(str(block.get("text") or "")) or {}
            child = data.get("id")
            # Some tool adapters return the raw error as a successful text
            # response. Only a confirmed editable child can prove insertion.
            if (_placement_failed(block, data) or block.get("status") != "success"
                    or not isinstance(child, str) or not re.fullmatch(_SHAPE_ID, child)):
                failures[key] = index
                candidates[key] = []
            elif (key in failures or key[1] in titles) and start > failures.get(key, -1) and key[0] not in exported:
                candidates.setdefault(key, []).append(child)

    # Rebuilding a title can change its ID. Ask for all candidate layers in the
    # existing canvas read, but only one matching layer on that board must survive.
    missing = set()
    for (frame, copy), children in candidates.items():
        target = TextReplacement(copy, frame)
        for child in reversed(children):
            if replacements.setdefault(child, target) == target and child in (verified_ids or ()):
                break
        else:
            missing.add(frame)
    return missing


def _failed_placements(blocks: list[dict], exports: dict[str, ArtboardState]) -> set[str]:
    """A current PNG can still be missing an image. Require a successful retry before export."""
    from .local_llm import _json_obj, _tool_base

    if not exports:
        return set()
    pending = {}
    failed = {frame: [] for frame in exports}
    blocked = set()
    for index, block in enumerate(blocks):
        if not isinstance(block, dict):
            continue
        name = _tool_base(str(block.get("name") or ""))
        kind, cid = block.get("type"), block.get("id")
        if kind == "tool_use" and name == "export_artboard":
            args = block.get("input")
            frame = args.get("id") if isinstance(args, dict) else None
            if isinstance(frame, str) and frame in failed and exports[frame].export_call == cid and not failed[frame]:
                # A successful retry alone cannot fix an already saved PNG.
                blocked.discard(frame)
            continue
        if name != "place_image" or not isinstance(cid, str) or not cid:
            continue
        if kind == "tool_use":
            args = block.get("input") if isinstance(block.get("input"), dict) else {}
            frame = args.get("frame")
            if not isinstance(frame, str) or frame not in failed:
                continue
            source = args.get("id")
            skill = args.get("skill_image")
            if isinstance(skill, dict):
                source = (skill.get("id"), skill.get("path"))
                if not all(isinstance(part, str) and part for part in source):
                    source = None
            elif not isinstance(source, str) or not source:
                source = None
            pending[cid] = (frame, source, index, args)
        elif kind == "tool_result" and cid in pending:
            frame, source, start, args = pending.pop(cid)
            data = _json_obj(str(block.get("text") or "")) or {}
            child = data.get("id")
            if _placement_failed(block, data):
                failed[frame].append((source, index, args))
                blocked.add(frame)
            elif (source and block.get("status") == "success" and isinstance(child, str)
                  and re.fullmatch(_SHAPE_ID, child)):
                failed[frame] = [
                    item for item in failed[frame]
                    if item[0] != source or item[1] >= start or not _same_placement(item[2], args)
                ]
    return blocked


def _native_exports(
    goal_text: str, goal: Optional[Goal], blocks: list[dict], *, generation_done: bool = False,
    review_frames: Optional[ReviewReader] = None, deferred: Optional[str] = None,
) -> tuple[Optional[Goal], dict[str, ArtboardState], set[str]]:
    from .local_llm import _json_obj, _tool_base

    raw = goal_text or ""
    # Canvas IDs are opaque. Their incidental digits and letters cannot set dimensions or scale.
    text = _CANVAS_REFERENCE.sub(" ", raw)
    if not generation_done and (_quoted_or_generated(blocks) or any(
        not (_NO_GENERATION.search(_COORDINATED_ACTION.sub("", prefix)) or _NO_GENERATION_LIST.search(prefix))
        for prefix in (text[:match.start()] for match in _NEW_IMAGE.finditer(text)
                       if not _PLACED_SOURCE.match(text, match.start()))
    )):
        return None, {}, set()
    # "等我确认后再导出…" and "before exporting…" are not standalone imperatives.
    # A failed preview must not send the planner back to paid generation.
    raw_clauses = _export_clauses(raw) or ([deferred] if deferred else [])
    clauses = [(raw_clause, clause) for raw_clause in raw_clauses
               if _EXPORT_TARGET.search(clause := _CANVAS_REFERENCE.sub(" ", raw_clause))]
    request = _EXPORT_DIMENSIONS.sub(" ", text)
    # Inspecting a whole page does not request a whole-page export.
    output_specs = _INSPECT_SCOPE.sub(" ", _INPUT_SPEC_PHRASE.sub(" ", request))
    incompatible = _OTHER_EXPORT.search(output_specs) or any(float(scale) != 1 for scale in _EXPORT_SCALE.findall(output_specs))
    if clauses:
        approved_clauses = [target for target, clause in clauses if _APPROVED_ARTBOARD_TARGET.search(clause)]
        if incompatible:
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
        required = set().union(*(_named_frames_in_target(clause) for clause, _ in clauses))
        reviewed = set()
        allow_ordinary = bool(approved_clauses)
        for target in approved_clauses:
            matches = list(_APPROVED_ARTBOARD_TARGET.finditer(target))
            noun = _EXPORT_ARTBOARD_NOUN.search(target)
            frames = [_named_frames_in_target(target[m.start():]) for m in matches]
            reviewed.update(*frames)
            # Only separately named targets can use an ordinary export in a mixed request.
            allow_ordinary &= (len(matches) == 1 and noun is not None
                               and matches[0].start() <= noun.start() < matches[0].end() and bool(frames[0]))
        required.update(reviewed)
        expected = max(1, len(required), *counts, *designs)
        current = review_frames() if approved_clauses and review_frames else None
        exports = _artboard_exports(blocks, approved_only=bool(approved_clauses), current_review=current,
                                    ordinary_frames=required - reviewed if allow_ordinary else frozenset()) or {}
        dimensions: set[tuple[int, int]] = set()
        named_sizes: dict[str, set[tuple[int, int]]] = {}
        for raw_clause, clause in clauses:
            requested = [(int(w), int(h)) for w, h in _EXPORT_DIMENSIONS.findall(clause)]
            sizes = set(requested)
            dimensions.update(sizes)
            targets = _named_frames_in_target(raw_clause)
            if len(sizes) == 1:
                for frame in targets:
                    named_sizes.setdefault(frame, set()).update(sizes)
            elif (len(clauses) == 1 and len(sizes) > 1
                  and len(requested) == len(targets) == len(required) == expected and set(targets) == required):
                # Only bind by position when the brief explicitly pairs the lists.
                if re.search(r"\b(?:respectively|in order)\b|分[别別]|依次|按[顺順]序", clause, re.I):
                    named_sizes.update({frame: {size} for frame, size in zip(targets, requested)})
                elif sorted(requested) == sorted(exports[f].size for f in targets if f in exports):
                    # Each named board must contribute once. Preserve repeated dimensions.
                    named_sizes.update({frame: {exports[frame].size} for frame in targets})
        # Never guess a positional mapping for multiple unnamed sizes.
        shared_size = dimensions
        exports = {frame: state for frame, state in exports.items()
                   if not (sizes := named_sizes.get(frame, shared_size)) or sizes == {state.size}}
        return Goal("image", expected, reviewed=bool(approved_clauses)), exports, required

    if generation_done:
        return None, {}, set()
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
    existing = set(exports) - authored
    if existing and not incompatible and (not raw_clauses or _same_layout_export(raw, raw_clauses, goal)):
        sizes = {(int(w), int(h)) for w, h in _EXPORT_DIMENSIONS.findall(text)}
        eligible = {f for f in existing if not sizes or sizes == {exports[f].size}}
        if eligible:
            goal.layout_layers = _composed_frames(blocks, eligible)
            authored.update(goal.layout_layers)
    current = {frame: size for frame, size in exports.items() if frame in authored}
    return (goal, current, set()) if current else (None, {}, set())


# Only coordinated outputs. A video cover or an image used to make a video
# does not imply that both assets were requested for delivery.
_STILL_AND_VIDEO = re.compile(
    r"(?<!不要)(?<!无需)(?<![不勿别未])(?:交付|生成|制作|创作|做)\s*(?:(\d+|[一两二三四五六七八九十])\s*[张幅])?\s*"
    r"(?:静帧|静态图|图片?|海报|插画|照片)\s*(?:和|与|及|、|[，,]?\s*再|[，,]?并)\s*(?:生成|制作|做)?\s*"
    r"(?:(\d+|[一两二三四五六七八九十])\s*[段条个支])?\s*(?:动态|短)?视频(?!\s*(?:的?(?:封面|缩略图|截图|脚本|文案|提示词)))"
    r"|(?<!not )(?<!n't )\b(?:deliver|generate|create|make|produce)\s+(?:both\s+)?(?:(\d+|one|two|three|an?)\s+)?"
    r"(?:stills?(?:\s+images?)?|images?|posters?|photos?)\s*,?\s+and\s+(?:then\s+)?"
    r"(?:(?:generate|create|make|produce)\s+)?(?:(\d+|one|two|three|a)\s+)?(?:short\s+)?"
    r"(?:videos?|clips?)\b(?!\s+(?:covers?|thumbnails?|screenshots?|scripts?|prompts?|captions?)\b)", re.I,
)


def check(goal_text: str, blocks: list[dict], canvas_ids: Optional[set] = None, *,
          canvas_artboards: Optional[dict[str, tuple[int, int]]] = None,
          canvas_export_revisions: Optional[dict[str, ArtboardState]] = None,
          verified_text_ids: Optional[set[str]] = None,
          unavailable_export_ids: Optional[set[str]] = None,
          live_layers: Optional[dict[str, tuple[str, str]]] = None,
          review_frames: Optional[ReviewReader] = None) -> SelfCheck:
    """Count successful generations and shapes placed on the canvas (from tool results). When
    `canvas_ids` is given, a placed shape must also still exist on the canvas."""
    replacements, goal_text = _requested_text_replacements(_delivery_scope(goal_text or ""))
    deferred = deferred_preview_export(goal_text)
    missing_previews = _missing_previews(blocks or []) if deferred else None
    if missing_previews == []:
        return SelfCheck(None, awaiting_input=True)
    if (_WAIT_FOR_EXPORT.search(goal_text or "") and _export_clauses(goal_text or "")
            and not _has_delivery_attempt(blocks) and not _latest_ask_answered(blocks)):
        return SelfCheck(None, awaiting_input=True)
    goal = parse_goal(goal_text)
    native_goal, exports, required = _native_exports(
        goal_text, goal, blocks or [], review_frames=review_frames, deferred=deferred)
    generated = None
    if not native_goal:
        pair = _STILL_AND_VIDEO.search(goal_text)
        if pair:
            zh_i, zh_v, en_i, en_v = pair.groups()
            goals = (Goal("image", _num(zh_i or en_i or "1")), Goal("video", _num(zh_v or en_v or "1")))
            checks = [_generation_check(g, blocks, canvas_ids, paired=True) for g in goals]
            # Keep the existing single-goal notice and retry contract. Surface a
            # missing output before a pending one, and retain both receipts.
            generated = min(checks, key=lambda sc: (sc.passed, sc.in_flight))
            generated.by_kind = {sc.goal.kind: sc.to_dict() for sc in checks}
            goal = generated.goal
        else:
            generated = _generation_check(goal, blocks, canvas_ids)
        if not (generated.applies and generated.passed and generated.goal.kind == "image"):
            return generated
        # A completed image cannot stand in for a separately requested PNG.
        native_goal, exports, required = _native_exports(goal_text, goal, blocks, generation_done=True,
                                                        review_frames=review_frames)
        if not native_goal:
            return generated
    targets = _delivery_ids(list(exports), required, native_goal.count)
    # Explicit layer edits require each named ID. Insertions are checked per frame below.
    unverified = [sid for sid in replacements if sid not in (verified_text_ids or ())]
    if not deferred and generated is None:
        native_goal.authored_frame = _authored_native_frame(goal_text, blocks or [], native_goal, exports)
    missing_copy = _failed_text_frames(goal_text, blocks or [], {f: exports[f] for f in targets},
                                       replacements, verified_text_ids, native_goal.authored_frame)
    result = _export_check(native_goal, exports, required, canvas_export_revisions, unavailable_export_ids,
                           generated.generated if generated else 0, live_layers,
                           _failed_placements(blocks or [], exports), missing_copy)
    if native_goal.authored_frame and _requests_motif(goal_text):
        frame = native_goal.motif_frame = native_goal.authored_frame
        if frame in result.placed_ids:
            evidence = canvas_export_revisions[frame].has_motif_layer
            if evidence is False:
                result.missing_motif_frame = frame
            if evidence is not True:
                result.placed_ids.remove(frame)
                result.placed = len(result.placed_ids)
                if evidence is None:
                    result.canvas_checked = False
    result.missing_preview_ids = missing_previews or []
    result.text_replacements = replacements
    result.unverified_text_ids = unverified
    return result


def _export_check(native_goal, exports, required, canvas_export_revisions, unavailable_export_ids, generated,
                  live_layers, failed_placements, missing_copy):
    live_revisions = canvas_export_revisions or {}
    live_ids = []
    stale_ids = []
    unavailable_ids = []
    missing_files = unavailable_export_ids or set()
    for frame, exported_state in exports.items():
        if frame in failed_placements or frame in missing_copy:
            continue
        if exported_state.content_revision is None:
            # Legacy receipts cannot prove that the current content was exported.
            continue
        current = live_revisions.get(frame)
        if current == exported_state:
            if layers := native_goal.layout_layers.get(frame):
                present = {kind for child, kind in layers.items() if (live_layers or {}).get(child) == (frame, kind)}
                if present != {"image", "ca-text"}:
                    continue
            (unavailable_ids if frame in missing_files else live_ids).append(frame)
        elif current and current.size == exported_state.size:
            stale_ids.append(frame)
    exported = _delivery_ids(list(exports), required, native_goal.count)
    sc = SelfCheck(native_goal, generated=generated, exported_artboards=len(exported),
                   canvas_checked=canvas_export_revisions is not None,
                   artboard_exports=exports,
                   failed_text_frame_ids=[frame for frame in exported if frame in missing_copy],
                   failed_placement_ids=[frame for frame in exported if frame in failed_placements],
                   stale_export_ids=_delivery_ids(stale_ids, required, native_goal.count),
                   unavailable_export_ids=_delivery_ids(unavailable_ids, required, native_goal.count))
    sc.placed_ids = _delivery_ids(live_ids, required, native_goal.count)
    sc.placed = len(sc.placed_ids)
    return sc


def _generation_check(goal: Optional[Goal], blocks: list[dict], canvas_ids: Optional[set], *, paired: bool = False) -> SelfCheck:
    from .local_llm import _SHAPE_TYPE, _json_obj, _shape_ids, _tool_base, turn_result_from_blocks
    # Imported skills can deliver a webpage without the brief naming the format.
    # A tool suggestion or a canvas read alone is not a delivery attempt.
    if not goal:
        results = {_tool_base(str(b.get("name") or "")) for b in blocks or []
                   if isinstance(b, dict) and b.get("type") == "tool_result"}
        if "place_html" in results and results.isdisjoint(_attempt_tools()):
            goal = Goal("html", 1)
    if goal:
        planned = confirmed_plan_count(blocks, goal.kind)
        if planned > goal.count:
            # #1067: a confirmed quote_plan is the turn's deliverable list (agent_plan skills ask
            # "设计一套…" with no number; the plan then fixes 3 boards).
            goal = Goal(goal.kind, planned)
    sc = SelfCheck(goal)
    if not goal:
        return sc
    generated = 0
    text_out = 0
    html_ids: dict[str, None] = {}
    asked_input = False
    attempt_tools = _attempt_tools()
    paired_ids: dict[str, None] = {}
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
            if not paired and not isinstance(results, list) and b.get("status") in ("error", "cancelled"):
                submitted.clear()  # the wait itself failed: nothing is known to be in flight
            for r in results if isinstance(results, list) else []:
                if not isinstance(r, dict) or r.get("status") == "running":
                    continue
                rid = str(r.get("id") or "")
                done_ids = [rid] if rid else []
                done_ids += [str(x) for x in _shape_ids(r.get("shapes"))]
                hit = [i for i in dict.fromkeys(done_ids) if i in submitted]
                if paired and not hit:
                    continue  # another kind's receipt cannot settle this job
                if not r.get("error") and not r.get("cancelled") and r.get("status") not in (
                        "error", "declined", "cancelled") and b.get("status") not in ("error", "cancelled"):
                    shapes = _shape_ids(r.get("shapes"))
                    generated += max(1, len(shapes))
                    if paired:
                        paired_ids.update(dict.fromkeys(shapes))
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
        if name in attempt_tools or (goal.kind == "html" and name == "place_html"):
            sc.attempted = True  # a generation was submitted (or errored) this turn: the check applies
        if b.get("status") in ("error", "cancelled"):
            continue
        if not isinstance(data, dict):
            continue
        if name == "add_text" and goal.kind == "text" and data.get("id"):
            text_out += 1
        elif name == "place_html" and goal.kind == "html" and not data.get("error"):
            sid = data.get("id")
            if isinstance(sid, str) and sid.strip() and data.get("status") not in ("error", "declined", "cancelled"):
                html_ids[sid] = None
    rec = turn_result_from_blocks(blocks) or {"shapes": [], "failures": []}
    if goal.kind == "html":
        # Only direct place_html receipts count, never inferred wait_generation shapes.
        ids = list(html_ids)
        generated = len(ids)
    elif paired:
        ids = list(paired_ids)
    else:
        ids = [s["id"] for s in rec["shapes"] if s.get("type") == goal.kind]
    if canvas_ids is not None:
        sc.missing_from_canvas = any(i not in canvas_ids for i in ids)
        ids = [i for i in ids if i in canvas_ids]
        sc.canvas_checked = True
    sc.placed_ids = ids
    sc.placed = len(ids)
    sc.generated = text_out if goal.kind == "text" else generated
    sc.failures = rec["failures"]
    # Waiting for the user only when nothing was submitted this turn; a submit that produced too few
    # results, or a generation call that errored, still fails the check.
    sc.awaiting_input = asked_input and not sc.attempted
    # #1072: a $0 waiting turn that only asks the user to upload/provide required
    # input (0 quote_plan, 0 generate_*) must not report "要 1 张图，已生成 0 张".
    if not sc.awaiting_input and not sc.attempted and not _quoted_or_generated(blocks) and _asks_for_required_input(blocks):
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
    "zh": "目标核对未通过。要 {exp} {unit}{kind}，已生成 {gen} {unit}，画布上 {placed} {unit}，缺 {miss} {unit}。",
    "en": "Goal check failed. {exp} {kind} requested, {gen} generated, {placed} on the canvas, {miss} missing.",
}
_KIND_LABEL = {"zh": {"image": "图", "video": "视频", "text": "文案", "html": "网页"},
               "en": {"image": "image(s)", "video": "video(s)", "text": "text item(s)", "html": "HTML page(s)"}}
_FAIL_TEXT = {"zh": "失败原因：{r}", "en": "Failure reason: {r}"}


_PENDING_TEXT = {
    "zh": "目标核对：要 {exp} {unit}{kind}，已提交 {sub} {unit}，其中 {pending} {unit}仍在生成，生成好后会自动出现在画布上，不会重复扣费。",
    "en": "Goal check: {exp} {kind} requested, {sub} submitted, {pending} still generating; they will appear on "
          "the canvas when ready, with no extra charge.",
}
_PENDING_SUFFIX = {"zh": "另有 {pending} {unit}已提交仍在生成。", "en": "{pending} more submitted and still generating."}


def missing_note(sc: SelfCheck, lang: str) -> str:
    lk = "zh" if lang == "zh" else "en"
    assert sc.goal
    if sc.from_native_export:
        if sc.failed_text_frame_ids:
            return ("尚未在导出画板上核实指定文字。请核对原文，修正后重新导出。"
                    if lk == "zh" else
                    "Could not verify the requested wording on the artboard. Check the text, correct any errors "
                    "and export again.")
        if sc.missing_motif_frame:
            return ("未能核实画板内的几何主体。请核对图层，补齐后再导出。" if lk == "zh" else
                    "Could not verify the requested geometric motif inside the artboard. "
                    "Check its layers and export again once the motif is in place.")
        if sc.failed_placement_ids:
            return (f"画板导出核对未通过。已核实 {sc.placed} 张，仍缺 {sc.missing} 张。图片放置失败，请重新放置图片并再次导出画板。"
                    if lk == "zh" else
                    f"Artboard export check incomplete. Verified {sc.placed}, still missing {sc.missing}. "
                    "Image placement failed. Place the image again and re-export the artboard.")
        if sc.goal.reviewed and not sc.exported_artboards:
            return ("画板导出核对未通过。请从最近一次评审中导出选定的画板。"
                    if lk == "zh" else
                    "Artboard export check incomplete. Export the selected artboard from the latest review.")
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
    unit = {"image": "张", "video": "段", "text": "条", "html": "个"}[sc.goal.kind]
    if sc.in_flight:
        return _PENDING_TEXT[lk].format(exp=sc.goal.count, kind=_KIND_LABEL[lk][sc.goal.kind], unit=unit,
                                        sub=min(sc.generated, sc.placed) + sc.pending, pending=sc.pending)
    text = _MISSING_TEXT[lk].format(exp=sc.goal.count, kind=_KIND_LABEL[lk][sc.goal.kind], unit=unit,
                                    gen=sc.generated, placed=sc.placed, miss=sc.missing)
    if sc.missing_from_canvas:
        text += ("请检查作品是否已移到其他页面或被删除。" if lk == "zh" else
                 " Check whether the work was moved to another page or deleted.")
    elif sc.placed:
        text += "已放置的部分保留在画布上。" if lk == "zh" else " Placed items are kept on the canvas."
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
