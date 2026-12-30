"""#383: post-run goal self-check. A run may only report "done" when the requested deliverables
were really generated, the count is right and they landed on the canvas. Otherwise the reply
must say what is missing and deliver what exists (never an empty / text-only "done")."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from math import isfinite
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
_ZH_EXPORT = r"[导導]出"
_ZH_ARTBOARD = r"[画畫]板"
_ZH_COUNT = r"(?:\d+|[一两兩二三四五六七八九十]{1,2})"
_ZH_EXPORT_LAYOUT = (
    r"(?:按(?:照)?|依(?:[照据據])?)\s*(?:[\w-]{1,24}的\s*)?"
    r"(?:比例|版式|尺寸|[规規]格)(?:[计計][划劃畫]|方案|要求)?\s*"
)
_EXPORT_REQUEST = re.compile(
    r"(?:^|[，,。.!?；;\n]|[并並]|然[后後]|最[后後]|\b(?:and|then)\s+)\s*"
    r"(?:(?:完成|[调調]整|修改|[编編][辑輯]|[处處]理|[审審][图圖]|[检檢]查|核[对對])[后後]\s*)?"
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
_TEXT_LITERAL = r"""(?:「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|"[^"]*"|(?<![A-Za-z0-9_])'[^']*'(?![A-Za-z0-9_]))"""
_TEXT_LITERALS = re.compile(_TEXT_LITERAL)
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
    r"(?:先)?等(?:待)?(?:我|用户|用戶)(?:的)?(?:确认|確認|选择|選擇|回复|回覆|同意)(?:后|後)?再\s*(?:开始|開始|执行|執行|导出|導出|匯出)"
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
    requires_motion: bool = False
    requested_seconds: float = 0
    requires_silence: bool = False
    requested_aspect: Optional[tuple[int, int]] = None
    first_frame_cover: bool = False
    requires_sound: bool = False
    requested_pixels: Optional[tuple[int, int]] = None
    requested_container: Optional[str] = None
    last_frame_cover: bool = False
    distinct_images: bool = False
    zoom_direction: int = 0
    final_freeze: float = 0


@dataclass(frozen=True)
class ArtboardState:
    size: tuple[int, int]
    content_revision: Optional[str] = None
    saved_png: Optional[tuple[str, str]] = field(default=None, compare=False)
    export_call: str = field(default="", compare=False, repr=False)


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
    by_kind: dict = field(default_factory=dict)
    media_unverified: bool = False
    media_not_visible: bool = False
    media_unavailable: bool = False
    probe_limited: bool = False
    moving_tail: bool = False
    opposite_zoom: bool = False
    unverified_motion: bool = False
    empty_alpha: bool = False
    duplicate_output: bool = False
    static_animation: bool = False
    short_clip: bool = False
    wrong_aspect: bool = False
    cover_mismatch: bool = False
    cover_unverified: bool = False
    unexpected_audio: bool = False
    missing_audio: bool = False
    container_unverified: bool = False
    actual_pixels: Optional[tuple[int, int]] = None
    audio_unverified: bool = False
    # Keep both sets for a targeted live read, including ambiguous receipt IDs.
    paired_candidates: list[str] = field(default_factory=list, repr=False)

    @property
    def from_native_export(self) -> bool:
        return self.exported_artboards is not None

    @property
    def hold_closing_reply(self) -> bool:
        return self.from_native_export or (self.applies and bool(self.by_kind))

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
        if not self.goal:
            return {"self_check": "skip"}
        if self.cancelled:
            return {"self_check": "skip", "reason": "user_cancelled"}
        if self.awaiting_input:
            return {"self_check": "skip", "reason": "awaiting_input"}
        out = {"self_check": "pass" if self.passed else "pending" if self.in_flight else "fail",
               "kind": self.goal.kind,
               "expected": self.goal.count, "generated": self.generated, "placed": self.placed,
               "missing": self.missing, "placed_ids": list(self.placed_ids)}
        if self.goal.first_frame_cover:
            out["first_frame_cover"] = True
        if self.goal.last_frame_cover:
            out["last_frame_cover"] = True
        if self.cover_mismatch:
            out["cover_mismatch"] = True
        if self.cover_unverified:
            out["cover_unverified"] = True
        if self.media_unverified:
            out["media_unverified"] = True
        if self.media_not_visible:
            out["media_not_visible"] = True
        if self.media_unavailable:
            out["media_unavailable"] = True
            if self.probe_limited:
                out["probe_limited"] = True
            if self.moving_tail:
                out["moving_tail"] = True
            if self.opposite_zoom:
                out["opposite_zoom"] = True
            if self.unverified_motion:
                out["unverified_motion"] = True
            if self.empty_alpha:
                out["empty_alpha"] = True
            if self.duplicate_output:
                out["duplicate_output"] = True
            if self.static_animation:
                out["static_animation"] = True
            if self.actual_pixels and self.goal.requested_pixels:
                out["actual_pixels"] = list(self.actual_pixels)
                out["requested_pixels"] = list(self.goal.requested_pixels)
            if self.container_unverified:
                out["requested_container"] = self.goal.requested_container
                out["container_unverified"] = True
            if self.missing_audio:
                out["missing_audio"] = True
            if self.unexpected_audio:
                out["unexpected_audio"] = True
            if self.audio_unverified:
                out["audio_unverified"] = True
            if self.wrong_aspect:
                out["wrong_aspect"] = True
            if self.short_clip:
                out["short_clip"] = True
                out["requested_seconds"] = max(self.goal.requested_seconds, self.goal.final_freeze)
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


def _same_placement(first: dict, retry: dict) -> bool:
    # One source can supply a background strip and a separate product photo.
    # Permit corrected dimensions, but require both centers to remain in the overlapping area.
    for axis, dim in (("x", "width"), ("y", "height")):
        x, w = first.get(axis), first.get(dim)
        y, h = retry.get(axis), retry.get(dim)
        if all(type(n) in (int, float) for n in (x, w, y, h)) and min(w, h) > 0:
            if abs((2 * x + w) - (2 * y + h)) > min(w, h):
                return False
    return True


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
            if (block.get("status") in ("error", "cancelled") or data.get("error")
                    or data.get("status") in ("error", "failed", "cancelled")):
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
    review_frames: Optional[ReviewReader] = None,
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
    raw_clauses = _export_clauses(raw)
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


_ZH_VIDEO_END = r"(?!\s*(?:的\s*)?(?:封面|缩略图|截图|脚本|文案|提示词|分[镜鏡]))"
_EN_VIDEO_END = r"(?!\s+(?:covers?|thumbnails?|screenshots?|scripts?|prompts?|captions?|storyboards?)\b)"


def _negated_action(prefix: str) -> bool:
    """An edit and a generation verb can share a prohibition within one clause."""
    return bool(_NO_GENERATION.search(_COORDINATED_ACTION.sub("", prefix)))


# Only fold the grammar used for counting. The user's copy, native edits,
# original brief boundaries and tool payloads must keep their exact spelling.
_MEDIA_GRAMMAR = str.maketrans({
    "張": "张", "兩": "两", "個": "个", "條": "条", "製": "制", "創": "创", "設": "设", "計": "计",
    "圖": "图", "報": "报", "縮": "缩", "靜": "静", "幀": "帧", "態": "态", "動": "动", "與": "与",
    "線": "线", "參": "参", "別": "别", "傳": "传", "過": "过", "經": "经", "請": "请",
    "會": "会", "將": "将", "無": "无", "給": "给", "發": "发", "來": "来",
    "並": "并", "視": "视", "頻": "频", "詞": "词", "風": "风", "標": "标", "語": "语", "寫": "写",
})


