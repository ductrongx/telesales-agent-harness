"""Execute discovered commerce and policy tools through their MCP clients."""
import asyncio
import hashlib
import json
import logging
import re
import time
from itertools import chain

from langchain_core.messages import HumanMessage
from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.guardrails.action import (
    BUDGET_EXEMPT_TOOLS, T_POLICY_S, T_READ_S, T_WRITE_S, check_order_quote, check_tool_call,
    execution_allowed, may_start_tool, remaining_time,
)
from ecommerce_callcenter_agent.guardrails.pii import TOKEN
from ecommerce_callcenter_agent.memory import capture_trace
from ecommerce_callcenter_agent.guardrails.result import mask_crm, safe_payload, safe_tool_trace
from ecommerce_callcenter_agent.tools.mcp_client import TrustedContext
from ecommerce_callcenter_agent.agent.checkout import (
    adequate_delivery_detail, assemble_order_create, assemble_order_update, asked_after_customer, consent_refusal,
    order_quantities, order_refusal, pending_address_update, stated_address_change, stated_delivery_address,
    stated_exchange_order, tool_events,
)
from ecommerce_callcenter_agent.agent.catalog_adapter import search_catalog
from ecommerce_callcenter_agent.agent import timeline
from ecommerce_callcenter_agent.agent.handoff_rules import (
    FORBIDDEN_FEEDBACK, handoff_sent,
)
from ecommerce_callcenter_agent.agent.turn_kind import classify_turn

#: Attached to an order created with no delivery address (none said, none on an earlier order).
ADDRESS_PENDING_NOTE = (
    "Đơn đã tạo nhưng chưa có số nhà, tên đường giao hàng. Báo khách đơn đã lên, rồi xin số nhà "
    "và tên đường cụ thể MỘT lần (không hỏi lại tỉnh/quận nếu đã biết). Khách đọc thì gọi "
    "order_update(action=update_address) với địa chỉ đó; khách chưa có hoặc không muốn đọc thì nói "
    "nhân viên sẽ gọi xác nhận khi xác nhận đơn, không hỏi lại.")

_GUARD_FEEDBACK = {
    "quote_required": "No current quote is available. Quote the selected basket before creating an order.",
    "order_level_quote_required": "This order has multiple units; obtain a pricing_quote_order quote and use its exact lines and per-unit prices.",
    "basket_product_unresolved": "Ask which model the customer wants for the unresolved item. Keep the other quantities. Do not quote a basket total or place an order yet.",
    "quote_items_changed": "Bind each requested quantity to its own product line. Repeat the quote using the exact requested quantities and products, without guessing a substitution.",
    "quote_price_mismatch": "The order lines do not match the current quote. Use the quoted SKU, quantities, and exact per-unit prices; do not substitute a variant SKU.",
    "order_not_owned": "That order ID is not in the resolved customer's CRM orders. Look up an order from the customer's CRM record; do not use a customer ID or guess.",
    "trusted_identity_required": "This needs the customer's record. Ask the customer, in shop language, for the phone number they order with; never mention systems, identity checks or internal limits.",
    "phone_required": "To place this for the customer you need the phone number they want it under. Ask for it naturally, in shop language, then retry; never mention systems or identity checks.",
    "trusted_argument_requires_context": "Customer identity fields are host-supplied and must be omitted from the tool arguments.",
    "customer_confirmation_required": "The customer's latest words ask, wait on a condition, or only describe a need or a problem; they have not told the shop to act yet. Answer what they said and ask whether they want it done; act only after they decide.",
    "checkout_readback_required": "Đơn cần được đọc lại trước khi khách xác nhận. Khi địa chỉ chưa đủ, hỏi số nhà và tên đường hoặc điểm nhận cụ thể.",
    "checkout_offer_changed": "Báo giá hoặc điều kiện giao đã đổi. Kiểm tra lại đúng giỏ và để khách xác nhận điều kiện mới.",
    "checkout_preview_unavailable": "Chưa xác minh đủ điều kiện giao và giá để đọc lại đơn. Báo khách đơn chưa được tạo.",
    "delivery_not_confirmed": "Chưa xác minh đơn đã giao. Kiểm tra trạng thái đơn trước khi tạo yêu cầu đổi/trả.",
    "return_window_unknown": "Chưa xác minh ngày tạo và ngày ký nhận. Nêu quy tắc chung và chỉ hỏi dữ liệu còn thiếu.",
    "return_window_expired": "Đơn đã quá hạn đổi trả thông thường. Nếu khách báo lỗi kỹ thuật, hướng dẫn xác minh theo quy trình bảo hành.",
    "return_lines_require_review": "Đơn có nhiều sản phẩm. Cần xác minh đúng dòng hàng, số lượng và chi phí áp dụng trước khi tạo yêu cầu đổi/trả.",
    "new_variant_required": "Chưa xác định biến thể đổi. Chỉ hỏi khách cỡ hoặc màu còn thiếu rồi tra biến thể và tồn kho.",
    "new_variant_out_of_stock": "Biến thể khách chọn đã hết hàng. Báo khách và đề nghị lựa chọn còn hàng sau khi kiểm tra.",
    "exchange_variant_unchanged": "Cỡ và màu được gửi trùng với biến thể trên đơn. Hỏi đúng cỡ hoặc màu khách muốn đổi sang.",
    "after_sale_request_pending": "Đơn đang có yêu cầu đổi/trả chờ xử lý. Báo trạng thái và tránh tạo phiếu hay báo phí lần hai.",
    "after_sale_terms_unverified": "Chưa xác minh được giá trị sản phẩm sau lần đổi đã hoàn tất. Nhờ nhân viên kiểm tra trước khi báo chênh lệch.",
    "address_details_required": "Hỏi số nhà, tên đường hoặc tên điểm nhận cụ thể trước khi gửi yêu cầu đổi địa chỉ.",
    "shipping_promotion_unverified": "Chưa xác nhận miễn phí vận chuyển cho đúng giỏ và địa chỉ này. Kiểm tra lại báo giá giao hàng. Nếu đơn không đủ điều kiện, thông báo phí đã xác minh và chờ khách quyết định.",
    "callback_not_requested": "The customer has not asked for a callback nor agreed to one. A callback does not record a note or a request that no tool performs: say what cannot be done now (\"hiện em chưa có thông tin về ...\"), offer a callback, and book it only after the customer agrees.",
    "callback_already_scheduled":"This callback is already booked in this conversation. Do not book it again; tell the customer the booked time from the earlier result.",
    "callback_change_unidentified": "The existing callback to change cannot be identified in this conversation. Do not claim it was changed or create another callback; ask the customer for clarification or offer staff assistance.",
    "callback_in_past": "callback_at is before today's date. Take the day the customer named from calendar in the application data, and send it again.",
    "invalid_callback_time": "The callback time is invalid. Ask for a valid day and time in the business calendar.",
    "callback_time_not_agreed": "Use the time the customer actually agreed to. A different time needs a proposal and a new customer confirmation before scheduling.",
    "customer_confirmation_pending": "The customer has not answered your confirmation question, and no new customer words came. Do not change or create the order; say goodbye in one sentence.",
    "variant_not_chosen": "The customer has not chosen the size and/or colour of this item. Ask them (list the options in stock); do not pick one for them.",
    "product_misses_stated_need": "This product misses a stated need. Explain the tradeoff and say which verified alternative fits, if there is one. Ask which model the customer wants. An old recommendation or a generic go-ahead does not select this model. Do not retry or switch the order without a new customer choice.",
    "product_retracted": "This order includes a product the customer explicitly dropped or declined in this conversation. Remove the dropped product, quote the remaining items with pricing_quote_order if needed, and retry order_create with only the items the customer wants.",
    "out_of_stock": "inventory_check showed this SKU is currently out of stock (or has fewer units available than requested). Do NOT call order_create; tell the customer clearly that the item is out of stock (mentioning restock_expected or successor_sku if returned) and offer an alternative or restock follow-up.",
    "cod_over_limit": "Orders exceeding 10,000,000 VND cannot use COD under shop policy. Do NOT call order_create with payment=COD; explain the 10,000,000 VND COD limit clearly and ask whether the customer prefers bank transfer/prepayment or adjusting the order.",
    "handoff_not_warranted": FORBIDDEN_FEEDBACK,
    "handoff_already_sent":"A transfer request was already sent in this conversation. Do not send another; tell the customer it has been sent and answer what you can now.",
    "order_update_already_done":"This exact change to this order already succeeded in this conversation. Do not repeat it; tell the customer the result you already have.",
    "price_not_disclosed":"Today's unit price for this exact item differs from the price the customer heard. Tell them today's price (and why it changed) and let them decide before creating the order.",
    "invalid_arguments": "The tool arguments are invalid. Correct the reported missing or malformed fields before retrying.",
    "order_creation_already_attempted": "This order was already attempted or resolved. Check its status; do not create it again.",
    "order_includes_committed_items": "Some lines of this basket already have an order. Keep that order intact. If the customer wants a different item, quote and confirm only the additional item; never include the already purchased lines without explicit consent to buy them again.",
    "basket_items_changed": "The submitted SKUs or quantities differ from the offer the customer is continuing. Use the disclosed basket as the starting point. For any change, show the full new basket and obtain new confirmation before writing.",
    "basket_confirmation_required": "The basket, price, or payment is different from the terms already spoken to the customer. Read the updated terms clearly and wait for the customer's confirmation before creating an order.",
    "exchange_is_not_new_purchase": (
        "A product exchange was already requested. Explain its result. Create a separate sale only "
        "when the customer explicitly asks to buy an additional or separate item."),
    "historical_basket_needs_confirmation": (
        "The customer wants the old basket but its full composition is unavailable. "
        "Ask one short question about the products and quantities. Do not place a guess."),
    "historical_product_needs_confirmation": "The customer refers to a previous price that does not uniquely identify the requested product. Ask which model they mean before quoting or creating an order.",
}


