"""Filler sentences for the wait before the agent has anything to say (design §7.5).

A filler is a sentence the voice layer speaks while the agent works: it names what is being
done ("em kiểm tra giá mới nhất cho chị nhé") so the line does not go silent. It is built from
the turn's own context — the kind of job the customer asked for, the product they named, how to
address them, whether they are upset — and does not repeat a line until every suitable one was used.

Hard rules, enforced by tests over every frame in the library:
* it carries no claim: no digit, no price, no stock or policy statement, no promise of a result;
* it begins with "Dạ" and keeps the shop's register.
The kind is read from the customer's words by closed lexical cues for *topics* (price, stock,
order...), not from any list of sentences.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

KINDS = ("callback", "order_change", "order_create", "order_status", "search", "stock", "price", "policy", "generic")

# Frames: {who} is how the agent addresses the customer ("chị Hoa", "anh"); {product} is the
# product the customer named, when the voice layer resolved one. A frame that needs {product}
# is only used when there is one.
STOCK_WAIT_LINE = "Dạ, em xem kho ạ."
ALTERNATE_STOCK_WAIT_LINE = "Dạ, em kiểm tra kho ạ."
CHECK_WAIT_LINE = "Dạ, em kiểm tra một chút ạ."
PRE_TOOL_WAIT_LINE = "Dạ, em xem ạ."
WAIT_LINES = {
    "price": "Dạ, em xem giá ạ.",
    "stock": STOCK_WAIT_LINE,
    "policy": "Dạ, em xem chính sách ạ.",
    "order_status": "Dạ, em kiểm tra đơn ạ.",
}

FRAMES: dict[str, tuple[str, ...]] = {
    "price": (
        "Dạ, để em xem giá cho {who} nhé.",
        "Dạ để em xem giá và khuyến mãi cho {who} ạ.",
        "Dạ vâng, em xem bảng giá rồi báo {who} ngay ạ.",
        "Dạ để em kiểm tra giá của {product} cho {who} nhé.",
        "Dạ em xem giá {product} hiện tại cho {who} ngay ạ.",
    ),
    "stock": (
        "Dạ, để em xem còn hàng cho {who} nhé.",
        "Dạ em xem kho giúp {who} ngay đây ạ.",
        "Dạ {who} đợi em chút, em xem {product} còn hàng không nhé.",
        "Dạ để em kiểm tra {product} trong kho cho {who} ạ.",
        STOCK_WAIT_LINE,
    ),
    "order_status": (
        "Dạ {who} chờ em tra đơn một chút nhé.",
        "Dạ để em kiểm tra tình trạng đơn của {who} ạ.",
        "Dạ em xem đơn giúp {who} ngay ạ.",
    ),
    "order_change": (
        "Dạ để em xem đơn và chính sách đổi trả nhé.",
        "Dạ {who} chờ em xem đơn rồi hỗ trợ ngay ạ.",
        "Dạ để em xem lại đơn của {who} ngay ạ.",
    ),
    "order_create": (
        "Dạ để em ghi đơn cho {who} nhé.",
        "Dạ {who} chờ em lên đơn một chút ạ.",
    ),
    "search": (
        "Dạ để em tìm mẫu phù hợp cho {who} nhé.",
        "Dạ {who} chờ em tìm giúp một chút ạ.",
    ),
    "callback": (
        "Dạ để em đặt lịch gọi lại cho {who} nhé.",
        "Dạ em ghi lại lịch hẹn cho {who} ngay ạ.",
    ),
    "policy": (
        "Dạ để em xem lại chính sách cho {who} nhé.",
        "Dạ {who} chờ em kiểm tra thông tin này nhé.",
    ),
    "generic": (
        "Dạ {who} chờ em một chút nhé.",
        "Dạ vâng ạ, để em xem giúp {who}.",
        "Dạ em kiểm tra ngay ạ.",
    ),
}

#: Said first when the customer is complaining, in place of a neutral frame.
APOLOGY_FRAMES = (
    "Dạ em xin lỗi {who}, em kiểm tra ngay ạ.",
    "Dạ em rất tiếc, {who} chờ em xem ngay nhé.",
)

#: A second filler, for a wait that is still going on. No apology (a wait is not a fault, and an apology on every turn
#: grates) and no "almost done" (the wait may be long): it only says the work goes on.
LONG_WAIT_FRAMES = (
    "Dạ {who} chờ em thêm chút nữa nhé.",
    "Dạ em đang kiểm tra, {who} đợi em chút ạ.",
    "Dạ vâng, em đang xem cho {who} đây ạ.",
)

#: Short, natural conversational acknowledgements for non-lookup turns (greetings, deferrals, goodbyes)
#: so the bot never says "để em kiểm tra" when the customer is simply wrapping up or acknowledging.
BRIEF_ACK_FRAMES = (
    "Dạ vâng ạ.",
    "Dạ vâng {who} ạ.",
)

#: Business tool name (the ``tool_planned`` event) → the job a filler names. A tool not listed
#: leaves the kind to the customer's words; a transfer gets no filler (the agent announces it).
TOOL_KINDS: dict[str, str | None] = {
    "pricing.get_quote": "price", "pricing.quote_order": "price", "catalog.search": "search", "order.create": "order_create",
    "crm.get_customer": "generic", "crm.register_customer": "generic",
    "inventory.check": "stock", "order.status": "order_status", "order.update": "order_change",
    "policy.search": "policy", "schedule.callback": "callback", "handoff.transfer": None,
}

#: The transcript was unusable (noise, silence, the model unsure): ask again, never guess.
#: Consecutive failures move down the list; the last offers a callback or a person.
REPEAT_FRAMES = (
    ("Dạ em nghe chưa rõ ạ, {who} nói lại giúp em được không ạ?",
     "Dạ xin lỗi {who}, em chưa nghe kịp, {who} nhắc lại giúp em nhé."),
    ("Dạ tiếng hơi nhỏ ạ, {who} nói chậm lại giúp em một chút nhé.",
     "Dạ đường truyền đang hơi rè, {who} nói lại giúp em lần nữa được không ạ?"),
    ("Dạ em vẫn chưa nghe rõ ạ. {who} muốn em gọi lại sau, hay em chuyển máy cho nhân viên hỗ trợ ạ?",),
)

#: The agent could not answer this turn (error, timeout): no claim, ask to go on.
FAILURE_FRAMES = (
    "Dạ em xin lỗi, hệ thống bên em đang chậm một chút, {who} nói lại giúp em được không ạ?",
    "Dạ em xin lỗi {who}, em chưa xử lý kịp, {who} nhắc lại giúp em nhé.",
)

_CUES: tuple[tuple[str, re.Pattern], ...] = (
    ("callback", re.compile(r"gọi\s+lại|hẹn\s+(?:lịch|giờ|gọi)|nhắc\s+lại")),
    ("order_change", re.compile(r"đổi\s+(?:size|cỡ|màu|hàng|địa\s+chỉ|sang)|trả\s+(?:hàng|lại)|hoàn\s+(?:hàng|tiền)|"
                                r"hủy\s+đơn|sửa\s+đơn")),
    ("order_status", re.compile(r"vận\s+đơn|đơn\s+(?:hàng|của|em|chị|anh|đó|kia|hôm)|giao\s+(?:tới|đến)\s+đâu|"
                                r"tình\s+trạng\s+đơn|tra\s+đơn|bao\s+giờ\s+(?:nhận|giao|tới)")),
    ("stock", re.compile(r"còn\s+hàng|có\s+hàng|hết\s+hàng|tồn\s+kho|có\s+sẵn|còn\s+không|còn\s+màu|còn\s+size|còn\s+cỡ")),
    ("policy", re.compile(r"bảo\s+hành|chính\s+sách|đổi\s+trả|quy\s+định|điều\s+kiện|freeship|phí\s+(?:ship|giao)")),
    ("price", re.compile(r"\bgiá\b|bao\s+nhiêu|khuyến\s+mãi|ưu\s+đãi|giảm\s+giá|\bsale\b|rẻ\s+hơn|mắc|đắt")),
)
_COMPLAINT = re.compile(r"phàn\s+nàn|khiếu\s+nại|\bbực|\btức\s+(?:giận|quá|lắm)|chậm\s+quá|mãi\s+(?:chưa|không)|sao\s+(?:chưa|lâu)|"
                        r"\blỗi\b|hỏng|sai\s+(?:hàng|đơn|size|màu)|thất\s+vọng|không\s+hài\s+lòng")
_INQUIRY_OR_ACTION = re.compile(
    r"\?|\b(?:không|chưa|sao|nào|đâu|bao\s+nhiêu|mấy|gì|như\s+thế\s+nào|thế\s+nào|như\s+nào|"
    r"kiểm\s+tra|tra\s+cứu|tra\s+giúp|xem\s+giúp|tìm\s+giúp|tư\s+vấn|báo\s+giá|báo\s+lại|"
    r"lên\s+đơn|ghi\s+đơn|đặt\s+(?:hàng|đơn|lịch|mua)|muốn\s+(?:mua|lấy|hỏi|đặt|đổi|trả)|"
    r"chốt\s+(?:đơn|mẫu|luôn)|đổi|trả|hoàn|hủy|sửa|cập\s+nhật|chuyển\s+(?:máy|nhân\s+viên)|"
    r"gặp\s+nhân\s+viên|nhờ\s+(?:em|bên|shop)|giúp\s+(?:anh|chị|em|mình))\b"
)
_PRODUCT_ADVICE = re.compile(r"\b(?:tư\s+vấn|gợi\s+ý|muốn\s+hỏi|loại\s+nào\s+phù\s+hợp)\b")
_SELF_CALL_BACK = re.compile(
    r"(?:anh|chị|mình|tôi)\s+(?:sẽ\s+)?gọi\s+lại(?:\s+em|\s+shop|\s+nhờ\s+em|\s+sau)"
)
_SELF_DEFERRAL = re.compile(
    r"\b(?:để\s+(?:anh|chị|mình|tôi)\s+(?:hỏi|bàn|xem\s+lại|cân\s+nhắc|suy\s+nghĩ)|"
    r"(?:chốt|hỏi|bàn)\s+xong\s+(?:anh|chị|mình|tôi)\s+(?:sẽ\s+)?gọi\s+lại|"
    r"chưa\s+(?:nhờ\s+)?lên\s+đơn\s+đâu)\b"
)
_DIRECT_QUESTION = re.compile(
    r"\?|\b(?:không\s+(?:em|ạ|shop)|chưa\s+(?:em|ạ|shop)|bao\s+nhiêu|thế\s+nào|như\s+nào|sao\s+(?:em|vậy))\b"
)


def topic_of(transcript: str) -> str:
    """The kind of job the customer's words ask for, or ``generic``."""
    text = transcript.casefold()
    for kind, cue in _CUES:
        if kind == "callback" and (_SELF_CALL_BACK.search(text) or _SELF_DEFERRAL.search(text)) and not re.search(
            r"hẹn\s+(?:lịch|giờ|gọi)|em\s+gọi\s+lại", text
        ):
            continue
        if cue.search(text):
            return kind
    return "generic"