# A shot list describes future media. Its example counts are not receipts
# owed this turn. Only match an instruction to write the plan, never a
# reference to an existing plan ("generate two images from the shot list").
_SHOT_PLAN = re.compile(
    r"(?:[写寫]|拟定|擬定|起草|列出|提供(?!的))[^，。！？,.;；!?\n]{0,32}?"
    r"(?:拍[摄攝](?:方案|[计計][划畫劃]|清[单單])|分[镜鏡](?:脚本|清[单單]|列表))"
    r"|\b(?:write|draft|outline|prepare)\s+(?:[\w-]+\s+){0,7}(?:shoot(?:ing)? plan|shot list)\b", re.I,
)
_PLAN_FOLLOWUP = re.compile(
    r"(?:^|[，,：:]|然后|接着|另外|同时|另|再|并|\b(?:then|also|and|now)\b)\s*"
    r"(?:(?:本轮|这次|先|只|请|直接|实际|再|please\b|only\b|now\b)\s*){0,4}"
    r"(?P<verb>生成|出图|制作|创作|交付|设计|做|[画畫](?=\s*[\d一二两三四五六七八九十])"
    r"|写(?=\s*(?:\d+|[一二两三四五六七八九十]+)?条?(?:文案|标语))"
    r"|\b(?:generate|create|make(?!\s+sure\b)|draw|render|produce|design)\b)", re.I,
)
_AFTER_APPROVAL = re.compile(
    r"(?:确[认認]|確[认認]|批准|同意|通[过過])(?:以|之)?[后後]"
    r"|\b(?:after|once|until)\s+(?:I\s+approve|(?:my|your|plan)\s+approval|(?:the\s+)?plan is approved)\b", re.I,
)


def _outside_shot_plan(text: str) -> str:
    plan = _SHOT_PLAN.search(text)
    if not plan:
        return text
    # Retain a separately requested deliverable before the plan, if any.
    before = text[:plan.start()]
    result = [before] if _PLAN_FOLLOWUP.search(before) else []
    for part in re.split(r"[。.!?！？；;\n]", text[plan.end():]):
        approval = _AFTER_APPROVAL.search(part)
        if approval:
            # A comma may separate the condition from its action.
            part = part[:approval.start()].replace("，", ",").rpartition(",")[0]
        for action in _PLAN_FOLLOWUP.finditer(part):
            if not _negated_action(part[:action.start("verb")]):
                result.append(part[action.start("verb"):])
                break
    return " ".join(result)


# Only coordinated outputs. A video cover or an image used to make a video
# does not imply that both assets were requested for delivery.
# Keep counts next to the noun they qualify, independent of mention order.
# A duration belongs to one clip and must never become its output count.
_PAIR_END = (r"(?:\s*(?:in\s+)?[（(]?\d+\s*[:：×x]\s*\d+[）)]?)?(?=\s*(?:$|\.(?!\d)|[,!?;，。！？；]))")
_ZH_PAIR_VERB = (r"(?<!不要)(?<!无需)(?<![不勿别未])(?:交付|生成|制作|创作|做|设计(?=\s*[一二两三四五六七八九十\d]))"
                 r"\s*(?:[:：]\s*)?")
_ZH_PAIR_JOIN = r"\s*(?:和|与|及|、|[+＋]|[，,]?\s*再|[，,]?并)\s*(?:(?:生成|制作|做)\s*)?"
# Bind sizes to a single deliverable. Bare 3x4 and 16x9 are ambiguous;
# require pixel units for small grids. A colon still means a ratio only.
_PAIR_ASPECT = r"[1-9]\d{0,4}\s*[:：]\s*[1-9]\d{0,4}(?!\d|\.\d)\s*"
_PAIR_GRID = r"[1-9]\d{0,4}\s*[×x]\s*[1-9]\d{0,4}(?!\d|\.\d)"
# Keep common ratio shorthand out of the bare pixel range.
_PAIR_EDGE = r"(?:3[2-9]|[4-9]\d|[1-9]\d{2,4})"
_PAIR_PIXELS = (rf"(?:{_PAIR_GRID}\s*(?:像素|px|-?pixels?\b)"
                rf"|{_PAIR_EDGE}\s*[×x]\s*{_PAIR_EDGE}(?!\d|\.\d))\s*")
_PAIR_SIZE = rf"(?:{_PAIR_ASPECT}|{_PAIR_PIXELS})"
_PAIR_SUFFIX = rf"\s*(?:(?:in|at)\s+)?[（(]?{_PAIR_SIZE}[）)]?"
_ZH_STILL = (r"(?:(?P<images>\d+|[一两二三四五六七八九十])\s*[张幅]\s*)?"
             rf"(?:新的?\s*)?(?:{_PAIR_SIZE}|{_PAIR_GRID}\s*)?"
             r"(?:静帧(?:封面)?|首帧静封|(?P<last_cover>[尾末]帧(?:静[图封]|图))|封面图?|静态图|图片?|海报|插[画畫]|照片)")
_ZH_CLIP = (
    r"(?:(?P<clips>\d+|[一两二三四五六七八九十])\s*[段条个支]\s*)?(?:新的?\s*)?"
    rf"(?:{_PAIR_SIZE})?"
    r"(?:(?P<seconds>\d+(?:\.\d+)?|[一二两三四五六七八九十]+)\s*(?:秒|[sS])\s*)?"
    rf"(?:{_PAIR_SIZE})?"
    r"(?:短?(?P<silent>静音|无声)\s*)?"
)
_ZH_LOOP = r"(?:无[缝縫]|短)?循[环環]"
_ZH_MOTION = (
    rf"(?:{_ZH_LOOP}\s*(?:mp4|webm)\s*(?:视频|短片|动[画畫])"
    rf"|(?:短片|动[画畫]|{_ZH_LOOP}(?:视频|短片|动[画畫])?)"
    r"(?:\s*(?P<motion_silent>静音|无声))?(?:\s*(?:mp4|webm))?)"
)
_EN_PAIR_VERB = r"(?<!not )(?<!n't )\b(?:deliver|generate|create|make|produce)(?:\s*[:：]\s*|\s+)(?:both\s+)?"
_EN_PAIR_JOIN = r"(?:(?:\s*,)?\s+and\s+(?:then\s+)?|\s*[+&]\s*)(?:(?:generate|create|make|produce)\s+)?"
_EN_STILL = (r"(?:(?P<images>\d+|one|two|three|an?)\s+)?(?:new\s+)?"
             rf"(?:{_PAIR_SIZE})?"
             r"(?:(?P<first_cover>first[- ]frame\s+still)|(?P<last_cover>(?:last|final)[- ]frame\s+(?:still|image))|stills?(?:\s+(?:images?|frames?))?|cover\s+images?|images?|posters?|photos?)\b")
_EN_CLIP = (
    r"(?:(?P<clips>\d+|one|two|three|an?)\s+)?(?:new\s+)?"
    rf"(?:{_PAIR_SIZE})?"
    r"(?:(?P<seconds>\d+(?:\.\d+)?)[ -]?(?:seconds?|s)\s+)?"
    rf"(?:{_PAIR_SIZE})?"
    r"(?:short\s+)?(?:(?P<silent>(?:seamless\s+)?silent)\s+)?(?:seamless\s+)?"
)
_EN_MOTION_NOUN = r"(?:loops?(?:\s+videos?)?|looping\s+(?:videos?|clips?)|animations?)\b"
_EN_MOTION = rf"(?:(?:mp4|webm)\s+{_EN_MOTION_NOUN}|{_EN_MOTION_NOUN}(?:\s+(?:in\s+)?(?:mp4|webm)\b)?)"


def _pair_patterns(verb, still, join, clip, video, motion, video_end):
    # Preserve video modifiers already recognized. Require a clause boundary
    # for ambiguous new nouns, e.g. a loop video storyboard is not a loop.
    # Keep the two noun phrases separate in both orders. The trailing
    # ratio in "a loop and a poster (4:5)" belongs to the poster.
    # A decimal ratio still identifies two requested files. Consume it
    # without turning e.g. 9:19.5 into an integer 9:19 requirement.
    decimal = r"\s*(?:(?:in|at)\s+)?[（(]?(?:\d+\.\d+\s*[:：]\s*\d+|\d+\s*[:：]\s*\d+\.\d+)[）)]?"
    suffix = rf"(?:{_PAIR_SUFFIX}|{decimal})"
    spec = rf"{clip}(?:{_PAIR_SIZE})?"
    final_video = rf"{video}{video_end}(?:{suffix}(?=\s*(?:$|[.,!?;，。！？；])))?"
    image = rf"(?P<image_spec>{still}(?:{suffix}(?![.]\d))?)"
    final_motion = rf"{motion}(?:{suffix}(?=\s*(?:$|[.,!?;，。！？；]))|{_PAIR_END})"
    forward = verb + image + join + rf"(?P<clip_spec>{spec}(?:{final_video}|{final_motion}))"
    first = rf"(?P<clip_spec>{spec}(?:{video}|{motion})(?:{suffix})?)"
    reverse = verb + first + join + image + _PAIR_END
    return re.compile(forward, re.I), re.compile(reverse, re.I)


