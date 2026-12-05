"""Finalize the orchestrator's answer without another model call.

The model's reply is the reply. The host does not shorten it, re-order it or swap it for
a canned sentence; earlier versions did, and each rewrite was a place where code that
could not read the conversation overruled the model that could. What remains are guards
that only remove what must not reach a customer:

1. a live-commerce claim (order created, today's price, stock) with no tool result is
   refused -- unchanged, fail-closed;
2. a sentence whose figure still has no source after the model's one rewrite is removed
   (``agent.verifier``; the customer is never a source);
3. generic address forms become the customer's known one;
4. internal limits ("hệ thống", "định danh") are said in shop language;
5. host notes the model copied into its answer (all-capitals labels, bracketed or English
   instruction text) are removed before anything else.

Accepted claims go to ``verified_claims`` so a later turn may repeat them.
"""
import re

from langchain_core.messages import AIMessage
from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.checkout import tool_events
from ecommerce_callcenter_agent.agent.stage import decision_from_state, next_stage_post
from ecommerce_callcenter_agent.memory import capture_trace
from ecommerce_callcenter_agent.agent.persona import (
    apply_persona, checking_line, closing_line, scrub_internal, strip_internal_notes,
    strip_unsent_transfer_claim)
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.verifier import bound_reply, drop_unsupported, verified_keys
from ecommerce_callcenter_agent.guardrails.output import validate_output


_MARKUP = re.compile(r"\*\*|__|`|^\s*#+\s*", re.MULTILINE)
_BULLET = re.compile(r"^\s*(?:[-•*]|\d+[.)])\s+", re.MULTILINE)
#: "4.890.000 đồng", "4.890.000 VNĐ", "4.890.000 đ" -> "4.890.000đ"; "0 đồng" -> "0đ".
_MONEY_UNIT = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+|0)\s*(?:đồng|vnđ|vnd|đ)(?!\w)",
                         re.IGNORECASE)


def normalize_style(reply: str) -> str:
    """One surface form for every reply: format only, never content.

    A call is spoken, and the trace is read by rules: bold markers, bullet lists and three
    ways of writing the same amount made both harder. The words stay the model's.
    """
    text = _MARKUP.sub("", reply)
    text = _BULLET.sub("", text)
    text = _MONEY_UNIT.sub(lambda m: m.group(1) + "đ", text)
    # Lines become sentences: a line that did not end a sentence gets a full stop.
    text = re.sub(r"([^.!?:;,\s])[ \t]*\n+[ \t]*", r"\1. ", text.strip())
    text = re.sub(r"[ \t]*\n+[ \t]*", " ", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def finalize_reply(text: str, state: AgentState, *, continuation: bool = False, prior_reply: str = "") -> str:
    text = strip_internal_notes(text)
    text = strip_unsent_transfer_claim(text, state)
    if not text.strip():
        # The model's whole answer was a host note: say the neutral line, never the note.
        return closing_line(state) if continuation else checking_line(state)
    from ecommerce_callcenter_agent.agent.ask_guard import drop_redundant_questions

    text = drop_redundant_questions(normalize_style(text), state)
    bound = bound_reply(text, state, prior_reply=prior_reply) if text.strip() else ""
    if not bound.strip():
        # Everything left was a re-ask of a known field (or bound away). When part of the
        # reply is already out, nothing more needs saying; otherwise use the neutral line.
        if prior_reply.strip():
            return ""
        return closing_line(state) if continuation else checking_line(state)
    reply = validate_output(bound, state)
    checked, missing = drop_unsupported(reply, state)
    if missing:
        if not checked.strip():
            checked = checking_line(state)
        else:
            # If the only surviving content is a follow-up question, retain it after
            # signaling that the requested fact needs checking.
            fragments = [part.strip() for part in checked.split("?") if part.strip()]
            substantive = [part for part in fragments if not any(
                phrase in part.lower() for phrase in (
                    "cần em hỗ trợ", "cần hỗ trợ gì", "muốn em tư vấn thêm",
                    "muốn đặt hàng", "cần tư vấn thêm"))]
            if not substantive:
                question = next((part + "?" for part in fragments if "ạ" in part.lower()
                                 or "em" in part.lower()), "")
                checked = checking_line(state) + ((" " + question) if question else "")
    reply = apply_persona(checked, state)
    reply = scrub_internal(reply, state)
    reply = _ensure_callback_acknowledged(reply, state, continuation=continuation)
    return reply if reply.strip() else checking_line(state)


def _format_callback_vi(callback_at: str) -> str:
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})", str(callback_at or ""))
    if match:
        return f"{match.group(4)} ngày {int(match.group(3)):02d}/{int(match.group(2)):02d}"
    return str(callback_at)


