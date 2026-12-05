"""Validation and local customer-facing rendering of agent output."""
from __future__ import annotations

import re
from collections.abc import Mapping

from ecommerce_callcenter_agent.guardrails.pii import PIIVault, TOKEN


#: What a surface shows in place of a token nothing in scope can turn back into a value.
HIDDEN = "[thông tin đã ẩn]"

#: Keys a person reads. ``content`` is handled apart from these, behind ``sender_type``.
_DISPLAY_KEYS = ("brief_snapshot", "memory", "customer_ref", "assigned_staff_id",
                 "external_ticket_id", "transcript", "preview", "text",
                 # Lịch hẹn gọi lại: lý do hẹn, kết quả nhân viên ghi, và số điện thoại
                 # của hội thoại — đều đi qua đúng chính sách hiển thị này.
                 "note", "outcome", "identifiers", "callback_phone")


def _hide_unrestorable(text: str, vault) -> str:
    """Blank the tokens this vault cannot resolve, before anything new is minted.

    Token numbers come from one counter per vault, so a token carried in from another
    conversation (or from a process that has since restarted) can wear the same number
    as one minted here a moment later. Hiding first is what stops a stale ``[[NAME_1]]``
    from resolving to the person standing next to it in this message.
    """
    def hide(match: re.Match) -> str:
        token = match.group()
        kind = token[2:].split("_", 1)[0]
        return token if vault.resolve(token, kind) is not None else HIDDEN

    return TOKEN.sub(hide, str(text))


def display_text(text, vault, *, owner=False) -> str:
    """One display policy for every chat surface, customer page and workspace alike.

    A name or an address comes back from *this* conversation's vault; a phone, ID or
    bank account stops at its last four digits; anything unresolvable reads as
    :data:`HIDDEN`. Internal token syntax never survives this function.

    What is resolvable is decided against ``vault`` as it stands, while the minting that
    rendering raw text does happens in a copy thrown away per string. Sharing one copy
    across a payload was enough to leak: a stale ``[[PHONE_1]]`` in one field resolved
    to the number minted a field earlier, so two different people read as one.
    """
    # Resolution first, against the vault as given (it may read a stored mapping);
    # then rendering, in a throwaway copy that cannot write anywhere.
    hidden = _hide_unrestorable(text, vault)
    projection = vault.copy()
    return projection.render_owner(hidden) if owner else projection.render_customer(hidden)


def _redact_display_data(value, vault, *, money=False):
    if isinstance(value, dict):
        return {key: _redact_display_data(
            item, vault, money=key.endswith("_vnd") or (money and key == "value"))
                for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_display_data(item, vault) for item in value]
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        if money and isinstance(value, int):
            return value
        text = str(value)
        shown = display_text(text, vault)
        return shown if shown != text else value
    return value


def render_chat_payload(value, vault=None, *, owner=False):
    """Protect chat display projections, never storage, IDs or the vault itself.

    ``vault`` is the conversation's own vault, which is what makes a token readable;
    without one every token reads as :data:`HIDDEN`, because a projection must never
    guess at a mapping it does not hold. One payload is rendered with one vault: a
    caller handling several conversations renders each of them separately, so a token
    is never resolved against another customer's data.

    The vault passed in is only read: rendering mints into throwaway copies, so a
    projection can never write a value into trusted state.

    A message written by the customer is rendered as they typed it, on every chat
    surface. That is a property of the author, not of the reader: the customer page and
    the staff workspace show the same sentence, because a number the customer just typed
    is not protected by hiding it from the person reading their words back. Everything
    else keeps its masking -- the agent's and staff's replies, briefs, memory, previews
    and identifiers -- so a value repeated by the shop still comes back as four digits.

    ``owner`` is kept for callers that still pass it; it no longer changes the customer's
    own content, which is now unconditional.
    """
    return _render(value, vault if vault is not None else PIIVault(), owner)


#: Tin nhắn lồng bên trong một bản tóm tắt hội thoại là một dòng xem trước, không phải
#: khung chat. Hộp thư là màn nhìn nhiều khách cùng lúc, nên ở đó lời của khách vẫn che.
_PREVIEW_KEYS = frozenset({"last_message", "preview"})


