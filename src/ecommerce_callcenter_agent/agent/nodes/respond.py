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
from ecommerce_callcenter_agent.agent.ask_guard import drop_redundant_questions
from ecommerce_callcenter_agent.agent.flags import rewrite_policy
from ecommerce_callcenter_agent.agent.persona import (
    apply_persona, checking_line, closing_line, scrub_internal, strip_internal_notes,
    strip_unsent_transfer_claim)
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.verifier import drop_unsupported, verified_keys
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


def finalize_reply(text: str, state: AgentState, *, continuation: bool = False) -> str:
    text = strip_internal_notes(text)
    text = strip_unsent_transfer_claim(text, state)
    if not text.strip():
        # The model's whole answer was a host note: say the neutral line, never the note.
        return closing_line(state) if continuation else checking_line(state)
    reply = validate_output(normalize_style(text), state)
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
    if rewrite_policy() == "critical":
        # Not worth a model round: drop the sentences that ask again for what the call knows.
        trimmed = drop_redundant_questions(checked, state)
        checked = trimmed if trimmed.strip() else checked
    reply = apply_persona(checked, state)
    reply = scrub_internal(reply, state)
    return reply if reply.strip() else checking_line(state)

async def respond_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    message = state["messages"][-1]
    if not isinstance(message, AIMessage) or message.tool_calls or message.invalid_tool_calls:
        raise ValueError("Respond requires a final assistant message, not a pending tool call")
    continuation = bool(runtime.context and runtime.context.final_continuation)
    final = finalize_reply(message.content, state, continuation=continuation)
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
    return patch