def _ensure_callback_acknowledged(reply: str, state: AgentState, *, continuation: bool) -> str:
    """Guarantee a callback booked this turn is explicitly confirmed back to the customer."""
    if continuation or not reply.strip():
        return reply
    if state.get("callback_observed") and not any(
            notice.get("turn_id") == state.get("turn_id") and notice.get("action") != "cancel"
            for notice in state.get("callback_notices") or []):
        return reply
    booked = None
    for event in reversed(tool_events(state)):
        if event.get("name") == "schedule_callback" and event.get("ok") \
                and event.get("turn_id") == state.get("turn_id"):
            booked = event.get("data") or {}
            break
    if not booked or not (booked_at := booked.get("callback_at")):
        return reply
    when_vi = _format_callback_vi(booked_at)
    if booked.get("moved_from"):
        from ecommerce_callcenter_agent.agent.turn_kind import sentences

        when = when_vi.split()[-1]
        if when in reply and re.search(r"\bđã (?:đặt|dời|ghi) lịch\b", reply, re.I):
            return reply
        remaining = " ".join(sentence for sentence in sentences(reply) if not re.search(
            r"\b(?:gọi lại|lịch hẹn|đặt lịch|chốt lịch|dời lịch)\b", sentence, re.I)
            and not re.search(r"\b(?:đồng ý|xác nhận)\s+(?:giờ|lịch|khung)\b", sentence, re.I))
        line = apply_persona(f"Lịch gọi lại đã được dời sang {when_vi} ạ.", state)
        return f"{remaining} {line}".strip()
    if re.search(r"gọi\s+lại|liên\s+hệ\s+lại|đặt\s+lịch|ghi\s+lịch|hẹn\s+gọi", reply, re.I):
        return reply
    line = apply_persona(f"Em đã đặt lịch {when_vi} gọi lại hỗ trợ anh/chị nhé ạ.", state)
    return f"{reply.rstrip()} {line}".strip()

def order_receipt_missing(reply: str, state: AgentState) -> str:
    """Supply the ID of an order committed this turn if no sentence told the customer."""
    for event in reversed(tool_events(state)):
        if not event["ok"] or event["name"] != "order_create" or event["turn_id"] != state["turn_id"]:
            continue
        order_id = (event.get("data") or {}).get("order_id")
        if isinstance(order_id, str) and re.fullmatch(r"[A-Za-z0-9-]+", order_id) \
                and order_id.casefold() not in reply.casefold():
            return f"Em đã lên đơn rồi ạ, mã đơn là {order_id}."
    return ""


def order_confirmation_call_missing(reply: str, state: AgentState) -> str:
    """Communicate the provider's confirmation step for an order created this turn."""
    if re.search(r"\b(?:gọi|gọi điện|điện thoại)\b[^.!?]{0,45}\b(?:xác nhận|xác minh)\b"
                 r"|\b(?:xác nhận|xác minh)\b[^.!?]{0,30}\b(?:qua điện thoại|qua cuộc gọi)\b", reply, re.I):
        return ""
    if any(event["ok"] and event["name"] == "order_create" and event["turn_id"] == state["turn_id"]
           and event["data"].get("needs_confirmation_call") is True for event in tool_events(state)):
        return "Shop sẽ gọi xác nhận đơn trước khi giao ạ."
    return ""


