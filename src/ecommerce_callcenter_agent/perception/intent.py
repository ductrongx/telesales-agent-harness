"""What the customer means this turn, read by rules from the canonical text.

Every decision that depends on what the customer *means* -- placing or changing an order on
their word, a transfer the playbook requires, a deferral, an objection, a customer coming back
about an earlier contact -- reads the same small reading, made once per customer turn here.

The rules are code, not a service: they run in microseconds, never fail, give the same answer
for the same words, and can be read, tested and corrected. What keeps them steady when people
word the same thing differently is not a longer phrase list but three habits:

* they read the **canonical text** (``perception/normalize.py``: shorthand expanded, accents
  restored where sure) and match each pattern on both the accented and the accent-folded form,
  so a message typed without accents reads like one typed with them;
* they read **structure** -- a verb of ordering, an object, a negation or a question in the same
  clause -- rather than whole sentences, and every wording class is covered by the tests with
  variants (accents, shorthand, politeness), never by one sentence copied from a scenario;
* a decision is **graded**: ``1.0`` clear, ``0.5`` possible (consumers keep their hands off),
  ``0.0`` absent. The thresholds ``YES`` and ``NO`` are where consumers act or refuse.

Who asks for a person, and health or child-safety questions, are read by
``perception/handoff_intent.py``, a module of its own because a wrong answer there costs most.
"""
from __future__ import annotations

import re
from typing import Any

from ecommerce_callcenter_agent.perception.accents import fold
from ecommerce_callcenter_agent.perception.handoff_intent import normalise, read_handoff

YES = 0.7
NO = 0.3
UNSURE = 0.5


def _f(pattern: str) -> re.Pattern:
    """A pattern written without accents, matched against the folded text."""
    return re.compile(pattern)


# -- ordering --------------------------------------------------------------------------------
#
# A go-ahead is a *performative*: a verb of ordering or changing an order, said as an assertion
# about now. What decides is not which phrase the verb sits in ("chốt luôn", "chốt giúp anh",
# "chốt 1 máy" are all the same act) but what surrounds it:
#
#   * the verb itself       -- a closed set of ordering and order-changing verbs;
#   * an operator before it -- negation, condition, hypothesis, "only"/"only then", intention
#                              ("định", "sẽ"): the customer is not doing it now;
#   * a nominal use         -- "theo ngày tạo đơn", "việc đặt hàng": a noun, not an act;
#   * a later time after it -- "chốt ngày hai mươi ba": an act, but not this turn's;
#   * a question            -- a clause that asks is a request only with a request marker next to
#                              the verb ("lên đơn giúp chị", "chốt luôn nhé").
#
# One scope rule for all of these, so a new way of wording the same thing falls under the same rule.

_ORDER_VERB = (
    r"(?:chot(?! (?:lai )?(?:doi|sua|cap nhat|huy|tra)\b)"
    r"(?! (?:(?:tam|lai|truoc|luon|nhe) ){0,2}(?:dia chi|gia|lich|phuong an|phuong thuc|thong tin)\b)|"
    r"dat(?! (?:lich|cau|ten|bao thuc|mat khau|lai))|"
    r"lay(?! (?:lai|ra|hoa don|ma|thong tin|bao gia|so|ket qua|lich|tien|dia chi|nguoi))|"
    r"mua|len don|tao don|lam don|xuat don|order|tach(?: \w+){0,2}? don|"
    r"xac nhan (?:don|dat|mua)|dong y (?:dat|mua|lay|chot|len don|don))")
_CHANGE_VERB = (
    r"(?:(?:doi|sua|cap nhat|thay) (?:\w+ ){0,4}?(?:dia chi|size|co|mau|san pham|hang|so luong|don|sang)|"
    r"doi (?:not )?(?:(?:noi|cho|diem) )?nhan(?: hang)? (?:sang|ve|den|toi|thanh)|"
    r"(?:doi|chuyen) (?:\w+ ){0,12}?tu (?:(?:size|co|mau) \w+|\d+) "
    r"(?:qua|sang|len|xuong) (?:size|co|mau|\d+)|"
    r"(?:doi|chuyen|nang|ha|nhich|lui|tang|giam) (?:(?:han|luon|them) )?(?:qua|sang|len|xuong) "
    r"(?:(?:size|co|ban|bien the|mau)(?: (?:to|lon|nho|rong|moi))? \w+|\d+|xxl|xl|xs|[sml])\b|"
    r"(?:len|xuong) (?:size|co) (?:\d+|xxl|xl|xs|[sml])\b|"
    r"(?:tao|lap|mo|gui) (?:phieu|yeu cau) (?:doi|tra)(?: hang| don)?|"
    r"huy (?:don|dat)|(?<!kiem )(?<!tra cuu )tra (?:hang|lai|don)|hoan (?:tra|hang)|lam thu tuc doi)")