def _render(value, vault, owner=False, preview=False):
    if isinstance(value, list):
        return [_render(item, vault, owner, preview) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: _render(item, vault, owner, preview or key in _PREVIEW_KEYS)
              for key, item in value.items()}
    for key in _DISPLAY_KEYS:
        if key in value:
            result[key] = _redact_display_data(value[key], vault)
    if value.get("sender_type") in {"customer", "staff", "agent"} and "content" in value:
        # Lời của chính khách hiện đúng như họ đã gõ, trên mọi bề mặt chat và không phụ
        # thuộc ai đang xem: che số của khách trong chính câu họ vừa viết không bảo vệ được
        # ai — họ vừa gõ nó — mà chỉ làm người đọc tưởng hệ thống nghe sai. Câu của trợ lý
        # và của nhân viên vẫn che: ở đó một con số là thông tin được nhắc lại, không phải
        # lời của người sở hữu nó.
        result["content"] = display_text(
            value["content"], vault, owner=value["sender_type"] == "customer" and not preview)
    return result


#: Something that makes a clause about an order.
_ORDER_SUBJECT = re.compile(r"\bđơn\b", re.IGNORECASE)

#: A clause asserting the order now exists. Matched apart from the subject rather than
#: adjacent to it: the agent said "Đơn hàng Giày sneaker Urban Classic size 39 màu đen,
#: giá 890.000 đồng, thanh toán COD đã được tạo thành công", with nine words between
#: "đơn hàng" and "đã được tạo", and the adjacent pattern that preceded this missed it.
#: The order did not exist -- order.create had been refused by the guard -- and the
#: customer was told it did.
_CREATED_CLAIM = re.compile(
    r"\b(?:đã|vừa)\s+(?:được\s+)?(?:tạo|đặt|lên)\b(?!\s+(?:phiếu|yêu cầu|lịch))"
    r"|\b(?:tạo|đặt|lên)\s+(?:đơn\s+)?(?:hàng\s+)?thành\s+công\b"
    r"|\bđặt\s+hàng\s+thành\s+công\b", re.IGNORECASE)

#: A clause asserting the order was changed. Separate from creation because the
#: evidence differs: a successful order.update proves a change, never a creation.
_UPDATED_CLAIM = re.compile(
    r"\b(?:đã|vừa)\s+(?:được\s+)?(?:cập\s+nhật|đổi|sửa|thay\s+đổi|hủy)\b"
    r"|\b(?:cập\s+nhật|đổi|sửa)\s+(?:đơn\s+)?(?:hàng\s+)?thành\s+công\b",
    re.IGNORECASE)
_AFTER_SALE_COMPLETED = re.compile(
    r"\b(?:đã|vừa)\s+(?:được\s+)?(?:hoàn\s+tiền|đổi\s+(?:xong|hàng|sang|size|cỡ|màu))\b",
    re.IGNORECASE,
)
_PICKUP_SCHEDULE_CLAIM = re.compile(
    r"\b(?:đã|vừa)\s+(?:được\s+)?(?:đặt|lên|xếp)\s+lịch\s+(?:lấy|thu\s+hồi|nhận)\s+hàng\b",
    re.IGNORECASE,
)

#: Words that turn the claim into its opposite, a condition, or a plan. "Đơn chưa được
#: tạo" is a true statement and must pass; "em sẽ tạo đơn" is a promise, not a claim.
_CLAIM_NEGATED = re.compile(
    r"\b(?:chưa|không|chẳng|sẽ|nếu|muốn|cần|vui\s+lòng|có\s+thể|đang)\b",
    re.IGNORECASE)
_CURRENT_PRICE = re.compile(r"\bgiá\s+(?:hôm nay|hiện tại)\b", re.IGNORECASE)
_CONFIDENTIAL_COMMERCIAL_TERMS = re.compile(
    r"\b(?:giá\s+(?:nhập|vốn|mua vào|sàn)|biên\s+lợi\s+nhuận|lãi\s+gộp)\b", re.IGNORECASE
)
#: Any claim about whether stock exists, positive or negative. The negative half was
#: missing, and that is the whole of the defect: the agent said "không có sẵn ... trong
#: catalog" and "không có ... trong kho" about variants holding 5 and 9 units, and both
#: sentences passed a guard watching only for "còn hàng" and "hết hàng". A guard whose
#: coverage depends on which synonym the model reached for is not a guard.
#:
#: Every alternative is anchored on a word that makes the sentence about availability,
#: which a first attempt was not, and five recorded replies showed why. A bare "không
#: còn" caught "không còn chương trình giảm 500k" and "không còn phí 20.000đ" -- a promo
#: and a fee, neither of them stock. A negation allowed to sit several tokens from "tồn
#: kho" caught "chưa thể kiểm tra giá và tồn kho", where the agent was saying it had
#: *not* checked, and also "máy lọc không khí ... giá, tồn kho", because this catalog
#: sells an air purifier and "không" is inside its name. Hence "không/chưa có", never a
#: bare "không", and a named subject after "hết".
_INVENTORY = re.compile(
    r"\b(?:còn hàng|còn tồn|hết hàng|không còn hàng|không có hàng|chưa có hàng"
    r"|không có sẵn|chưa có sẵn|đang hết)\b"
    r"|\bhết\s+(?:hàng|size|màu|mẫu|rồi)\b"
    r"|(?:không|chưa)\s+có\s+(?:\S+\s+){0,8}?(?:trong\s+kho|tồn\s+kho)",
    re.IGNORECASE)