def order_payment_pending(state: AgentState) -> str:
    if any(event["ok"] and event["name"] == "order_create" and event["turn_id"] == state["turn_id"]
           and event["data"].get("payment_status") == "awaiting_payment" for event in tool_events(state)):
        return "Đơn đang chờ thanh toán. Shop sẽ xử lý giao sau khi xác nhận đã nhận tiền ạ."
    return ""


def exchange_fee_notice(reply: str, state: AgentState) -> str:
    from ecommerce_callcenter_agent.perception.numbers import money_values

    for event in reversed(tool_events(state)):
        if not event["ok"] or event["name"] != "order_update" or event["turn_id"] != state["turn_id"]:
            continue
        amount = event["data"].get("fee_vnd")
        if type(amount) is int and amount > 0 and amount not in money_values(reply):
            fee = f"{amount:,}".replace(",", ".")
            return f"Tổng phí vận chuyển cho lần đổi này là {fee}đ ạ."
    return ""


async def respond_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    message = state["messages"][-1]
    if not isinstance(message, AIMessage) or message.tool_calls or message.invalid_tool_calls:
        raise ValueError("Respond requires a final assistant message, not a pending tool call")
    continuation = bool(runtime.context and runtime.context.final_continuation)
    if message.additional_kwargs.get("streamed") or message.additional_kwargs.get("checkout_readback"):
        # Every sentence was checked and formatted as it was sent: this is exactly what the
        # customer received, and filtering it again would make the record disagree with it.
        final = message.content
    elif message.additional_kwargs.get("verified_return_policy"):
        # This answer was built from the host's calendar and policy versions, neither
        # of which depends on a model claim or a successful policy-search round.
        final = apply_persona(validate_output(normalize_style(message.content), state), state)
    else:
        final = finalize_reply(message.content, state, continuation=continuation)
    if receipt := order_receipt_missing(final, state):
        if message.additional_kwargs.get("streamed"):
            from ecommerce_callcenter_agent.agent.streaming import _writer

            _writer()({"type": "sentence", "text": receipt})
            final = f"{final} {receipt}".strip()
        else:
            final = f"{receipt} {final}".strip()
    if notice := order_confirmation_call_missing(final, state):
        if message.additional_kwargs.get("streamed"):
            from ecommerce_callcenter_agent.agent.streaming import _writer

            _writer()({"type": "sentence", "text": notice})
        final = f"{final} {notice}".strip()
    for notice in (order_payment_pending(state), exchange_fee_notice(final, state)):
        if notice:
            if message.additional_kwargs.get("streamed"):
                from ecommerce_callcenter_agent.agent.streaming import _writer

                _writer()({"type": "sentence", "text": notice})
            final = f"{final} {notice}".strip()
    ledger = sorted({*(state.get("verified_claims") or []), *verified_keys(final, state)})
    patch = {
        "final_response": final,
        "verified_claims": ledger,
        "orchestration": {
            **state["orchestration"], "next_action": None,
            "step_count": state["orchestration"]["step_count"] + 1,
        },
    }
    if final != message.content and message.id:
        # History holds what the customer was told, not the draft.
        patch["messages"] = [message.model_copy(update={"content": final})]
    patch.update(_stage_after_loop(state))
    return patch


def _stage_after_loop(state: AgentState) -> dict:
    """Move the stage again from what the tools actually did this turn (never raises)."""
    try:
        events = [{"name": e["name"], "ok": e["ok"]} for e in tool_events(state)
                  if e.get("turn_id") == state["turn_id"]]
        current = decision_from_state(state)
        after = next_stage_post(current, events)
        if after == current:
            return {}
        capture_trace.record("stage", turn_id=state["turn_id"], phase="post",
                             before=current.stage, after=after.stage, rule=after.rule)
        return {"stage": after.stage, "stage_flags": sorted(after.flags),
                "resume_stage": after.resume_stage,
                "stage_history": [*(state.get("stage_history") or []),
                                  {"turn_id": state["turn_id"], "phase": "post",
                                   "from": current.stage, "to": after.stage,
                                   "rule": after.rule}]}
    except Exception:  # noqa: BLE001 - a hint about the call must not fail the call
        return {}