def wait_line(transcript: str, tool: str, *, sku: str | None = None,
              origin: str | None = None, previous: str | None = None) -> str | None:
    """Name only work that matches the request and is safe to announce before a result."""
    kind = TOOL_KINDS.get(tool)
    topic = topic_of(transcript)
    if kind == "search":
        return CHECK_WAIT_LINE if topic == "generic" and not is_conversational_turn(transcript) else None
    if kind != topic or kind not in WAIT_LINES:
        return None
    if kind == "stock":
        if not sku:
            return None
        if origin != "voice_inventory":
            from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

            if {item for _, item in product_mentions(transcript)} != {sku}:
                return None
        if previous == STOCK_WAIT_LINE:
            return ALTERNATE_STOCK_WAIT_LINE
    return WAIT_LINES[kind]


def pre_tool_wait_line(transcript: str) -> str | None:
    """A neutral line for clear lookups and requests for advice."""
    text = transcript.casefold().strip()
    lookup = topic_of(text) in WAIT_LINES and _INQUIRY_OR_ACTION.search(text)
    if (not lookup and not _PRODUCT_ADVICE.search(text)) or is_complaint(text):
        return None
    if _SELF_DEFERRAL.search(text) or re.search(
        r"\b(?:lên đơn|ghi đơn|đặt|chốt|hủy|sửa|cập nhật|chuyển máy|gặp nhân viên|gọi lại|đổi|trả|hoàn)\b", text
    ):
        return None
    return PRE_TOOL_WAIT_LINE


