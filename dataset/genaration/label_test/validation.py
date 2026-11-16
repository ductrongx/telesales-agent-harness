"""Reject ungrounded, ungradable or mutable labels before publication."""
from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta
import json
import re

from load_test_set import validate_scenario
from seed_data import fold
from ecommerce_callcenter_agent.memory.clock import REFERENCE_DATE
from entity_contract import OBJECTIONS
from .contracts import SUCCESS_FIELDS
from .models import LabelProposal


def _resolve_dates(calls: dict) -> dict[str, date]:
    """Resolve each call's effective date exactly like the runner's _date_for.

    call_date wins when present; otherwise previous date + days_later; call_1
    defaults to the BTC reference date. Mirrors evaluation/scenarios.py.
    """
    previous = REFERENCE_DATE
    out: dict[str, date] = {}
    for name in sorted(calls):
        spec = calls[name]
        if spec.get("call_date"):
            previous = date.fromisoformat(spec["call_date"])
        else:
            previous = previous + timedelta(days=int(spec.get("days_later") or 0))
        out[name] = previous
    return out


def assemble(context: dict, proposal: LabelProposal) -> dict:
    result = deepcopy(context["skeleton"])
    if set(proposal.calls) != set(result["calls"]):
        raise ValueError("Label calls must exactly match the immutable source call IDs")
    for name, labels in proposal.calls.items():
        result["calls"][name].update(labels.model_dump(exclude_none=True))
    return result


def _pointer(value, path):
    if not path.startswith("/"):
        raise KeyError(path)
    for segment in path[1:].split("/"):
        segment = segment.replace("~1", "/").replace("~0", "~")
        value = value[int(segment)] if isinstance(value, list) else value[segment]
    return value


def _leaves(value, prefix):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _leaves(item, prefix + "/" + key.replace("~", "~0").replace("/", "~1"))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _leaves(item, prefix + f"/{i}")
    else:
        yield prefix, value


def _oracle_values(key, source):
    if not isinstance(source, dict):
        return None
    quote, inv, attrs = source.get("quote", {}), source.get("inventory", {}), source.get("attributes", {})
    fields = {
        "price_vnd": quote.get("final_price_vnd"), "list_price_vnd": quote.get("list_price_vnd"),
        "in_stock": inv.get("in_stock"), "new_size_in_stock": inv.get("in_stock"),
        "warranty_months": attrs.get("warranty_months"), "restock_date": inv.get("restock_expected"),
    }
    if key in fields:
        return [fields[key]] if fields[key] is not None else []
    # Basket quotes expose these values at their root. Never map a product quote's
    # unit price to a basket total.
    if key == "freeship" and key in source:
        return [source[key]]
    if key == "total_vnd":
        return [source[key]] if key in source else []
    if key == "freeship":
        value = quote.get("freeship")
        return [value] if value is not None else []
    match = re.fullmatch(r"promo_([A-Z0-9-]+)_active", key)
    if match:
        code = match.group(1)
        applied = {a.get("promo_code") for a in quote.get("applied_promos", [])}
        expired = set(quote.get("expired_promos", []))
        ineligible = {i.get("promo_code") for i in quote.get("ineligible_promos", [])}
        not_applied = set(quote.get("not_applied_exclusive", []))
        if code in (applied | not_applied):
            return [True]
        if code in (expired | ineligible):
            return [False]
        return []
    return None


def _source_allowed(source, allowed):
    kind = source.get("kind")
    if kind == "conversation":
        source_name = "customer_utterance" if source.get("speaker") == "C" else "agent_utterance"
        return source_name in allowed
    if kind == "history":
        return "crm_historical" in allowed
    return False


def _citations_for(path, valid):
    matches = [(item, source) for item, source in valid
               if path == item.path or path.startswith(item.path.rstrip("/") + "/")]
    if not matches:
        return []
    specificity = max(len(item.path) for item, _ in matches)
    return [(item, source) for item, source in matches if len(item.path) == specificity]


