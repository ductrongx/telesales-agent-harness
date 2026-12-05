"""The agent loop's model step: build the prompt, call the model, check the draft.

``orchestrator`` (the controller) decides *what happens next* in code and never calls the
model; this node is the one place that does. It returns either tool calls (the loop's next
step is ``dispatch``) or the turn's final answer (``respond``), and control then goes back
to the controller.
"""
import asyncio
import json
import logging
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.runtime import Runtime
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.guardrails.action import (
    BUDGET_EXEMPT_TOOLS, DEADLINE_NOTE, DEADLINE_WRITE_NOTE, MAX_TOOL_ROUNDS, budget_left,
    may_start_round,
)
from ecommerce_callcenter_agent.memory import capture_trace
from ecommerce_callcenter_agent.agent.request import (
    DATA_BLOCK_HEADER, build_request, cache_key, continue_request, remember_request,
)
from ecommerce_callcenter_agent.agent.turn_kind import (
    call_opening_facts, connected_greeting, valid_call_opening, voice_social_reply,
)
from ecommerce_callcenter_agent.llm.client import hard_timeout
from ecommerce_callcenter_agent.skills import runtime as skill_runtime
from ecommerce_callcenter_agent.guardrails.output import grounded_output
from ecommerce_callcenter_agent.agent.verifier import bound_reply, retry_feedback, unsupported_claims
from ecommerce_callcenter_agent.agent.ask_guard import redundant_questions
from ecommerce_callcenter_agent.agent.questions import asked_parts, completion_feedback, unanswered
from ecommerce_callcenter_agent.agent.ask_guard import retry_feedback as ask_retry_feedback
from ecommerce_callcenter_agent.agent.checkout import tool_events
from ecommerce_callcenter_agent.agent.streaming import (
    HEARD_NOTE, _writer, stream_allowed, stream_completion,
)

#: What the customer is told when the host's transfer went through but the model wrote nothing.
TRANSFERRED_LINE = ("Dạ em đã chuyển yêu cầu của mình cho nhân viên phụ trách, nhân viên sẽ "
                    "liên hệ lại mình sớm ạ.")

GROUNDING_RETRY_PROMPT = (
    "Bản nháp vừa rồi khẳng định giá hiện tại, tồn kho hoặc đơn đã tạo nhưng phiên này chưa có "
    "kết quả công cụ thành công tương ứng. Hãy gọi công cụ cần thiết (pricing_get_quote, "
    "inventory_check, order_create...) với on=call_date, hoặc viết lại câu trả lời mà không khẳng "
    "định điều chưa tra cứu. Giá đã báo ở cuộc gọi trước chỉ được nói là giá đã báo hôm trước."
)


LOGGER = logging.getLogger(__name__)

def _heard_earlier(state: AgentState) -> str:
    """What the customer was already sent this turn by a pass that went on to a tool round."""
    return " ".join(
        m.additional_kwargs["spoken"] for m in state["messages"]
        if isinstance(m, AIMessage) and m.additional_kwargs.get("turn_id") == state["turn_id"]
        and m.additional_kwargs.get("spoken"))


def _join(*parts: str | None) -> str:
    return " ".join(part.strip() for part in parts if part and part.strip())


def _heard_update(state: AgentState, context: LLMContext, heard: str, rest: str | None,
                  reason: str) -> dict:
    """The final reply when part of it is already out: the sent sentences, then the rest
    after the whole-reply checks. Marked streamed so ``respond`` does not filter it again."""
    from ecommerce_callcenter_agent.agent.nodes.respond import finalize_reply

    checked = finalize_reply(rest, state, prior_reply=heard) if rest and rest.strip() else ""
    if checked:
        _writer()({"type": "sentence", "text": checked})
    update = final_update(state, context, _join(heard, checked), reason)
    update["messages"][0].additional_kwargs.update(streamed=True)
    return update

def _unanswered_parts(state: AgentState, context: LLMContext, reply: str) -> list[dict]:
    """What the customer asked this turn that the reply leaves untouched (agent.questions)."""
    if context.final_continuation:
        return []
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    return unanswered(asked_parts(current_customer_message(state)), reply)


