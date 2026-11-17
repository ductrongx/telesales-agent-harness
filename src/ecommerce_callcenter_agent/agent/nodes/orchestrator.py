"""Code-first capability routing and the single native-tool reasoning loop."""
import json
import logging
import time
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.runtime import Runtime
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.guardrails.action import MAX_TOOL_ROUNDS
from ecommerce_callcenter_agent.agent.flags import rewrite_policy
from ecommerce_callcenter_agent.agent.prefetch import prefetch_update
from ecommerce_callcenter_agent.agent.nodes.retrieval import retrieval_needed
from ecommerce_callcenter_agent.agent.request import build_request
from ecommerce_callcenter_agent.skills import runtime as skill_runtime
from ecommerce_callcenter_agent.guardrails.output import grounded_output
from ecommerce_callcenter_agent.agent.verifier import retry_feedback, unsupported_claims
from ecommerce_callcenter_agent.agent.ask_guard import redundant_questions
from ecommerce_callcenter_agent.agent.ask_guard import retry_feedback as ask_retry_feedback
from ecommerce_callcenter_agent.agent.checkout import CONFIRMATION_ARG
from ecommerce_callcenter_agent.agent.handoff_rules import (
    FOLLOWUP_RETRY, REQUIRED_RETRY, abstains, followup_question, handoff_sent, reason_text,
)
from ecommerce_callcenter_agent.agent.turn_kind import classify_turn

#: One rewrite per turn. A rewrite used to be allowed to call tools again, and the new draft
#: went through every guard again: one question took 6 model rounds (18 s) instead of 3.
MAX_REWRITES_PER_TURN = 1
#: The guards whose fix is a tool call or a transfer; every other note only asks for wording.
#: A price with no source is fixed by pricing it; any other unsourced number is only reworded.
NEEDS_TOOLS = frozenset({"grounding", "unsupported_price", "handoff_required", "followup_handoff"})

GROUNDING_RETRY_PROMPT = (
    "Bản nháp vừa rồi khẳng định giá hiện tại, tồn kho hoặc đơn đã tạo nhưng phiên này chưa có "
    "kết quả công cụ thành công tương ứng. Hãy gọi công cụ cần thiết (pricing_get_quote, "
    "inventory_check, order_create...) với on=call_date, hoặc viết lại câu trả lời mà không khẳng "
    "định điều chưa tra cứu. Giá đã báo ở cuộc gọi trước chỉ được nói là giá đã báo hôm trước."
)


LOGGER = logging.getLogger(__name__)

INTERNAL_RETRY_PROMPT = (
    "Bản nháp nhắc tới hệ thống, công cụ, dữ liệu hay quy trình nội bộ. Viết lại đúng nội dung "
    "đó bằng lời của shop với khách (ví dụ 'theo chính sách của shop', 'em kiểm tra thấy'), giữ "
    "nguyên mọi dữ kiện và kết luận; không nhắc tới hệ thống, công cụ, tool, CRM hay định danh."
)


def _is_empty(message) -> bool:
    content = getattr(message, "content", None)
    return not getattr(message, "tool_calls", None) and not (
        isinstance(content, str) and content.strip())


def _log_empty(response, stage: str) -> None:
    """Provider metadata only: never the prompt, the reply or anything a customer said."""
    try:
        choice = response.choices[0]
        usage = getattr(response, "usage", None)
        LOGGER.warning("empty model message (%s): finish_reason=%s model=%s output_tokens=%s",
                       stage, getattr(choice, "finish_reason", None),
                       getattr(response, "model", None),
                       getattr(usage, "completion_tokens", None))
    except Exception:  # noqa: BLE001 - logging must never break a turn
        LOGGER.warning("empty model message (%s)", stage)


def _log_request_shape(messages) -> None:
    """On a provider refusal, the structure of the request only: roles and content kinds."""
    try:
        shape = []
        for message in messages:
            content = message.get("content")
            kind = ("text" if isinstance(content, str) and content.strip() else
                    "empty" if not content else type(content).__name__)
            calls = len(message.get("tool_calls") or [])
            shape.append(f"{message.get('role')}:{kind}" + (f"+{calls}calls" if calls else ""))
        LOGGER.warning("model request refused; shape=%s", " ".join(shape))
    except Exception:  # noqa: BLE001
        LOGGER.warning("model request refused; shape unavailable")