_ORDER_COMMAND = _f(r"\b" + _ORDER_VERB + r"\b")
_CHANGE_COMMAND = _f(r"\b" + _CHANGE_VERB + r"\b")
_PERFORMATIVE = _f(r"\b(?:" + _ORDER_VERB + "|" + _CHANGE_VERB + r")\b")
_PURCHASE_LEAD = _f(
    r"^(?:(?:da|vang|ok|vay|the|thi|thoi|anh|chi|minh|toi|em) )*"
    r"(?:thong nhat|quyet dinh|(?:gia (?:nay |do )?|nghe |thay )(?:on|chuan|hop ly|duoc|dung roi)"
    r"(?: day| roi| rui)?|"
    r"(?:giam|ha) (?:xuong|con)|(?:tang|nang) (?:len|them)) "
    r"(?=" + _ORDER_VERB + r"\b)"
)
_DIRECT_CHANGE_LEAD = _f(
    r"^(?:(?:da|vang|em|shop|anh|chi|minh|toi|xin|vui long) )*"
    r"(?:(?:ho tro|giup|nho) (?:[a-z]+ )?|(?:voi|va) )(?=" + _CHANGE_VERB + r"\b)"
)
_BUY_COUNT = _f(
    r"^(?:" + _ORDER_VERB + r") (?:co |con |thanh )?"
    r"(?:\d+|mot|hai|ba|bon|tu|nam|sau|bay|tam|chin|muoi) "
    r"(?:cai|chiec|cay|doi|bo|may|hop|tui|goi|mon|combo|san pham)\b"
)

#: Operators that make the verb after them something other than "I do it now". Written without
#: accents, so only words that stay unambiguous folded are here: "chị" and "chỉ" fold together
#: ("chị chốt cái này" is not "only"), as do "dạ"/"đã" and "đúng"/"đừng"; those are read accented below.
_SCOPE_BEFORE = _f(
    r"\b(?:khong|chua|khoi|chang|"                              # negation
    r"neu|gia su|xem co|co nen|hay la|co le|chac la|lieu|"       # condition, hypothesis
    r"truoc khi|sau khi|khi nao|bao gio|khi|"                    # another moment
    r"dinh|tinh|se|"                                             # intention, not act
    r"luc|thoi diem|viec|theo|buoc)\b")
_SCOPE_ACCENTED = {"chỉ", "mới", "đã"}                           # only; only then; already
#: Wanting to do it, while the same message still asks something, is a question.
_DESIRE = _f(r"\b(?:muon|can|mong|xin)\b")
_SCOPE_WINDOW = 4
#: What may stand right before an ordering verb for it to be the clause's own predicate: who does it
#: and how it is said. Any other word there ("ưu đãi mua hai máy", "theo ngày tạo đơn", "chỉ mua")
#: makes the verb part of a noun phrase or of a restriction.
_LEAD = frozenset(
    "anh chi em minh toi ban co chu bac ong ba u um uh uhm vang da oi a ak ok oke okay okie thoi roi vay the "
    "nen xong luon gio bay tiep van cung xin vui long lam on giup gium ho dum cho nho hay cu nua "
    "con muon can mong tien hanh xac nhan dong y".split())
#: A yes/no question about whether it is allowed or possible ("COD được không em"): the answer
#: comes before a decision that only says "nhé"/"nha". A wh-question ("khi nào giao") does not.
_ELIGIBILITY = _f(r"\b(?:duoc|co|con|phai|dung)\b.*\b(?:khong|chu|chua|ha|hay)\b(?: (?:em|anh|chi|a|ak|ah|shop))?\s*$")
_WH = _f(r"\b(?:bao nhieu|bao lau|khi nao|bao gio|o dau|the nao|nhu nao|nao|gi|ai)\b")
_STRONG_MARKER = _f(r"\b(?:luon|ngay|di|nhanh|giup|gium|ho|dum|cho (?:anh|chi|em|minh|toi))\b")
#: A time other than now right after the verb: "chốt ngày hai mươi ba", "đặt tuần sau".
_LATER = _f(
    r"^(?:\w+ ){0,2}?(?:vao )?(?:ngay (?:\d|mai|sau|do|kia|(?:mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi)\b)|"
    r"hom (?:sau|do|kia)|thu (?:hai|ba|tu|nam|sau|bay|\d)|tuan sau|thang sau|mai\b|sang mai|chieu mai|toi mai)")
#: Next to the verb, these make a question a request ("lên đơn giúp chị", "chốt luôn nhé").
_REQUEST_MARKER = _f(r"\b(?:giup|gium|ho|dum|nha|nhe|di|luon|ngay|nhanh|cho (?:anh|chi|em|minh|toi))\b")
#: A question that sets an alternative or a condition is not a request, whatever it contains.
_ALTERNATIVE = _f(r"\b(?:hay phai|hay la|co phai|chu khong|phai khong|dung khong)\b")
_PROHIBITIVE = re.compile(r"(?:^|\W)đừng(?:\W|$)")
#: Walking away from an order (for ``revokes``).
_ORDER_NEGATION = _f(
    r"\b(?:khong|chua|khoi|huy|hoan)\s+(?:(?:muon|can|co|cho|giup|voi|dong y|y|the|nen|duoc|phai|nho)\s+){0,3}"
    r"(?:len don|chot|dat|tao don|lay|mua|ship|gui|giao|xac nhan|cap nhat|dong y)\b|\b(?:huy|hoan)\s+don\b|"
    r"\b(?:do not|don t|dont|not yet|never|no need|cancel)\b|\bde (?:sau|khi khac|lan sau)\b|"
    r"\bchua (?:\w+ ){0,2}(?:quyet|chac|chot)\b|\bdoi y\b|\bthoi (?:khong|khoi|de sau)\b|\bkhong (?:mua|lay|dat) nua\b")
