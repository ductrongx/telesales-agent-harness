"""Load authoritative BTC and runtime contracts instead of inventing label keys."""
from __future__ import annotations

import json
from pathlib import Path
from hashlib import sha256

from llm import ROOT
from load_test_set import CALL_FIELDS, TOP_FIELDS
from ecommerce_callcenter_agent.memory.keys import BY_EXPORT, BTC_CARRY_OVER_KEYS, TTL_DAYS
from entity_contract import BLOCKERS, PAYMENTS, COLORS, OBJECTIONS, OBJECTION_MEANINGS
from .models import SuccessCondition

BTC = ROOT / "dataset/btc"
SUCCESS_FIELDS = frozenset(SuccessCondition.model_fields)


def load_contracts() -> dict:
    samples = [json.loads(p.read_text(encoding="utf-8"))
               for p in sorted((BTC / "test_set/public_sample").glob("*.json"))]
    calls = [call for sample in samples for call in sample["calls"].values()]
    keys = {field: sorted({key for call in calls for key in call.get(field, {})})
            for field in ("facts_established", "ground_truth_facts", "memory_expectation")}
    # facts_established / memory_expectation describe facts the system must actually
    # store in memory, so they are limited to registered memory slots (BY_EXPORT),
    # plus the memory_expectation meta keys. Sample-only fields such as promo_expiry,
    # alt_suggested, channel or phone_provided are NOT storable slots and must not be
    # used here (use the storable equivalent, e.g. promo_code).
    keys["facts_established"] = sorted(BY_EXPORT.keys())
    keys["memory_expectation"] = sorted(set(keys["memory_expectation"]) | BY_EXPORT.keys()
                                        | {"superseded", "must_not_write_to", "address_ttl_check", "profile_state"})
    keys["ground_truth_facts"] = sorted(set(keys["ground_truth_facts"]) | {
        "is_human", "promo_discount_vnd", "previous_promo_discount_vnd", "gift_value_vnd",
    })
    specs = {
        name: {"canonical_key": spec.canonical_key, "value_type": spec.value_type,
               "consumer": spec.consumer, "ttl_days": TTL_DAYS[spec.ttl_class],
               "allowed_sources": sorted(str(s) for s in spec.allowed_sources),
               "confirm_required": spec.confirm_required, "note": spec.note}
        for name, spec in BY_EXPORT.items()
    }
    # BTC scenario labels use a scalar canonical code for blocker; the memory layer
    # stores a nested object ({label,key,...}) but the scenario format does not.
    specs["blocker"] = {**specs["blocker"], "value_type": "string",
                        "note": "scalar canonical code in BTC scenarios; see canonical_values.blocker"}
    tools = json.loads((BTC / "schemas/tools.schema.json").read_text(encoding="utf-8"))["tools"]
    return {
        "backend_version": sha256((BTC / "eval/mock_tools.py").read_bytes()).hexdigest(),
        "scenario_format": (BTC / "schemas/scenario_format.md").read_text(encoding="utf-8"),
        "top_fields": list(TOP_FIELDS) + ["calls"], "call_fields": sorted(CALL_FIELDS),
        "success_fields": sorted(SUCCESS_FIELDS),
        "success_if_schema": SuccessCondition.model_json_schema(),
        "tools": {name: tool for tool in tools for name in tool["name"].split(" / ")},
        "handoff_schema": json.loads((BTC / "schemas/handoff_brief.schema.json").read_text(encoding="utf-8")),
        "keys": keys, "slot_specs": specs, "carry_over_keys": sorted(BTC_CARRY_OVER_KEYS),
        "canonical_values": {"blocker": sorted(BLOCKERS), "payment": sorted(PAYMENTS), "color": sorted(COLORS),
                             "objection": sorted(OBJECTIONS)},
        "objection_meaning": OBJECTION_MEANINGS,
        "must_not_ask_keys": sorted(name for name, spec in BY_EXPORT.items()
                                    if spec.consumer in {"both", "must_not_ask"}),
        "tool_execution_contract": Path(__file__).with_name("tool_contract.md").read_text(encoding="utf-8"),
        "example": samples[0],
        "example_warning": "Samples define format, not numeric truth: SAMPLE-01 says budget 5 million but labels 5700000. Use actual evidence, never copy this discrepancy.",
        "evaluator_semantics": {
            "args_match": "subset, not a complete required-arguments schema",
            "tool_called_null": "does not forbid other tools; use must_not_call_tools explicitly",
            "new_keys": "unknown predicates are unsupported; facts need a recognized trace/memory consumer",
            "ground_truth_facts": "matched only against claims with exactly the same field name",
            "memory_expectation": "heuristic, not proof; do not require storage of prohibited PII",
            "must_say_any": "one phrase must occur as complete normalized words; do not pin whole agent replies",
            "agent_must_say": "requests abstention; BTC checks known abstention phrases, not arbitrary values",
        },
    }
