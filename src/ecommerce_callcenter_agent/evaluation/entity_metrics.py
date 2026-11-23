"""Additional strict entity metrics; BTC reference scoring remains unchanged."""
from __future__ import annotations

from collections import defaultdict


CRITICAL_FIELDS = frozenset({
    "sku", "price_vnd", "budget_vnd", "min_free_ship_vnd", "in_stock",
    "promo_expiry", "promo_condition", "consent", "payment", "size", "size_old", "size_new", "phone",
})


def _values(value: object) -> set[tuple[str, str]]:
    if value is None:
        return set()
    items = value if isinstance(value, list) else [value]
    # Keep booleans distinct from integers; JSON primitives compare by type and value.
    return {(type(item).__name__, str(item)) for item in items}


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _prf(tp: int, fp: int, fn: int) -> dict:
    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    return {"tp": tp, "fp": fp, "fn": fn,
            "precision": precision, "recall": recall,
            "f1": _ratio(2 * tp, 2 * tp + fp + fn)}


def validate_entity_provenance(hypotheses: dict) -> dict:
    """Validate optional field/value/evidence records against frozen transcript text."""
    checked = valid = 0
    failures = []
    for identity, hypothesis in hypotheses.items():
        texts = [hypothesis.get("text", "")]
        texts.extend(turn.get("text", "") for turn in hypothesis.get("turns", []))
        for index, item in enumerate(hypothesis.get("entity_provenance", [])):
            checked += 1
            field = item.get("field") if isinstance(item, dict) else None
            value = item.get("value") if isinstance(item, dict) else None
            evidence = item.get("source_text") if isinstance(item, dict) else None
            predicted = _values((hypothesis.get("entities") or {}).get(field))
            value_present = bool(_values(value) & predicted)
            evidence_present = isinstance(evidence, str) and bool(evidence.strip()) and any(
                evidence in text for text in texts)
            if field and value_present and evidence_present:
                valid += 1
            else:
                failures.append({"id": identity, "index": index, "field": field,
                                 "value": value, "source_text": evidence,
                                 "value_present": value_present,
                                 "evidence_present": evidence_present})
    return {"status": "measured" if checked else "not_measured", "checked": checked,
            "valid": valid, "invalid": checked - valid,
            "valid_rate": _ratio(valid, checked), "failures": failures}