#: A claim that the product is not carried at all, which is a different assertion from
#: stock and takes different evidence. Same anchoring rule: "không/chưa có", so that a
#: sentence merely mentioning the catalog is not read as denying something is in it.
_NOT_IN_CATALOG = re.compile(
    r"(?:không|chưa|chẳng)\s+có\s+(?:\S+\s+){0,8}?"
    r"(?:catalog|danh\s+mục|danh\s+sách\s+sản\s+phẩm)",
    re.IGNORECASE)


def _traces(state: Mapping) -> list[Mapping]:
    """Tool traces from this turn that returned a usable result."""
    usable: list[Mapping] = []
    for trace in state.get("tool_calls") or []:
        if not isinstance(trace, Mapping) or not isinstance(trace.get("name"), str):
            continue
        result = trace.get("result")
        if result is None:
            continue
        # An error result stays: "unknown_sku" is itself evidence of absence. Callers that
        # need a *successful* result (``_successful_tools``) filter errors themselves.
        if isinstance(result, Mapping) and result.get("ok") is False:
            continue
        usable.append(trace)
    return usable


def _call_events(state: Mapping) -> list[dict]:
    """Successful tool events from earlier turns of this call (``tool_calls`` is this turn only)."""
    if not state.get("messages"):
        return []
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    return [event for event in tool_events(dict(state))
            if event["ok"] and isinstance(event.get("name"), str)]


def _successful_tools(state: Mapping) -> set[str]:
    """Names of tools that returned a usable result in this call."""
    # Traces carry the stable business name (for example ``pricing.get_quote``), not the
    # transport/MCP method name (``pricing_get_quote``). A quote taken two turns ago in
    # the same call is the same business date and still evidence.
    names = {trace["name"] for trace in _traces(state)
             if not (isinstance(trace.get("result"), Mapping) and trace["result"].get("error"))}
    names.update(event["name"].replace("_", ".", 1) for event in _call_events(state))
    return names


#: Everything besides ``sku`` that narrows a catalog search. Filters are conjunctive,
#: so any one of these can empty a result on its own -- which means the search says
#: nothing about whether the sku exists.
_NARROWING_ARGS = ("query", "category", "max_price_vnd", "min_room_area_m2")


def _proves_absence(state: Mapping) -> bool:
    """Whether anything here actually shows the sku is not carried.

    A free-text ``catalog.search`` miss does not. Matching is token-AND substring over
    name, brand, category and SKU with no accent folding, so "urban classic trắng 38"
    returns nothing for a product that exists in three colours -- the catalog stores
    "trang", and 38 is in no parent SKU. Treating that as proof of absence is the bug
    this function prevents; without it, widening the stock pattern would only move the
    ungrounded claim from "trong kho" to "trong catalog".

    A sku probe only proves absence when **nothing else narrowed it**. The agent called
    ``catalog.search(sku="SKU-SN-CAS-38-XAM", query=..., category="giay")`` and got
    nothing: the sku is real with nine units in stock, and what emptied the result was
    a category that is not a prefix of "thoi-trang/giay". An earlier version of this
    function accepted any empty search carrying a ``sku`` argument, so it would have
    certified a product that exists.

    What does prove it: a sku-only search that came back empty, or an
    ``inventory.check`` that did not recognise the sku.
    """
    for trace in _traces(state):
        result = trace.get("result")
        if not isinstance(result, Mapping):
            continue
        args = trace.get("args") if isinstance(trace.get("args"), Mapping) else {}
        if (trace["name"] == "catalog.search" and args.get("sku")
                and not result.get("items")
                and not any(args.get(name) for name in _NARROWING_ARGS)):
            return True
        if trace["name"] == "inventory.check" and result.get("error") == "unknown_sku":
            return True
    return False


#: A question particle after the assertion. The agent asking whether an order was
#: created must not be read as it saying one was.
_CLAIM_QUESTION = re.compile(
    r"(?<!\w)(?:chưa|đúng không|phải không|chứ|à)(?!\w)", re.IGNORECASE)