def _guard_feedback(code: str | None, state, context) -> str:
    message = _GUARD_FEEDBACK.get(
        code, f"Tool call rejected ({code or 'unknown'}). Correct the issue using verified host data.")
    if code in {"quote_price_mismatch", "quote_required", "order_level_quote_required"}:
        from ecommerce_callcenter_agent.agent.working import quote_status

        if quote_status(state)[0] == "valid":
            snapshot = state["quote_snapshot"]
            message += " Verified current quote: " + json.dumps({
                "cart": snapshot.get("cart_snapshot"), "quotes": snapshot.get("quotes"),
                "quoted_on": snapshot.get("quoted_on"),
            }, ensure_ascii=False)
    if code == "product_retracted":
        from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
        from ecommerce_callcenter_agent.agent.checkout import retracted_skus

        resolver = default_resolver()
        dropped = sorted(retracted_skus(state, resolver))
        if dropped:
            names = [f"{(resolver.product(s) or {}).get('name') or s} ({s})" for s in dropped]
            message += " Dropped products: " + ", ".join(names) + "."
        advised = [
            q.get("variant_sku") or q.get("sku")
            for q in (state.get("call_brief") or {}).get("products_advised") or []
            if isinstance(q, dict)
        ]
        remaining = [
            f"{(resolver.product(resolver.parent_of(s)) or {}).get('name') or s} ({s})"
            for s in dict.fromkeys(advised)
            if s and resolver.parent_of(s) not in set(dropped)
        ]
        if remaining:
            message += " Remaining advised items: " + ", ".join(remaining) + "."
    if code == "order_not_owned":
        record = _identity_record(state, context)
        if record is not None:
            ids = {row["order_id"] for row in record.get("orders", [])
                   if isinstance(row, dict) and isinstance(row.get("order_id"), str)}
            ids.update(context.trust.created_orders.get(state["identity"]["customer_ref"], set()))
            message += " Verified owned order IDs: " + json.dumps(sorted(ids))
            message += ". Select only when the customer's request identifies the order; otherwise ask."
    return message



#: Dates written the way the policy server recognises them (it refuses a query carrying a
#: date the customer did not say, because a date picks the policy version).
_POLICY_DATE = re.compile(
    r"(?<!\d)(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}/\d{4}|\d{1,2}/\d{1,2})(?!\d)")


def _without_invented_dates(query: str, source_query: str) -> str:
    """Drop dates the model added to a policy query.

    The business date already travels in ``call_date``; a date the customer never said must
    not choose the policy version, and refusing the whole search for it left the model with
    no policy at all. Removing only that date keeps the rest of the question.
    """
    from ecommerce_callcenter_agent.evaluation.speech_rules import canonical

    def key(text: str) -> tuple:
        # "30/09" and "30/9" are one date; ISO is compared as day/month too.
        if "-" in text:
            year, month, day = text.split("-")
            return int(day), int(month)
        parts = text.split("/")
        return tuple(int(p) for p in parts[:2])

    # The customer says dates in words ("ba mươi tháng chín"); compare against the same
    # words written as digits, so a date they did say is never removed as invented.
    said = source_query or ""
    spoken: dict[tuple, str] = {}
    for spelled in _POLICY_DATE.findall(canonical(said)):
        spoken.setdefault(key(spelled), spelled)

    def keep(match) -> str:
        # Spelled exactly as in the customer's digit-normalised words, which is what the
        # policy server compares against; the year travels in the context dates.
        return spoken.get(key(match.group()), "")

    cleaned = _POLICY_DATE.sub(keep, query)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,;:")
    return cleaned or query


# Reading or changing an existing order discloses a customer's record: identity first.
ORDER_TOOLS = {"order_status", "order_update"}
#: Writes on behalf of the caller: they need a phone to write against, not a CRM read.
WRITE_TOOLS = {"order_create", "schedule_callback"}
PRIVATE_TOOLS = ORDER_TOOLS | WRITE_TOOLS | {"handoff_transfer"}


def _identity_record(state, context):
    trust = context.trust
    identity = trust.identity if trust else None
    if (trust is None or state["identity"]["status"] != "resolved"
            or not state["identity"].get("customer_ref") or identity is None
            or identity.identity_status != "resolved"
            or identity.customer_ref != state["identity"]["customer_ref"]
            or len(identity.matches) != 1):
        return None
    return identity.matches[0]


def _address_on_file(state, context) -> bool:
    """Whether "the old address" names something: an earlier order of this customer with one.

    The CRM keeps addresses on orders, not on the customer. Orders made earlier in this call
    count too: the CRM record was read when the caller was identified, before them.
    """
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    record = _identity_record(state, context)
    orders = record.get("orders", []) if isinstance(record, dict) else []
    if any(isinstance(row, dict) and row.get("address") for row in orders):
        return True
    return any(event.get("name") == "order_create" and event.get("ok")
               and (event.get("args") or {}).get("address") for event in tool_events(state))


def _restore_tokens(value, vault):
    if isinstance(value, dict):
        return {key: _restore_tokens(item, vault) for key, item in value.items()}
    if isinstance(value, list):
        return [_restore_tokens(item, vault) for item in value]
    if not isinstance(value, str):
        return value
    def restore(match):
        token = match.group()
        kind = token[2:-2].rsplit("_", 1)[0]
        # The vault names address tokens ADDR; ADDRESS is kept for older checkpoints.
        if kind not in {"ADDR", "ADDRESS", "NAME", "PRIVATE"}:
            return token
        raw = vault.resolve(token, kind)
        if raw is None:
            raise ValueError("unknown_private_token")
        return raw
    result = TOKEN.sub(restore, value)
    if TOKEN.search(result):
        if TOKEN.fullmatch(result.strip()):
            # A structured field that is nothing but an identifier token: refuse.
            raise ValueError("unknown_private_token")
        # Free text (a handoff summary mentioning "[[PHONE_2]]"): the identifier stays
        # hidden, and the rest of the message still reaches the backend.
        result = TOKEN.sub("[đã ẩn]", result)
    return result


def _drop_unknown_tokens(value, vault):
    """Remove arguments that carry a private token the vault never issued.

    The model writes ``[[ADDR_1]]`` for "the old address" when no address was ever given.
    That argument has no value to restore; dropping it leaves an optional field empty (the
    backend then uses what it has) instead of refusing the customer's whole order.
    """
    def known(text: str) -> bool:
        for token in TOKEN.findall(text):
            kind = token[2:-2].rsplit("_", 1)[0]
            if kind in {"ADDR", "ADDRESS", "NAME", "PRIVATE"} and vault.resolve(token, kind) is None:
                return False
        return True

    if isinstance(value, dict):
        return {key: _drop_unknown_tokens(item, vault) for key, item in value.items()
                if not (isinstance(item, str) and not known(item))}
    if isinstance(value, list):
        return [_drop_unknown_tokens(item, vault) for item in value
                if not (isinstance(item, str) and not known(item))]
    return value


#: What a person taking over needs before anything else, written by the model.
_BRIEF_REQUIRED = ("escalation_reason", "conversation_summary", "open_questions", "next_action")


def _last_customer_words(state, limit: int = 240) -> str:
    """What the customer last said (masked as the agent sees it), or ""."""
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage) and isinstance(message.content, str) \
            and message.content.strip():
            return " ".join(message.content.split())[:limit]
    return ""


def _handoff_refused_before(state) -> bool:
    """A transfer was already tried in this conversation and refused."""
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    return any(event.get("name") == "handoff_transfer" and not event.get("ok")
               for event in tool_events(state))


def _known_facts(state) -> dict:
    """Slots the customer said or confirmed (this call or an earlier one), so the person
    taking over does not ask them again. Disputed facts are left out; inferred ones never
    reach a stored fact. Almost every fact is "stated", so asking for "confirmed" only
    would send an empty list on nearly every transfer."""
    facts = (state.get("call_brief") or {}).get("profile_facts") or {}
    return {slot: entry.get("value") for slot, entry in facts.items()
            if isinstance(entry, dict) and entry.get("confirmation") in {"stated", "confirmed"}
            and entry.get("status") not in {"disputed", "stale"} and entry.get("value") not in (None, "")}