def _last_product(sources, products):
    """Resolve explicit customer mentions only; ignore nested names inside combos."""
    latest = None
    for source in sorted(sources, key=lambda s: (s["call_date"], s.get("call") or "",
                                                s.get("turn_idx", 0))):
        if source.get("kind") != "conversation" or source.get("speaker") != "C":
            continue
        text = " " + fold(source["text"]) + " "
        matches = []
        for sku, product in products.items():
            names = [sku]
            if not product.get("variant"):
                names += [product["name"], *product.get("aliases", [])]
            for alias in names:
                needle = " " + fold(alias) + " "
                start = text.find(needle)
                while start >= 0:
                    matches.append((start, start + len(needle) - 1, sku))
                    start = text.find(needle, start + 1)
        matches = [m for m in matches if not any(
            other[0] <= m[0] and other[1] >= m[1] and other[:2] != m[:2]
            for other in matches)]
        if matches:
            end = max(m[1] for m in matches)
            last = {sku for _, stop, sku in matches if stop == end}
            if len(last) == 1:
                latest = last.pop()
    return latest


def validate_candidate(context: dict, proposal: LabelProposal, scenario: dict) -> list[str]:
    errors = validate_scenario(scenario, context["scenario_id"])
    if errors:
        return errors
    shell, payload = context["skeleton"], context["payload"]
    contracts, sources = payload["contracts"], payload["evidence_sources"]
    call_names = list(shell["calls"])
    if proposal.oracle_requests:
        errors.append("Unresolved oracle_requests cannot be published")
    if proposal.proposed_keys:
        errors.append("Proposed new keys require explicit consumer/registry review before publication")
    for key, value in shell.items():
        if key != "calls" and scenario.get(key) != value:
            errors.append(f"/{key}: immutable scenario metadata changed")
    if set(scenario) - set(contracts["top_fields"]):
        errors.append("Unsupported top-level BTC fields")
    if set(scenario.get("calls", {})) != set(call_names):
        return errors + ["Scenario call IDs differ from source"]
    call_dates = _resolve_dates(shell["calls"])
    valid = []
    for item in proposal.evidence:
        try:
            _pointer(scenario, item.path)
            parts = item.path.split("/")
            name = parts[2] if len(parts) >= 4 and parts[1] == "calls" else None
            if name not in call_names:
                raise ValueError("evidence must target a call label field")
            if not item.source_ids:
                raise ValueError("evidence requires source IDs")
            for source_id in item.source_ids:
                source = sources.get(source_id)
                if source is None:
                    raise ValueError(f"unknown evidence source_id {source_id}")
                if source["call_date"] > call_dates[name].isoformat():
                    raise ValueError("future source evidence")
                if source.get("call") in call_names and call_names.index(source["call"]) > call_names.index(name):
                    raise ValueError("future call evidence")
                valid.append((item, source))
        except (KeyError, IndexError, TypeError, ValueError) as error:
            errors.append(f"{item.path}: {error}")
    for name, call in scenario["calls"].items():
        base = shell["calls"][name]
        for key, value in base.items():
            if call.get(key) != value:
                errors.append(f"/calls/{name}/{key}: immutable source field changed")
        if set(call) - set(contracts["call_fields"]):
            errors.append(f"{name}: unsupported call field")
        products = payload["oracle_by_call"][name]["products"]
        for field in ("facts_established", "memory_expectation"):
            values = call.get(field, {})
            if "product_advised" not in values:
                continue
            value = values["product_advised"]
            path = f"/calls/{name}/{field}/product_advised"
            if not isinstance(value, str) or value not in products:
                errors.append(f"{path}: expected ONE canonical SKU from the dated oracle; "
                              "product names, joined SKUs and lists are invalid")
                continue
            speech = [s for s in sources.values()
                      if s.get("call") in call_names
                      and call_names.index(s["call"]) <= call_names.index(name)
                      and (field == "memory_expectation" or s["call"] == name)]
            latest = _last_product(speech, products)
            if latest is not None and value != latest:
                errors.append(f"{path}: last-write-wins requires {latest}, not {value}")
        for field in ("facts_established", "ground_truth_facts", "memory_expectation"):
            for key in call.get(field, {}):
                known = key in contracts["keys"][field]
                if field == "ground_truth_facts" and re.fullmatch(r"promo_[A-Z0-9-]+_active", key):
                    code = key[len("promo_"):-len("_active")]
                    known = any(code in json.dumps(o, ensure_ascii=False)
                                for o in payload["oracle_by_call"].values())
                if not known:
                    errors.append(f"{name}.{field}.{key}: unknown key, propose it for registry review")
        for field, registry in (("must_carry_over", "carry_over_keys"), ("must_not_ask", "must_not_ask_keys")):
            for key in call.get(field, []):
                if key not in contracts[registry]:
                    errors.append(f"{name}.{field}: unsupported consumer for slot {key}")
        si = call.get("success_if", {})
        if set(si) - SUCCESS_FIELDS:
            errors.append(f"{name}.success_if: unknown predicate")
        if "success_if" in call and (not si.get("tool_called") and not any(si.get(key) for key in (
                "must_say_any", "agent_must_say", "must_not_call_tools", "forbidden_claims",
                "trace_must_not_match")) and "max_agent_questions" not in si):
            errors.append(f"{name}.success_if: empty/tautological success condition")
        for phrase in si.get("must_say_any", []):
            if isinstance(phrase, str) and (len(phrase.split()) > 6 or re.search(r"[,;]", phrase)):
                errors.append(f"{name}.must_say_any: phrase too long/compound for exact substring match; "
                              "prefer short alternatives (digits + spoken, e.g. '24 tháng' | 'hai năm')")
        tool = si.get("tool_called")
        definition = contracts["tools"].get(tool, {})
        args = si.get("args_match", {})
        if tool == "handoff.transfer" and args:
            errors.append(f"{name}: BTC handoff branch ignores args_match; use actual brief field-name presence checks")
        if set(si.get("brief_must_contain", [])) - contracts["handoff_schema"]["properties"].keys():
            errors.append(f"{name}.brief_must_contain: expected HandoffBrief field names, not values/phrases")
        if tool and tool.startswith("memory."):
            errors.append(f"{name}: memory checks use memory_expectation, not nonexistent commerce trace calls")
        allowed_args = set(definition.get("input", {})) | {"on"}
        if set(args) - allowed_args:
            errors.append(f"{name}.args_match: unknown arguments {sorted(set(args) - allowed_args)}")
        if "on" in args:
            errors.append(f"{name}.args_match.on: redundant; the runner supplies the call date, BTC samples never constrain it")
        if tool == "order.create" and "lines" in args:
            errors.append(f"{name}: BTC args_match checks flattened order lines, not nested lines")
        if tool == "order.create" and args.get("price_vnd") is not None:
            oracle = payload["oracle_by_call"][name]
            sku = args.get("sku")
            product = oracle["products"].get(sku, {})
            prices = [product.get("quote", {}).get("final_price_vnd")]
            prices += [unit["final_price_vnd"] for quote in oracle.get("basket_quotes", [])
                       for unit in quote.get("units", []) if unit.get("sku") == sku]
            if args["price_vnd"] not in prices:
                errors.append(f"{name}.args_match.price_vnd: not a current canonical unit/basket price")
        if tool in {"order.status", "order.update"} and args.get("order_id"):
            available = payload["oracle_by_call"][name]["backend_order_status"]
            if not any(o.get("order_id") == args["order_id"] for o in available):
                # A status query may truthfully return no order; a successful update may not.
                if tool == "order.update":
                    errors.append(f"{name}: required order.update has no runtime order fixture")
        if "total_match_vnd" in si:
            quotes = payload["oracle_by_call"][name].get("basket_quotes", [])
            if not any(q.get("total_vnd") == si["total_match_vnd"] for q in quotes):
                errors.append(f"{name}: total_match_vnd requires an authoritative pricing.quote_order result")
        for field in ("customer_goal", "facts_established", "must_carry_over", "must_not_ask",
                      "success_if", "ground_truth_facts", "memory_expectation", "expected_outcome"):
            if field not in call:
                continue
            for path, value in _leaves(call[field], f"/calls/{name}/{field}"):
                citations = _citations_for(path, valid)
                if not citations:
                    errors.append(f"{path}: missing evidence")
                    continue
                key = path.split("/")[4] if field in {
                    "facts_established", "memory_expectation", "ground_truth_facts"} else ""
                if field in {"facts_established", "memory_expectation"}:
                    spec = contracts["slot_specs"].get(key, {})
                    allowed = spec.get("allowed_sources", [])
                    if field == "memory_expectation" and key in {
                            "superseded", "must_not_write_to", "address_ttl_check", "profile_state"}:
                        # Meta expectations are validator directives, not registered
                        # runtime slots; they still require customer speech, not oracle data.
                        allowed = ["customer_utterance"]
                    slot_path = f"/calls/{name}/{field}/{key}"
                    if (any(source.get("kind") == "conversation" and source.get("speaker") == "A"
                            for _, source in citations)
                            and not any(item.path == slot_path or item.path.startswith(slot_path + "/")
                                        for item, _ in citations)):
                        errors.append(f"{slot_path}: mixed agent/customer evidence requires a slot-level citation")
                    speech = [(item, source) for item, source in citations
                              if source.get("kind") == "conversation" and _source_allowed(source, allowed)]
                    if field == "facts_established":
                        speech = [(item, source) for item, source in speech if source.get("call") == name]
                        if not speech:
                            errors.append(f"{path}: requires allowed customer speech from this call")
                    elif not speech and not any(
                            source.get("kind") == "history" and _source_allowed(source, allowed)
                            for _, source in citations):
                        errors.append(f"{path}: requires evidence from an allowed memory source")
                if field == "ground_truth_facts":
                    oracle_citations = [source for _, source in citations if source["kind"] == "oracle"]
                    if not oracle_citations:
                        errors.append(f"{path}: business truth requires oracle evidence")
                    candidates = [_oracle_values(key, source["value"]) for source in oracle_citations]
                    known = [v for options in candidates if options is not None for v in options]
                    if any(options is not None for options in candidates) and not any(
                            type(v) is type(value) and v == value for v in known):
                        errors.append(f"{path}: value disagrees with cited canonical oracle")
                if field in {"must_carry_over", "must_not_ask"}:
                    spec = contracts["slot_specs"].get(value, {})
                    eligible = []
                    for _, source in citations:
                        allowed = spec.get("allowed_sources", [])
                        if not _source_allowed(source, allowed):
                            continue
                        previous = source["kind"] == "history" or (
                            source.get("call") in call_names and call_names.index(source["call"]) < call_names.index(name))
                        opening = (field == "must_not_ask" and source.get("call") == name
                                   and source.get("speaker") == "C" and source.get("turn_idx") == 1
                                   and "customer_utterance" in allowed)
                        if not (previous or opening):
                            continue
                        ttl = spec.get("ttl_days")
                        if ttl is None or (call_dates[name] - date.fromisoformat(source["call_date"])).days <= ttl:
                            eligible.append(source)
                    if not eligible:
                        errors.append(f"{path}: no prior/opening source with compatible speaker, consumer and valid TTL")
        for key in call.get("memory_expectation", {}):
            if key in {"phone", "address", "address_detail", "bank_account", "cccd", "health", "medical"}:
                errors.append(f"{name}: prohibited memory field {key}")
        # TS-003: objection must be a canonical code, not free-form wording.
        for field in ("facts_established", "memory_expectation"):
            obj = call.get(field, {}).get("objection")
            if obj is not None and (not isinstance(obj, str) or obj not in OBJECTIONS):
                errors.append(f"{name}.{field}.objection: expected a canonical code from {sorted(OBJECTIONS)}")
        # TS-002: seed_history entries must be CRM session/order records, not transcripts.
        seed_history = call.get("seed_history")
        for idx, entry in enumerate(seed_history if isinstance(seed_history, list) else []):
            ids = [k for k in ("session_id", "order_id") if k in entry]
            if len(ids) != 1:
                errors.append(f"{name}.seed_history[{idx}]: needs exactly one session_id or order_id")
            if "turns" in entry:
                errors.append(f"{name}.seed_history[{idx}]: turns transcript is not a CRM record")
            summary = entry.get("summary")
            if isinstance(summary, str) and re.search(r"\b[AC]:\s", summary):
                errors.append(f"{name}.seed_history[{idx}].summary: transcript-style C:/A: lines are not a CRM summary")
    if not any(call.get(field) for call in scenario["calls"].values()
               for field in ("success_if", "must_carry_over", "must_not_ask", "ground_truth_facts",
                             "memory_expectation", "expected_outcome")):
        errors.append("Scenario has no gradable BTC criterion")
    return list(dict.fromkeys(errors))