async def _complete_reply(context: LLMContext, messages: list[dict], kwargs: dict, heard: str,
                          missing: list[dict]) -> str | None:
    """One more pass that answers only what was left out, after what the customer already heard."""
    from ecommerce_callcenter_agent.agent.streaming import HEARD_NOTE

    # Keep ``tools`` and ``tool_choice`` identical to the first pass: on DeepSeek, switching
    # ``tool_choice`` to ``"none"`` omits the ~3k-token tool schema block from the serialized
    # prompt and invalidates the entire KV prefix cache from token 0.
    plain = dict(kwargs)
    try:
        response = await context.client.acompletion(
            model=context.model,
            messages=[*messages, {"role": "assistant", "content": heard},
                      {"role": "system", "content": completion_feedback(missing)
                       + " Không gọi công cụ nào, chỉ viết 1–2 câu bổ sung ngắn gọn cho phần còn thiếu. "
                       + HEARD_NOTE.format(heard=heard)}],
            **plain)
    except Exception:  # noqa: BLE001 - the reply already sent stands on its own
        LOGGER.warning("completing an unanswered part failed", exc_info=True)
        return None
    if not isinstance(response, ModelResponse):
        return None
    msg = response.choices[0].message
    if getattr(msg, "tool_calls", None):
        return None
    content = msg.content
    return content if isinstance(content, str) and content.strip() else None


MARKUP_RETRY_PROMPT = (
    "Bản nháp viết lời gọi công cụ thành chữ (thẻ <...>). Nếu cần tra thêm thì gọi công cụ "
    "đúng cách qua function calling; nếu không thì viết câu trả lời cho khách bằng lời "
    "thường, không có thẻ hay cú pháp nào.")

INTERNAL_RETRY_PROMPT = (
    "Bản nháp nhắc tới hệ thống, công cụ, dữ liệu hay quy trình nội bộ. Viết lại đúng nội dung "
    "đó bằng lời của shop với khách (ví dụ 'theo chính sách của shop', 'em kiểm tra thấy'), giữ "
    "nguyên mọi dữ kiện và kết luận; không nhắc tới hệ thống, công cụ, tool, CRM hay định danh."
)

def _insert_before_data_block(messages: list[dict], block: dict) -> None:
    """Exemplars change every turn, so they sit after the history, not ahead of it.

    The provider caches an exact prefix; an exemplar placed right after the system prompt
    would change the prefix of everything behind it on every turn.
    """
    for index in range(len(messages) - 1, -1, -1):
        content = messages[index].get("content")
        if messages[index].get("role") == "system" and isinstance(content, str) \
            and content.startswith(DATA_BLOCK_HEADER):
            messages.insert(index, block)
            return
    messages.append(block)


def _handoff_sent_this_turn(state: AgentState) -> bool:
    return any(event.get("name") == "handoff_transfer" and event.get("ok")
               and event.get("turn_id") == state["turn_id"] for event in tool_events(state))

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
    from ecommerce_callcenter_agent.tools.mcp_client import TRUSTED_ARGS

    schema = json.loads(json.dumps(spec.input_schema))
    properties = schema.get("properties", {})
    for key in TRUSTED_ARGS:
        properties.pop(key, None)
    schema["required"] = [key for key in schema.get("required", [])
                          if key not in TRUSTED_ARGS]
    if spec.mcp_name == "handoff_transfer":
        brief = properties.get("brief")
        if isinstance(brief, dict):
            brief["description"] = (
                (brief.get("description", "") + " ")
                + "Không ghi số điện thoại và tên khách; shop tự điền."
            ).strip()
            brief_properties = brief.get("properties", {})
            for private_field in ("customer_phone", "customer_name"):
                brief_properties.pop(private_field, None)
            brief["required"] = [key for key in brief.get("required", [])
                                 if key not in {"customer_phone", "customer_name"}]
    description = spec.description or ""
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
            "mình. Chọn customer_ref trong identity.matches có tên trùng tên khách tự xưng. Host tự "
            "đối chiếu với lời khách; không đoán, không gợi ý tên."),
        "parameters": {"type": "object", "properties": {
            "candidate_ref": {"type": "string",
                              "description": "customer_ref của ứng viên trong identity.matches"},
        }, "required": ["candidate_ref"], "additionalProperties": False},
    }}]

