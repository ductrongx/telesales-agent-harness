"""Mask data before graph commits; never rewrite protocol/source identifiers."""
# Thực hiện sau kết quả từ Perception LLM
from langchain_core.messages import AIMessage, RemoveMessage

from ecommerce_callcenter_agent.agent.context import LLMContext

# duyệt dữ liệu và che thông tin cá nhân bằng vault của phiên
def safe_payload(value, context: LLMContext):
    if isinstance(value, dict):
        return {key: safe_payload(item, context) for key, item in value.items()
                if not str(key).startswith("_")}
    if isinstance(value, list):
        return [safe_payload(item, context) for item in value]
    if isinstance(value, str) and context.trust:
        return context.trust.vault.redact(value)
    return value

# che dữ liệu đầu vào/đầu ra của tool trong trace
def safe_tool_trace(trace: dict, context: LLMContext) -> dict:
    """Tool names are registry metadata; only arguments/results are business data."""
    result = {"name": trace["name"], "args": safe_payload(trace["args"], context)}
    if "result" in trace:
        result["result"] = safe_payload(trace["result"], context)
    return result

# che các trường như tên, SĐT, địa chỉ trong kết quả CRM.
def mask_crm(value, vault):
    """Register structured CRM PII before exposing masked matches to state."""
    kinds = {"phone": "PHONE", "customer_phone": "PHONE", "fb_id": "FB",
             "zalo_id": "ZALO", "name": "NAME", "customer_name": "NAME",
             "address": "ADDRESS", "email": "EMAIL"}
    if isinstance(value, dict):
        field = value.get("field")
        # Seed history encodes structured facts as {"field": "address", "value": ...}.
        masked = {}
        for key, item in value.items():
            if key.startswith("_"):
                continue
            field_name = field if key == "value" and isinstance(field, str) else key
            kind = kinds.get(field_name)
            masked[key] = (vault.token(item, kind) if kind and isinstance(item, str) and item
                           else mask_crm(item, vault))
        return masked
    if isinstance(value, list):
        return [mask_crm(item, vault) for item in value]
    return vault.redact(value) if isinstance(value, str) else value

# áp dụng việc che cho các trường và message được chỉ định trước khi cập nhật graph state
def check_result(update: dict, context: LLMContext) -> dict:
    """Sanitize model/business payloads, retaining message IDs and reducer commands."""
    result = dict(update)
    for key in ("working_slots", "confirmed_slots", "pending_items",
                "profile_update",
                "cart", "final_response"):
        if key in result:
            result[key] = safe_payload(result[key], context)
    if "retrieval_context" in result:
        original = result["retrieval_context"]
        retrieval = safe_payload(original, context)
        # These markers are host-owned protocol IDs, not customer text. Masking a numeric
        # UUID here makes retrieval_needed() loop forever because the turn never matches.
        for group, fields in (
            ("policy", ("refreshed_for_turn_id",)),
            ("episodic", ("snapshot_scope",)),
            ("status", ("policy_turn_id", "profile_turn_id", "episodic_scope")),
        ):
            if isinstance(original.get(group), dict):
                for field in fields:
                    if field in original[group]:
                        retrieval[group][field] = original[group][field]
        result["retrieval_context"] = retrieval
    if "quote_snapshot" in result:
        # These host-owned links must equal AIMessage.tool_calls[].id, even with numeric runs.
        snapshot = result["quote_snapshot"]
        result["quote_snapshot"] = (
            {key: item if key == "source_tool_call_ids" else safe_payload(item, context)
             for key, item in snapshot.items() if not key.startswith("_")}
            if snapshot is not None else None
        )
    if "tool_calls" in result:
        result["tool_calls"] = [safe_tool_trace(trace, context) for trace in result["tool_calls"]]
    if "orchestration" in result:
        orchestration = dict(result["orchestration"])
        if orchestration.get("task") is not None:
            task = orchestration["task"]
            orchestration["task"] = {
                "action": task["action"], "call_id": task["call_id"],
                "arguments": safe_payload(task["arguments"], context),
            }
        if "last_result" in orchestration:
            orchestration["last_result"] = safe_payload(orchestration["last_result"], context)
        if "tool_outcomes" in orchestration:
            orchestration["tool_outcomes"] = [{
                "id": outcome["id"], "name": outcome["name"],
                "payload": safe_payload(outcome["payload"], context),
                **({"trace": safe_tool_trace(outcome["trace"], context)}
                   if "trace" in outcome else {}),
            } for outcome in orchestration["tool_outcomes"]]
        result["orchestration"] = orchestration
    if "messages" in result:
        messages = []
        for message in result["messages"]:
            if isinstance(message, RemoveMessage):
                messages.append(message)
                continue
            values = {"content": safe_payload(message.content, context)}
            if isinstance(message, AIMessage):
                values["tool_calls"] = [{**call, "args": safe_payload(call["args"], context)}
                                        for call in message.tool_calls]
                values["invalid_tool_calls"] = [{**call, "args": safe_payload(call["args"], context)}
                                                for call in message.invalid_tool_calls]
            messages.append(message.model_copy(update=values))
        result["messages"] = messages
    return result