def _model_tool_schema(spec) -> dict:
    schema = json.loads(json.dumps(spec.input_schema))
    properties = schema.get("properties", {})
    properties.pop("customer_phone", None)
    schema["required"] = [key for key in schema.get("required", [])
                          if key != "customer_phone"]
    if spec.mcp_name == "order_update":
        properties[CONFIRMATION_ARG] = {
            "type": "string",
            "description": ("Câu khách đã nói để yêu cầu thay đổi đơn này (đổi size, trả hàng, "
                            "đổi địa chỉ...), chép NGUYÊN VĂN từ lời khách. Than phiền hay câu "
                            "hỏi 'đổi được không?' chưa phải là yêu cầu."),
        }
        schema.setdefault("required", []).append(CONFIRMATION_ARG)
    if spec.mcp_name == "order_create":
        # The model quotes the customer's own words of agreement, which the host checks
        # against the transcript (not a keyword list).
        properties[CONFIRMATION_ARG] = {
            "type": "string",
            "description": ("Câu khách đã nói để đồng ý đặt đơn này, chép NGUYÊN VĂN từ lời khách "
                            "(không diễn đạt lại). Chỉ gọi order_create khi khách thật sự đã "
                            "đồng ý mua sau khi biết giá."),
        }
        schema["required"].append(CONFIRMATION_ARG)
    if spec.mcp_name == "handoff_transfer":
        brief = properties.get("brief")
        if isinstance(brief, dict):
            brief["description"] = (
                (brief.get("description", "") + " ")
                + "Omit customer_phone and customer_name; the host supplies verified identity."
            ).strip()
            brief_properties = brief.get("properties", {})
            for private_field in ("customer_phone", "customer_name"):
                brief_properties.pop(private_field, None)
            brief["required"] = [key for key in brief.get("required", [])
                                 if key not in {"customer_phone", "customer_name"}]
    description = spec.description or ""
    if spec.mcp_name == "order_create":
        description += (
            " For exactly one product SKU, use the single-item fields sku, qty, and "
            "price_vnd; use lines only when the order contains multiple product lines."
        )
    return {"type": "function", "function": {"name": spec.mcp_name,
            "description": description, "parameters": schema}}




def control_tools() -> list[dict]:
    return [{"type": "function", "function": {
        "name": "route_identity",
        "description": "Tra lại CRM bằng định danh đã cung cấp; không tự chọn ứng viên.",
        "parameters": {"type": "object", "properties": {
            "reason": {"type": "string"},
        }, "required": ["reason"], "additionalProperties": False},
    }}, {"type": "function", "function": {
        "name": "select_customer",
        "description": (
            "Chỉ dùng khi identity ambiguous (số dùng chung) và khách đã TỰ GIỚI THIỆU tên của "
            "mình. Chọn customer_ref trong identity.matches có tên trùng tên khách tự xưng, và "
            "chép nguyên văn câu khách đã nói. Host tự kiểm tra; không đoán, không gợi ý tên."),
        "parameters": {"type": "object", "properties": {
            "candidate_ref": {"type": "string",
                              "description": "customer_ref của ứng viên trong identity.matches"},
            "customer_quote": {"type": "string",
                               "description": "Câu nguyên văn của khách có tự giới thiệu tên"},
        }, "required": ["candidate_ref", "customer_quote"], "additionalProperties": False},
    }}]


def _identity_needed(state: AgentState) -> bool:
    identity = state["identity"]
    if state["orchestration"]["identity_attempted_for_turn_id"] == state["turn_id"]:
        return False
    entities = state.get("perception", {}).get("entities", [])
    supplied = any(
        e.get("source_turn_id") == state["turn_id"] and (
            (e.get("name") == "speaker_changed" and e.get("value") is True) or
            (e.get("name") in {"phone_ref", "fb_id_ref", "zalo_id_ref"} and
             e.get("value") != identity["identifiers"].get(e["name"])))
        for e in entities)
    # A shared number stays ambiguous until the caller says who they are. Re-entering the
    # node each turn costs no CRM call (the lookup is cached) and lets a name said in any
    # later turn select the caller, so what they say is remembered against them.
    return (supplied or identity["checked_revision"] != identity["input_revision"]
            or identity["status"] == "ambiguous")


def _route(state: AgentState, target: str) -> dict:
    return {"orchestration": {
        **state["orchestration"], "next_action": target, "task": None,
        "step_count": state["orchestration"]["step_count"] + 1,
    }}


def final_update(state: AgentState, context: LLMContext, text: str, reason: str) -> dict:
    orchestration = dict(state["orchestration"])
    orchestration.update(step_count=orchestration["step_count"] + 1,
                         next_action="respond", stop_reason=reason)
    return {"orchestration": orchestration, "messages": [AIMessage(content=text,
        additional_kwargs={"turn_id": state["turn_id"],
            "visibility": "private" if state["identity"]["status"] == "resolved" else "conversation"})]}