_PAIR_PATTERNS = (
    *_pair_patterns(_ZH_PAIR_VERB, _ZH_STILL, _ZH_PAIR_JOIN, _ZH_CLIP, r"(?:动态|短)?视频", _ZH_MOTION, _ZH_VIDEO_END),
    *_pair_patterns(_EN_PAIR_VERB, _EN_STILL, _EN_PAIR_JOIN, _EN_CLIP, r"(?:videos?|clips?)\b", _EN_MOTION, _EN_VIDEO_END),
)


_SILENT_SUFFIX = re.compile(
    r"(?:\s+(?:with no|without) (?:audio|sound)|\s*[,，。.]\s*(?:成片|视频|短片)(?:必须|要求|需)?静音)"
    r"(?=\s*(?:$|[.,!?;，。！？；]))", re.I,
)


def _single_aspect(spec: str) -> Optional[tuple[int, int]]:
    ratios = re.findall(r"(?<![\d.])" + _PAIR_ASPECT, spec)
    if len(ratios) != 1:
        return None
    w, h = re.split("[:：]", ratios[0])
    return int(w), int(h)


def _single_pixels(spec: str) -> Optional[tuple[int, int]]:
    grids = re.findall(r"(?<![\d.])" + _PAIR_PIXELS, spec, re.I)
    if len(grids) == 1:
        w, h = re.findall(r"\d+", grids[0])
        return int(w), int(h)
    return None


def _paired_goals(media: str) -> Optional[tuple[Goal, Goal]]:
    media = re.sub(r"\s+", " ", media)
    matches = (m for pattern in _PAIR_PATTERNS for m in pattern.finditer(media)
               if not _negated_action(media[:m.start()]))
    pair = min(matches, key=lambda m: m.start(), default=None)
    if pair is None:
        return None
    image = Goal("image", _num(pair["images"] or "1"), requested_aspect=_single_aspect(pair["image_spec"]),
                 requested_pixels=_single_pixels(pair["image_spec"]))
    clip = _clip_goal(media, pair)
    if image.count == clip.count == 1:
        if pair["last_cover"]:
            image = replace(image, last_frame_cover=True)
        elif "首帧静封" in pair["image_spec"] or pair.groupdict().get("first_cover"):
            image = replace(image, first_frame_cover=True)
    return image, clip


_DELIVERY_QUESTION = re.compile(
    r"(?:(?:最终|本次|本轮)?交付(?:内容|组合|形式|物|哪些成品|哪些文件|什么)|"
    r"(?:final )?(?:deliverables|delivery format)|(?:what|which files) should (?:we|I) deliver)\s*[?？:：]?", re.I,
)
_RESTRICTED_MEDIA = re.compile(
    r"(?:仅|只|不要|无需|别|暂不|不|勿)\s*(?:做|交付|生成|制作|提供|出)?\s*"
    r"(?:[一两二三四五六七八九十\d]+[张幅段条个])?\s*(?:静[帧封]|封面图?|图片?|海报|短片|视频|动[画效]|循环|分镜|方案)"
    r"|\b(?:only|not|no|without|never|don't)\s+(?:(?:make|deliver|create|generate|a|an|one|the|short|silent)\s+)*"
    r"(?:cover\s+images?|images?|posters?|stills?|videos?|clips?|loops?|animations?|storyboards?)\b"
    r"|\b(?:image|poster|still|video|clip|loop|animation|storyboard)s?[- ]only\b", re.I,
)


# A question scoped to the final cut stands on its own, even alongside reference questions.
_FINAL_DURATION_AUDIO = r"(?:成片(?:的)?时长与声音|final (?:video |clip )?duration and (?:audio|sound))"
_OUTPUT_AUDIO_QUESTION = re.compile(
    rf"(?:{_FINAL_DURATION_AUDIO}|"
    r"(?:(?:成片|视频|短片|动画|动态海报)(?:(?:的)?(?:声音|音频|音轨)|(?:是否)?需要(?:声音|音频)(?:吗)?)|"
    r"(?:final (?:video )?|video |clip )(?:audio|sound)|does the (?:video|clip|animation) need (?:sound|audio)))"
    r"\s*[?？:：]?", re.I,
)
_MUTED_CHOICE = re.compile(
    r"(?:(?:静音|无声)(?:版本|版|输出)?|不带声音|silent(?: version)?|muted?|no (?:audio|sound))", re.I,
)


_DURATION_AUDIO_QUESTION = re.compile(
    rf"(?:{_FINAL_DURATION_AUDIO}|时长与声音|duration and (?:audio|sound))\s*[?？:：]?", re.I,
)
_SOUND_CHOICE = re.compile(
    r"(?:有声(?:版本|版)?|带声音|"
    r"带(?![^，。]*(?:不|勿|无|没|除|禁|去掉|取消|静音|关闭|可选|或))[一-鿿]{0,10}音效|"
    r"with (?:audio|sound|sound effects))", re.I,
)


_TRACK_DURATION = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:秒|s|seconds?)\s*[,，]\s*", re.I)


@dataclass(frozen=True)
class _TrackChoice:
    mode: str
    seconds: float = 0


def _audio_choice(label: Optional[str]) -> Optional[str]:
    # A duration prefix describes the same output. Do not infer a soundtrack
    # from a source, free text, or an instruction to preserve whatever is there.
    choice = _TRACK_DURATION.sub("", (label or "").strip())
    if _MUTED_CHOICE.fullmatch(choice):
        return "silent"
    if _SOUND_CHOICE.fullmatch(choice):
        return "sound"
    return None


def _selected_label(question: dict, row: object) -> Optional[str]:
    if not isinstance(row, dict) or row.get("other_text"):
        return None
    ids, options = row.get("selected"), question.get("options")
    if not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str) or not ids[0]:
        return None
    if not isinstance(options, list):
        return None
    labels = [o.get("label") for o in options if isinstance(o, dict) and str(o.get("id") or "").strip() == ids[0]]
    if len(labels) == 1 and isinstance(labels[0], str) and len(labels[0]) <= 240:
        return labels[0]
    return None


def _output_question(spec: dict, questions: list, pattern: re.Pattern) -> tuple[bool, Optional[tuple[dict, str]]]:
    """An ambiguous replacement question supersedes the old choice without supplying one."""
    matches = [q for q in questions if isinstance(q, dict)
               and pattern.fullmatch(str(q.get("prompt") or "").strip())]
    if len(matches) != 1:
        return bool(matches), None
    question = matches[0]
    if question is spec:  # validate_spec gives a legacy single question the ID "_".
        return True, (question, "_")
    key = str(question.get("id") or "").strip()
    keys = [str(q.get("id") or "").strip() for q in questions if isinstance(q, dict)]
    if key and keys.count(key) == 1:
        return True, (question, key)
    return True, None


def _card_label(item: Optional[tuple[dict, str]], answer: dict, size: int) -> Optional[str]:
    if not item:
        return None
    question, key = item
    rows = answer.get("answers")
    row = rows.get(key) if isinstance(rows, dict) else answer if rows is None and size == 1 else None
    return _selected_label(question, row)


