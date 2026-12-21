"""Import selected Excel sheets as BTC scenarios; no LLM, agent or memory seeding.

Contract: btc/schemas/scenario_format.md, tools.schema.json and public samples.
Validation checks format and declared references, not catalog/business execution.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta
from functools import cache
import json
import math
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from convert_excel_to_jsonl import shared_strings, sheet_rows, tag, worksheets

ROOT = Path(__file__).resolve().parents[2]
BTC = ROOT / "dataset" / "btc"
DEFAULT_INPUT = Path(__file__).resolve().parent / "input_data" / "test_dataset.xlsx"
DEFAULT_OUTPUT = ROOT / "dataset" / "generated" / "test_set"
DEFAULT_CRM = BTC / "catalog" / "crm_seed.json"
SPLITS = ("public", "private")
OUTCOMES = {"hen_goi_lai", "chot_don", "chuyen_may", "tu_choi"}
CHANNELS = {"hotline", "chat_fanpage", "zalo_oa"}
CHANNEL_MAPPING = {"facebook": "chat_fanpage", "zalo": "zalo_oa"}
TOP_FIELDS = ("scenario_id", "level", "persona", "hard_case", "customer_phone", "customer_name", "honorific", "notes")
CALL_FIELDS = {
    "channel", "channel_identity", "call_date", "days_later", "input_mode",
    "customer_goal", "customer_turns", "customer_turns_asr", "seed_history",
    "facts_established", "must_carry_over", "must_not_ask", "success_if",
    "ground_truth_facts", "memory_expectation", "expected_outcome",
}
JSON_FIELDS = {
    "customer_turns", "customer_turns_asr", "seed_history", "facts_established",
    "must_carry_over", "must_not_ask", "success_if", "ground_truth_facts", "memory_expectation",
}
SOURCE_FIELDS = CALL_FIELDS | set(TOP_FIELDS) | {"session_index", "customer_id", "test_notes"}
SOURCE_REQUIRED = {"scenario_id", "session_index", "customer_id", "persona", "level", "customer_turns"}
SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")


class DatasetError(ValueError):
    """Actionable source or output diagnostics; never a successful partial import."""


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DatasetError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _constant(value):
    raise DatasetError(f"non-finite JSON number {value}")


def _json(text):
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)


def _read_json(path):
    return _json(Path(path).read_text(encoding="utf-8-sig"))


def _integer(value):
    return type(value) is int


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _iso_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("expected YYYY-MM-DD")
    return date.fromisoformat(value)


@cache
def _tool_contracts():
    tools = _read_json(BTC / "schemas" / "tools.schema.json")["tools"]
    return {name: tool.get("input", {}) for tool in tools for name in tool["name"].split(" / ")}


@cache
def _handoff_schema():
    return _read_json(BTC / "schemas" / "handoff_brief.schema.json")


def validate_scenario(document, location: str = "scenario") -> list[str]:
    """BTC format checks, independent of source Excel and catalog membership.

    Facts are open JSON objects, not the conversation/ASR entity vocabulary.
    args_match is a subset: absent required tool arguments are NOT errors.
    """
    errors = []

    def bad(field, message):
        errors.append(f"{location}: {field}: {message}")

    def strings(value, field, nonempty=False):
        if not isinstance(value, list):
            bad(field, "expected array of strings")
            return
        if nonempty and not value:
            bad(field, "must contain at least one turn")
        for i, item in enumerate(value):
            if not _text(item):
                bad(f"{field}[{i}]", "expected non-empty string")

    def json_value(value, field):
        if value is None or type(value) in (str, bool, int):
            return
        if type(value) is float:
            if not math.isfinite(value):
                bad(field, "expected finite JSON number")
        elif isinstance(value, list):
            for i, item in enumerate(value):
                json_value(item, f"{field}[{i}]")
        elif isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str):
                    bad(field, "JSON object keys must be strings")
                json_value(item, f"{field}.{key}")
        else:
            bad(field, "not a JSON value")

    def partial_schema(value, schema, field):
        # args_match is partial even for a nested HandoffBrief.
        types = schema.get("type", [])
        types = [types] if isinstance(types, str) else types
        matches = {
            "string": isinstance(value, str), "null": value is None,
            "integer": _integer(value), "number": type(value) in (int, float),
            "boolean": type(value) is bool, "array": isinstance(value, list),
            "object": isinstance(value, dict),
        }
        if types and not any(matches.get(t, False) for t in types):
            bad(field, f"expected {' or '.join(types)}")
            return
        if "enum" in schema and value not in schema["enum"]:
            bad(field, f"expected one of {schema['enum']}")
        if isinstance(value, dict):
            for key, item in value.items():
                if key in schema.get("properties", {}):
                    partial_schema(item, schema["properties"][key], f"{field}.{key}")
        if isinstance(value, list) and "items" in schema:
            for i, item in enumerate(value):
                partial_schema(item, schema["items"], f"{field}[{i}]")
        if isinstance(value, str):
            if "pattern" in schema and re.search(schema["pattern"], value) is None:
                bad(field, "does not match BTC pattern")
            if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", math.inf):
                bad(field, "length outside BTC bounds")
            if schema.get("format") == "date-time":
                try:
                    datetime.fromisoformat(value)
                except ValueError:
                    bad(field, "expected ISO date-time")

    def tool_name(value, field):
        if not isinstance(value, str) or value not in _tool_contracts():
            bad(field, "unknown tool name in BTC tools.schema.json")

    def success(value, field):
        if not isinstance(value, dict):
            bad(field, "expected object")
            return
        supported = {
            "tool_called", "args_match", "also_ordered", "total_match_vnd",
            "brief_must_contain", "must_say_any", "agent_must_say",
            "must_not_call_tools", "forbidden_claims", "trace_must_not_match",
            "max_agent_questions",
        }
        for key in value.keys() - supported:
            bad(f"{field}.{key}", "unsupported success_if condition in BTC scenario_format.md")
        tool = value.get("tool_called")
        if tool is not None:
            tool_name(tool, field + ".tool_called")
        args = value.get("args_match", {})
        if not isinstance(args, dict):
            bad(field + ".args_match", "expected object (subset of tool arguments)")
        elif args and tool is None:
            bad(field + ".args_match", "requires a non-null tool_called reference")
        elif isinstance(tool, str) and tool in _tool_contracts():
            for key, item in args.items():
                if item is None:  # BTC args_match: null means no constraint.
                    continue
                kind = _tool_contracts()[tool].get(key, "").split("?", 1)[0]
                argfield = f"{field}.args_match.{key}"
                if kind == "HandoffBrief":
                    partial_schema(item, _handoff_schema(), argfield)
                elif kind in ("int", "string", "array", "object", "boolean"):
                    partial_schema(item, {"type": {"int": "integer"}.get(kind, kind)}, argfield)
                elif kind == "date":
                    try:
                        _iso_date(item)
                    except (ValueError, TypeError):
                        bad(argfield, "expected YYYY-MM-DD")
                elif kind == "datetime":
                    try:
                        if not isinstance(item, str) or "T" not in item:
                            raise ValueError()
                        datetime.fromisoformat(item)
                    except ValueError:
                        bad(argfield, "expected ISO date-time")
                elif "|" in kind and item not in kind.split("|"):
                    bad(argfield, f"expected {kind}")
        for key in ("also_ordered", "brief_must_contain", "must_say_any", "must_not_call_tools", "trace_must_not_match"):
            if key in value:
                strings(value[key], f"{field}.{key}")
        names = value.get("must_not_call_tools")
        if isinstance(names, list):
            for i, name in enumerate(names):
                tool_name(name, f"{field}.must_not_call_tools[{i}]")
        patterns = value.get("trace_must_not_match")
        if isinstance(patterns, list):
            for i, pattern in enumerate(patterns):
                if isinstance(pattern, str):
                    try:
                        re.compile(pattern)
                    except re.error as error:
                        bad(f"{field}.trace_must_not_match[{i}]", f"invalid regex: {error}")
        for key in ("total_match_vnd", "max_agent_questions"):
            if key in value and (not _integer(value[key]) or value[key] < 0):
                bad(f"{field}.{key}", "expected nonnegative integer")
        if "agent_must_say" in value and not _text(value["agent_must_say"]):
            bad(field + ".agent_must_say", "expected non-empty string")
        if "forbidden_claims" in value:
            claims = value["forbidden_claims"]
            if not isinstance(claims, list):
                bad(field + ".forbidden_claims", "expected array")
            else:
                for i, claim in enumerate(claims):
                    if _text(claim):
                        continue
                    if not isinstance(claim, dict) or not _text(claim.get("field")) or "value" not in claim:
                        bad(f"{field}.forbidden_claims[{i}]", "expected string or {field, value}")

    if not isinstance(document, dict):
        return [f"{location}: scenario: expected object"]
    json_value(document, "scenario")
    for key in TOP_FIELDS:
        if key not in document:
            bad(key, "required field missing")
    for key in ("scenario_id", "persona", "customer_phone", "customer_name", "honorific"):
        if key in document and not _text(document[key]):
            bad(key, "expected non-empty string")
    if isinstance(document.get("scenario_id"), str) and not SAFE_ID.fullmatch(document["scenario_id"]):
        bad("scenario_id", "expected filename-safe identifier (letters, digits, _ or -)")
    if document.get("level") not in ("M1", "M2"):
        bad("level", "expected M1 or M2")
    if "hard_case" in document and document["hard_case"] is not None and not _text(document["hard_case"]):
        bad("hard_case", "expected non-empty string or null")
    if "notes" in document and not isinstance(document["notes"], str):
        bad("notes", "expected string")
    calls = document.get("calls")
    if not isinstance(calls, dict) or not calls:
        bad("calls", "required non-empty object call_1..call_3")
        return errors
    valid_keys = {f"call_{i}" for i in range(1, len(calls) + 1)}
    if len(calls) > 3 or set(calls) != valid_keys:
        bad("calls", "expected contiguous call_1..call_3, starting at call_1")
    previous_date = date(2026, 10, 15)  # BTC reference_date, scenario_format.md.
    for name in sorted(calls):
        call = calls[name]
        field = f"calls.{name}"
        if not isinstance(call, dict):
            bad(field, "expected object")
            continue
        strings(call.get("customer_turns"), field + ".customer_turns", nonempty=True)
        for key in ("customer_turns_asr", "must_carry_over", "must_not_ask"):
            if key in call:
                strings(call[key], f"{field}.{key}")
        for key in ("customer_goal", "channel_identity", "input_mode"):
            if key in call and not _text(call[key]):
                bad(f"{field}.{key}", "expected non-empty string")
        if "channel" in call and call["channel"] not in tuple(CHANNELS):
            bad(field + ".channel", "expected hotline, chat_fanpage or zalo_oa")
        if "expected_outcome" in call and call["expected_outcome"] not in tuple(OUTCOMES):
            bad(field + ".expected_outcome", "expected BTC outcome; omit field if unspecified")
        for key in ("facts_established", "ground_truth_facts", "memory_expectation"):
            if key in call and not isinstance(call[key], dict):
                bad(f"{field}.{key}", "expected object")
        if "seed_history" in call and not isinstance(call["seed_history"], (list, dict)):
            bad(field + ".seed_history", "expected structured CRM history (array or object)")
        if "success_if" in call:
            success(call["success_if"], field + ".success_if")
        days = call.get("days_later", 0)
        if not _integer(days) or days < 0:
            bad(field + ".days_later", "expected nonnegative integer")
            days = 0
        try:
            current_date = (
                _iso_date(call["call_date"]) if "call_date" in call
                else previous_date + timedelta(days=days)
            )
            previous_date = current_date
        except (ValueError, OverflowError, TypeError):
            bad(field + ".call_date", "invalid date or days_later outside date range")
    return errors


def _repo_path(path):
    path = Path(path)
    return path if path.is_absolute() else ROOT / path


def _excel_date(value, epoch_1904):
    if isinstance(value, str):
        return _iso_date(value).isoformat()
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or not float(value).is_integer():
        raise ValueError("expected whole Excel date serial or YYYY-MM-DD")
    if not epoch_1904 and value == 60:
        raise ValueError("Excel serial 60 is fictitious 1900-02-29")
    epoch = date(1904, 1, 1) if epoch_1904 else date(1899, 12, 31)
    days = int(value) if epoch_1904 or value < 60 else int(value) - 1
    return (epoch + timedelta(days=days)).isoformat()


def load_workbook(input_path: Path, split: str = "public", crm_path: Path = DEFAULT_CRM) -> list[dict]:
    """Read only the requested sheet; all errors abort before any output changes."""
    if split not in SPLITS:
        raise DatasetError(f"Unknown split {split!r}; expected public or private")
    errors = []
    groups = defaultdict(list)
    customers = {}
    for customer in _read_json(crm_path)["customers"]:
        cid = customer["customer_id"]
        if cid in customers:
            raise DatasetError(f"{crm_path}: duplicate customer_id {cid!r}")
        customers[cid] = customer
    with ZipFile(input_path) as archive:
        paths = dict(worksheets(archive))
        if split not in paths:
            raise DatasetError(f"{input_path}: missing sheet {split!r}")
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        props = workbook.find(tag("workbookPr"))
        epoch_1904 = props is not None and props.get("date1904") in ("1", "true")
        rows = iter(sheet_rows(archive, paths[split], shared_strings(archive)))
        try:
            _, header_cells = next(rows)
        except StopIteration:
            raise DatasetError(f"{split}: missing header row") from None
        headers = {i: v for i, v in header_cells.items() if _text(v)}
        if len(headers) != len(header_cells) or len(headers) != len(set(headers.values())):
            raise DatasetError(f"{split}: missing or duplicate column headers")
        missing = SOURCE_REQUIRED - set(headers.values())
        unknown = set(headers.values()) - SOURCE_FIELDS
        if missing or unknown:
            raise DatasetError(f"{split}: missing columns {sorted(missing)}; unsupported columns {sorted(unknown)}")
        xml = ET.fromstring(archive.read(paths[split]))
        for cell in xml.iter(tag("c")):
            if cell.find(tag("f")) is not None or cell.get("t") == "e":
                errors.append(f"{split}!{cell.get('r')}: formulas/error cells are not source values")
        for row_number, cells in rows:
            if not any(v not in (None, "") for v in cells.values()):
                continue
            where = f"{input_path.name}:{split}!row {row_number}"
            if any(i not in headers and v not in (None, "") for i, v in cells.items()):
                errors.append(f"{where}: data without column header")
            record = {key: cells.get(i) for i, key in headers.items()}
            sid = record.get("scenario_id")
            if not isinstance(sid, str) or not SAFE_ID.fullmatch(sid):
                errors.append(f"{where}: scenario_id: expected filename-safe string")
                continue
            for key in JSON_FIELDS & record.keys():
                raw = record[key]
                if isinstance(raw, str) and raw.strip():
                    try:
                        record[key] = _json(raw)
                    except ValueError as error:
                        errors.append(f"{where} ({sid}): {key}: {error}")
            index = record.get("session_index")
            if type(index) not in (int, float) or not math.isfinite(index) or not float(index).is_integer() or not 1 <= index <= 3:
                errors.append(f"{where} ({sid}): session_index: expected integer 1..3")
                continue
            record["session_index"] = int(index)
            for key in ("call_date", "days_later"):
                value = record.get(key)
                if value in (None, ""):
                    continue
                try:
                    if key == "call_date":
                        record[key] = _excel_date(value, epoch_1904)
                    elif type(value) in (int, float) and math.isfinite(value) and float(value).is_integer() and value >= 0:
                        record[key] = int(value)
                    else:
                        raise ValueError("expected nonnegative integer")
                except (ValueError, OverflowError) as error:
                    errors.append(f"{where} ({sid}): {key}: {error}")
            groups[sid].append((row_number, record))
    documents = []
    filenames = set()
    for sid, records in groups.items():
        records.sort(key=lambda item: item[1]["session_index"])
        _, first = records[0]
        row_label = ",".join(str(n) for n, _ in records)
        where = f"{input_path.name}:{split}!rows {row_label} ({sid})"
        if sid.casefold() in filenames:
            errors.append(f"{where}: scenario_id collides on case-insensitive filesystems")
        filenames.add(sid.casefold())
        indices = [r["session_index"] for _, r in records]
        if indices != list(range(1, len(records) + 1)):
            errors.append(f"{where}: session_index: duplicate or missing call index {indices}")
        for key in ("customer_id", "level", "persona", "hard_case", "customer_phone", "customer_name", "honorific"):
            if any(r.get(key) != first.get(key) for _, r in records):
                errors.append(f"{where}: {key}: inconsistent across scenario rows")
        cid = first.get("customer_id")
        customer = customers.get(cid) if isinstance(cid, str) else None
        doc = {key: first.get(key) for key in ("scenario_id", "level", "persona", "hard_case")}
        if not _text(cid):
            errors.append(f"{where}: customer_id: expected non-empty string")
        if customer is None:
            # A legitimate new-customer case must stay absent from initial CRM.
            for key in ("customer_phone", "customer_name", "honorific"):
                doc[key] = first.get(key)
            if not all(_text(doc[k]) for k in ("customer_phone", "customer_name", "honorific")):
                errors.append(f"{where}: customer_id {cid!r} absent from CRM; provide customer_phone/customer_name/honorific in source")
        else:
            for dest, origin in (("customer_phone", "phone"), ("customer_name", "name"), ("honorific", "honorific")):
                doc[dest] = customer.get(origin)
                if first.get(dest) not in (None, "", doc[dest]):
                    errors.append(f"{where}: {dest}: conflicts with CRM customer_id {cid}")
        call_notes = []
        for row_number, record in records:
            note = record.get("test_notes") if "test_notes" in record else record.get("notes", "")
            if note is None:
                note = ""
            row_where = f"{input_path.name}:{split}!row {row_number} ({sid})"
            if not isinstance(note, str):
                errors.append(f"{row_where}: notes: expected string")
                note = ""
            if "test_notes" in record and "notes" in record and record["notes"] not in (None, "", note):
                errors.append(f"{row_where}: notes conflicts with test_notes")
            call_notes.append((record["session_index"], note))
        if all(note == call_notes[0][1] for _, note in call_notes):
            doc["notes"] = call_notes[0][1]
        else:
            doc["notes"] = "\n\n".join(
                f"call_{index}: {note}" for index, note in call_notes if note
            )
        doc["calls"] = {}
        for _, record in records:
            call = {key: record[key] for key in sorted(CALL_FIELDS) if record.get(key) not in (None, "")}
            if "channel" in call and isinstance(call["channel"], str):
                call["channel"] = CHANNEL_MAPPING.get(call["channel"], call["channel"])
            doc["calls"][f"call_{record['session_index']}"] = call
        errors.extend(validate_scenario(doc, where))
        documents.append(doc)
    if not groups:
        errors.append(f"{input_path}:{split}: no scenario rows")
    if errors:
        raise DatasetError("\n".join(errors))
    return documents


def export_workbook(input_path: Path, output_dir: Path, split: str = "public") -> dict[str, int]:
    """Replace the selected split's complete snapshot, never append stale cases."""
    input_path, output_dir = Path(input_path), Path(output_dir)
    documents = load_workbook(input_path, split)
    output_dir.mkdir(parents=True, exist_ok=True)
    for name in SPLITS:
        folder = output_dir / name
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise DatasetError(f"{folder}: expected split directory (not a symlink)")
    target = output_dir / split
    if target.exists():
        if not target.is_dir():
            raise DatasetError(f"{target}: expected directory")
        if any(p.is_symlink() or not p.is_file() or p.suffix.lower() != ".json" for p in target.iterdir()):
            raise DatasetError(f"{target}: contains non-scenario entries; refusing to replace")
    with TemporaryDirectory(prefix=".test-set-", dir=output_dir) as temp:
        staging = Path(temp) / "new"
        staging.mkdir()
        for doc in documents:
            (staging / f"{doc['scenario_id']}.json").write_text(
                json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8",
            )
        backup = Path(temp) / "previous"
        if target.exists():
            target.rename(backup)
        try:
            staging.rename(target)
        except OSError:
            if backup.exists():
                backup.rename(target)
            raise
    for name in SPLITS:
        (output_dir / name).mkdir(exist_ok=True)
    return {"scenarios": len(documents), "calls": sum(len(doc["calls"]) for doc in documents)}