# A confirmation question's “không” does not negate the next clause's verb.
_CONFIRMATION_QUESTION_TAIL = _f(
    r"\b(?:dung|phai) (?:khong|ko)(?: (?:em|anh|chi|a|shop))?(?=\s*[,.;!?\n])")
_DEFERRAL = _f(
    r"\b(?:de (?:anh|chi|em|minh|toi|co|chu|me|bo)?\s*(?:hoi|ban|tinh|suy nghi|can nhac|xem|trao doi|tham khao|coi|nghi)|"
    r"(?<!\bda )(?:hoi|ban|trao doi|tham khao|xin y kien)(?: \w+){0,3}? (?:vo|chong|nguoi nha|gia dinh|ong xa|ba xa|bo me|me|bo)|"
    r"(?:suy nghi|can nhac|trao doi|tham khao|xem xet) them|tinh sau|xem lai da|"
    r"(?:goi|nhan|lien he) lai sau|"
    r"(?:neu can|co gi|khi nao (?:can|quyet|chot))(?:\s+\w+){0,3}?\s+(?:goi|nhan|lien he) lai|"
    r"chua quyet|chua chot|thoi gian (?:suy nghi|can nhac|tinh))\b")
# The customer may want the item and still reserve permission for a later turn.
_WAIT_PARTICLE = re.compile(r"\bhẵng (?:lên|tạo|đặt|làm)\b", re.I)
_WAIT_TO_ORDER = _f(
    r"\b(?:(?:roi|thi) hang (?:len|tao|dat|lam)\b|"
    r"truoc khi (?:len|tao|dat|lam) don|"
    r"(?:bao|tinh|doc) (?:(?:gia|tong(?: tien)?|phi(?: (?:giao(?: hang)?|ship|van chuyen))?)"
    r"(?: (?:va|kem|cong) phi(?: (?:giao(?: hang)?|ship|van chuyen))?)? )?truoc|"
    r"(?:doi|cho) (?:anh|chi|em|minh|toi) (?:chot|xac nhan) (?:roi|moi))\b")
_ASK_FAMILY = _f(r"\b(?:vo|chong|nguoi nha|gia dinh|ong xa|ba xa|bo me|me|bo)\b")
_CONFIRM_PROMPT = _f(
    r"\b(?:xac nhan|dong y|len don|chot don|dat hang|dat don|tao don|lam don|em dat|chot nhe|"
    r"chot (?:giup|gium|ho|luon|ngay)|(?:anh|chi|minh) (?:chot|van (?:muon )?(?:lay|mua|dat)))\b")
_CHANGE_OFFER = _f(r"\b(?:co muon|dong y|xac nhan|de)\b.{0,40}\bem\b")
_ORDER_TOTAL_CONFIRM = _f(
    r"\b(?:tong (?:tien )?don|tong (?:gia tri|thanh toan)(?: don)?) "
    r"(?:la )?(?:\d[\d .,]*(?:dong|trieu|nghin|ngan|d)?|\w+ trieu)\b.*\bdong y\b")
_NON_ORDER_CONFIRM = _f(
    r"\b(?:xac nhan|dong y)\s+(?:(?:giup|cho) em\s+)?"
    r"(?:dia chi|so dien thoai|gio giao|lich hen|size|co giay|mau|da nhan|thong tin)\b"
    r"|\b(?:huong dan|giai thich|chi cach|cach) (?:em |anh |chi |minh )?(?:len|tao|dat|chot|lam) (?:don|hang)\b")
_CONDITIONAL_APPROVAL = _f(r"\b(?:neu|mien la|voi dieu kien|chi khi)\b")
_EXPLICIT_APPROVAL = _f(
    r"^(?:da |vang |ok |okie )?(?:dong y|chinh xac|phai roi)(?: (?:em|anh|chi|nha|nhe|a))*$")
# A spoken offer can invite consent without question punctuation.
_DIRECT_ORDER_OFFER = _f(
    r"^(?:da )?(?:anh|chi|minh) (?:(?:chot|dong y|xac nhan) thi em (?:len|tao) don"
    r"|chot don giao (?:toi|ve|den))\b"
    r"|^(?:da )?(?:de )?em (?:len|tao|dat|lam) don "
    r"(?:\w+ ){0,12}(?:nhe|nha)(?: a)?$"
    r"|\b(?:anh|chi|minh) xac nhan (?:giup|cho) em (?:la )?(?:minh |em )?"
    r"(?:len|tao|dat|lam) don(?: \w+){0,12} (?:nhe|nha)(?: a)?$")