def _output_selection(blocks: list[dict], *, explicit_video: bool = False,
                      final_only: bool = False) -> tuple[Optional[str], Optional[_TrackChoice]]:
    """Refine an existing check only after generation. A card never authorizes work."""
    from .local_llm import _json_obj, _tool_base

    pending = delivery = audio = None
    generated = False
    track = None
    tools = ("generate_video", "animate_image") if explicit_video else ("generate_image", "generate_video")
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        name = _tool_base(str(b.get("name") or ""))
        if name != "ask_user":
            if b.get("type") == "tool_use" and name in tools:
                generated = True
            continue
        if b.get("type") == "tool_use":
            spec = b.get("input")
            if not isinstance(spec, dict):
                continue
            questions = spec.get("questions", [spec])
            if not isinstance(questions, list):
                continue
            has_audio, sound = _output_question(spec, questions, _OUTPUT_AUDIO_QUESTION)
            has_files, files = _output_question(spec, questions, _DELIVERY_QUESTION)
            if not has_audio:
                # A bare duration question may describe a source. Only use a
                # combined question on a card that also scopes the output.
                context = " ".join(str(q.get("prompt") or "") for q in questions if isinstance(q, dict))
                if (has_files or re.search(r"交付|成片|发布|使用场景|deliverable|publish", context, re.I)) and not re.search(
                    r"参考|原片|源片|source|reference", context, re.I
                ):
                    has_audio, sound = _output_question(spec, questions, _DURATION_AUDIO_QUESTION)
            if explicit_video:
                # The brief already specifies every deliverable. Ignore delivery labels.
                if not has_audio:
                    continue
                files = None
            elif not has_files:
                # Card-defined deliverables can only use sound from that same card.
                if has_audio:
                    track = None
                    audio = None
                continue
            # A generic video brief can mention the source's own soundtrack.
            # An ambiguous replacement still clears any previous selection.
            if final_only and sound and not sound[0]["prompt"].strip().lower().startswith(("成片", "final ")):
                sound = None
            audio = sound
            delivery = pending = None
            generated = False
            track = None
            if b.get("id") and (audio if explicit_video else files):
                pending = b["id"], len(questions), files
        elif b.get("type") == "tool_result" and pending and b.get("id") == pending[0]:
            _, size, files = pending
            pending = None
            answer = _json_obj(str(b.get("text") or "")) or {}
            if b.get("status") != "success" or answer.get("status") != "answered" or answer.get("skipped"):
                continue
            delivery = _card_label(files, answer, size)
            label = _card_label(audio, answer, size)
            mode = _audio_choice(label)
            # Only a scoped duration-and-audio question specifies the length
            # of an explicit video job. A delivery selection can be activated
            # by an image call alone, and a soundtrack label can time an effect.
            seconds = 0.0
            if explicit_video and mode and audio and _DURATION_AUDIO_QUESTION.fullmatch(audio[0]["prompt"].strip()):
                duration = _TRACK_DURATION.match(label.strip())
                if duration:
                    seconds = float(duration[1])
            track = _TrackChoice(mode, seconds) if mode else None
            generated = False

    return (delivery, track) if generated else (None, None)


def _apply_track(clip: Goal, track: Optional[_TrackChoice], blocks: list[dict]) -> Goal:
    if not track:
        return clip
    # A card cannot override an explicit brief or set every step of a multi-clip plan.
    if (track.seconds and not clip.requested_seconds and clip.count == 1
            and confirmed_plan_count(blocks, "video", paired=True) <= 1):
        clip = replace(clip, requested_seconds=track.seconds)
    if clip.requires_silence or clip.requires_sound:
        return clip
    return replace(clip, requires_silence=track.mode == "silent", requires_sound=track.mode == "sound")


def _apply_clip_audio(goals: tuple[Goal, ...], blocks: list[dict], *,
                      final_only: bool = False) -> tuple[Goal, ...]:
    clip = goals[-1]
    if clip.kind == "video" and clip.count == 1:
        _, track = _output_selection(blocks, explicit_video=True, final_only=final_only)
        if track:
            return (*goals[:-1], _apply_track(clip, track, blocks))
    return goals


# A style transfer can describe the source's timing, not the output's.
# Only require visible change for an explicit motion-preservation clause.
_KEEP_MOTION = re.compile(
    r"(?:^|[，,。.;；!！\n]|\b(?:video|clip)\s+and\b)[ \t]*(?:(?:请\s*)?(?:保留|保持)\s*(?:[镜鏡][头頭][节節]奏[和与及、])?"
    r"(?:(?:原片|原视频|原有|原本)的?(?:人物|角色|主[体體])?|人物|角色|主[体體]|[镜鏡][头頭])"
    r"(?:动作|[运運]动)"
    r"|(?:please\s+)?(?:keep|preserve|retain)\s+(?:the\s+)?(?:original|source|character|subject|camera)\s+"
    r"(?:motion|movement))\s*(?=$|[，,。.;；!！\n])", re.I,
)


def _continuous_zoom(text: str) -> int:
    """Only a direct, unambiguous full-shot direction. Never infer it from the source."""
    if (any(p.search(text) for p in (_SHOT_PLAN, _AFTER_APPROVAL, _RESTRICTED_MEDIA,
                                    _ORIGINAL_BRIEF, _REVIEW_ONLY))
            or re.search(r"脚本|分镜|提示词|参考|示例|(?:原片|原视频)(?:中|要求|描述|里|[：:])|示范|无需|不用|不要|取消|改为|改成|倒放|反向|拉近|推远"
                         r"|\b(?:script|storyboard|prompt|reference|example|source|instructions|"
                         r"reverse|instead|not|never|don't)\b", text, re.I)):
        return 0
    if len(re.findall(r"推近|拉远|\b(?:zoom|push|pull|zooms|zooming)[ -](?:in|out)\b", text, re.I)) != 1:
        return 0
    match = re.search(
        r"(?:^|[，,。.;；!！\n])\s*(?:请?镜头全程(?:缓慢|持续)?(推近|拉远)"
        r"|(?:please )?(?:slowly )?zoom (in|out) throughout)\s*(?=$|[，,。.;；!！\n])", text, re.I)
    if not match:
        return 0
    return 1 if (match[1] or match[2]).lower() in ("推近", "in") else -1


def _retains_motion(text: str) -> bool:
    if not _KEEP_MOTION.search(text):
        return False
    if any(p.search(text) for p in (_SHOT_PLAN, _AFTER_APPROVAL, _RESTRICTED_MEDIA, _ORIGINAL_BRIEF, _REVIEW_ONLY)):
        return False
    # An input script is not the requested deliverable.
    text = re.sub(r"\bfrom (?:this|the|my) script\b", "", text, flags=re.I)
    return not re.search(
        r"(?:来源|参考|原片要求|source instructions|reference)\s*[:：]"
        r"|[脚腳]本|分[镜鏡]|提示词|定格图|静止画面|(?:不要|不用|无需|不必|勿)\s*(?:保留|保持)"
        r"|\b(?:script|storyboard|prompt|freeze frame|static video|(?:not|never|don't)\s+(?:preserve|retain|keep))\b",
        text, re.I,
    )


def _chosen_pair(text: str, goal: Optional[Goal], blocks: list[dict]) -> Optional[tuple[Goal, Goal]]:
    """Refine an active check only. Never authorize or start work from an answer."""
    if not goal or goal.kind not in ("image", "video"):
        return None
    if _SHOT_PLAN.search(text) or _AFTER_APPROVAL.search(text) or _RESTRICTED_MEDIA.search(text):
        return None
    delivery, track = _output_selection(blocks)
    if not delivery:
        return None
    # Consume the entire label. A storyboard or a reference is not a delivery.
    label = delivery.strip().translate(_MEDIA_GRAMMAR).rstrip("。.!！")
    suffix = _SILENT_SUFFIX.search(label)
    if suffix and suffix.end() != len(label):
        return None
    if suffix:
        label = label[:suffix.start()]
    for candidate in ("交付" + label, "deliver " + label, label):
        if not any(pattern.fullmatch(candidate) for pattern in _PAIR_PATTERNS):
            continue
        pair = _paired_goals(candidate)
        if pair and any(g.kind == goal.kind and g.count == goal.count for g in pair):
            image, video = pair
            if suffix:
                video = replace(video, requires_silence=True)
            return image, _apply_track(video, track, blocks)
    return None


def _clip_goal(media: str, pair: re.Match) -> Goal:
    duration = pair["seconds"] or "0"
    seconds = float(duration) if duration[0].isdecimal() else _num(duration)
    if not isfinite(seconds):
        seconds = 0
    # Only the matched delivery clause counts. A plain video may be a still
    # with narration, even if the brief mentions animation elsewhere.
    motion = re.search(r"动[画畫]|动态视频|循[环環]|\b(?:loops?|looping|animations?)\b", pair[0], re.I)
    # Only an immediate, complete instruction can qualify the matched output.
    # A silent reference or "no audio description" does not request a mute.
    # Chinese permits the mute modifier on either side of the motion noun.
    silent = bool(pair["silent"] or pair.groupdict().get("motion_silent")
                  or _SILENT_SUFFIX.match(media, pair.end()))
    aspect = _single_aspect(pair["clip_spec"])
    container = re.search(r"mp4|webm", pair["clip_spec"], re.I)
    return Goal("video", _num(pair["clips"] or "1"), requires_motion=bool(motion),
                 requested_seconds=seconds, requires_silence=silent, requested_aspect=aspect,
                 requested_pixels=_single_pixels(pair["clip_spec"]),
                 requested_container=container[0].lower() if container else None)