def _stop_reason(state: AgentState, tool_failed: bool, exhausted: bool) -> str:
    """Why this answer is the last one of the turn."""
    if tool_failed:
        return "tool_error"
    if exhausted:
        return "loop_limit"
    # Only the latest observation batch determines whether this answer follows a tool error.
    failed = False
    for observation in reversed(state["messages"]):
        if not isinstance(observation, ToolMessage):
            break
        failed = failed or observation.status == "error"
    return "tool_error" if failed else "final"


def final_update(state: AgentState, context: LLMContext, text: str, reason: str) -> dict:
    orchestration = dict(state["orchestration"])
    orchestration.update(step_count=orchestration["step_count"] + 1,
                         next_action="respond", stop_reason=reason)
    return {"orchestration": orchestration, "messages": [AIMessage(content=text,
        additional_kwargs={"turn_id": state["turn_id"],
            **({"call_opening": True} if context.opening_call else {}),
            "visibility": "private" if state["identity"]["status"] == "resolved" else "conversation"})]}


def exemplar_query(state: AgentState) -> str:
    """Keep retrieval anchored to the current customer turn across tool rounds."""
    for message in reversed(state["messages"]):
        if (isinstance(message, HumanMessage)
                and message.additional_kwargs.get("turn_id") == state["turn_id"]):
            return message.content if isinstance(message.content, str) else ""
    return ""