def validate_directory(input_dir: Path, split: str | None = None) -> tuple[dict[str, dict[str, int]], list[str]]:
    """Read every selected JSON; duplicates are scoped to each independent split."""
    input_dir = Path(input_dir)
    if split is not None and split not in SPLITS:
        raise DatasetError(f"Unknown split {split!r}")
    errors = []
    counts = {}
    for name in ((split,) if split else SPLITS):
        folder = input_dir / name
        counts[name] = {"scenarios": 0, "calls": 0}
        if not folder.is_dir() or folder.is_symlink():
            errors.append(f"{folder}: expected split directory (not a symlink)")
            continue
        ids = {}
        for path in sorted(folder.iterdir()):
            if path.is_symlink() or not path.is_file() or path.suffix.lower() != ".json":
                errors.append(f"{path}: unexpected non-scenario entry")
                continue
            try:
                document = _read_json(path)
            except (OSError, ValueError) as error:
                errors.append(f"{path}: invalid JSON: {error}")
                continue
            errors.extend(validate_scenario(document, str(path)))
            if not isinstance(document, dict):
                continue
            sid = document.get("scenario_id")
            if isinstance(sid, str):
                if sid in ids:
                    errors.append(f"{path}: scenario_id {sid!r}: duplicate within {name}; first in {ids[sid]}")
                ids[sid] = path
                if path.stem != sid:
                    errors.append(f"{path}: scenario_id {sid!r} must match filename")
            counts[name]["scenarios"] += 1
            if isinstance(document.get("calls"), dict):
                counts[name]["calls"] += len(document["calls"])
    if not any(c["scenarios"] for c in counts.values()):
        errors.append(f"{input_dir}: no scenarios in selected splits")
    return counts, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--split", choices=SPLITS, default="public", help="Only this sheet is read and replaced (default: public)")
    args = parser.parse_args()
    try:
        counts = export_workbook(_repo_path(args.input), _repo_path(args.output_dir), args.split)
    except (OSError, ValueError, BadZipFile, ET.ParseError) as error:
        print(f"Load failed:\n{error}", file=sys.stderr)
        return 1
    print(f"Exported {args.split}: {counts['scenarios']} scenarios / {counts['calls']} calls")
    other = "private" if args.split == "public" else "public"
    print(f"{other}: not loaded or validated; existing data preserved")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