# A standalone request must consume the whole instruction. In particular, a
# storyboard, reference, future approval or second deliverable is not a clip.
_SOLO_ANIMATION = (
    re.compile(r"(?:请\s*)?" + _ZH_PAIR_VERB +
               rf"(?P<clip_spec>{_ZH_CLIP}(?:{_ZH_MOTION}|(?:mp4|webm)\s*动[画畫]|(?:动态|短)?视频|(?:标志|logo)\s*动[画畫])(?:{_PAIR_SUFFIX})?)[。.!！]?", re.I),
    re.compile(r"(?:please\s+)?" + _EN_PAIR_VERB +
               rf"(?P<clip_spec>{_EN_CLIP}(?:{_EN_MOTION}|(?:video|clip)\b|logo\s+animations?)(?:{_PAIR_SUFFIX})?)[.!]?", re.I),
)


# Require positive delivery language. A subject description, different reference
# images or a request for duplicate copies must not change ordinary batch semantics.
_DISTINCT_IMAGES = re.compile(
    rf"(?:生成|制作|做|画|创作|设计)\s*(?P<zh>{_ZH_COUNT})\s*(?P<unit>[张幅组組])\s*"
    r"(?:(?:不同|各不相同)(?:姿[势勢]|造型|视角|角度|构图|风格|场景|方案)?的?\s*"
    r"(?:电商|商品|产品|人像|人物|宣传)?(?:图片|图像|海报|插画|照片|图)"
    r"|(?:图片?|海报|照片|插画)[，, ]\s*(?:每张)?(?:姿[势勢]|造型|角度|构图|风格|场景)(?:各|都)?不同)"
    r"|\b(?:generate|create|make|render|draw|design|produce)\s+"
    r"(?P<en>\d{1,3}|two|three|four|five|six|seven|eight|nine|ten)\s+"
    rf"(?:(?:distinct|different|unique)\s+(?:(?:product|portrait|studio)\s+)?(?:{_KINDS['image'][1]})\b"
    rf"|(?:{_KINDS['image'][1]})\s+(?:in|from|with)\s+different\s+(?:poses|angles|styles|scenes)\b)",
    re.I,
)


def _distinct_series(text: str, goal: Goal, blocks: list[dict]) -> Optional[Goal]:
    if _SHOT_PLAN.search(text) or _AFTER_APPROVAL.search(text) or _RESTRICTED_MEDIA.search(text):
        return None
    brief = _TEXT_LITERALS.sub(" ", text)
    request = _DISTINCT_IMAGES.search(brief)
    if not request or _NO_GENERATION.search(brief[:request.start()]):
        return None
    count = _num(request["zh"] or request["en"])
    # A group is not a picture count. Use the confirmed plan for an unspecified series.
    if request["unit"] in ("组", "組"):
        count = confirmed_plan_count(blocks, "image", paired=True)
    return replace(goal, count=count, distinct_images=True) if count > 1 else None


def _solo_raster(text: str) -> Optional[Goal]:
    """Only an explicit single-output request. Canvas sizes and references are not file contracts."""
    grid = r"([1-9][0-9]{0,4})\s*[×x]\s*([1-9][0-9]{0,4})"
    brief = text.strip().rstrip("。.!！").strip()
    # A separately quoted description can itself contain sizes or instructions.
    caption = re.fullmatch(r'(.+?)[。.!！]\s*(?:画面内容[：:]\s*「[^」]+」|description:\s*"[^"]+")', brief, re.I)
    if caption:
        brief = caption[1].strip()
    start = r"(?:请)?(?:生成|制作|交付)\s*(?:一|1)\s*张\s*"
    item = r"(?:图片|图像|插画|照片|海报|横幅|封面|图)"
    zh = start + item + r"\s*[,，]\s*"
    en = r"(?:please )?(?:generate|create|deliver) (?:one|a|an|1) (?:image|illustration|photo|poster|banner|cover) "
    # Only a named output ratio is a file requirement. A bare ratio can
    # describe a proposed layout, a crop or a reference.
    ratio = (
        zh + r"(?:成品|原图|输出)?(?:宽高比|画幅比例|比例)\s*(?:必须)?(?:为|是|[:：])?\s*",
        en + r"(?:with|at) (?:an? )?(?:output )?aspect ratio(?: of|:)?\s+",
    )
    for prefix in ratio:
        match = re.fullmatch(prefix + _PAIR_ASPECT, brief.replace("∶", ":"), re.I)
        if match:
            return Goal("image", 1, requested_aspect=_single_aspect(match[0]))

    native = r"(?:原生|原始(?:像素)?)(?:尺寸|分辨率)"
    pixels = native + r"\s*(?:为|是|[:：])?\s*" + grid + r"(?:\s*(像素|px))?"
    patterns = (
        zh + pixels,
        start + pixels + r"\s*的?" + item,
        start + grid + r"\s*(像素|px)\s*的?" + item + r"[，,]\s*(?:要求|必须是)?" + native,
        en + r"(?:at|with|of) (?:a )?native (?:size|resolution)(?: of|:)?\s+" + grid + r"(?:\s*(px|pixels))?",
    )
    for pattern in patterns:
        match = re.fullmatch(pattern, brief, re.I)
        if match:
            size = (int(match[1]), int(match[2]))
            if match[3] or min(size) >= 10:  # Bare 3x4 could be a ratio.
                return Goal("image", 1, requested_pixels=size)
    return None


# An explicit minimum applies to the delivered picture, never the audio tail.
# Strip only a standalone final clause. The rest must still fully match the
# single clip grammar, including any format, audio and duration constraints.
_FINAL_FREEZE = re.compile(
    r"[，,。.;；!！\n]\s*(?:片尾定格至少\s*(?P<zh>\d{1,2}(?:\.\d{1,3})?)\s*秒"
    r"|freeze the final frame for at least (?P<en>\d{1,2}(?:\.\d{1,3})?)\s*(?:seconds?|s))"
    r"[。.!！]?$", re.I,
)


def _solo_animation(text: str) -> Optional[Goal]:
    text = text.strip()
    if len(text) > 240 or re.search(r"\bboth\b", text, re.I):
        return None
    hold = _FINAL_FREEZE.search(text)
    if hold:
        text = text[:hold.start()].rstrip()
    for pattern in _SOLO_ANIMATION:
        match = pattern.fullmatch(text)
        if match:
            goal = _clip_goal(text, match)
            if hold:
                goal.final_freeze = float(hold["zh"] or hold["en"])
                if not goal.final_freeze:
                    return None
            # An unspecified loop may be musical. A plain short film may be static.
            if goal.count != 1 or not (goal.requires_motion or goal.final_freeze):
                return None
            if not (goal.final_freeze or goal.requested_container or goal.requested_aspect or
                    (goal.requested_seconds and goal.requires_silence) or
                    re.search(r"动[画畫]|视频|短片|\b(?:animations?|videos?|clips?)\b", text, re.I)):
                return None
            return goal
    return None


class WrongPixels(Exception):
    """Decoded dimensions differ from the requested pixel grid."""


class UnverifiedContainer(Exception):
    """Cannot establish the explicitly requested video container from the file."""


class MissingAudio(Exception):
    """No audio track, only zero samples, or a silent default on a requested sound version."""


class UnexpectedAudio(Exception):
    """Decoded nonzero samples on an explicitly silent deliverable."""


class UnverifiedAudio(Exception):
    """An embedded track could not be verified against the requested audio mode."""


class WrongAspect(Exception):
    """A decoded picture has a different display ratio from the requested video."""


class ShortClip(Exception):
    """A local video track falls short of an explicit per-clip duration."""


class ProbeLimit(Exception):
    """The bounded picture check ended before all animation requirements were verified."""


class MovingTail(Exception):
    """The final picture is still changing during the requested freeze."""


class OppositeZoom(Exception):
    """Both halves show strong scale change opposite to the requested direction."""


class UnverifiedMotion(Exception):
    """Decoded frames differ but the variation may be compression noise."""


class EmptyAlpha(Exception):
    """No visible pixel in the delivered PNG."""


class DuplicateOutput(Exception):
    """Two local receipts point to one previously verified file."""


class StaticAnimation(Exception):
    """A readable clip with identical pictures through the end of the stream."""