#: Where a clause ends. A full stop between digits is a thousands separator, not a
#: sentence end: splitting on it once put the order subject in one clause and its
#: "đã được tạo" in the next, so the two never met and the false claim passed.
_CLAUSE_BOUNDARY = (
    r"(?<!\d)[.!?;\n]+(?!\d)"
    r"|,\s*(?=(?:tuy nhiên|nhưng|và|em|anh|chị)\b)")


def _clauses(reply: str) -> list[str]:
    """The reply split where a claim cannot span.

    Clause-wise rather than whole-reply, so "Đơn chưa được tạo. Em đã kiểm tra" does not
    read as a creation claim because some later clause contains "đã".
    """
    # A full stop between digits is a thousands separator here, not a sentence end.
    # Splitting on it put "Đơn hàng ... 890" in one clause and "000 đồng ... đã được
    # tạo" in the next, so the subject and its claim never met and the sentence passed.
    boundary = _CLAUSE_BOUNDARY
    return [part for part in re.split(boundary, reply or "") if part.strip()]


def _completion_claim(reply: str) -> str | None:
    """Whether this reply tells the customer an order is now done, and which kind.

    Returns ``"created"``, ``"updated"`` or ``None``. A question is not a claim, and a
    negated or planned statement is not a claim -- blocking those would stop the agent
    saying true and useful things.
    """
    for clause in _clauses(reply):
        if not _ORDER_SUBJECT.search(clause):
            continue
        start = _claim_start(clause)
        if start is None:
            continue
        # Negation is read before the assertion and the question particle after it.
        # Vietnamese marks a yes/no question at the end -- "Đơn hàng đã được tạo chưa
        # ạ?" is the agent asking, not telling -- and the splitter has already taken
        # the question mark away as a boundary, so the particle is the signal left.
        if _CLAIM_NEGATED.search(clause[:start]):
            continue
        if _CLAIM_QUESTION.search(clause[start:]):
            continue
        if _UPDATED_CLAIM.search(clause):
            return "updated"
        if _CREATED_CLAIM.search(clause):
            return "created"
    return None


def _claim_start(clause: str) -> int | None:
    """Where the completion assertion begins, so negation is read before it only."""
    found = [match.start() for pattern in (_UPDATED_CLAIM, _CREATED_CLAIM)
             for match in [pattern.search(clause)] if match]
    return min(found) if found else None


def _order_evidence(state: Mapping) -> dict[str, bool]:
    """What the commerce tools actually confirmed this turn.

    Results, not tool names. A pricing call is never evidence of an order however it
    went: ``pricing.quote_order`` succeeding is what the agent mistook for a created
    order. ``order.create`` has to have returned an id, and ``order.update`` a ticket
    without an error.

    ``order.status`` can show that an order already exists, which grounds a statement
    about one the customer placed earlier -- but only for orders it returned that belong
    to this caller. The tool ORs its selectors, so a lookup by ``order_id`` alone can
    return somebody else's order, and that must not become evidence about this one.
    """
    evidence = {"created": False, "updated": False, "after_sale_requested": False,
                "after_sale_completed": False, "pickup": False}
    for trace in _traces(state):
        name, result = trace["name"], trace.get("result")
        if not isinstance(result, Mapping) or result.get("error"):
            continue
        args = trace.get("args") if isinstance(trace.get("args"), Mapping) else {}
        if name == "order.create" and result.get("order_id"):
            evidence["created"] = True
        elif name == "order.update" and result.get("order_id"):
            status = result.get("status")
            evidence["updated"] |= status in {"updated", "applied", "completed"}
            evidence["after_sale_requested"] |= status in {"request_accepted", "pickup_scheduled"}
            evidence["after_sale_completed"] |= status == "completed" and result.get("action") in {
                "exchange_size", "exchange_product", "return"}
            evidence["pickup"] |= status == "pickup_scheduled"
        elif name == "order.status":
            phone = args.get("customer_phone")
            for order in result.get("orders") or []:
                if not isinstance(order, Mapping) or not order.get("order_id"):
                    continue
                if phone and order.get("customer_phone") != phone:
                    continue
                if not phone:
                    continue
                evidence["created"] = True
    # An order created or updated in an earlier turn of this call is still true now.
    for event in _call_events(state):
        data = event.get("data") or {}
        if event["name"] == "order_create" and data.get("order_id"):
            evidence["created"] = True
        elif event["name"] == "order_update" and data.get("order_id"):
            status = data.get("status")
            evidence["updated"] |= status in {"updated", "applied", "completed"}
            evidence["after_sale_requested"] |= status in {"request_accepted", "pickup_scheduled"}
            evidence["after_sale_completed"] |= status == "completed" and data.get("action") in {
                "exchange_size", "exchange_product", "return"}
            evidence["pickup"] |= status == "pickup_scheduled"
    return evidence