def exemplar_query(state: AgentState) -> str:
    """Keep retrieval anchored to the current customer turn across tool rounds."""
    for message in reversed(state["messages"]):
        if (isinstance(message, HumanMessage)
                and message.additional_kwargs.get("turn_id") == state["turn_id"]):
            return message.content if isinstance(message.content, str) else ""
    return ""


async def orchestrator_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    """The model decides what to say and which tool to call; the host never acts for it.

    The host routes identity and retrieval, executes the model's tool calls through the
    guards, and gives one rewrite when a draft states an unsourced figure or asks again
    for something known. It does not issue tool calls of its own: an action inferred by
    code from structured state can contradict what the customer just said, and the model
    reading the customer's words is the better judge of what they want.
    """
    context = runtime.context
    orchestration = state["orchestration"]
    identity = state["identity"]
    if _identity_needed(state):
        return _route(state, "identity")
    if not context.final_continuation and retrieval_needed(state):
        return _route(state, "retrieval")
    # Read-only lookups of the products the customer named, so the model's first call has them
    # (see agent/prefetch.py). After identity and retrieval: a quote depends on who is asking.
    prefetch = prefetch_update(state, context)
    if prefetch is not None:
        return prefetch
    # Position 1 of the harness: the procedure this turn calls for, decided from state
    # before the prompt is built. In off and shadow mode this returns None and the
    # request below is byte-for-byte what it always was; in active mode it is the
    # rendered workflow. A tool error is not answered here with a fixed sentence: the
    # model is called with tool_choice=none further down and explains it in the shop's
    # voice.
    skill_context = skill_runtime.turn_context(state, model=context.model)
    messages = build_request(state, context, skill_context)
    if context.improvement_service is not None:
        exemplar_block, exemplar_ids = context.improvement_service.retrieve_for_turn(
            exemplar_query(state))
        context.used_exemplar_ids[:] = exemplar_ids
        if exemplar_block:
            messages.insert(1, {"role": "system", "content": exemplar_block})
    tools = control_tools()
    if context.crm_client is not None:
        tools.extend(_model_tool_schema(spec)
                     for spec in await context.crm_client.list_tools())
    if context.rag_client is not None:
        for spec in await context.rag_client.list_tools():
            if spec.mcp_name == "policy_search":
                tools.append({"type": "function", "function": {
                    "name": spec.mcp_name, "description": spec.description or "",
                    "parameters": {"type": "object", "properties": {
                        "query": {"type": "string", "description": "Focused policy question to search"},
                    }, "required": ["query"], "additionalProperties": False},
                }})
    tool_failed = orchestration["stop_reason"] == "tool_error"
    exhausted = tool_failed or orchestration["tool_rounds"] >= MAX_TOOL_ROUNDS
    kwargs = {"tools": tools, "tool_choice": "none" if exhausted else "auto"} if tools else {}
    stats = context.turn_stats
    stats["llm_rounds"] = stats.get("llm_rounds", 0) + 1

    def marker(box: dict):
        """Record when this call's first word appeared, if the turn is timing it."""
        if not context.stream_ttft:
            return {}

        def mark() -> None:
            box.setdefault("ns", time.perf_counter_ns())
        return {"on_first_text": mark}

    first_box, again_box, retry_box = {}, {}, {}
    chosen_box = first_box
    try:
        response = await context.client.acompletion(model=context.model, messages=messages,
                                                    **marker(first_box), **kwargs)
    except Exception:
        _log_request_shape(messages)
        raise
    if not isinstance(response, ModelResponse):
        raise TypeError("Orchestrator yêu cầu phản hồi không streaming.")
    message = response.choices[0].message
    if _is_empty(message):
        # A provider occasionally returns neither text nor a tool call. Ask the same
        # question once more; a second empty answer still fails the turn honestly.
        _log_empty(response, "first")
        stats["llm_rounds"] += 1
        again = await context.client.acompletion(model=context.model, messages=messages,
                                                 **marker(again_box), **kwargs)
        if isinstance(again, ModelResponse):
            message = again.choices[0].message
            chosen_box = again_box
    draft = message.content
    if not message.tool_calls and isinstance(draft, str) and draft.strip():
        # The final guards would replace an ungrounded live claim with a bare refusal, or
        # cut a sentence whose number has no source. Give the model one chance to fetch the
        # evidence or rewrite while it still can.
        notes = []
        if not exhausted and tools and grounded_output(draft, state) != draft:
            notes.append(("grounding", GROUNDING_RETRY_PROMPT))
        else:
            missing = unsupported_claims(draft, state)
            if missing:
                code = ("unsupported_price" if any(claim.kind == "money" for claim in missing)
                        else "unsupported_number")
                notes.append((code, retry_feedback(missing)))
        verdict = classify_turn(state, continuation=context.final_continuation)["handoff"]
        if (verdict["verdict"] == "required" and not exhausted and tools
                and not handoff_sent(state)):
            # PB-06 / PB-07: the transfer is the answer, and a callback or "em chưa có thông
            # tin" in its place is the failure seen on child-safety questions.
            notes.append(("handoff_required", REQUIRED_RETRY.format(reasons=reason_text(verdict))))
        elif (verdict["verdict"] != "forbidden" and not exhausted and tools
              and not handoff_sent(state) and followup_question(state) and abstains(draft)):
            # Asked again and still nothing to say: the second time PB-05 does not cover.
            notes.append(("followup_handoff", FOLLOWUP_RETRY))
        redundant = redundant_questions(draft, state)
        if redundant:
            notes.append(("redundant_question", ask_retry_feedback(redundant)))
        from ecommerce_callcenter_agent.agent.persona import _INTERNAL

        if _INTERNAL.search(draft):
            # Left to the final filter, the whole sentence -- often the correct answer -- is
            # replaced by a stock line. The model can say the same thing in shop language.
            notes.append(("internal_words", INTERNAL_RETRY_PROMPT))
        if rewrite_policy() == "critical":
            # What needs no tool is fixed in place when the reply is finalized (respond).
            notes = [(code, text) for code, text in notes if code in NEEDS_TOOLS]
        if context.rewrites >= MAX_REWRITES_PER_TURN:
            notes = []   # already rewrote once this turn: what is left is fixed in place
        # One rewrite covers every problem found, so a fix for one cannot reintroduce another.
        feedback = " ".join(text for _, text in notes) if notes else None
        if feedback is not None:
            context.rewrites += 1
            codes = [code for code, _ in notes]
            stats["llm_rounds"] += 1
            stats.setdefault("rewrites", []).append({"codes": codes, "draft": draft[:300]})
            # A rewrite that only fixes wording must not open another round of tool calls.
            retry_kwargs = (kwargs if not kwargs.get("tools") or NEEDS_TOOLS & set(codes)
                            else {**kwargs, "tool_choice": "none"})
            retry = await context.client.acompletion(
                model=context.model,
                messages=[*messages, {"role": "assistant", "content": draft},
                          {"role": "system", "content": feedback}],
                **marker(retry_box), **retry_kwargs)
            # An empty rewrite must not replace a usable draft.
            if isinstance(retry, ModelResponse) and not _is_empty(retry.choices[0].message):
                message = retry.choices[0].message
                chosen_box = retry_box
            elif isinstance(retry, ModelResponse):
                _log_empty(retry, "rewrite")
    if message.tool_calls:
        if exhausted:
            return final_update(state, context,
                "Dạ em cần kiểm tra thêm một chút, em sẽ xác nhận lại ngay khi có thông tin ạ.",
                "tool_error" if tool_failed else "loop_limit")
        calls = []
        invalid_calls = []
        for call in message.tool_calls:
            try:
                args = json.loads(call.function.arguments)
                if not isinstance(args, dict):
                    raise ValueError("Tool arguments must be an object")
            except (TypeError, ValueError):
                invalid_calls.append({"id": f"call_{uuid4().hex}", "name": call.function.name,
                                      "args": "{}", "error": "invalid_arguments"})
                continue
            # IDs are host-owned and unique even if the provider repeats an ID.
            call_id = f"call_{uuid4().hex}"
            calls.append({"id": call_id, "name": call.function.name, "args": args})
        updated = dict(orchestration)
        updated.update(step_count=orchestration["step_count"] + 1,
                       next_action="tools", task=None)
        return {"orchestration": updated, "messages": [AIMessage(
            content="", tool_calls=calls, invalid_tool_calls=invalid_calls,
            additional_kwargs={"turn_id": state["turn_id"],
                "visibility": "private" if identity["status"] == "resolved" else "conversation"},
        )]}
    content = message.content
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Model không trả về text hoặc tool call.")
    # Only the latest observation batch determines whether this answer follows a tool error.
    failed = False
    for observation in reversed(state["messages"]):
        if not isinstance(observation, ToolMessage):
            break
        failed = failed or observation.status == "error"
    reason = "tool_error" if tool_failed else ("loop_limit" if exhausted else ("tool_error" if failed else "final"))
    # The reply this turn gives is this call's, or the rewrite's: the draft a rewrite replaced
    # never reached the customer, so its first word is not the answer's.
    if context.first_text_ns is None and chosen_box.get("ns") is not None:
        context.first_text_ns = chosen_box["ns"]
    return final_update(state, context, content, reason)