def is_conversational_turn(transcript: str) -> bool:
    """True when the customer is greeting, acknowledging, or deferring ("để chị hỏi chồng rồi gọi sau")
    with no question or action request — speaking "để em kiểm tra" here sounds unnatural."""
    text = transcript.casefold().strip()
    if not text:
        return True
    if is_complaint(text):
        return False
    if _SELF_DEFERRAL.search(text) and not _DIRECT_QUESTION.search(text):
        return True
    if topic_of(text) != "generic":
        return False
    return not bool(_INQUIRY_OR_ACTION.search(text))


def address_title(who: str) -> str:
    """"chị Hoa" → "chị", "anh Nam" → "anh": a filler says the title only, never the name.

    A line made of fixed words is synthesized once and kept (``CachedSpeech``), so it plays the moment its
    timer fires; a line with the customer's name in it is new every time and costs a synthesis (~0.7 s) of
    TTFA. The agent's own sentences still use the name.
    """
    words = who.split()
    return words[0] if words and words[0] in ("anh", "chị") else who.strip() or "chị"


def is_complaint(transcript: str) -> bool:
    return bool(_COMPLAINT.search(transcript.casefold()))


def all_frames() -> tuple[str, ...]:
    return (*[f for frames in FRAMES.values() for f in frames], *APOLOGY_FRAMES, *LONG_WAIT_FRAMES,
            *BRIEF_ACK_FRAMES, *[f for frames in REPEAT_FRAMES for f in frames], *FAILURE_FRAMES)