# wait_generation lists all placements of each file, not one per URL. Keep
# sources local to this check: no URLs in SelfCheck, prompts or status cards.
def _output_clip_url(src: object) -> bool:
    """Exclude inputs and remote URLs that the legacy pair probe can skip."""
    if not isinstance(src, str) or not src.startswith(("/api/view?", "/view?")):
        return False
    try:
        query = parse_qs(urlsplit(src).query, keep_blank_values=True, max_num_fields=32, errors="strict")
    except ValueError:
        return False
    return query.get("type", ["output"]) == ["output"]


def _live_pair_ids(sc: SelfCheck, batches: list[tuple[list[str], dict]], sources: dict[str, object],
                   available: Optional[Callable[[str, Goal], bool]], *,
                   require_receipt: bool = False) -> tuple[list[str], bool, bool]:
    live = set(sc.placed_ids)
    assert sc.goal
    placed = {}
    seen = set()
    uncertain = unavailable = False
    for candidates, result in batches:
        urls = result.get("urls")
        expected = {u for u in urls if isinstance(u, str) and u.strip()} if isinstance(urls, list) else set()
        remaining = result.get("delivered")
        if type(remaining) is not int:
            remaining = len(candidates)
        for sid in candidates:
            if remaining <= 0:
                break
            if sid not in live or sid in placed:
                continue
            src = sources.get(sid)
            # Legacy results without urls can only establish shape ownership.
            # An explicit source list must match this job, never a sibling job.
            has_src = isinstance(src, str) and bool(src.strip())
            if require_receipt and (not has_src or src not in expected or not available):
                unavailable = True
                continue
            if "urls" in result and (not has_src or src not in expected):
                uncertain = True
                continue
            if has_src:
                if src in seen:
                    if sc.goal.distinct_images:
                        sc.duplicate_output = unavailable = True
                    continue
                seen.add(src)
                # Only a URL on this job's receipt can authorize a local lookup.
                if src in expected and available:
                    try:
                        if not available(src, sc.goal):
                            unavailable = True
                            continue
                    except WrongPixels as mismatch:
                        sc.actual_pixels = mismatch.args[0]
                        unavailable = True
                        continue
                    except UnverifiedContainer:
                        sc.container_unverified = True
                        unavailable = True
                        continue
                    except MissingAudio:
                        sc.missing_audio = True
                        unavailable = True
                        continue
                    except UnexpectedAudio:
                        sc.unexpected_audio = True
                        unavailable = True
                        continue
                    except UnverifiedAudio:
                        sc.audio_unverified = True
                        unavailable = True
                        continue
                    except WrongAspect:
                        sc.wrong_aspect = True
                        unavailable = True
                        continue
                    except ShortClip:
                        sc.short_clip = True
                        unavailable = True
                        continue
                    except ProbeLimit:
                        sc.probe_limited = True
                        unavailable = True
                        continue
                    except MovingTail:
                        sc.moving_tail = True
                        unavailable = True
                        continue
                    except OppositeZoom:
                        sc.opposite_zoom = True
                        unavailable = True
                        continue
                    except UnverifiedMotion:
                        sc.unverified_motion = True
                        unavailable = True
                        continue
                    except EmptyAlpha:
                        sc.empty_alpha = True
                        unavailable = True
                        continue
                    except DuplicateOutput:
                        sc.duplicate_output = True
                        unavailable = True
                        continue
                    except StaticAnimation:
                        sc.static_animation = True
                        unavailable = True
                        continue
            placed[sid] = None
            remaining -= 1
    return list(placed), uncertain, unavailable


def check(goal_text: str, blocks: list[dict], canvas_ids: Optional[set] = None, *,
          canvas_types: Optional[dict[str, str]] = None,
          canvas_sources: Optional[dict[str, object]] = None,
          invisible_ids: Optional[set[str]] = None,
          media_available: Optional[Callable[[str, Goal], bool]] = None,
          cover_matches: Optional[Callable[[str, str], Optional[bool]]] = None,
          canvas_artboards: Optional[dict[str, tuple[int, int]]] = None,
          canvas_export_revisions: Optional[dict[str, ArtboardState]] = None,
          verified_text_ids: Optional[set[str]] = None,
          unavailable_export_ids: Optional[set[str]] = None,
          live_layers: Optional[dict[str, tuple[str, str]]] = None,
          review_frames: Optional[ReviewReader] = None) -> SelfCheck:
    """Count successful generations and shapes placed on the canvas (from tool results). When
    `canvas_ids` is given, a placed shape must also still exist on the canvas."""
    replacements, goal_text = _requested_text_replacements(_delivery_scope(goal_text or ""))
    if (_WAIT_FOR_EXPORT.search(goal_text or "") and _export_clauses(goal_text or "")
            and not _has_delivery_attempt(blocks) and not _latest_ask_answered(blocks)):
        return SelfCheck(None, awaiting_input=True)
    goal = parse_goal(goal_text)
    native_goal, exports, required = _native_exports(goal_text, goal, blocks or [], review_frames=review_frames)
    generated = None
    if not native_goal:
        media = _outside_shot_plan(goal_text.translate(_MEDIA_GRAMMAR))
        goals = _paired_goals(re.sub(r"(?<!投)影片(?!段)", "视频", media))
        if not goals:
            single = _solo_animation(goal_text.translate(_MEDIA_GRAMMAR)) or _solo_raster(goal_text)
            # A confirmed multi-image plan supersedes the single deliverable (#1067).
            # No per-step sizes can be inferred for its other outputs.
            if single and single.kind == "image" and confirmed_plan_count(blocks, "image") > 1:
                # The generic parser may not know the noun (e.g. "banner").
                goal = goal or Goal("image", 1)
                single = None
            goals = (single,) if single else None
        if goals:
            goals = _apply_clip_audio(goals, blocks)
        else:
            goals = _chosen_pair(media, goal, blocks)
            if not goals and goal and goal.kind == "image":
                series = _distinct_series(media, goal, blocks)
                if series:
                    goals = (series,)
            if not goals and goal and goal.kind == "video" and goal.count == 1:
                # A final-track answer can qualify an ordinary single video
                # without imposing an animation or changing unqualified jobs.
                clip, = _apply_clip_audio((goal,), blocks, final_only=True)
                brief = goal_text.translate(_MEDIA_GRAMMAR)
                zoom = _continuous_zoom(brief)
                if zoom or _retains_motion(brief):
                    clip = replace(clip, requires_motion=True, zoom_direction=zoom)
                if clip.requires_motion or clip.requires_silence or clip.requires_sound:
                    goals = (clip,)
        if goals:
            batches = {g.kind: [] for g in goals}
            animations: dict[str, None] = {}

            def is_video(sid: str) -> bool:
                # First pass collects IDs for get_canvas. On the second pass,
                # _live_pair_ids also checks the job URL and probes the file.
                animations[sid] = None
                return (media_available is not None and canvas_sources is not None
                        and (canvas_types or {}).get(sid) == "video"
                        and _output_clip_url(canvas_sources.get(sid)))

            checks = [_generation_check(g, blocks, canvas_ids, paired_batches=batches[g.kind],
                                        animation_video=is_video) for g in goals]
            solo = len(checks) == 1
            bound = goals[0].first_frame_cover or goals[0].last_frame_cover
            bind_cover = not solo and bound and all(c.goal.count == 1 for c in checks)
            if bound and not bind_cover:
                checks[0].goal = replace(checks[0].goal, first_frame_cover=False, last_frame_cover=False)
            shared = set() if solo else set(checks[0].placed_ids).intersection(checks[1].placed_ids)
            candidates = list(dict.fromkeys([sid for sc in checks for sid in sc.placed_ids] + list(animations)))
            # A placeholder/job ID establishes ownership, not the type of the
            # resulting shape. An untyped shared ID cannot prove either item.
            types = canvas_types or {}
            for sc in checks:
                unknown = any(sid in types and not types[sid] for sid in sc.placed_ids)
                sc.placed_ids = [sid for sid in sc.placed_ids
                                 if types.get(sid) == sc.goal.kind or (sid not in types and sid not in shared)]
                # Discard invisible copies before de-duplicating original sources.
                hidden = set(sc.placed_ids).intersection(invisible_ids or ())
                sc.placed_ids = [sid for sid in sc.placed_ids if sid not in hidden]
                unavailable = False
                if canvas_sources is not None:
                    sc.placed_ids, uncertain, unavailable = _live_pair_ids(
                        sc, batches[sc.goal.kind], canvas_sources, media_available,
                        require_receipt=solo or bind_cover or bool(sc.goal.requested_pixels))
                    unknown = unknown or uncertain
                sc.placed = len(sc.placed_ids)
                sc.media_unavailable = unavailable and not sc.passed
                sc.media_not_visible = bool(hidden) and not sc.passed
                sc.media_unverified = (unknown or bool(hidden)) and not sc.passed
            if bind_cover and canvas_sources is not None and all(c.passed and c.applies for c in checks):
                # Never match a convenient thumbnail from another job or guess between variants.
                image, clip = checks
                match = None
                if cover_matches and image.placed == clip.placed == 1:
                    match = cover_matches(canvas_sources[image.placed_ids[0]], canvas_sources[clip.placed_ids[0]])
                if match is not True:
                    image.placed_ids = []
                    image.placed = 0
                    image.media_unavailable = True
                    image.cover_mismatch = match is False
                    image.cover_unverified = match is None
            # Keep the existing single-goal notice and retry contract. Surface a
            # missing output before a pending one, and retain both receipts.
            generated = min(checks, key=lambda sc: (sc.passed, sc.in_flight))
            generated.paired_candidates = candidates
            generated.by_kind = {sc.goal.kind: sc.to_dict() for sc in checks}
            goal = generated.goal
        else:
            generated = _generation_check(goal, blocks, canvas_ids)
        if not (generated.applies and generated.passed and goal.kind == "image"):
            return generated
        # A completed image cannot stand in for a separately requested PNG.
        native_goal, exports, required = _native_exports(goal_text, goal, blocks, generation_done=True,
                                                        review_frames=review_frames)
        if not native_goal:
            return generated
    result = _export_check(native_goal, exports, required, canvas_export_revisions, unavailable_export_ids,
                           generated.generated if generated else 0, live_layers, _failed_placements(blocks or [], exports))
    result.text_replacements = replacements
    result.unverified_text_ids = [sid for sid in replacements if sid not in (verified_text_ids or ())]
    return result