_SHORT_PURCHASE_REPLY = _f(
    r"^(?:(?:da|vang|ok|oke|okay|okie|u|uh) )*(?:anh|chi|em|minh|toi) "
    r"(?:lay|mua|chot)(?: (?:nha|nhe|a|em|luon|roi))*$")
_NON_BINARY_ORDER_PROMPT = _f(
    r"\b(?:mau nao|size nao|co nao|mau gi|mau sac nao|mau sac gi|"
    r"bao nhieu|khi nao|luc nao|o dau|ve dau|dia chi nao|giao dau|"
    r"hay (?:la |de |muon |can |chon |lay |cho |van |chi |anh |em ))\b")

# -- order topic -----------------------------------------------------------------------------

_STATUS_QUERY = _f(
    r"\b(?:toi dau|den dau|giao chua|nhan chua|bao lau|khi nao (?:toi|co|giao|nhan)|tinh trang|trang thai|"
    r"(?:dua|giao|ban giao|chuyen) (?:cho )?(?:shipper|ben giao|don vi van chuyen) (?:chua|roi)"
    r"|kiem tra (?:\w+ ){0,3}?don|tra cuu don|chua (?:thay|nhan|co)(?: duoc)? (?:hang|don))\b")
_EXISTING_ORDER = _f(
    r"\bdon (?:hom truoc|cu|truoc|hang)\b|\bda (?:dat|nhan|mua)\b|\bma don\b|\bdon so\b|\bod\d+\b|"
    r"\bmoi nhan\b|\bdon (?:nay|cua|kia|do)\b|\bdon dat\b|\bdon hang\b|"
    r"\b(?:dat|mua|lay) (?:hom|bua) (?:qua|truoc|kia)\b")
_BUY_WISH = _f(r"\b(?:muon|can|dinh|se|xin) (?:mua|dat|lay|order)\b|\bdat mua\b")

# -- the rest ---------------------------------------------------------------------------------

_COMPETITOR = _f(r"\b(?:ben kia|cho khac|re hon|so sanh|noi khac|hang khac|shop khac)\b")
_PRICE_COMPLAINT_F = _f(
    r"\b(?:cao qua|(?:dat|mac) (?:qua|the|lam|ghe)|hoi (?:dat|mac)|giam (?:them|duoc|gia|chut|bot)|bot (?:duoc|cho|them|chut)|"
    r"chua tin|khong dang|kho chap nhan|vuot ngan sach|qua ngan sach|hoi cao)\b")
_PRICE_COMPLAINT_A = re.compile(r"(?:^|\W)(?:đắt|mắc)(?:\W|$)")
_CLOSING = _f(
    r"\b(?:cam on|thank|tam biet|bye|chao em|chao ban|the thoi|vay thoi|vay nhe|het roi|"
    r"khong can gi them|khong con gi|hen gap lai)\b")
_RETURNING = _f(
    r"\b(?:hom truoc|lan truoc|hom qua|hom kia|tuan truoc|thang truoc|bua truoc|bua qua|vua nhan|vua goi|"
    r"da hoi|da nhan|da goi|hoi .{0,20} roi|nhu lan truoc|goi lai (?:ve|vu|hoi|viec))\b")
_PRICE_OR_STOCK = _f(r"\b(?:gia(?! (?:dinh|dung)\b)|bao nhieu tien|con hang|het hang|ton kho|con khong|co san)\b")
_CALLBACK = _f(
    r"\b(?:goi lai|goi them|alo lai|dien lai|phone lai|lien he lai|hen goi|nhan lai|"
    r"goi cho (?:anh|chi|em|minh|toi|co|chu|a|c) (?:vao|luc|sau)|"
    r"(?:goi|alo|dien|lien he) (?:giup |lai )?(?:cho )?(?:anh|chi|em|minh|toi|co|chu|a|c)\b|"
    r"goi (?:vao|luc|sau|hom|sang|chieu|toi|mai|thu))\b")
_EXPLICIT_CALLBACK_VERB = _f(
    r"\b(?:goi lai|goi them|alo lai|dien lai|phone lai|lien he lai|hen goi|nhan lai|"
    r"goi cho (?:anh|chi|em|minh|toi|co|chu|a|c) (?:vao|luc|sau)|"
    r"goi (?:vao|luc|sau|hom|sang|chieu|toi|mai|thu))\b")
_CALLBACK_AVAILABILITY = _f(
    r"\b(?:tien nghe may|ranh nghe may|nghe may duoc|co the nghe may)\b")
_CALLBACK_INVITATION = _f(
    r"\b(?:anh|chi|em|minh|toi|a|c) (?:tien|ranh) nghe may (?:nha|nhe|a|nhe em|do)\b")
_CALLBACK_DECLINED = _f(
    r"\b(?:khong|chua|khong co|chang|khoi|dung) (?:tien nghe may|ranh nghe may|nghe may|goi|hen|nhac)\b")