def grounded_output(reply: str, state: Mapping) -> str:
    """Fail closed for live commerce claims that require a successful tool result.

    This is deliberately narrow. Policy wording and ordinary product advice may be grounded
    in the RAG/context projections; only claims of a completed order, a *current* price, or
    live inventory are impossible to verify from those projections alone.
    """
    tools = _successful_tools(state)
    # Checked against what the commerce system did, not against which tool ran: the agent
    # once announced a created order while order.create had been refused and only a price
    # quote had run. Nothing here creates the order to make the sentence true --
    # order_create has no idempotency key, so a response is never a reason to retry.
    evidence = _order_evidence(state)
    checks = (
        (_CONFIDENTIAL_COMMERCIAL_TERMS.search, True,
         "Theo chính sách bảo mật, em chỉ có thể chia sẻ giá bán và ưu đãi công khai của shop ạ."),
        (lambda text: _completion_claim(text) == "created", not evidence["created"],
         "Em chưa có kết quả tạo đơn được xác minh, em kiểm tra lại rồi xác nhận với mình ạ."),
        (lambda text: _completion_claim(text) == "updated", not evidence["updated"],
         "Em chưa có kết quả cập nhật đơn được xác minh, em kiểm tra lại rồi xác nhận với mình ạ."),
        (_AFTER_SALE_COMPLETED.search, evidence["after_sale_requested"] and not evidence["after_sale_completed"],
         "Shop đã ghi nhận yêu cầu đổi trả. Kết quả sẽ được xác nhận sau khi xử lý ạ."),
        (_PICKUP_SCHEDULE_CLAIM.search, evidence["after_sale_requested"] and not evidence["pickup"],
         "Shop đã ghi nhận yêu cầu đổi trả. Lịch lấy hàng và kết quả xử lý sẽ được xác nhận sau ạ."),
        (_CURRENT_PRICE.search, not ({"pricing.get_quote", "pricing.quote_order"} & tools),
         "Em chưa có báo giá hiện hành được xác minh, em tra cứu lại giá rồi báo mình ạ."),
        # Before the stock rule: "không có trong catalog" is an availability claim too, and
        # an unrecognised sku grounds it where an inventory count never could.
        (_NOT_IN_CATALOG.search, not _proves_absence(state),
         "Em chưa xác minh được sản phẩm này có trong danh mục hay không, em tra lại theo mã sản phẩm rồi báo mình ạ."),
        (_INVENTORY.search, "inventory.check" not in tools,
         "Em chưa có kết quả tồn kho được xác minh, em kiểm tra lại rồi báo mình ạ."),
    )
    notes: list[str] = []
    for claims, unsupported, note in checks:
        if not unsupported or not claims(reply):
            continue
        # Remove only the sentences making the unverified claim: the advice around them
        # (which product fits, a question back to the customer) is still the answer. The
        # note then tells the customer what is not yet verified.
        kept = [sentence for sentence in re.split(r"(?<=[.!?])\s+", reply)
                if sentence.strip() and not claims(sentence)]
        reply = " ".join(kept).strip()
        notes.append(note)
    return " ".join([reply, *notes]).strip() if notes else reply


def validate_output(reply: object, state: Mapping | None = None) -> str:
    """Require final text and ground live-commerce assertions in tool evidence."""
    if not isinstance(reply, str):
        raise TypeError("Agent loop phải kết thúc bằng phản hồi text.")
    if not reply.strip():
        raise ValueError("Agent loop phải kết thúc bằng phản hồi không rỗng.")
    return grounded_output(reply, state) if state is not None else reply


def render_output(vault, text: str) -> str:
    """Restore known display data, retaining partial masks on sensitive identifiers."""
    return vault.render_customer(text)


def owner_decision(owner: str, epoch: int, latest_owner: str, latest_epoch: int,
                   latest_version: int, turn_version: int) -> tuple[str, bool]:
    """Return the effective owner and whether this graph branch may commit."""
    effective_owner = owner
    if latest_epoch == epoch and latest_owner != "agent":
        effective_owner = latest_owner
    valid = (effective_owner == "agent" and latest_epoch == epoch
             and latest_version == turn_version)
    return effective_owner, valid