@dataclass
class FillerContext:
    transcript: str
    who: str                       # "chị Hoa", "anh", "chị"
    product: str | None = None     # product name the customer named, resolved by the voice layer
    patience: float = 1.0          # < 0.4: the customer is running out of patience → shortest frames
    kind: str | None = None        # the job, when the agent already said which tool it runs


@dataclass
class FillerComposer:
    """One per call: remembers what it said, so a line comes again only after every suitable one was used, and never
    twice in a row. (A turn can wait 10 s; saying nothing then is worse than a line the customer heard before.)"""

    used: set[str] = field(default_factory=set)
    spoken: int = 0
    last: str | None = None

    def compose(self, ctx: FillerContext, *, long_wait: bool = False, brief_ack: bool = False) -> str | None:
        """A filler for this turn, or ``None`` when there is no suitable sentence at all."""
        who = ctx.who.strip() or "chị"
        kind = ctx.kind if ctx.kind in FRAMES else topic_of(ctx.transcript)
        if brief_ack:
            candidates = list(BRIEF_ACK_FRAMES)
        elif long_wait:
            candidates = list(LONG_WAIT_FRAMES)
        else:
            candidates = []
            if is_complaint(ctx.transcript) and kind in ("order_status", "order_change", "generic"):
                candidates += APOLOGY_FRAMES
            candidates += FRAMES[kind]
            if kind != "generic":
                candidates += FRAMES["generic"]
        usable = [f for f in candidates if "{product}" not in f or ctx.product]
        if ctx.patience < 0.4 and not long_wait:
            usable = sorted(usable, key=len)
        if not usable:
            return None
        fresh = [f for f in usable if f not in self.used]
        if not fresh:                                    # all said: start over, but not with the line just said
            self.used.difference_update(usable)
            fresh = [f for f in usable if f != self.last] or usable
        usable = fresh
        frame = usable[self.spoken % len(usable)] if ctx.patience >= 0.4 else usable[0]
        self.used.add(frame)
        self.last = frame
        self.spoken += 1
        return frame.format(who=who, product=ctx.product or "")