def _history_refs(state) -> list[str]:
    """Ids of the earlier calls this conversation continues; [] for a first-time caller."""
    brief = state.get("call_brief") or {}
    refs = [ref for ref in brief.get("history_refs") or [] if isinstance(ref, str) and ref]
    if not refs:
        episodic = ((state.get("retrieval_context") or {}).get("episodic") or {}).get("items") or []
        refs = [item["session_id"] for item in episodic
                if isinstance(item, dict) and item.get("session_id")]
    if not refs and isinstance(brief.get("last_session"), dict) and brief["last_session"].get("session_id"):
        refs = [brief["last_session"]["session_id"]]
    return list(dict.fromkeys(refs))


def _complete_brief(state, brief) -> tuple[dict, list[str]]:
    """Fill what the host knows; name what only the model can write.

    The product being discussed and the price the customer heard are structured facts the
    host holds (quotes this call, the brief from earlier calls), so a transfer never goes out
    with them blank. Why the customer is being transferred and what is still open are the
    model's to say; when they are missing the model is asked to write them.
    """
    from ecommerce_callcenter_agent.agent.checkout import checkout_view

    brief = dict(brief) if isinstance(brief, dict) else {}
    view = checkout_view(state)
    focus = view.get("focus") or {}
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.handoff_brief import handoff_sentiment
    from ecommerce_callcenter_agent.agent.working import working_projection

    resolver = default_resolver()
    call_brief = state.get("call_brief") or {}
    past_quotes = [quote for quote in call_brief.get("products_advised") or []
                   if isinstance(quote, dict)]
    quote = view.get("quote") or {}
    supplied = brief.get("product_advised")
    supplied_sku = supplied if resolver.parent_of(supplied) else None
    if not supplied_sku and isinstance(supplied, str):
        matches = [sku for sku, product in resolver.products.items()
                   if str(product.get("name") or "").casefold() == supplied.strip().casefold()]
        supplied_sku = matches[0] if len(matches) == 1 else None
    historical_skus = [q.get("variant_sku") or q.get("sku") for q in past_quotes]
    candidates = [quote.get("sku"), focus.get("variant_sku"), focus.get("parent_sku"),
                  supplied_sku, *historical_skus]
    sku = next((candidate for candidate in candidates if resolver.parent_of(candidate)), None)
    brief["product_advised"] = sku
    # Both price and promo must refer to the same product and quote.
    if not quote or quote.get("sku") != sku:
        quote = next((q for q, q_sku in zip(past_quotes, historical_skus)
                      if sku and q_sku == sku), {})
    price = quote.get("final_price_vnd", quote.get("price_quoted_vnd"))
    supplied_price = brief.get("price_quoted_vnd") if supplied_sku == sku and sku else None
    brief["price_quoted_vnd"] = (price if type(price) is int
                                 else supplied_price if type(supplied_price) is int else None)
    from ecommerce_callcenter_agent.agent.promotions import handoff_promo_code
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    brief["promo_code"] = handoff_promo_code(quote, current_customer_message(state))
    if state.get("channel") in {"hotline", "chat_fanpage", "zalo_oa", "web_chat", "other"}:
        brief["channel"] = state["channel"]
    else:
        brief.pop("channel", None)
    if (state.get("identity") or {}).get("status") == "resolved":
        brief["customer_id"] = (state.get("identity") or {}).get("customer_ref")
    else:
        brief.pop("customer_id", None)
    sentiment = handoff_sentiment(state)
    if sentiment:
        brief["sentiment"] = sentiment
    elif brief.get("sentiment") not in ("binh_thuong", "hai_long", "kho_chiu", "gian"):
        brief.pop("sentiment", None)
    enums = {"cau_hoi_y_te", "ngoai_pham_vi_tai_lieu", "khach_yeu_cau_gap_nguoi",
             "khieu_nai_nghiem_trong", "loi_he_thong", "khach_mat_kien_nhan", "khac"}
    if isinstance(brief.get("escalation_reason"), str) and brief["escalation_reason"] not in enums:
        brief.setdefault("escalation_reason_detail", brief["escalation_reason"])
        brief["escalation_reason"] = "khac"
    summary = brief.get("conversation_summary")
    if isinstance(summary, str) and summary.strip():
        summary = summary.strip()
        brief["conversation_summary"] = (summary if len(summary) >= 20 else
                                         f"Nội dung bàn giao: {summary}")[:800]
    questions = brief.get("open_questions")
    if isinstance(questions, str):
        brief["open_questions"] = [questions] if questions.strip() else []
    working = working_projection(state)
    facts = brief.get("facts_confirmed")
    brief["facts_confirmed"] = {**(facts if isinstance(facts, dict) else {}), **_known_facts(state),
                                **working["stated"], **working["confirmed"]}
    if not brief.get("history_refs"):
        brief["history_refs"] = _history_refs(state)
    from datetime import datetime, timezone

    brief["generated_at"] = datetime.now(timezone.utc).isoformat()
    # The first time a brief is thin it goes back to the model, which is the one that knows why
    # the customer is being transferred. If the model has already been refused and still did
    # not write it, the customer's own words complete it: a transfer refused over and over
    # once ended with the customer being told it had been sent. What the model wrote is never
    # replaced.
    if _handoff_refused_before(state):
        words = _last_customer_words(state)
        if brief.get("conversation_summary") in (None, "", [], {}):
            reason = str(brief.get("escalation_reason") or "").strip()
            summary = (reason + " Khách nói: " + words if words else reason).strip()[:800]
            if len(summary) >= 20:
                brief["conversation_summary"] = summary
        if brief.get("open_questions") in (None, "", [], {}) and words:
            brief["open_questions"] = [words]
        if brief.get("next_action") in (None, "", [], {}):
            brief["next_action"] = "Liên hệ khách và xử lý yêu cầu nêu trong tóm tắt."
    missing = [key for key in _BRIEF_REQUIRED if brief.get(key) in (None, "", [], {})]
    return brief, missing


def _handoff_already_sent(state) -> bool:
    """A transfer request already succeeded in this conversation."""
    return handoff_sent(state)


def _handoff_notice(state, brief, result) -> dict | None:
    """What the chat host reads to put this conversation in the staff queue.

    A queued ticket is a confirmed transfer. A timeout or a dropped connection may have
    reached the provider or not, so the case is published as ``unknown`` for a person to
    check. A refused or invalid brief transferred nothing and publishes nothing.
    """
    if not isinstance(brief, dict):
        return None
    data = result.data if isinstance(result.data, dict) else {}
    if result.ok and not data.get("error") and data.get("ticket_id"):
        status, ticket_id = "queued", str(data["ticket_id"])
    elif result.error is not None and result.error.kind in ("timeout", "transport"):
        status, ticket_id = "unknown", None
    else:
        return None
    return {"handoff_status": status, "handoff_ticket_id": ticket_id,
            "handoff_brief": brief, "handoff_turn_id": state["turn_id"]}


def _callback_change_text(text: str) -> bool:
    """Recognize an explicit request to move an existing callback, not a new booking."""
    import re
    from ecommerce_callcenter_agent.perception.intent import fold

    text = fold(text)
    if re.search(r"\b(?:khong|dung|chua)\s+(?:doi|doi lai|dieu chinh|chuyen)\b", text):
        return False
    return bool(re.search(r"\b(?:doi|doi lai|dieu chinh|chuyen)\s+(?:gio|lich|hen|cuoc hen)\b", text))


def _callback_additional_text(text: str) -> bool:
    """Khách nói rõ muốn **thêm** một cuộc hẹn nữa, không phải đổi cuộc đang có."""
    import re

    from ecommerce_callcenter_agent.perception.intent import fold

    return bool(re.search(
        r"\b(?:(?:goi|hen|dat|lien he) them|them (?:mot )?(?:lich|cuoc hen)|"
        r"mot lich khac|mot cuoc hen khac|ngoai lich)\b", fold(text)))


def _callback_change_requested(state, today: str | None = None) -> bool:
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    text = current_customer_message(state)
    if _callback_change_text(text):
        return True
    # A new specific callback time in the same conversation normally revises the
    # existing appointment, even when the customer omits "đổi lịch". An explicit
    # request for an additional appointment remains a separate booking.
    from ecommerce_callcenter_agent.agent.checkout import tool_events
    from ecommerce_callcenter_agent.agent.nodes.orchestrator import _callback_moment

    if _callback_additional_text(text) or not (moment := _callback_moment(state, today)):
        return False
    previous = [e for e in tool_events(state) if e.get("name") == "schedule_callback"
                and e.get("ok") and e.get("turn_id") != state.get("turn_id")
                and (e.get("data") or {}).get("callback_id")]
    return bool(previous and str(previous[-1]["data"].get("callback_at") or "")[:16] != moment)