_CALLBACK_TIME_PROMPT = _f(
    r"\b(?:goi|lien he|hen)\b.*\b(?:luc nao|gio nao|may gio|khi nao|khung gio|ngay nao|gio cu the)\b"
    r"|\b(?:luc nao|gio nao|may gio|khi nao|khung gio|ngay nao)\b.*\b(?:goi|lien he|nghe may|hen)\b")
_PAST_CALLBACK_REPORT = _f(r"\b(?:da|vua)\s+(?:goi|alo|dien|lien he)\b")
_CUSTOMER_FOLLOWUP = _f(
    r"^(?:anh|chi|co|chu|bac|minh|toi) (?:goi|alo|dien|lien he) lai "
    r"(?:vu|ve|de hoi|hoi tiep)\b")
_QUESTION_WORD = _f(
    r"\b(?:bao nhieu|bao lau|bao gio|khi nao|the nao|nhu nao|o dau|ai|sao|gi|nao|"
    r"(?:co |con |duoc |phai |dung |roi )?(?:khong|chua|hong|ko)|duoc khong|phai khong|dung khong)(?: (?:em|anh|chi|a|ak|ah|ha|vay|nhe|nha|shop|ban))?\s*[?.!]*$"
    r"|\b(?:cho (?:anh|chi|em|minh|toi) hoi|hoi (?:chut|xiu|ti)|kiem tra giup|xem giup|tu van|bao gia|"
    r"co .{1,30} khong)\b")
_RAW_QUESTION_PARTICLE = re.compile(r"(?:^|\s)(?:à|hả|hử|nhỉ|chứ|sao|thế|vậy)\s*[?.!]*$")
_IMPATIENT = _f(
    r"\b(?:(?:noi|hoi|bao) roi|da (?:noi|hoi|bao)|hoi (?:lai|hoai|mai)|bao nhieu lan|met qua|nhanh len)\b")
_MANY_CONTACTS = _f(
    r"\b(?:lan thu (?:ba|3|tu|4|nam|5)|goi (?:may|nhieu|bao nhieu) lan|may lan roi|"
    r"lan truoc (?:\w+ )?(?:bao|noi|hua)(?: \w+){0,3} chuyen)\b")
_STILL_UNRESOLVED = _f(
    r"\b(?:chua (?:duoc )?(?:tu van|giai quyet|ho tro|xu ly|goi lai|ai goi|co ai)|(?:hoai|mai) (?:khong|chua))\b")


def _clean(text: str) -> str:
    return re.sub(r"[^\w\s]", " ", text)


def _words(folded: str) -> str:
    return re.sub(r"\s+", " ", _clean(folded)).strip()


#: "Đúng rồi, anh Tú đây": the yes confirms who is speaking, not an offer made before it.
_SELF_ID = _f(r"\b(?:anh|chi|em|toi|minh|co|chu|bac|ba|ong) \w+ (?:day|nay)\b|\b(?:toi|minh|em|anh|chi) (?:la|ten la)\b")
#: Next to a callback, these make a question a request ("chị xin hẹn ... được không em?").
_CALLBACK_REQUEST = _f(r"\b(?:xin|nho|giup|nhe|nha|muon|can|hen)\b")
_REMINDER_REQUEST = _f(r"\bnhac (?:cho )?(?:anh|chi|minh|toi|co|chu|bac)\b")


_CUSTOMER_WILL_RETURN = _f(
    r"\b(?:anh|chi|co|chu|bac|minh|toi)\s+"
    r"(?:(?:se\s+)?tu\s+|se\s+|(?:hoi|ban|trao doi)\s+(?:voi\s+)?"
    r"(?:gia dinh|nguoi nha|chong|vo)\s+(?:da\s+)?roi\s+(?:tu\s+)?)"
    r"(?:goi|nhan|lien he)\s+lai\b")


def customer_will_return(text: str) -> bool:
    return bool(_CUSTOMER_WILL_RETURN.search(_words(fold(text))))


def _asks_for_callback(text: str) -> bool:
    """A callback asked for or agreed in some clause: stated, or asked with a request word in it.

    "Chị xin hẹn ngày 26 lúc 10 giờ. Bên em gọi được khung đó không?" asks for the callback and checks
    the slot; the check does not take the request back.
    """
    from ecommerce_callcenter_agent.perception.datetimes import names_a_moment

    for said in re.findall(r"[^.!?;\n]+[.!?]*", text or ""):
        clause = fold(said)
        words = _words(clause)
        if _CALLBACK_DECLINED.search(words):
            continue
        if re.search(r"\b(?:doi|chuyen|dieu chinh)\s+(?:gio|lich|cuoc hen|hen)\b", words) \
                and not re.search(r"\b(?:khong|dung|chua)\s+(?:doi|chuyen|dieu chinh)\b", words) \
                and names_a_moment(said):
            return True
        words = _CUSTOMER_WILL_RETURN.sub("", words)
        if _REMINDER_REQUEST.search(words) and names_a_moment(said) and (
            _CALLBACK_REQUEST.search(words) or re.search(r"\bem nhac\b", words)
        ):
            return True
        if re.search(r"\b(?:goi|lien he) them\b", words) and names_a_moment(said):
            return True
        if not _CALLBACK.search(words):
            continue
        if _PAST_CALLBACK_REPORT.search(words) or _CUSTOMER_FOLLOWUP.search(words):
            continue
        has_moment = names_a_moment(said)
        if not _EXPLICIT_CALLBACK_VERB.search(words) and not has_moment:
            continue
        asked = "?" in clause or bool(_QUESTION_WORD.search(words))
        # A question that names when ("em gọi lại cho chị chiều mai được không?") asks for that
        # call; one that names no moment ("gọi lại được không em?") asks whether the shop does.
        if not asked or _CALLBACK_REQUEST.search(words) or has_moment:
            return True
    return False