def _export_check(native_goal, exports, required, canvas_export_revisions, unavailable_export_ids, generated,
                  live_layers, failed_placements):
    live_revisions = canvas_export_revisions or {}
    live_ids = []
    stale_ids = []
    unavailable_ids = []
    missing_files = unavailable_export_ids or set()
    for frame, exported_state in exports.items():
        if frame in failed_placements:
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
                   failed_placement_ids=[frame for frame in exported if frame in failed_placements],
                   stale_export_ids=_delivery_ids(stale_ids, required, native_goal.count),
                   unavailable_export_ids=_delivery_ids(unavailable_ids, required, native_goal.count))
    sc.placed_ids = _delivery_ids(live_ids, required, native_goal.count)
    sc.placed = len(sc.placed_ids)
    return sc


def _generation_check(goal: Optional[Goal], blocks: list[dict], canvas_ids: Optional[set], *,
                      paired_batches: Optional[list[tuple[list[str], dict]]] = None,
                      animation_video: Optional[Callable[[str], bool]] = None) -> SelfCheck:
    from .local_llm import (
        _SHAPE_TYPE, _json_obj, _mixed_wait, _shape_ids, _tool_base, _wait_delivered, turn_result_from_blocks,
    )
    paired = paired_batches is not None
    if goal:
        planned = confirmed_plan_count(blocks, goal.kind, paired=paired)
        if planned > goal.count:
            # #1067: a confirmed quote_plan is the turn's deliverable list (agent_plan skills ask
            # "设计一套…" with no number; the plan then fixes 3 boards).
            goal = replace(goal, count=planned, final_freeze=0)
    sc = SelfCheck(goal)
    if not goal:
        return sc
    generated = 0
    text_out = 0
    html_ids: dict[str, None] = {}
    asked_input = attempted = False
    attempt_tools = _attempt_tools()
    paired_ids: dict[str, None] = {}
    animation_jobs: set[str] = set()
    submitted: list[str] = []   # job/shape ids from paid submits of the goal kind, in order
    for b in blocks or []:
        if not isinstance(b, dict) or b.get("type") != "tool_result":
            continue
        name = _tool_base(str(b.get("name") or ""))
        data = _json_obj(str(b.get("text") or ""))
        # animate_image can place WebP or MP4. In a film delivery it is
        # never a static cover, and only a verified video can count.
        animation = paired and name == "animate_image"
        kind = "video" if animation else _SHAPE_TYPE.get(name)
        if (name != "wait_generation" and name in attempt_tools and kind == goal.kind
                and b.get("status") not in ("error", "cancelled") and isinstance(data, dict)
                and not data.get("cancelled") and data.get("status") not in ("error", "declined", "cancelled")):
            for sid in data.get("ids") or []:
                if sid and str(sid) not in submitted:
                    submitted.append(str(sid))
                    if animation:
                        animation_jobs.add(str(sid))
        if name == "wait_generation":
            results = data.get("results") if isinstance(data, dict) else None
            batch_status = b.get("status")
            usable = batch_status not in ("error", "cancelled") or _mixed_wait(data, batch_status)
            if not paired and not isinstance(results, list) and b.get("status") in ("error", "cancelled"):
                submitted.clear()  # the wait itself failed: nothing is known to be in flight
            for r in results if isinstance(results, list) else []:
                if not isinstance(r, dict) or r.get("status") == "running":
                    continue
                rid = str(r.get("id") or (paired and r.get("job_id")) or "")
                done_ids = [rid] if rid else []
                if not paired or not rid:
                    done_ids += _shape_ids(r.get("shapes"))
                hit = [i for i in dict.fromkeys(done_ids) if i in submitted]
                if paired and not hit:
                    continue  # another kind's receipt cannot settle this job
                if r.get("status") in ("pending", "queued", "processing"):
                    continue
                if usable and _wait_delivered(r):
                    if paired_batches is not None:
                        raw = r.get("shapes")
                        items = raw if isinstance(raw, list) else [raw]
                        from_animation = any(job in animation_jobs for job in hit)
                        if from_animation and (rid not in hit or r.get("status") != "done"
                                               or not isinstance(r.get("urls"), list) or not r["urls"]
                                               or type(r.get("delivered")) is not int or r["delivered"] < 1
                                               or r.get("placed") is not True or r.get("generation_succeeded") is not True):
                            items = []
                        batch = []
                        for item in items:
                            if isinstance(item, dict) and item.get("type") and item["type"] != goal.kind:
                                continue
                            batch.extend(_shape_ids(item))
                        if from_animation:
                            batch = [sid for sid in batch if animation_video and animation_video(sid)]
                        paired_batches.append((batch, r))
                        prior = len(paired_ids)
                        paired_ids.update(dict.fromkeys(batch))
                        # The same source can appear in multiple placements on the canvas.
                        delivered = r.get("delivered")
                        added = len(paired_ids) - prior
                        generated += min(added, max(0, delivered)) if type(delivered) is int else added
                    else:
                        generated += max(1, len(_shape_ids(r.get("shapes"))))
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
            attempted = True  # a generation was submitted (or errored) this turn: the check applies
        if b.get("status") in ("error", "cancelled"):
            continue
        if not isinstance(data, dict):
            continue
        if name == "add_text" and goal.kind == "text" and data.get("id"):
            text_out += 1
        elif name == "place_html" and goal.kind == "html" and not data.get("error"):
            sid = data.get("id")
            if isinstance(sid, str) and sid and data.get("status") not in ("error", "declined", "cancelled"):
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