def _callback_notice(state, args, result, today: str | None = None) -> dict | None:
    """Lịch hẹn mà chat host sẽ đưa vào sổ gọi lại của nó.

    Chỉ một cuộc hẹn đã được xác nhận mới được công bố: tool trả về giờ hẹn thật (có thể
    đã dời) nên đó là giờ được lưu, đúng giờ Agent vừa nói với khách. Hết giờ hoặc mất kết
    nối thì chưa chắc đã đặt được, và một cuộc hẹn không chắc chắn thì không được biến
    thành việc cho nhân viên: lượt đó không công bố gì, và chính câu trả lời cũng không
    được khẳng định đã hẹn (xem action_claims).

    Số điện thoại cố tình không có ở đây. Host biết hội thoại này của ai, và danh tính trên
    đĩa vẫn chỉ là token — thêm số vào state chỉ tạo thêm một chỗ chứa PII.
    """
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    data = result.data if isinstance(result.data, dict) else {}
    if not result.ok or data.get("error") or not data.get("callback_at"):
        return None
    notice = {"turn_id": state["turn_id"],
            "callback_at": str(data["callback_at"]),
            "moved_from": data.get("moved_from") or None,
            "move_reason": data.get("move_reason") or None,
            "external_callback_id": data.get("callback_id") or None,
            # Lý do gọi lại, như đã gửi cho tool; store cho qua PII vault khi lưu.
            "note": str((args or {}).get("note") or ""),
            # Khách xin thêm một cuộc nữa là việc khác với đổi giờ cuộc đang có. Chỉ khi
            # khách nói rõ như vậy thì sổ lịch mới được có hai lịch cùng mở.
            "additional": _callback_additional_text(current_customer_message(state) or "")}
    if _callback_change_requested(state, today):
        from ecommerce_callcenter_agent.agent.checkout import tool_events
        previous = [e for e in tool_events(state) if e.get("name") == "schedule_callback"
                    and e.get("ok") and e.get("turn_id") != state.get("turn_id")
                    and (e.get("data") or {}).get("callback_id")]
        if previous:
            notice["replaces_external_id"] = str(previous[-1]["data"]["callback_id"])
    return notice


def _callback_day(state, context) -> str:
    """The callback day for this turn (orchestrator.callback_today), never the BTC call date."""
    from ecommerce_callcenter_agent.agent.nodes.orchestrator import callback_today

    return callback_today(state, context)


def _callback_wanted(state, today: str | None = None) -> bool:
    """The customer asked for a callback, named a future callback moment without refusing,
    agreed to one, or put the decision off in this call."""
    from ecommerce_callcenter_agent.perception.datetimes import Ambiguous, Slot, callback_slot
    from ecommerce_callcenter_agent.perception.intent import YES, _PAST_CALLBACK_REPORT, reading_at
    from ecommerce_callcenter_agent.perception.accents import fold

    call_date = str(today or state.get("call_date") or "")[:10]
    for index, message in enumerate(state.get("messages") or []):
        if not isinstance(message, HumanMessage) or not isinstance(message.content, str):
            continue
        reading = reading_at(state, index)
        if reading and (reading.get("callback_agreed", 0.0) >= YES or reading.get("deferral")):
            return True
        # Asymmetric low-risk gate: if the customer stated a concrete future time slot or
        # time window with no refusal and not reporting a past call, let the LLM schedule it.
        if (reading is None or reading.get("revokes", 0.0) < YES) and call_date \
                and not _PAST_CALLBACK_REPORT.search(fold(message.content)):
            slot = callback_slot(message.content, call_date)
            if isinstance(slot, Slot) and slot.at[:10] >= call_date:
                return True
            if (isinstance(slot, Ambiguous) and slot.reason == "time_window"
                    and slot.candidates and slot.candidates[0][:10] >= call_date):
                return True
    return False


def _update_already_done(state, args) -> bool:
    """Match the requested change against the latest recorded receipt for that action."""
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    from ecommerce_callcenter_agent.agent.working import normalise

    order_id, action = args.get("order_id"), args.get("action")
    for event in reversed(tool_events(state)):
        if event.get("name") != "order_update" or not event.get("ok"):
            continue
        done = event.get("data") or {}
        if done.get("order_id") != order_id or (done.get("action") or event["args"].get("action")) != action:
            continue
        if action == "update_address":
            return bool(done.get("address")) and normalise(done["address"]) == normalise(args.get("reason"))
        if action in {"exchange_size", "exchange_product"}:
            return bool(done.get("new_variant_sku")) and done["new_variant_sku"] == args.get("new_variant_sku")
        return action == "return"
    return False


def _order_owned(order_id, record, trust, customer_ref):
    orders = record.get("orders") or []
    known = {order["order_id"] for order in orders
             if isinstance(order, dict) and isinstance(order.get("order_id"), str)}
    return order_id in known or order_id in trust.created_orders.get(customer_ref, set())


def _order_fingerprint(args):
    return json.dumps(sorted(order_quantities(args).items()), separators=(",", ":"))

def _same_order_already_resolved(state, call) -> bool:
    """Block matching successful/unknown attempts unless a later customer asks for another order."""
    from ecommerce_callcenter_agent.agent.working import normalise
    import re

    target = order_quantities(call.get("args") or {})
    # Failed turns roll messages back, but their actual execution receipts survive in replay state.
    for record in (state.get("turn_results") or {}).values():
        response = record.get("response") or {}
        for trace in response.get("tool_calls") or []:
            if trace.get("name") != "order.create":
                continue
            if not (order_quantities(trace.get("args") or {}).keys() & target.keys()):
                continue
            result = trace.get("result")
            if isinstance(result, dict) and result.get("error"):
                continue
            if not isinstance(result, dict) or response.get("status") == "failed":
                return True
    messages = state["messages"]
    last_customer = max(
        (index for index, message in enumerate(messages) if message.type == "human"),
        default=-1)
    customer_text = normalise(messages[last_customer].content) if last_customer >= 0 else ""
    explicit_new_order = any(marker in customer_text for marker in (
        "mua them", "lay them", "dat them", "don moi", "don nua",
        "another order", "new order", "place another order",
    ))
    if re.search(
        r"\b(?:khong|chua)\s+(?:(?:muon|can)\s+)?(?:mua them|lay them|dat them|don moi)\b",
        re.sub(r"[^\w\s]", " ", customer_text),
    ) or (last_customer >= 0 and re.search(
        r"\b(?:đừng|dừng|dung)\s+(?:mua|lấy|lay|đặt|dat)\s+thêm\b",
        messages[last_customer].content.casefold(),
    )):
        explicit_new_order = False
    observations = {
        message.tool_call_id: message
        for message in messages if message.type == "tool"
    }
    for index, message in enumerate(messages):
        if message.type != "ai":
            continue
        for prior in message.tool_calls:
            if prior.get("name") != "order_create":
                continue
            if call.get("id") and prior.get("id") == call["id"]:
                continue
            prior_items = order_quantities(prior.get("args") or {})
            if not (prior_items.keys() & target.keys()):
                continue
            observation = observations.get(prior.get("id"))
            if observation is None:
                return True
            try:
                payload = json.loads(observation.content)
            except (TypeError, ValueError):
                return True
            if not isinstance(payload, dict):
                return True
            data = payload.get("data")
            if payload.get("ok") and isinstance(data, dict):
                if isinstance(data.get("order_id"), str) and data["order_id"]:
                    if prior_items != target or (last_customer > index and explicit_new_order):
                        continue
                    return True
                if isinstance(data.get("error"), str) and data["error"]:
                    continue
            error = payload.get("error")
            if (not payload.get("ok") and isinstance(error, dict)
                    and error.get("kind") in {"validation", "business"}):
                continue
            return True
    return False


def _stated_phone(state, context) -> str | None:
    """The latest phone number the customer said in this session, raw, from the vault."""
    from ecommerce_callcenter_agent.guardrails.pii import PHONE

    vault = context.trust.vault if context.trust else None
    for message in reversed(state.get("messages") or []):
        if getattr(message, "type", None) != "human" or not isinstance(message.content, str):
            continue
        for token in reversed(TOKEN.findall(message.content)):
            raw = vault.resolve(token, "PHONE") if vault else None
            if raw:
                return raw
        found = PHONE.findall(message.content)
        if found:
            return re.sub(r"[ .-]", "", found[-1])
    return None


def _prepare_without_record(state, context, name, args):
    """A tool call for a caller the CRM has not (yet) matched.

    Writes made on the caller's behalf only need a number to write against: a new order or
    a callback goes to the phone the customer gave in this call. A transfer to a person is
    never refused; the brief says who is calling as far as anyone knows. Reading or changing
    an existing order still needs a matched record (``ORDER_TOOLS``).
    """
    status = (state.get("identity") or {}).get("status")
    # Two CRM customers share this number, or the channel account belongs to someone else:
    # which person is ordering is the open question, so ask; never pick one.
    contested = status in {"ambiguous", "conflicting"}
    caller = (context.trust.identifiers or {}).get("phone") if context.trust else None
    phone = _stated_phone(state, context) or caller
    if name == "handoff_transfer":
        brief = args.get("brief")
        if isinstance(brief, dict):
            if {"customer_phone", "customer_name"} & brief.keys():
                raise ValueError("trusted_argument_requires_context")
            args["brief"] = {**brief, "customer_phone": phone, "customer_name": None,
                             "identity_status": state["identity"].get("status") or "unknown"}
        return args, TrustedContext("handoff for an unmatched caller")
    if name in WRITE_TOOLS:
        if contested:
            raise ValueError("trusted_identity_required")
        if not phone:
            raise ValueError("phone_required")
        args["customer_phone"] = phone
        return args, TrustedContext("phone stated by the caller in this session")
    if name in ORDER_TOOLS:
        raise ValueError("trusted_identity_required")
    return args, None