_OWN_REQUEST = _f(
    r"\b(?:kiem tra|xem|cho (?:\w+ )?(?:biet|xem)|bao (?:gia|lai)|hoi|tinh|gui|goi|tra cuu|ghi chu|cap nhat)\b")


def _short_yes(text: str) -> bool:
    """A yes with at most a few words around it, and no question, refusal, or deferral."""
    from ecommerce_callcenter_agent.agent.working import is_affirmation

    flat = _words(fold(text))
    if "?" in text or _ORDER_NEGATION.search(flat) or _DEFERRAL.search(_deferral_words(text)):
        return False
    # A multi-clause message longer than a brief confirmation without an explicit ordering
    # verb is polite acknowledgement/explanation, not a bare "yes" to place an order.
    if len(flat) > 60:
        return False
    clauses = [c for c in re.split(r"[.,;!\n]+", text) if c.strip()]
    if not clauses:
        return False
    first = fold(clauses[0]).strip()
    # "Đúng rồi, em kiểm tra giúp anh tồn kho nhé": the yes answers one thing and the rest asks for
    # another, so it is that request that the customer made, not a go-ahead to the offer.
    rest = _words(fold(" ".join(clauses[1:])))
    if (_OWN_REQUEST.search(flat) or _SELF_ID.search(flat) or _CLOSING.search(rest)
            or re.search(r"\b(?:kiem lai|nhan lai|nhan (?:anh|chi|em|tin|cho))\b", flat)):
        return False
    return is_affirmation(clauses[0]) or (
        len(clauses) > 1 and first in {"da", "vang", "u", "ok"} and is_affirmation(clauses[1]))


def _is_question(text: str, folded: str) -> bool:
    from ecommerce_callcenter_agent.agent.working import is_yes_no_question

    flat = _words(folded)
    return ("?" in text or bool(_QUESTION_WORD.search(flat)) or bool(_RAW_QUESTION_PARTICLE.search(text))
            or is_yes_no_question(text))


#: A short answer that is only a no: "không", "thôi em", "chưa nhé", "khỏi cảm ơn".
_BARE_NO = _f(r"^(?:khong|ko|k|hong|hok|chua|thoi|khoi)(?: (?:em|anh|chi|a|oi|nhe|nha|ah|dau|cam on|roi|can|co))*$")


def _revokes(text: str, folded: str) -> bool:
    # "không khí" and "không gian" are words, not refusals.
    bare = re.sub(r"không (?:khí|gian)", " ", text)
    flat = _words(fold(bare))
    return bool(_negates_order(bare) or _PROHIBITIVE.search(text) or _BARE_NO.search(flat))


def _negates_order(text: str) -> bool:
    without_question_tails = _CONFIRMATION_QUESTION_TAIL.sub(" ", fold(text))
    return bool(_ORDER_NEGATION.search(_words(without_question_tails)))


def _deferral_words(text: str) -> str:
    # “Hơi bó” describes the fit. Its folded spelling is also how “hỏi bố” is typed.
    return _words(fold(re.sub(r"\bhơi\b", "khá", text, flags=re.I)))


