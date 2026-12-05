"""Validate the bundled BTC schema and exact scenario/call/turn coverage."""
from __future__ import annotations
from collections import Counter
import json
from pathlib import Path
from jsonschema import Draft202012Validator
from ecommerce_callcenter_agent.evaluation.scenarios import load_scenarios
from ecommerce_callcenter_agent.guardrails.pii import PIIVault


def commerce_receipt_summary(trace: str | Path) -> dict:
    """Count business acknowledgements separately from attempted writes and BTC matching."""
    counters: Counter[str] = Counter()
    orders: set[tuple[str, str]] = set()
    with Path(trace).open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            for call in row["tool_calls"]:
                name = call["name"]
                if name not in {"order.create", "order.update", "schedule.callback", "handoff.transfer"}:
                    continue
                result = call.get("result")
                if not isinstance(result, dict):
                    counters["unknown_outcomes"] += 1
                elif result.get("error"):
                    counters["business_rejections"] += 1
                elif name == "order.create" and result.get("status") == "created" and result.get("order_id"):
                    receipt = row["scenario_id"], result["order_id"]
                    if receipt in orders:
                        counters["replayed_order_receipts"] += 1
                    orders.add(receipt)
                elif name == "order.update" and result.get("order_id") and result.get("status") in {
                    "requested", "pickup_scheduled", "applied", "updated",
                }:
                    key = "address_requests" if result["status"] == "requested" else "order_update_receipts"
                    counters[key] += 1
                elif name == "order.update" and result.get("order_id") and result.get("request_id") \
                        and result.get("status") == "request_accepted":
                    counters["return_or_exchange_requests"] += 1
                elif name == "schedule.callback" and result.get("callback_id") and result.get("callback_at"):
                    counters["callbacks_booked"] += 1
                elif name == "handoff.transfer" and result.get("ticket_id") and result.get("status") == "queued":
                    counters["handoffs_queued"] += 1
                else:
                    counters["unverified_receipts"] += 1
    return {"orders_created": len(orders), **{key: counters[key] for key in (
        "address_requests", "order_update_receipts", "return_or_exchange_requests",
        "callbacks_booked", "handoffs_queued",
        "business_rejections", "unknown_outcomes", "unverified_receipts", "replayed_order_receipts",
    )}}


def validate_evaluation(scenarios: str | Path, trace: str | Path,
                        schema: str | Path | None = None, *,
                        config: str | None = None) -> list[str]:
    root = Path(__file__).resolve().parents[3]
    schema_path = Path(schema) if schema else root / "dataset/btc/schemas/trace_log.schema.json"
    errors = []
    try:
        validator = Draft202012Validator(json.loads(schema_path.read_text(encoding="utf-8")))
        plans = load_scenarios(scenarios)
    except (OSError, ValueError, KeyError) as error:
        return [f"Cannot load evaluation inputs: {error}"]
    if not plans:
        return ["No scenarios found"]
    expected = {}
    ids = set()
    for plan in plans:
        if plan.scenario_id in ids:
            errors.append(f"Duplicate scenario_id: {plan.scenario_id}")
        ids.add(plan.scenario_id)
        for call in plan.calls:
            vault = PIIVault()
            vault.token(plan.customer_phone, "PHONE")
            for turn, text in enumerate(call.turns, 1):
                # ``render_audit``, not ``redact``: the runner writes the audit rendering
                # into the trace, and a validator that rebuilt the expectation with a
                # different masking function would reject every turn containing a masked
                # span -- a disagreement about presentation reported as corrupted input.
                expected[(plan.scenario_id, call.call, turn)] = (
                    vault.render_audit(text), call.input_mode,
                    bool(call.spec.get("memory_expectation")))
            expected[(plan.scenario_id, call.call, len(call.turns) + 1)] = (
                "", call.input_mode, bool(call.spec.get("memory_expectation")))
    seen, configs = set(), set()
    try:
        with Path(trace).open(encoding="utf-8") as stream:
            for line_no, line in enumerate(stream, 1):
                label = f"{trace}:{line_no}"
                try:
                    row = json.loads(line, parse_constant=_invalid_constant)
                except ValueError as error:
                    errors.append(f"{label}: invalid JSON: {error}")
                    continue
                issues = list(validator.iter_errors(row))
                if issues:
                    errors.extend(f"{label}: {'.'.join(map(str, issue.path))}: {issue.message}" for issue in issues)
                    continue
                key = row["scenario_id"], row["call"], row["turn"]
                if key not in expected:
                    errors.append(f"{label}: unknown scenario/call/turn {key}")
                    continue
                if key in seen:
                    errors.append(f"{label}: Duplicate turn {key}")
                seen.add(key)
                expected_text, expected_mode, memory_required = expected[key]
                if row["customer_text"] != expected_text:
                    errors.append(f"{label}: customer_text differs from scenario input")
                if row.get("customer_input_mode") != expected_mode:
                    errors.append(f"{label}: customer_input_mode differs from scenario")
                configs.add(row["config"])
                if config is not None and row["config"] != config:
                    errors.append(f"{label}: config must be {config}")
                if not row["agent_text"].strip():
                    errors.append(f"{label}: empty agent response is not a completed turn")
                if row["config"] == "baseline_no_memory" and (row.get("facts_used") or row.get("memory_writes")):
                    errors.append(f"{label}: baseline cannot claim memory use/writes")
                if len(row.get("facts_used", [])) != len(set(row.get("facts_used", []))):
                    errors.append(f"{label}: duplicate facts_used slot")
                for collection in ("questions", "claims"):
                    for item in row[collection]:
                        if "text" in item and (not item["text"] or item["text"] not in row["agent_text"]):
                            errors.append(f"{label}: {collection} evidence is not verbatim agent_text")
                if memory_required and "memory_writes" not in row:
                    errors.append(f"{label}: missing memory_writes required by memory_expectation")
                for write in row.get("memory_writes", []):
                    if not {"key", "value", "op", "source", "customer_id"} <= write.keys():
                        errors.append(f"{label}: incomplete memory_writes entry")
                    elif write["op"] not in ("set", "supersede", "delete"):
                        errors.append(f"{label}: invalid memory_writes op")
                    elif write["source"] != f"{row['call']}#turn{row['turn']}":
                        errors.append(f"{label}: memory_writes source does not identify this turn")
                for name in ("ttft_ms", "total_ms", "ttfa_ms"):
                    value = row["latency"].get(name)
                    if value is not None and value < 0:
                        errors.append(f"{label}: negative latency {name}")
                if "call_brief_latency_ms" in row and (row["call"] == "call_1" or row["turn"] != 1):
                    errors.append(f"{label}: invalid call brief timing location")
    except OSError as error:
        errors.append(f"Cannot read trace {trace}: {error}")
    if len(configs) > 1:
        errors.append("Mixed configurations in one trace")
    errors.extend(f"Missing trace coverage for {key}" for key in sorted(set(expected) - seen))
    return errors


def _invalid_constant(value):
    raise ValueError(f"Non-finite JSON constant: {value}")