def _prepare_arguments(state, context, name, args):
    record = _identity_record(state, context)
    if name in PRIVATE_TOOLS and record is None:
        args, trusted_context = _prepare_without_record(state, context, name, args)
        if context.trust is not None:
            args = _restore_tokens(_drop_unknown_tokens(args, context.trust.vault),
                                   context.trust.vault)
        return args, trusted_context
    trusted_context = None
    if record is not None:
        mask_crm(record, context.trust.vault)
        customer = record.get("customer") or {}
        phone = record.get("phone") or customer.get("phone")
        if name in ORDER_TOOLS:
            order_id = args.get("order_id")
            if not isinstance(order_id, str) or not _order_owned(
                    order_id, record, context.trust, state["identity"]["customer_ref"]):
                raise ValueError("order_not_owned")
        if name in {"order_create", "schedule_callback", "handoff_transfer"}:
            if not phone:
                raise ValueError("trusted_identity_required")
            if name == "handoff_transfer":
                brief = args.get("brief")
                if isinstance(brief, dict):
                    if {"customer_phone", "customer_name"} & brief.keys():
                        raise ValueError("trusted_argument_requires_context")
                    args["brief"] = {
                        **brief, "customer_phone": phone,
                        "customer_name": record.get("name") or customer.get("name"),
                    }
            else:
                args["customer_phone"] = phone
        elif name in {"pricing_get_quote", "pricing_quote_order"} and phone:
            args["customer_phone"] = phone
        trusted_context = TrustedContext("resolved CRM identity binding")
    if context.trust is not None:
        args = _restore_tokens(_drop_unknown_tokens(args, context.trust.vault),
                                   context.trust.vault)
    return args, trusted_context




def _rejection(state: AgentState, context: LLMContext, *, business_name: str,
               args: dict, guard: str, code: str | None, attempt: int) -> dict:
    """One refused attempt, recorded where the refusal happens.

    Refusals never reach ``state["tool_calls"]``: ``observe`` keeps only outcomes that
    carry a ``trace``, and a refused call has none. That is correct for the BTC trace --
    the grader matches ``order.create`` on arguments alone, so a refused attempt listed
    there would score as a created order -- but it leaves no way to tell "the agent never
    tried" from "the agent tried and was stopped". This record is that evidence, on its
    own key, and nothing reads it back into a prompt.

    Arguments are masked with the session vault before they are stored, because a refused
    call carries the same identifiers an accepted one would.
    """
    return {
        "turn_id": state["turn_id"],
        "tool_name": business_name,
        "args": safe_payload(dict(args or {}), context),
        "guard": guard,
        "reason_code": code or "unknown",
        "attempt": attempt,
    }


def _policy_fallback(name: str, args: dict, timed_out, correlation_id: str):
    """The same policy question over the BM25 index, in-process, after a timed-out search.

    Returns the timed-out result unchanged if the fallback cannot run either, so the model
    still sees an honest failure rather than an invented answer.
    """
    from ecommerce_callcenter_agent.agent.nodes.retrieval import _POLICY_INDEX
    from ecommerce_callcenter_agent.rag.policy_payload import local_bm25_search
    from ecommerce_callcenter_agent.tools.mcp_client import ToolResult

    started = time.perf_counter()
    try:
        data = local_bm25_search(args, _POLICY_INDEX)
    except Exception as error:  # noqa: BLE001 - a fallback must not fail the turn
        logging.getLogger(__name__).warning("policy fallback failed: %s", type(error).__name__)
        return timed_out
    return ToolResult(business_name="policy.search", mcp_name=name, arguments=dict(args),
                      status="ok", duration_ms=int((time.perf_counter() - started) * 1000),
                      model_safe=True, data=data, correlation_id=correlation_id)