def confirmed_plan_count(blocks: list[dict], kind: str, *, paired: bool = False) -> int:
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
            tool = _tool_base(str(step.get("tool") or ""))
            if paired and tool == "animate_image":
                continue  # neither a static poster nor a guaranteed extra video
            if _SHAPE_TYPE.get(tool) != kind:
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
    if sc.cover_mismatch or sc.cover_unverified:
        if sc.goal.last_frame_cover:
            if lk == "zh":
                reason = "静图与视频末帧明显不同。" if sc.cover_mismatch else "无法核实静图与视频末帧是否一致。"
                return reason + "请核对原片和末帧静图，在原位置修正后点继续。不会自动重新生成。"
            return (("The still differs from the last frame. " if sc.cover_mismatch else
                     "Could not verify the still against the last frame. ") +
                    "Check both files, restore the correct one in place and continue. No automatic regeneration.")
        reason = ("封面与视频首帧明显不同。" if sc.cover_mismatch else "无法核实封面与视频首帧是否一致。")
        if lk == "zh":
            return reason + "请核对原片和静封，在原位置修正后点继续。不会自动重新生成。"
        return (("The cover differs from the first frame. " if sc.cover_mismatch else
                 "Could not verify the cover against the first frame. ") +
                "Check both files, restore the correct one in place and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.empty_alpha:
        return ("PNG 全透明，画面中没有可见像素。请检查导出图层，换回可见的原图后点继续。不会自动重新生成。"
                if lk == "zh" else "The PNG is fully transparent. Check the exported layers, restore a visible "
                "image in place and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.actual_pixels and sc.goal.requested_pixels:
        w, h = sc.goal.requested_pixels
        x, y = sc.actual_pixels
        if lk == "zh":
            label = "视频" if sc.goal.kind == "video" else "静图"
            return f"{label}要求原生尺寸 {w}×{h}，实际文件为 {x}×{y}。请在原位置换回符合尺寸的原件后点继续。不会自动重新生成。"
        label = "video" if sc.goal.kind == "video" else "image"
        return (f"Requested {w}×{h} pixels. The {label} is {x}×{y}. "
                "Restore the correct original in place and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.container_unverified:
        label = "MP4" if sc.goal.requested_container == "mp4" else "WebM"
        if lk == "zh":
            return (f"无法确认原片为要求的 {label} 格式。仅修改扩展名不会改变格式。"
                    "请在原位置换回正确文件后点继续。不会自动重新生成。")
        return (f"Could not verify the requested {label} format. Renaming the file does not convert it. "
                "Restore the correct file in place and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.missing_audio:
        return ("要求有声版，但默认播放时没有声音。请检查默认音轨，在原位置换回有声版后点继续。不会自动重新生成。"
                if lk == "zh" else "The requested video with sound has no audio signal on default playback. "
                "Restore the version with sound in place and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.audio_unverified and sc.goal.requires_sound:
        return ("暂时无法核实有声版的音轨。请检查文件和默认音轨，在原位置恢复后点继续。不会自动重新生成。"
                if lk == "zh" else "Could not verify the soundtrack. Check the file and default track, restore it in place "
                "and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.unexpected_audio:
        return ("要求静音，但视频音轨有非零采样。请在原位置恢复静音版后点继续。不会自动重新生成。"
                if lk == "zh" else "The requested silent video has nonzero audio samples. "
                "Restore the silent version in place and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.audio_unverified:
        return ("暂时无法核实视频是否静音。请核对音轨，在原位置恢复静音版后点继续。不会自动重新生成。"
                if lk == "zh" else "Could not verify silence. Check the audio tracks, restore the silent "
                "version in place and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.wrong_aspect and sc.goal.requested_aspect:
        w, h = sc.goal.requested_aspect
        if sc.goal.kind == "image":
            return (f"静图显示画幅与要求的 {w}:{h} 不符。请把正确版本放回原位置后点继续。不会自动重新生成。"
                    if lk == "zh" else f"The still image does not match the requested {w}:{h} aspect ratio. "
                    "Restore the correct version in place and continue. No automatic regeneration.")
        return (f"视频显示画幅与要求的 {w}:{h} 不符。请把正确版本放回原位置后点继续。不会自动重新生成。"
                if lk == "zh" else f"The video does not match the requested {w}:{h} display aspect ratio. "
                "Restore the correct version in place and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.short_clip:
        seconds = f"{max(sc.goal.requested_seconds, sc.goal.final_freeze):g}"
        return (f"视频时长不足 {seconds} 秒。请核对完整原片，恢复到原位置后点继续。不会自动重新生成。"
                if lk == "zh" else f"The video is shorter than the requested {seconds} seconds. "
                "Restore the full clip in place and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.probe_limited:
        return ("已达本地检查上限，尚未核实视频。请检查所需画面、尺寸和时长，"
                "将可核验版本放回原位置后点继续。不会自动重新生成。"
                if lk == "zh" else "The local check limit was reached before the video could be verified. "
                "Check the requested frames, dimensions and duration. Restore a verifiable clip in place "
                "and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.moving_tail:
        return ("要求定格的片尾仍有明显变化。请核对片尾，放回修正后的视频并点继续。不会自动重新生成。"
                if lk == "zh" else "The picture still changes during the requested final freeze. "
                "Restore the corrected clip in place and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.opposite_zoom:
        return ("画面缩放方向似乎与要求相反。请核对推近或拉远的方向，把确认好的视频放回原位置后点继续。不会自动重新生成。"
                if lk == "zh" else "The zoom appears to run in the opposite direction. Check the camera move, "
                "restore the intended clip in place and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.unverified_motion:
        return ("画面变化很小，可能来自压缩，无法确认动画。请核对并放回有清晰动态的版本，再点继续。不会自动重新生成。"
                if lk == "zh" else "The changes may be compression noise. Motion could not be verified. "
                "Restore a version with clear motion and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.static_animation:
        return ("要求的动画画面全程静止。请核对动画原件，恢复到原位置后点继续。不会自动重新生成。"
                if lk == "zh" else "The requested animation is static throughout. Check the original animation, "
                "restore it in place and continue. No automatic regeneration.")
    if sc.media_unavailable and sc.duplicate_output:
        if sc.goal.distinct_images:
            return ("要求不同的图片，但发现了重复画面。请核对各张原图，补回缺少的图片后点继续。不会自动重新生成。"
                    if lk == "zh" else "The requested images must differ, but some are identical. "
                    "Restore the missing originals and continue. No automatic regeneration.")
        return ("多个交付地址指向同一份文件，只计一份。请核对画布引用，补回缺少的原件后点继续。无需重新生成。"
                if lk == "zh" else "Multiple outputs point to the same file and count only once. "
                "Check the canvas links, restore the missing original and continue. No need to regenerate.")
    if sc.media_unavailable and set(sc.by_kind) == {"video"}:
        return ("无法核实该任务的本地动画原件。请检查输出文件和画布引用后点继续，无需重新生成。"
                if lk == "zh" else "Cannot verify this job's local animation. Check the output file and canvas "
                "reference, then continue without regenerating.")
    if sc.media_unavailable:
        return ("画布上的静图或视频文件缺失、无法读取或内容已变。请将原文件恢复到原位置后点继续，无需重新生成。"
                if lk == "zh" else "A local still or video file is missing, empty, inaccessible or has changed. "
                "Restore the original file in place and continue. No need to regenerate.")
    if sc.media_not_visible:
        return ("部分作品在画布上不可见。请检查图层和父画板的隐藏、透明度及裁切，恢复显示后点继续。无需重新生成。"
                if lk == "zh" else "Some media are not visible. Check layer and frame visibility, opacity and clipping. "
                "Restore visibility and continue. No need to regenerate.")
    if sc.media_unverified and set(sc.by_kind) == {"video"}:
        return ("暂时无法从画布核实动画。请检查已有作品，无需重新生成。" if lk == "zh" else
                "Could not verify the animation on the canvas. Check the existing file before generating again.")
    if sc.media_unverified:
        return ("暂时无法从画布核实静图和视频。请先检查已有作品，无需重新生成。" if lk == "zh" else
                "Could not verify the still and video on the canvas. Check the existing files before generating again.")
    if sc.from_native_export:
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
    if sc.pending:
        text += " " + _PENDING_SUFFIX[lk].format(pending=sc.pending, unit=unit)
    if sc.failures:
        text += " " + _FAIL_TEXT[lk].format(r="; ".join(str(f.get("reason") or "") for f in sc.failures[:3]))
    return text


_STEP_LIST = (("已完成：", "已做步骤："), ("Done so far:", "Steps taken:"))


def claims_full_delivery(text: str) -> bool:
    """Only suppress explicit combined success claims, not questions or progress notes."""
    return bool(re.search(r"(?:已全部|均已|都已|全部已)(?:完成|交付|生成)(?=[。！.!]|$)|"
                          r"\b(?:both|all)(?: (?:items|files|outputs))? (?:are |have been )?"
                          r"(?:complete|completed|done|delivered|ready)(?=[.!]|$)", text, re.I))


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