def _act_in_clause(tokens: list[str], accented: list[str], asked: bool, eligibility: bool = False) -> str | None:
    """Whether a clause, given as folded and accented tokens, performs an order or a change now."""
    joined = " ".join(tokens)
    if lead := _PURCHASE_LEAD.match(joined) or _DIRECT_CHANGE_LEAD.match(joined):
        start = lead.group().count(" ")
        tokens, accented = tokens[start:], accented[start:]
        joined = " ".join(tokens)
    for found in _PERFORMATIVE.finditer(joined):
        first = joined[:found.start()].count(" ")
        last = first + found.group().count(" ")
        # "dat" is also "đắt" (dear) and "đạt": the accents tell which.
        if tokens[first] == "dat" and accented[first] not in {"đặt", "dat"}:
            continue
        if any(t not in _LEAD for t in tokens[max(0, first - 2):first]):
            continue
        before = tokens[max(0, first - _SCOPE_WINDOW):first]
        # "đừng" and "đúng" fold together; "đúng" never stands right before an ordering verb.
        if before[-1:] == ["dung"] or _SCOPE_BEFORE.search(" ".join(before)) \
                or _SCOPE_ACCENTED & set(accented[max(0, first - _SCOPE_WINDOW):first]):
            continue
        if _LATER.search(" ".join(tokens[last + 1:last + 6])):
            continue
        marked = bool(_REQUEST_MARKER.search(" ".join(tokens[first:last + 4])))
        wanting = bool(_DESIRE.search(" ".join(before)))
        if asked and (not marked or _ALTERNATIVE.search(joined)):
            continue
        if wanting and not marked and not found.group().startswith(("xac nhan ", "dong y ")):
            continue
        if eligibility and (asked or not _BUY_COUNT.match(" ".join(tokens[first:]))) \
                and not _STRONG_MARKER.search(" ".join(tokens[first:last + 4])):
            continue
        if _CHANGE_COMMAND.fullmatch(found.group()):
            if found.group() == "doi sang" and _ORDER_COMMAND.match(joined[found.end():].lstrip()):
                return "dat_moi"
            return "thay_doi"
        return "dat_moi"
    return None


def _approved_offer(previous: str, text: str, flat: str) -> str | None:
    from ecommerce_callcenter_agent.agent.turn_kind import _acknowledged

    # A yes responds to the last question, not to an ordering verb in a previous sentence.
    prompt = fold(re.split(r"(?<=[.!?])\s+", previous.strip())[-1])
    words = _words(prompt)
    offered = "?" in prompt or _DIRECT_ORDER_OFFER.search(words)
    if (not offered or "?" in text or _SELF_ID.search(flat)
            or _NON_ORDER_CONFIRM.search(prompt) or _NON_BINARY_ORDER_PROMPT.search(prompt)):
        return None
    if not (_acknowledged(text) or _SHORT_PURCHASE_REPLY.fullmatch(flat)
            or _EXPLICIT_APPROVAL.fullmatch(flat)):
        return None
    change = _CHANGE_COMMAND.search(words)
    order = _ORDER_COMMAND.search(words)
    if change and (not order or change.start() < order.start()) and _CHANGE_OFFER.search(words):
        return "thay_doi"
    if _CONFIRM_PROMPT.search(words) and (order or _ORDER_TOTAL_CONFIRM.search(prompt)):
        return "dat_moi"
    return None


def _action_decision(text: str, previous: str, speaker_name: str | None) -> tuple[bool, str | None]:
    accented = normalise(text)
    flat = _words(fold(accented))
    if (_DEFERRAL.search(_deferral_words(accented)) or _PROHIBITIVE.search(accented) or _negates_order(accented)
            or _WAIT_PARTICLE.search(accented) or _WAIT_TO_ORDER.search(flat)
            # “nêu” (state) and “nếu” (if) fold to the same word.
            or _CONDITIONAL_APPROVAL.search(_words(fold(re.sub(r"\bnêu\b", " ", accented))))):
        return False, None
    clauses = []
    speaker = _words(fold(speaker_name or ""))
    self_reference = None
    if speaker:
        names = "|".join(re.escape(name) for name in (speaker, speaker.split()[-1]))
        self_reference = _f(r"^(?:(?:anh|chi|chu|co|bac|ong|ba) )?(?:" + names
                            + r") (?=(?:" + _ORDER_VERB + "|" + _CHANGE_VERB + r")\b)")
    # Preserve decimal amounts while splitting independent questions and instructions.
    for clause in re.split(r"(?<=[!?])|(?<!\d)[.,]|[.,](?!\d)|[;\n]", accented):
        tokens = re.findall(r"\w+", clause)
        words = _words(fold(clause))
        asked = "?" in clause or bool(_QUESTION_WORD.search(words))
        if self_reference and (name := self_reference.match(words)):
            tokens = tokens[name.group().count(" "):]
        clauses.append((tokens, asked))
    eligibility = any(asked and _ELIGIBILITY.search(" ".join(fold(t) for t in tokens))
                      and not _WH.search(" ".join(fold(t) for t in tokens)) for tokens, asked in clauses)
    for tokens, asked in clauses:
        if act := _act_in_clause([fold(t) for t in tokens], tokens, asked, eligibility):
            return True, act if act == "thay_doi" else None
    topic = _approved_offer(previous, text, flat)
    return topic is not None, topic


def _order_topic(flat: str, acts: bool, revoked: bool) -> str | None:
    if acts and not _EXISTING_ORDER.search(flat) and _ORDER_COMMAND.search(flat):
        return "dat_moi"
    existing = _EXISTING_ORDER.search(flat)
    delivery_subject = re.search(
        r"\b(?:don|hang (?:cua|toi|den|giao)|chua (?:thay|nhan|co)(?: duoc)? hang)\b", flat)
    if _STATUS_QUERY.search(flat) and (existing or delivery_subject):
        return "tinh_trang"
    # "một đôi có ..." is a quantity, not the unaccented spelling of "đổi cỡ".
    change_text = re.sub(r"\b(?:mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi|\d+) doi\b", "", flat)
    change = _CHANGE_COMMAND.search(change_text)
    if revoked and not change:
        return None
    if change and (existing or not _ORDER_COMMAND.search(flat)):
        return "thay_doi"
    if acts or _ORDER_COMMAND.search(flat) or _BUY_WISH.search(flat):
        return "dat_moi"
    return None