async def agent_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    """The model decides what to say and which tool to call; the host never acts for it.

    The controller has already routed identity and retrieval and made any host-owned call.
    Here the model is asked once; its tool calls go to ``dispatch`` through the guards, and
    one rewrite is given when a draft states an unsourced figure or asks again for
    something known. This node issues no tool call of its own.
    """
    context = runtime.context
    opening = context.opening_call
    opening_facts = call_opening_facts(state) if opening else None
    now = asyncio.get_running_loop().time()
    if state["orchestration"].get("budget_started_at") is None:
        # The controller starts the clock; this only covers a node entered on its own.
        state = {**state, "orchestration": {**state["orchestration"], "budget_started_at": now}}
    orchestration = state["orchestration"]
    identity = state["identity"]
    if (context.output_mode == "speech" and not opening and not context.final_continuation
            and not orchestration["tool_outcomes"]):
        line = voice_social_reply(state)
        if line:
            return final_update(state, context, line, "final")
    # A later round or subsequent turn of the same session extends the request the previous
    # call sent (append-only prefix + delta data update), so the provider's KV cache stays
    # warm across turns instead of re-reading the history and data block uncached every turn.
    skill_context = None if opening else skill_runtime.turn_context(state, model=context.model)
    messages = None if opening else continue_request(state, context, skill_context=skill_context)
    if messages is None:
        messages = build_request(state, context, skill_context, opening_facts=opening_facts)
        if not opening and context.improvement_service is not None:
            exemplar_block, exemplar_ids = context.improvement_service.retrieve_for_turn(
                exemplar_query(state))
            context.used_exemplar_ids[:] = exemplar_ids
            if exemplar_block:
                _insert_before_data_block(messages, {"role": "system", "content": exemplar_block})
    tools = [] if opening else control_tools()
    if not opening and context.crm_client is not None:
        tools.extend(_model_tool_schema(spec)
                     for spec in await context.crm_client.list_tools())
    if not opening and context.rag_client is not None:
        for spec in await context.rag_client.list_tools():
            if spec.mcp_name == "policy_search":
                tools.append({"type": "function", "function": {
                    "name": spec.mcp_name, "description": spec.description or "",
                    "parameters": {"type": "object", "properties": {
                        "query": {"type": "string", "description": "Focused policy question to search"},
                    }, "required": ["query"], "additionalProperties": False},
                }})
    tool_failed = orchestration["stop_reason"] == "tool_error"
    rounds_out = orchestration["tool_rounds"] >= MAX_TOOL_ROUNDS
    time_out = not may_start_round(orchestration, now)
    if not opening and time_out and not tool_failed and not rounds_out:
        # Out of time, not out of rounds: no more lookups. The tools that complete an agreed
        # action stay available, so a slow model cannot cost the customer their order.
        finishing = [tool for tool in tools
                     if tool["function"]["name"] in BUDGET_EXEMPT_TOOLS]
        if finishing:
            tools = finishing
            time_out = False
            messages.append({"role": "system", "content": DEADLINE_WRITE_NOTE})
        else:
            messages.append({"role": "system", "content": DEADLINE_NOTE})
        capture_trace.record("budget", turn_id=state["turn_id"],
                             event="deadline_writes_only" if finishing else "deadline_forced_final",
                             left_s=round(budget_left(orchestration, now), 2))
    exhausted = tool_failed or rounds_out or time_out
    kwargs = {"tools": tools, "tool_choice": "none" if exhausted else "auto"} if tools else {}
    kwargs["cache_key"] = cache_key(state)
    earlier = _heard_earlier(state)
    if earlier:
        messages.append({"role": "system", "content": HEARD_NOTE.format(heard=earlier)})
    if not opening:
        remember_request(
            state, context, messages, skill_context=skill_context,
            cross_turn_ok=(not exhausted and not earlier and not context.final_continuation
                           and context.improvement_service is None),
        )
    delivered = None
    try:
        if not opening and stream_allowed(state, context):
            # Sentences go out as they complete, each past the guards first. ``delivered`` is
            # None when nothing was sent (a tool call, or a bad first sentence): then the
            # response is handled exactly as if it had not been streamed.
            response, delivered = await stream_completion(state, context, messages, kwargs)
        else:
            wait = 4.0
            if opening and context.deadline is not None:
                wait = min(wait, context.deadline - asyncio.get_running_loop().time() - 0.2)
            if opening and wait <= 0:
                raise TimeoutError("Call opening budget exhausted")
            completion = context.client.acompletion(model=context.model, messages=messages, **kwargs)
            response = await (hard_timeout(completion, wait) if opening else completion)
    except Exception as exc:
        if opening_facts is None:
            _log_request_shape(messages)
            raise
        LOGGER.info("Call opening fallback: %s", type(exc).__name__)
        return final_update(state, context, connected_greeting(opening_facts), "final")
    if opening_facts is not None:
        message = (response.choices[0].message
                   if isinstance(response, ModelResponse) and response.choices else None)
        if message and not message.tool_calls and isinstance(message.content, str):
            reply = message.content.strip()
            if valid_call_opening(reply, opening_facts) and grounded_output(reply, state) == reply:
                return final_update(state, context, reply, "final")
        LOGGER.info("Call opening fallback: invalid_draft")
        return final_update(state, context, connected_greeting(opening_facts), "final")
    if not isinstance(response, ModelResponse):
        raise TypeError("Orchestrator yêu cầu phản hồi không streaming.")
    message = response.choices[0].message
    reason = _stop_reason(state, tool_failed, exhausted)
    sent_now = delivered.text if delivered is not None else ""
    heard = _join(earlier, sent_now)
    if delivered is not None and delivered.held is None and not message.tool_calls:
        # Every sentence was checked before it was sent, so there is nothing left to rewrite --
        # unless a part of what the customer asked went unanswered: then the reply goes on.
        missing = _unanswered_parts(state, context, heard)
        if missing:
            rest = await _complete_reply(context, messages, kwargs, heard, missing)
            if rest:
                return _heard_update(state, context, heard, rest, reason)
        from ecommerce_callcenter_agent.agent.nodes.respond import _ensure_callback_acknowledged

        with_cb = _ensure_callback_acknowledged(heard, state, continuation=context.final_continuation)
        if with_cb != heard:
            extra = with_cb[len(heard):].strip()
            if extra:
                _writer()({"type": "sentence", "text": extra})
                heard = with_cb
        update = final_update(state, context, heard, reason)
        update["messages"][0].additional_kwargs.update(streamed=True)
        return update
    if _is_empty(message):
        # A provider occasionally returns neither text nor a tool call. Ask the same
        # question once more; a second empty answer still fails the turn honestly.
        _log_empty(response, "first")
        again = await context.client.acompletion(model=context.model, messages=messages, **kwargs)
        if isinstance(again, ModelResponse):
            message = again.choices[0].message
    # The part still to check: what the stream held back, or the whole unstreamed draft.
    draft = delivered.held if delivered is not None and delivered.held else message.content
    if isinstance(draft, str) and draft.strip():
        # A price stated for the wrong product is corrected first, so the rewrite decision
        # below sees what the customer would hear.
        draft = bound_reply(draft, state, prior_reply=heard)
    rest = draft
    if not message.tool_calls and isinstance(draft, str) and draft.strip():
        # The final guards would replace an ungrounded live claim with a bare refusal, or
        # cut a sentence whose number has no source. Give the model one chance to fetch the
        # evidence or rewrite while it still can.
        notes = []
        if not exhausted and tools and grounded_output(draft, state) != draft:
            notes.append(GROUNDING_RETRY_PROMPT)
        else:
            missing = unsupported_claims(draft, state)
            if missing:
                notes.append(retry_feedback(missing))
        # No handoff rewrite: a required transfer is made by the controller, and a question
        # the documents do not answer stays with PB-05 however often it is asked.
        redundant = redundant_questions(draft, state)
        if redundant:
            notes.append(ask_retry_feedback(redundant))
        missing = _unanswered_parts(state, context, _join(heard, draft))
        if missing:
            notes.append(completion_feedback(missing))
        from ecommerce_callcenter_agent.agent.persona import _INTERNAL, TOOL_MARKUP

        if TOOL_MARKUP.search(draft):
            # A tool call written out as text: the customer would hear the syntax.
            notes.append(MARKUP_RETRY_PROMPT)
        if _INTERNAL.search(draft):
            # Left to the final filter, the whole sentence -- often the correct answer -- is
            # replaced by a stock line. The model can say the same thing in shop language.
            notes.append(INTERNAL_RETRY_PROMPT)
        if notes and heard:
            # Part of the reply is already out: the rewrite continues it, it does not restart.
            notes.append(HEARD_NOTE.format(heard=heard))
        # One rewrite covers every problem found, so a fix for one cannot reintroduce another.
        feedback = " ".join(notes) if notes else None
        if feedback is not None:
            retry = await context.client.acompletion(
                model=context.model,
                messages=[*messages, {"role": "assistant", "content": message.content},
                          {"role": "system", "content": feedback}],
                **kwargs)
            # An empty rewrite must not replace a usable draft.
            if isinstance(retry, ModelResponse) and not _is_empty(retry.choices[0].message):
                message = retry.choices[0].message
                rest = message.content
            elif isinstance(retry, ModelResponse):
                _log_empty(retry, "rewrite")
    if message.tool_calls:
        if exhausted:
            line = "Dạ em cần kiểm tra thêm một chút, em sẽ xác nhận lại ngay khi có thông tin ạ."
            stop = "tool_error" if tool_failed else "loop_limit"
            return (_heard_update(state, context, heard, line, stop) if heard
                    else final_update(state, context, line, stop))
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
        # Sentences sent before the model turned to a tool are remembered, so the next pass
        # continues the reply instead of greeting and answering from the start again.
        extra = {"spoken": sent_now} if sent_now else {}
        return {"orchestration": updated, "messages": [AIMessage(
            content="", tool_calls=calls, invalid_tool_calls=invalid_calls,
            additional_kwargs={"turn_id": state["turn_id"], **extra,
                "visibility": "private" if identity["status"] == "resolved" else "conversation"},
        )]}
    if heard:
        return _heard_update(state, context, heard,
                             rest if isinstance(rest, str) else None, reason)
    content = message.content
    if not isinstance(content, str) or not content.strip():
        if _handoff_sent_this_turn(state):
            # The transfer happened and the model said nothing: what happened is known.
            content = TRANSFERRED_LINE
        else:
            raise ValueError("Model không trả về text hoặc tool call.")
    return final_update(state, context, content, reason)