async def tool_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    context = runtime.context
    commerce = context.crm_client
    rag = context.rag_client
    commerce_specs = {spec.mcp_name: spec for spec in await commerce.list_tools()} if commerce else {}
    rag_specs = {spec.mcp_name: spec for spec in await rag.list_tools()
                 if spec.mcp_name == "policy_search"} if rag else {}
    specs = {**commerce_specs, **rag_specs}
    orchestration = state["orchestration"]
    outcomes = list(orchestration["tool_outcomes"])
    message = state["messages"][-1]
    attempted_orders = set()
    refused: list[dict] = []
    handoff_notice: dict | None = None
    # Lịch hẹn chốt được trong lượt này; node có thể chạy nhiều vòng nên cộng dồn, và chỉ
    # của lượt hiện tại vì host tiêu thụ xong từng lượt.
    callback_notices: list[dict] = [
        notice for notice in (state.get("callback_notices") or [])
        if isinstance(notice, dict) and notice.get("turn_id") == state["turn_id"]]
    from ecommerce_callcenter_agent.agent.streaming import _writer

    announce = _writer()
    origin = message.additional_kwargs.get("origin") or "model"

    def refuse(business_name: str, args: dict, guard: str, code: str | None) -> None:
        # Counted across the whole turn, not this visit: the orchestrator loops, and two
        # refusals of the same tool in one turn are what "the agent kept retrying" looks
        # like. Resetting per visit would hide exactly that.
        earlier = [item for item in (state.get("rejected_calls") or [])
                   if item.get("turn_id") == state["turn_id"]
                   and item.get("tool_name") == business_name]
        attempt = 1 + len(earlier) + sum(
            1 for item in refused if item["tool_name"] == business_name)
        refused.append(_rejection(state, context, business_name=business_name, args=args,
                                  guard=guard, code=code, attempt=attempt))
    for call in chain(message.tool_calls, message.invalid_tool_calls):
        name = call["name"]
        args = dict(call["args"]) if isinstance(call["args"], dict) else {}
        offer_version = None
        offer_turn_id = None
        address_pending = False
        supplied_address_update = False
        address_change = None
        calendar_move = None
        if name == "order_create":
            # The host repairs the transaction arguments within the model's product: variant,
            # quoted unit price and payment come from CheckoutState.
            args = assemble_order_create(state, args)
            call = {**call, "args": args}
        elif name == "order_update":
            args = assemble_order_update(state, args)
            if args.get("action") == "update_address":
                address_change = stated_address_change(state)
            pending = address_change or (pending_address_update(state) if args.get("action") == "update_address" else None)
            if pending and pending["order_id"] == args.get("order_id"):
                args = {**args, "reason": pending["reason"]}
                supplied_address_update = True
            call = {**call, "args": args}
        if not execution_allowed(state, context):
            # Deadline or ownership closed the window. It produced no outcome and so was
            # the most invisible refusal of all.
            refuse(specs[name].business_name if name in specs else name, args,
                   "execution_window", "execution_not_allowed")
            break
        # A transfer the host makes because the playbook requires it (safety, a request for a
        # person) is never dropped for lack of soft budget; the hard turn deadline still applies.
        # The same holds for every tool that completes an agreed action (order, callback,
        # transfer): they take milliseconds and refusing one loses the customer's order.
        required_transfer = (message.additional_kwargs.get("origin") == "harness_handoff"
                             or name in BUDGET_EXEMPT_TOOLS)
        if not required_transfer and not may_start_tool(
                name, orchestration, asyncio.get_running_loop().time(),
                WRITE_TOOLS | {"order_update", "handoff_transfer"}):
            # Not enough time to run this and still answer. The model is told so and
            # explains it; nothing is left half done, because the tool never started.
            business = specs[name].business_name if name in specs else name
            refuse(business, args, "time_budget", "insufficient_time")
            outcomes.append({"id": call["id"], "name": name, "payload": {
                "ok": False, "error": {"kind": "validation", "code": "insufficient_time",
                "message": "Không đủ thời gian để chạy công cụ này trong lượt này; nói với "
                           "khách là sẽ kiểm tra và báo lại."}}})
            capture_trace.record("budget", turn_id=state["turn_id"], event="tool_deferred",
                                 tool=name)
            continue
        decision = check_tool_call(call, specs)
        if decision.allowed:
            decision = check_order_quote(call, state)
        if decision.allowed and name == "pricing_quote_order":
            from ecommerce_callcenter_agent.agent.basket import quote_basket_refusal

            if refusal := quote_basket_refusal(state, args):
                refuse(specs[name].business_name, args, "action_guard", refusal)
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": refusal,
                                           "message": _guard_feedback(refusal, state, context)}}})
                continue
        if not decision.allowed:
            refuse(specs[name].business_name if name in specs else name, args,
                   "action_guard", decision.code)
            outcomes.append({"id": call["id"], "name": name, "payload": {
                "ok": False, "error": {"kind": "validation", "code": decision.code,
                "message": _guard_feedback(decision.code, state, context)}}})
            continue
        client = rag if name in rag_specs else commerce
        if name in rag_specs:
            if set(args) != {"query"} or not isinstance(args["query"], str) or not args["query"].strip():
                refuse(specs[name].business_name, args, "policy_query",
                       "invalid_policy_query")
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": "invalid_policy_query",
                    "message": "Chỉ cung cấp query không rỗng cho policy_search."}}})
                continue
            from ecommerce_callcenter_agent.agent.nodes.retrieval import _policy_context, policy_query
            source_query = policy_query(state)
            policy_context = _policy_context(source_query, state)
            from ecommerce_callcenter_agent.evaluation.speech_rules import canonical

            args = {"query": _without_invented_dates(args["query"], source_query),
                    # Spoken numbers written as digits ("ba mươi tháng chín" -> "30/9"), so
                    # the server sees the dates the customer actually said.
                    "source_query": canonical(source_query),
                    "call_date": policy_context.call_date.isoformat(),
                    "scope": policy_context.scope}
            for field in ("order_created_at", "received_at", "requested_at"):
                value = getattr(policy_context, field)
                if value is not None:
                    args[field] = value.isoformat()
        if name in {"pricing_get_quote", "pricing_quote_order", "order_create"} \
                and not args.get("address"):
            # The address the customer said in this call (or remembered in Call Brief when no
            # old CRM order address is being referenced): a quote without one is priced for the
            # default region, and an order without one would needlessly re-ask the customer.
            from ecommerce_callcenter_agent.agent.checkout import checkout_view

            stated = stated_delivery_address(state)
            if not stated and name == "order_create" and not _address_on_file(state, context):
                stated = checkout_view(state).get("address")
            if stated:
                args["address"] = stated
        if name == "order_create" and getattr(context, "require_checkout_readback", False) is True:
            if stated := stated_delivery_address(state, current_only=True):
                args["address"] = stated
        trusted_context = None
        if name in PRIVATE_TOOLS or name in {"pricing_get_quote", "pricing_quote_order"}:
            try:
                args, trusted_context = _prepare_arguments(state, context, name, args)
            except ValueError as error:
                refuse(specs[name].business_name, args, "argument_preparation", str(error))
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": str(error),
                    "message": _guard_feedback(str(error), state, context)}}})
                continue
            if name == "order_create" and context.trust:
                if not args.get("address") and (address := stated_delivery_address(state)):
                    args.update(_restore_tokens(_drop_unknown_tokens({"address": address}, context.trust.vault),
                                                context.trust.vault))
            address = args.get("reason" if supplied_address_update else "address")
            if (name == "order_create" or supplied_address_update) and context.trust \
                    and isinstance(address, str) and address:
                vault = context.trust.vault
                if not re.fullmatch(r"\[\[(?:ADDR|ADDRESS)_\d+\]\]", vault.redact(address)):
                    vault.token(address, "ADDR")
        handoff_verdict = (classify_turn(state, continuation=context.final_continuation)["handoff"]
                           if name == "handoff_transfer" else None)
        if handoff_verdict is not None and handoff_verdict["verdict"] == "forbidden":
            # A transfer with no reason the playbook recognises: a stock check, an answered
            # refusal, an out-of-document question asked the first time, the end of a call.
            refuse(specs[name].business_name, args, "handoff_policy", "handoff_not_warranted")
            outcomes.append({"id": call["id"], "name": name, "payload": {
                "ok": False, "error": {"kind": "validation", "code": "handoff_not_warranted",
                "message": _guard_feedback("handoff_not_warranted", state, context)}}})
            continue
        if name == "handoff_transfer" and _handoff_already_sent(state):
            # 25 of 140 calls sent two or three tickets for one conversation: each a new
            # queue entry for a person, none of them new information.
            refuse(specs[name].business_name, args, "handoff_duplicate", "handoff_already_sent")
            outcomes.append({"id": call["id"], "name": name, "payload": {
                "ok": False, "error": {"kind": "validation", "code": "handoff_already_sent",
                "message": _guard_feedback("handoff_already_sent", state, context)}}})
            continue
        if name == "handoff_transfer":
            brief, missing = _complete_brief(state, args.get("brief"))
            if missing:
                refuse(specs[name].business_name, args, "handoff_brief", "handoff_brief_incomplete")
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": "handoff_brief_incomplete",
                    "message": "The brief must state, non-empty: " + ", ".join(missing)
                               + ". Write them from this conversation and send the transfer again."}}})
                continue
            args = {**args, "brief": brief}
            call = {**call, "args": args}
        local_handoff = False
        if name == "handoff_transfer":
            from ecommerce_callcenter_agent.agent.handoff_brief import brief_schema_errors

            brief = args["brief"]
            phone = brief.get("customer_phone")
            if isinstance(phone, str):
                phone = re.sub(r"[ .-]", "", phone)
                if re.fullmatch(r"\+84[0-9]{9}", phone):
                    phone = "0" + phone[3:]
                brief["customer_phone"] = phone or None
            invalid_fields = brief_schema_errors(brief)
            if invalid_fields == ["customer_phone"]:
                # The current chat/call can be taken over in Workspace without a callback number.
                # A local ticket is never sent as (or counted as) a BTC provider call.
                local_handoff = True
            elif invalid_fields:
                refuse(specs[name].business_name, args, "handoff_brief", "handoff_brief_incomplete")
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": "handoff_brief_incomplete",
                    "message": "Các trường bàn giao cần kiểm tra: " + ", ".join(invalid_fields)}}})
                continue
        callback_scope = None
        callback_plan = state.get("callback_plan") or {}
        planned_callback = (name == "schedule_callback" and origin == "host_write"
                            and callback_plan.get("status") == "executing"
                            and callback_plan.get("attempt_turn") == state["turn_id"]
                            and callback_plan.get("customer_ref") == state["identity"].get("customer_ref"))
        reader = getattr(getattr(context, "trust", None), "open_callbacks", None)
        if planned_callback:
            operation = callback_plan["operation"]
            callback_scope = {"customer_ref": callback_plan["customer_ref"], "action": operation}
            if operation == "reschedule":
                callback_scope.update(target_id=callback_plan["target_id"], expected_at=callback_plan["target_at"])
        elif name == "schedule_callback" and reader:
            from ecommerce_callcenter_agent.agent.turn_kind import _acknowledged, current_customer_message

            ref = state["identity"].get("customer_ref")
            rows = reader(ref) if ref else []
            text = current_customer_message(state)
            if _acknowledged(text):
                # Keep the requested operation when accepting the counteroffer.
                text = next((message.content for message in reversed(state["messages"])
                             if isinstance(message, HumanMessage) and isinstance(message.content, str)
                             and message.additional_kwargs.get("turn_id") != state["turn_id"]), text)
            additional = _callback_additional_text(text)
            changing = _callback_change_text(text) or (bool(rows) and not additional)
            if changing:
                from ecommerce_callcenter_agent.agent.nodes.orchestrator import callback_move_parts
                from ecommerce_callcenter_agent.perception.datetimes import Slot, callback_slot, names_a_moment

                move = callback_move_parts(text)
                if move and names_a_moment(move[0]):
                    from ecommerce_callcenter_agent.agent.nodes.orchestrator import callback_today
                    old = callback_slot(move[0], callback_today(state, context))
                    rows = [row for row in rows if isinstance(old, Slot) and row["callback_at"] == old.at]
            if changing and len(rows) != 1:
                refuse(specs[name].business_name, args, "callback_target", "callback_change_unidentified")
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": "callback_change_unidentified",
                    "message": _guard_feedback("callback_change_unidentified", state, context)}}})
                continue
            callback_scope = {"customer_ref": ref, "action": "add" if additional else "create"}
            if changing:
                callback_scope.update(action="reschedule", target_id=rows[0]["id"],
                                      expected_at=rows[0]["callback_at"])
        if name == "schedule_callback" and not reader and _callback_change_requested(
                state, _callback_day(state, context)) and not any(
                event.get("name") == "schedule_callback" and event.get("ok")
                and event.get("turn_id") != state.get("turn_id")
                and (event.get("data") or {}).get("callback_id") for event in tool_events(state)):
            refuse(specs[name].business_name, args, "callback_time", "callback_change_unidentified")
            outcomes.append({"id": call["id"], "name": name, "payload": {
                "ok": False, "error": {"kind": "validation", "code": "callback_change_unidentified",
                "message": _guard_feedback("callback_change_unidentified", state, context)}}})
            continue
        if name == "schedule_callback" and not reader and _callback_change_requested(
                state, _callback_day(state, context)):
            from ecommerce_callcenter_agent.agent.nodes.orchestrator import _callback_moment
            moment = _callback_moment(state, _callback_day(state, context))
            if not moment or moment != str(args.get("callback_at") or "")[:16]:
                refuse(specs[name].business_name, args, "callback_time", "callback_change_unidentified")
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": "callback_change_unidentified",
                    "message": _guard_feedback("callback_change_unidentified", state, context)}}})
                continue
        if name == "schedule_callback" and not planned_callback and any(
                event.get("name") == "schedule_callback" and event.get("ok")
                and str((event.get("args") or {}).get("callback_at") or "")[:16]
                == str(args.get("callback_at") or "")[:16]
                for event in tool_events(state)):
            # Already booked this call (by the host or an earlier round): a second booking
            # of the same moment would only duplicate the customer's callback.
            refuse(specs[name].business_name, args, "callback_time", "callback_already_scheduled")
            outcomes.append({"id": call["id"], "name": name, "payload": {
                "ok": False, "error": {"kind": "validation", "code": "callback_already_scheduled",
                "message": _guard_feedback("callback_already_scheduled", state, context)}}})
            continue
        if name == "schedule_callback":
            from ecommerce_callcenter_agent.agent.nodes.orchestrator import _callback_clock, callback_time_authorized
            from ecommerce_callcenter_agent.callback_rules import check_callback_time, mandatory_callback_move, parse

            requested = str(args.get("callback_at") or "")
            preview_name = getattr(client, "resolve", lambda _: None)("callback_preview")
            # Older MCP implementations may lack the read. Keep the callback path
            # available and let the response distinguish a shifted receipt.
            code = None
            proposed = None
            reason = None
            authorized = (requested == callback_plan.get("confirmed_at") if planned_callback
                          else not callback_plan or callback_plan.get("status") in ("stored", "declined"))
            if not planned_callback:
                authorized = authorized and callback_time_authorized(
                    state, requested, _callback_day(state, context))
            try:
                decision = check_callback_time(requested, now=_callback_clock(state, context))
            except (TypeError, ValueError):
                decision = None
            if decision and authorized and not context.final_continuation and mandatory_callback_move(requested, decision):
                calendar_move = (requested, decision.reason)
                requested = decision.callback_at
                args["callback_at"] = requested
                decision = check_callback_time(requested, now=_callback_clock(state, context))
            if decision is None:
                code = "invalid_callback_time"
            elif context.final_continuation or not authorized:
                code = ("callback_time_not_agreed" if _callback_wanted(state, _callback_day(state, context))
                        else "callback_not_requested")
            elif decision.reason_code == "callback_in_past" or (reader and decision.reason_code):
                code = "callback_time_requires_confirmation"
                proposed, reason = decision.callback_at, decision.reason
            elif isinstance(preview_name, str):
                preview = await client.call_tool(
                    preview_name, {"callback_at": requested},
                    trusted_context=TrustedContext("check callback availability before booking"),
                    timeout=T_READ_S)
                result = preview.data if preview.ok and isinstance(preview.data, dict) else {}
                proposed = result.get("callback_at")
                try:
                    if proposed is not None:
                        parse(proposed)
                except (TypeError, ValueError):
                    proposed = None
                if proposed is None or (reader and proposed != decision.callback_at):
                    code = "callback_availability_unknown"
                    proposed = None
                elif proposed != requested:
                    code = "callback_time_requires_confirmation"
                    reason = result.get("reason") or decision.reason
            if code:
                message_text = _guard_feedback(code, state, context)
                if code == "callback_time_requires_confirmation":
                    message_text = (f"Chưa đặt lịch: {reason or 'giờ khách chọn nằm ngoài lịch của tổng đài'}. Hỏi khách có đồng ý "
                                    f"giờ thay thế {proposed} không; chờ khách trả lời ở lượt sau.")
                elif code == "callback_availability_unknown":
                    message_text = "Chưa kiểm tra được giờ hẹn. Báo khách chưa đặt lịch."
                refuse(specs[name].business_name, args, "callback_time", code)
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": code,
                                           "message": message_text,
                                           "proposed_callback_at": proposed, "reason": reason}}})
                continue
        if name in {"order_update", "order_create"} and context.final_continuation \
            and asked_after_customer(state):
            # The call is ending and the customer never answered the agent's last question
            # ("chị xác nhận giúp em nhé"): their earlier wish is not that answer.
            refuse(specs[name].business_name, args, "order_consent", "customer_confirmation_pending")
            outcomes.append({"id": call["id"], "name": name, "payload": {
                "ok": False, "error": {"kind": "validation",
                "code": "customer_confirmation_pending",
                "message": _guard_feedback("customer_confirmation_pending", state, context)}}})
            continue
        if name == "order_update":
            # Changing an order is a decision of the customer's, like placing one: a
            # question ("đổi được không?") is not that decision.
            code = (None if supplied_address_update else consent_refusal(state, changing=True)) or (
                "order_update_already_done" if _update_already_done(state, args) else None)
            if address_change and supplied_address_update and not adequate_delivery_detail(args.get("reason")):
                code = "address_details_required"
            if code is None and args.get("action") == "exchange_size" and not args.get("new_variant_sku"):
                code = "new_variant_required"
            if getattr(context, "require_checkout_readback", False) is True and args.get("action") != "update_address" \
                    and code in {None, "customer_confirmation_required"}:
                from ecommerce_callcenter_agent.agent.checkout_readback import (
                    accepted_readback, matches_readback, prepare_update_readback,
                )
                from ecommerce_callcenter_agent.perception.intent import NO, YES, reading_for_turn

                vault = getattr(context.trust, "vault", None)
                reading = reading_for_turn(state) or {}
                accepted = accepted_readback(state)
                stated = stated_exchange_order(state) if args.get("action") == "exchange_size" else None
                matching_choice = stated is not None and all(args.get(key) == value for key, value in stated.items())
                if accepted and accepted.get("name") == name and matches_readback(accepted, args, vault):
                    offer_version, code = accepted["version"], None
                    offer_turn_id = accepted.get("issued_turn_id")
                elif ((matching_choice or (reading.get("order_topic") == "thay_doi" and reading.get("acts_now", 0) >= YES))
                      and reading.get("revokes", 0) < NO and not reading.get("deferral") and not context.final_continuation):
                    code = "checkout_preview_unavailable"
                    if "prepare_only" in specs[name].input_schema.get("properties", {}):
                        preview = await client.call_tool(
                            name, {**args, "on": state["call_date"], "prepare_only": True},
                            trusted_context=trusted_context, timeout=min(remaining_time(context) or T_READ_S, T_READ_S),
                        )
                        if preview.ok and isinstance(preview.data, dict):
                            context.checkout_readback = prepare_update_readback(preview.data, args, vault, state["call_date"])
                        if context.checkout_readback:
                            code = "checkout_readback_required"
                        elif getattr(preview.error, "code", None) in {
                            "delivery_not_confirmed", "return_window_unknown", "return_window_expired",
                            "return_lines_require_review", "new_variant_required", "new_variant_out_of_stock",
                            "exchange_variant_unchanged", "after_sale_request_pending", "after_sale_terms_unverified",
                        }:
                            code = preview.error.code
                else:
                    code = "customer_confirmation_required"
            if code:
                refuse(specs[name].business_name, args, "order_consent", code)
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": code,
                    "message": _guard_feedback(code, state, context)}}})
                continue
        if name == "order_create":
            # After identity binding and token restoration: a missing identity or an
            # unknown token is reported as itself, not as missing consent.
            fingerprint = _order_fingerprint(args)
            strict = getattr(context, "require_checkout_readback", False) is True
            if strict:
                from ecommerce_callcenter_agent.agent.checkout_readback import (
                    accepted_readback, matches_readback, prepare_readback,
                )

                vault = getattr(context.trust, "vault", None)
                accepted = accepted_readback(state)
                if accepted and accepted.get("name") == name and matches_readback(accepted, args, vault):
                    offer_version = accepted["version"]
                    offer_turn_id = accepted.get("issued_turn_id")
            refusal = order_refusal(state, args, accepted_readback=offer_version is not None)
            if strict and offer_version is None and refusal in {None, "basket_confirmation_required"}:
                detail = adequate_delivery_detail(args.get("address"))
                refusal = "checkout_readback_required"
                properties = specs[name].input_schema.get("properties", {})
                from ecommerce_callcenter_agent.perception.intent import NO, reading_for_turn

                reading = reading_for_turn(state) or {}
                if (detail and "prepare_only" in properties and not context.final_continuation
                        and reading.get("revokes", 0) < NO and not reading.get("deferral")):
                    preview = await client.call_tool(
                        name, {**args, "on": state["call_date"], "prepare_only": True},
                        trusted_context=trusted_context, timeout=min(remaining_time(context) or T_READ_S, T_READ_S),
                    )
                    if preview.ok and isinstance(preview.data, dict):
                        context.checkout_readback = prepare_readback(preview.data, args, vault, state["call_date"])
                    if context.checkout_readback is None:
                        refusal = ("checkout_offer_changed" if getattr(preview.error, "code", None) == "price_mismatch"
                                   else "checkout_preview_unavailable")
            # The provider accepts pending-address orders. A CRM address on file does not
            # fill this order unless that address was actually passed to the provider.
            address_pending = refusal is None and not args.get("address")
            if refusal:
                refuse(specs[name].business_name, args, "order_consent", refusal)
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": refusal,
                    "message": _guard_feedback(refusal, state, context)}}})
                continue
            if fingerprint in attempted_orders or _same_order_already_resolved(state, call):
                refuse(specs[name].business_name, args, "order_duplicate",
                       "order_creation_already_attempted")
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation",
                    "code": "order_creation_already_attempted",
                    "message": _guard_feedback("order_creation_already_attempted", state, context)}}})
                continue
        if name in ("inventory_check", "pricing_get_quote", "pricing_quote_order",
                    "order_create", "order_update"):
            args["on"] = state["call_date"]
        remaining = remaining_time(context)
        trace_name = "workspace.handoff" if local_handoff else specs[name].business_name
        trace = safe_tool_trace({"name": trace_name, "args": args}, context)
        if name == "order_create":
            attempted_orders.add(fingerprint)
        # Preserve attempts if the enclosing turn cancels while awaiting MCP.
        context.executed_calls.append(trace)
        # Notify voice only after the guards admit the tool and before dispatch.
        sku = args.get("sku")
        event = {"type": "tool_planned", "name": specs[name].business_name,
                 "sku": sku if isinstance(sku, str) else None}
        if context.output_mode == "speech":
            event["tool_id"] = call["id"]
        if origin != "model":
            event["origin"] = origin
        announce(event)
        began = time.perf_counter()
        try:
            if local_handoff:
                from uuid import uuid4

                from ecommerce_callcenter_agent.tools.mcp_client import ToolResult

                result = ToolResult(trace_name, name, args, "ok", 0, True, data={
                    "ticket_id": f"LOCAL-{uuid4().hex[:12]}", "status": "queued"})
            elif name == "catalog_search":
                result, args = await search_catalog(client, args, state, timeout=remaining,
                                                    correlation_id=call["id"])
                trace["args"] = safe_tool_trace({"name": "", "args": args}, context)["args"]
            elif name in rag_specs:
                # The dense policy search gets its own cap; past it, the same question goes to the
                # BM25 index, which answers in milliseconds. A slow model then costs a little
                # ranking quality instead of the turn (one search was measured at 28 s).
                result = await client.call_tool(
                    name, args, timeout=min(remaining or T_POLICY_S, T_POLICY_S),
                    correlation_id=call["id"], trusted_context=trusted_context)
                if not result.ok and result.error is not None and result.error.kind == "timeout":
                    # Run the lexical fallback locally so it does not queue behind the timed-out search.
                    timeline.record("tool", began=began, name=name, ok=False, origin="timeout")
                    began = time.perf_counter()
                    result = _policy_fallback(name, args, result, call["id"])
            else:
                cap = T_WRITE_S if name in WRITE_TOOLS else T_READ_S
                provider_args = args
                properties = getattr(specs[name], "input_schema", {}).get("properties", {})
                if name == "schedule_callback" and "exact_time" in properties:
                    provider_args = {**args, "exact_time": True}
                if name in {"order_create", "order_update"} and "idempotency_key" in properties:
                    target = (_order_fingerprint(args) if name == "order_create" else
                              [args.get("order_id"), args.get("action"), args.get("new_variant_sku")])
                    operation = json.dumps([state.get("session_id"), offer_turn_id or state["turn_id"], name, target])
                    provider_args = {**provider_args, "idempotency_key": hashlib.sha256(operation.encode()).hexdigest()}
                if offer_version is not None:
                    provider_args = {**provider_args, "offer_version": offer_version}
                result = await client.call_tool(
                    name, provider_args, timeout=min(remaining or cap, cap),
                    correlation_id=call["id"], trusted_context=trusted_context)
        finally:
            if context.output_mode == "speech":
                announce({"type": "tool_finished", "tool_id": call["id"]})
        timeline.record("tool", began=began, name=name, ok=bool(result.ok),
                        origin=origin)
        data = result.data
        if calendar_move and result.ok and isinstance(data, dict) and data.get("callback_at") == args.get("callback_at"):
            data = {**data, "moved_from": calendar_move[0], "move_reason": calendar_move[1]}
        if name == "schedule_callback" and planned_callback and result.ok and isinstance(data, dict) \
                and callback_plan.get("calendar_move_reason") \
                and data.get("callback_at") == callback_plan.get("confirmed_at"):
            data = {**data, "moved_from": callback_plan["requested_at"],
                    "move_reason": callback_plan["calendar_move_reason"]}
        if name == "handoff_transfer":
            # The brief as sent, identity restored: staff are the trusted host side.
            handoff_notice = _handoff_notice(state, args.get("brief"), result) or handoff_notice
        if name == "schedule_callback":
            booked = _callback_notice(state, args, result, _callback_day(state, context))
            if planned_callback and booked is not None and booked["callback_at"] != callback_plan["confirmed_at"]:
                booked = None
            if booked is not None and callback_scope is not None:
                booked.pop("replaces_external_id", None)
                booked.update(callback_scope)
                phone = args.get("customer_phone")
                vault = context.trust.vault
                if isinstance(phone, str) and phone and vault.backed():
                    booked["phone_token"] = vault.token(phone, "PHONE")
            if booked is not None and isinstance(data, dict):
                booked.update(moved_from=data.get("moved_from"), move_reason=data.get("move_reason"))
            if booked is not None and not any(
                    notice["callback_at"] == booked["callback_at"] for notice in callback_notices):
                callback_notices.append(booked)
        if name in {"pricing_get_quote", "pricing_quote_order"} and result.ok \
                and isinstance(data, dict) and not data.get("error"):
            from ecommerce_callcenter_agent.agent.promotions import with_validity

            # When each promotion runs, and what starts later, from the public catalogue.
            data = with_validity(data, args.get("sku"), args.get("on"))
            if name == "pricing_get_quote":
                from ecommerce_callcenter_agent.agent.basket import disclosed_basket

                prior_quote = disclosed_basket(state, carry=True)
                if prior_quote and sum(line["qty"] for line in prior_quote["lines"]) > 1 \
                        and any(line["sku"] == args.get("sku") for line in prior_quote["lines"]):
                    data = {**data, "prior_order_quote": prior_quote,
                            "quote_scope_note": "Giá này theo một sản phẩm. Nếu khách hỏi về giỏ đã báo, "
                            "dùng pricing_quote_order để xác minh giá cả giỏ và ưu đãi theo đơn."}
            if context.trust is not None and (quoted_address := args.get("address")):
                vault = context.trust.vault
                if isinstance(quoted_address, str) and vault.backed():
                    data = {**data, "quoted_delivery_address": vault.token(quoted_address, "ADDR")}
            regional = [item.get("promo_code") for item in data.get("ineligible_promos") or []
                        if isinstance(item, dict) and item.get("reason") == "region"]
            if regional and not args.get("address"):
                # Without an address the backend assumes a default region; the promotion is
                # unknown for this customer, not refused.
                data = {**data, "region_not_checked": {
                    "promo_codes": regional,
                    "note": "Chưa có địa chỉ giao nên chưa xét được KM theo vùng; hỏi địa chỉ "
                            "nếu khách quan tâm, không kết luận là không áp dụng."}}
            from ecommerce_callcenter_agent.agent.checkout import COD_MAX_VND

            quote_total = (data.get("final_total_vnd") or data.get("total_vnd")
                           or data.get("final_price_vnd"))
            if isinstance(quote_total, int) and not isinstance(quote_total, bool) \
                    and quote_total > COD_MAX_VND:
                data = {**data, "cod_not_eligible": (
                    "Tổng giá trị vượt 10.000.000đ nên theo chính sách KHÔNG hỗ trợ thanh toán "
                    "COD (chỉ nhận chuyển khoản/thanh toán trước). Báo rõ ngay cho khách từ bước "
                    "báo giá/tóm tắt đơn, tuyệt đối không hẹn giao COD cho tổng đơn này."
                )}
        if (name in PRIVATE_TOOLS or name == "pricing_quote_order") and result.ok:
            data = mask_crm(data, context.trust.vault)
            if name == "order_create" and isinstance(data, dict):
                order_id = result.data.get("order_id")
                if isinstance(order_id, str) and order_id:
                    context.trust.created_orders.setdefault(
                        state["identity"]["customer_ref"], set()).add(order_id)
                if address_pending:
                    data = {**data, "address_pending": ADDRESS_PENDING_NOTE}
        payload = {"ok": result.ok, "data": data}
        if result.error:
            # Do not forward transport exception bodies or raw provider diagnostics.
            payload["error"] = {"kind": result.error.kind, "code": result.error.code,
                                "message": "Tra cứu chưa thành công; không coi đây là kết quả xác nhận."}
        outcome = {"id": call["id"], "name": name, "payload": safe_payload(payload, context)}
        if result.error is None or result.error.kind != "validation":
            executed = result.as_tool_call()
            if {"idempotency_key", "offer_version"} & (executed.get("args") or {}).keys():
                executed["args"] = {key: value for key, value in executed["args"].items()
                                    if key not in {"idempotency_key", "offer_version"}}
            if name in PRIVATE_TOOLS and result.ok:
                executed["result"] = data
            trace.update(safe_tool_trace(executed, context))
            outcome["trace"] = trace
        else:
            refuse(specs[name].business_name, args, "mcp_validation", result.error.code)
            context.executed_calls.pop()
        outcomes.append(outcome)
    orchestration = {
        **orchestration, "step_count": orchestration["step_count"] + 1,
        "next_action": None, "tool_outcomes": outcomes,
    }
    patch: dict = {"orchestration": orchestration}
    if handoff_notice:
        patch.update(handoff_notice)
    if callback_notices:
        patch["callback_notices"] = callback_notices
    if refused:
        # Accumulated, not replaced: a turn can reach this node several times and each
        # round's refusals are part of the same story.
        patch["rejected_calls"] = [*(state.get("rejected_calls") or []), *refused]
    return patch