def read(previous_agent: str, customer: str, typed: str | None = None, *,
         speaker_name: str | None = None) -> dict[str, Any]:
    """The reading of one customer turn. ``previous_agent`` is the agent's last words before it."""
    text = normalise(customer)
    folded = fold(text)
    flat = _words(folded)
    question = _is_question(text, folded)
    revoked = _revokes(text, folded)
    acts, approved_topic = _action_decision(text, previous_agent or "", speaker_name)
    handoff = read_handoff(text, previous_agent or "", typed=typed)

    deferral = None
    if _DEFERRAL.search(_deferral_words(text)):
        asked_family = re.search(r"\b(?:hoi|ban|trao doi|xin y kien)\b", flat) and _ASK_FAMILY.search(flat)
        deferral = "hoi_nguoi_nha" if asked_family else "can_nhac"
    objection = None
    if _COMPETITOR.search(flat):
        objection = "doi_thu"
    elif _PRICE_COMPLAINT_F.search(flat) or _PRICE_COMPLAINT_A.search(text):
        objection = "phan_doi_gia"

    from ecommerce_callcenter_agent.perception.datetimes import names_a_moment

    availability = (_CALLBACK_AVAILABILITY.search(flat) and names_a_moment(text)
                    and not _CALLBACK_DECLINED.search(flat)
                    and (_CALLBACK_INVITATION.search(flat)
                         or _CALLBACK_TIME_PROMPT.search(_words(fold(previous_agent or "")))))
    callback = bool(_asks_for_callback(text) or availability) and not revoked and not customer_will_return(text)
    if not callback and "?" in (previous_agent or "") and _CALLBACK.search(fold(previous_agent or "")):
        callback = _short_yes(text)

    asks_person = 1.0 if handoff.asks_person == "strong" or handoff.accepts_offer \
        else UNSURE if handoff.asks_person == "weak" else 0.0
    health = 1.0 if handoff.health == "strong" else UNSURE if handoff.health == "weak" else 0.0

    return {
        "acts_now": 1.0 if acts else 0.0,
        "asks_person": asks_person,
        "health": health,
        "order_topic": approved_topic or _order_topic(flat, acts, revoked),
        "callback_agreed": 1.0 if callback else 0.0,
        "repeat_unresolved": 1.0 if (_MANY_CONTACTS.search(flat) and _STILL_UNRESOLVED.search(flat))
        or _IMPATIENT.search(flat) else 0.0,
        "revokes": 1.0 if revoked else 0.0,
        "deferral": deferral,
        "objection": objection,
        "returning": 1.0 if _RETURNING.search(flat) else 0.0,
        "closing": 1.0 if _CLOSING.search(flat) else 0.0,
        "asks_price_stock": 1.0 if _PRICE_OR_STOCK.search(flat) else 0.0,
        "asks": 1.0 if question else 0.0,
    }


def _previous_agent_text(messages: list, before: int) -> str:
    from langchain_core.messages import AIMessage

    for message in reversed(messages[:before]):
        if isinstance(message, AIMessage) and not message.tool_calls \
                and isinstance(message.content, str) and message.content.strip():
            return message.content
    return ""


def reading_at(state: dict, index: int) -> dict[str, Any] | None:
    """The reading of the customer message at ``index`` in ``state["messages"]``, if it has words."""
    messages = list(state.get("messages") or [])
    message = messages[index]
    turn_id = (getattr(message, "additional_kwargs", None) or {}).get("turn_id")
    intents = state.get("intents") or {}
    if turn_id is not None and turn_id in intents:
        return intents[turn_id]
    text = (message.additional_kwargs or {}).get("canonical") or message.content
    if not isinstance(text, str) or not text.strip():
        return None
    return read(_previous_agent_text(messages, index), text, typed=message.content)


def reading_for_turn(state: dict, turn_id: str | None = None) -> dict[str, Any] | None:
    """This turn's reading (or another turn's of this call), if it has customer words."""
    from langchain_core.messages import HumanMessage

    turn_id = turn_id or state.get("turn_id")
    intents = state.get("intents") or {}
    if turn_id in intents:
        return intents[turn_id]
    messages = list(state.get("messages") or [])
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if isinstance(message, HumanMessage) \
                and message.additional_kwargs.get("turn_id") == turn_id:
            return reading_at(state, index)
    if turn_id == state.get("turn_id"):
        # Messages without turn ids (built by hand): the current turn is the last customer one.
        for index in range(len(messages) - 1, -1, -1):
            if isinstance(messages[index], HumanMessage):
                return reading_at(state, index)
    return None