def score_entities(reference: dict, hypotheses: dict, *, completed_ids: set[str] | None = None) -> dict:
    """Score each distinct value, including extras and partially correct lists.

    The legacy BTC-style any-match entity_accuracy is intentionally outside this
    function. Failed extraction IDs are excluded from measured precision/recall
    and listed as unmeasured rather than converted to empty predictions.
    """
    rows = reference["dialogues"]
    ids = {row["id"] for row in rows}
    if len(ids) != len(rows) or set(hypotheses) != ids:
        raise ValueError("Reference and hypotheses require identical unique IDs")
    completed = ids if completed_ids is None else set(completed_ids)
    if not completed <= ids:
        raise ValueError("Unknown completed IDs")
    totals = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0,
                                 "exact_slots": 0, "reference_slots": 0,
                                 "missing_slots": 0, "wrong_slots": 0, "extra_slots": 0})
    errors = []
    no_sku, false_sku = 0, 0
    for row in rows:
        identity = row["id"]
        if identity not in completed:
            continue
        expected = row.get("entities", {})
        predicted = hypotheses[identity].get("entities", {})
        if not isinstance(predicted, dict):
            raise ValueError(f"Invalid predicted entities for {identity}")
        if "sku" not in expected:
            no_sku += 1
            false_sku += int(bool(_values(predicted.get("sku"))))
        for field in set(expected) | set(predicted):
            gold, actual = _values(expected.get(field)), _values(predicted.get(field))
            metric = totals[field]
            metric["tp"] += len(gold & actual)
            metric["fp"] += len(actual - gold)
            metric["fn"] += len(gold - actual)
            if gold:
                metric["reference_slots"] += 1
                metric["exact_slots"] += int(gold == actual)
                if not actual:
                    metric["missing_slots"] += 1
                elif gold != actual:
                    metric["wrong_slots"] += 1
            elif actual:
                metric["extra_slots"] += 1
            if gold != actual:
                errors.append({"id": identity, "field": field,
                               "expected": expected.get(field), "predicted": predicted.get(field),
                               "missing_values": sorted(gold - actual),
                               "extra_values": sorted(actual - gold)})
    all_counts = {key: sum(item[key] for item in totals.values()) for key in ("tp", "fp", "fn")}
    critical_counts = {key: sum(item[key] for field, item in totals.items() if field in CRITICAL_FIELDS)
                       for key in ("tp", "fp", "fn")}
    per_field = {field: {**_prf(item["tp"], item["fp"], item["fn"]),
                         **{key: item[key] for key in ("exact_slots", "reference_slots", "missing_slots",
                                                        "wrong_slots", "extra_slots")},
                         "exact_slot_accuracy": _ratio(item["exact_slots"], item["reference_slots"])}
                 for field, item in sorted(totals.items())}
    errors_by_dialogue = defaultdict(list)
    for item in errors:
        errors_by_dialogue[item["id"]].append(item)
    return {"status": "measured" if completed else "not_measured",
            "n_dialogues_measured": len(completed), "n_dialogues_unmeasured": len(ids - completed),
            "unmeasured_ids": sorted(ids - completed),
            "micro": _prf(**all_counts), "critical": _prf(**critical_counts),
            "critical_fields": sorted(CRITICAL_FIELDS), "per_field": per_field,
            "false_positive_rate": _ratio(all_counts["fp"], all_counts["tp"] + all_counts["fp"]),
            "sku_false_positive_rate_no_sku_dialogues": _ratio(false_sku, no_sku),
            "sku_false_positive_dialogues": false_sku,
            "dialogues_without_reference_sku": no_sku,
            "errors": sorted(errors, key=lambda item: (item["id"], item["field"])),
            "errors_by_dialogue": dict(sorted(errors_by_dialogue.items())),
            "provenance": validate_entity_provenance(hypotheses)}


def score_aligned_turn_entities(reference: dict, hypotheses: dict, alignment: dict) -> dict:
    """Score only dialogues with a complete, explicit 1:1 turn alignment.

    Alignment is evaluation metadata, never a hint passed to inference. Missing or
    partial alignments are unmeasured rather than inferred from speaker order.
    """
    ref_rows, pred_rows = [], {}
    unmeasured = []
    for row in reference["dialogues"]:
        identity = row["id"]
        gold_turns = row.get("turns", [])
        predicted = hypotheses[identity].get("turns", [])
        mapping = alignment.get(identity)
        expected_indices = {str(turn["idx"]) for turn in gold_turns}
        predicted_by_id = {turn.get("turn_id"): turn for turn in predicted}
        if (not isinstance(mapping, dict) or not gold_turns or
                len(predicted_by_id) != len(predicted) or
                set(mapping) != expected_indices or
                set(mapping.values()) != set(predicted_by_id) or
                len(set(mapping.values())) != len(mapping)):
            unmeasured.append(identity)
            continue
        for turn in gold_turns:
            key = f"{identity}:{turn['idx']}"
            ref_rows.append({"id": key, "entities": turn.get("entities", {})})
            pred_rows[key] = {"entities": predicted_by_id[mapping[str(turn["idx"])]]
                              .get("entities", {})}
    result = score_entities({"dialogues": ref_rows}, pred_rows)
    result["n_dialogues_aligned"] = len(reference["dialogues"]) - len(unmeasured)
    result["unaligned_dialogue_ids"] = unmeasured
    result["alignment_policy"] = "explicit complete one-to-one turn_id mapping; no speaker-order inference"
    return result
