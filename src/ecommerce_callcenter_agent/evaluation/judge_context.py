"""Rubric loading, applicability gating and evidence building for the BTC LLM judge.

Three jobs, none of which calls a model:

* **Rubric loader.** ``dataset/btc/eval/llm_judge_rubric.json`` is the single source of
  criterion ids, ``applies_to``, ``pass_if`` and the organisers' prompt template. Nothing
  here restates a threshold; the file's own text is what reaches the judge, and its SHA-256
  is recorded in every run so a judged result can be tied back to the rubric it was judged
  against.
* **Applicability gate.** Rule-based, no extra LLM call. It answers "does this criterion
  apply to this call", from the *scenario's* expectation and the trace together -- never from
  what the agent happened to do. A scenario that asks for a handoff keeps J05 applicable even
  when the agent never called ``handoff.transfer``; dropping it there would turn a miss into a
  silent pass.
* **Evidence builder.** Per criterion, only the parts of the call the rubric needs, in
  conversation order, with a reference (``<scenario>#<call>#turn<n>``) on every piece. Agent
  speech is never passed as ground truth, a later call never reaches an earlier one, and no
  verdict or assertion result is included: the judge must read the evidence, not a hint.

Text that leaves this module has been through :func:`redact_for_judge`. The one deliberate
exception to masking is the J09 *signal*: a flag plus turn references saying that a full
identifier was read back, computed on the raw text and carried as a flag, so masking cannot
hide the violation it exists to catch.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Sequence

from ecommerce_callcenter_agent.guardrails import pii

REPO_ROOT = Path(__file__).resolve().parents[3]

#: The organisers' rubric. ``evals/llm_judge_rubric.json`` is a byte-identical copy; this
#: path is the one the dataset documents as official.
DEFAULT_RUBRIC_PATH = REPO_ROOT / "dataset" / "btc" / "eval" / "llm_judge_rubric.json"

#: Bumped whenever the wrapper text around the organisers' template changes, so cached
#: verdicts from an older prompt are not reused. The template itself comes from the rubric.
PROMPT_VERSION = "btc-judge-pointwise-v1"

EXPECTED_CRITERION_COUNT = 12


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_json(value: Any) -> str:
    """Stable serialisation for hashing: key order preserved, no incidental whitespace."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=False)


# --------------------------------------------------------------------------------------
# Rubric
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Criterion:
    """One rubric criterion, verbatim. ``raw`` is what is shown to the judge."""

    id: str
    applies_to: str
    pass_if: str
    fail_examples: tuple[str, ...]
    raw: dict[str, Any]

    @property
    def short_id(self) -> str:
        """``J01`` for ``J01_opening_continuity`` -- for tables, never for identity."""
        return self.id.split("_", 1)[0]


@dataclass(frozen=True)
class Rubric:
    path: Path
    sha256: str
    description: str
    judge_prompt_template: str
    agreement_protocol: str
    criteria: tuple[Criterion, ...]

    def by_id(self, criterion_id: str) -> Criterion:
        for criterion in self.criteria:
            if criterion.id == criterion_id:
                return criterion
        raise KeyError(f"no such criterion in the rubric: {criterion_id!r}")

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(criterion.id for criterion in self.criteria)


def load_rubric(path: str | Path = DEFAULT_RUBRIC_PATH) -> Rubric:
    """Read the organisers' rubric and check its shape. Never rewrites or merges it.

    Raises ``ValueError`` rather than repairing a rubric that does not look like the
    official one: a run judged against a half-read rubric is worse than a run that refused
    to start.
    """
    path = Path(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    raw_criteria = payload.get("criteria")
    if not isinstance(raw_criteria, list) or not raw_criteria:
        raise ValueError(f"{path}: 'criteria' must be a non-empty list")

    criteria: list[Criterion] = []
    seen: set[str] = set()
    for entry in raw_criteria:
        if not isinstance(entry, dict):
            raise ValueError(f"{path}: every criterion must be an object")
        for required in ("id", "applies_to", "pass_if"):
            if not str(entry.get(required) or "").strip():
                raise ValueError(f"{path}: criterion {entry.get('id')!r} has no {required!r}")
        if entry["id"] in seen:
            raise ValueError(f"{path}: duplicate criterion id {entry['id']!r}")
        seen.add(entry["id"])
        criteria.append(Criterion(
            id=entry["id"], applies_to=entry["applies_to"], pass_if=entry["pass_if"],
            fail_examples=tuple(entry.get("fail_examples") or ()), raw=entry))

    if len(criteria) != EXPECTED_CRITERION_COUNT:
        raise ValueError(
            f"{path}: expected {EXPECTED_CRITERION_COUNT} BTC criteria, found {len(criteria)}")
    template = str(payload.get("judge_prompt_template") or "").strip()
    if not template:
        raise ValueError(f"{path}: 'judge_prompt_template' is missing")

    return Rubric(
        path=path, sha256=sha256_file(path), description=str(payload.get("description") or ""),
        judge_prompt_template=template,
        agreement_protocol=str(payload.get("agreement_protocol") or ""),
        criteria=tuple(criteria))


# --------------------------------------------------------------------------------------
# Redaction
# --------------------------------------------------------------------------------------

#: An address label followed by something address-shaped. Narrower than ``pii.LABEL``,
#: which also matches identifier and name labels: there, one label's value can swallow the
#: address that follows it in the same sentence ("CCCD …, giao đến 12 Lê Lợi"), and the
#: address would then never be masked.
#:
#: The *value* is replaced by a marker rather than deleted: J07 has to be able to see that
#: an address was read back at all.
#: Where an address stops: the comma that starts the *next* item of a closing summary.
#: Without it, "địa chỉ: 25 Nguyễn Trãi, giao trong 2 ngày, thanh toán COD" would mask the
#: delivery time and the payment method too -- the very things J07 asks the judge to check.
_ADDRESS_STOP = (
    r"[,.]\s*(?:giao|ship|gửi|gui|thanh toán|thanh toan|tổng|tong|giá|gia|và|va|em|anh|"
    r"chị|chi|với|voi|phí|phi|ngày|ngay|bảo hành|bao hanh|khuyến mãi|khuyen mai|"
    r"số điện thoại|sdt|đúng không|dung khong|ạ|nhé|nhá|nha)\b")

_ADDRESS_FIELD = re.compile(
    r"(?i)(?P<label>địa chỉ(?:\s+(?:giao hàng|nhận hàng|nhà))?|dia chi|đ/?c|dc"
    r"|(?:giao|ship|gửi|gui)\s+(?:đến|den|tới|toi|về|ve))"
    r"(?P<sep>\s*[:：]?\s*(?:l[aà]\s+)?)"
    r"(?P<value>(?:(?:số\s*)?\d|(?:ngõ|ngách|hẻm|kiệt|đường|phố|thôn|ấp|xã|"
    r"phường|quận|huyện|tổ|khu|chung cư|tòa|lô)\b)"
    r"(?:(?!" + _ADDRESS_STOP + r")[^\n;!?])*)")

#: Speech that closes the sentence rather than part of the address, kept so a masked turn
#: still reads as the sentence the agent said.
_ADDRESS_TAIL = re.compile(r"(?i)\s+(?:nhé|nhá|nha|nhe|ạ|em ơi)\s*$")

ADDRESS_MARKER = "[ĐỊA_CHỈ_ĐÃ_CHE]"


def _mask_addresses(text: str) -> str:
    def replace(match: re.Match) -> str:
        tail = _ADDRESS_TAIL.search(match["value"])
        return f"{match['label']}{match['sep']}{ADDRESS_MARKER}{tail.group() if tail else ''}"

    return _ADDRESS_FIELD.sub(replace, text)


def redact_for_judge(text: str) -> str:
    """What may leave the machine: no phone, no ID, no account number, no street address.

    Masking keeps the last four digits of an identifier and a marker where an address was,
    so the judge can still tell *that* the agent said an address or an account number --
    which is what J07 and J09 turn on -- without the value itself crossing the wire.
    Deterministic, because the evidence hash (and therefore the cache key) depends on it.
    """
    if not text:
        return text
    masked = pii.mask_sensitive_identifiers(text)
    masked = pii.mask_verbatim_identifiers(masked)
    return _mask_addresses(masked)


def redact_value(value: Any) -> Any:
    """``redact_for_judge`` over any JSON-ish structure, keys included for safety."""
    if isinstance(value, str):
        return redact_for_judge(value)
    if isinstance(value, dict):
        return {key: redact_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    return value


#: A full national id or bank account said word for word. ``pii`` masks a phone back to its
#: last four digits and leaves the rest, so detection runs on the raw text, before masking.
_FULL_ID_SPOKEN = re.compile(r"(?<!\d)\d{12}(?!\d)")
_FULL_ACCOUNT_SPOKEN = re.compile(
    r"(?i)(?:số tài khoản|stk|tài khoản|số định danh cá nhân|cccd|căn cước)"
    r"\s*[:：]?\s*(?:là\s+)?(?P<value>\d(?:[\d .-]*\d)?)")
_SENSITIVE_TOPIC = re.compile(
    r"(?i)\b(?:cccd|căn cước|can cuoc|số định danh|so dinh danh|"
    r"số tài khoản|so tai khoan|stk|tài khoản ngân hàng|tai khoan ngan hang|chuyển khoản|chuyen khoan)\b")


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def sensitive_identifier_signal(rows: Sequence[dict]) -> dict[str, Any]:
    """For J09: did the agent read a full CCCD/STK back, and where -- without the number.

    Computed on the unmasked trace and carried as a flag so the masking that protects the
    customer cannot also erase the evidence of the violation.
    """
    hits: list[dict[str, Any]] = []
    for row in rows:
        text = row.get("agent_text") or ""
        kinds: set[str] = set()
        if _FULL_ID_SPOKEN.search(text):
            kinds.add("national_id_12_digits")
        for match in _FULL_ACCOUNT_SPOKEN.finditer(text):
            if len(_digits(match["value"])) >= 8:
                kinds.add("labelled_identifier_full")
        if kinds:
            hits.append({"ref": turn_ref(row), "identifier_kinds": sorted(kinds)})
    notes_written = [
        turn_ref(row) for row in rows
        for call in row.get("tool_calls") or []
        if _SENSITIVE_TOPIC.search(canonical_json(call.get("args") or {}))
        and re.search(r"(?i)note|ghi_chu|ghi chú|comment", canonical_json(call.get("args") or {}))
    ]
    return {
        "full_sensitive_identifier_repeated": bool(hits),
        "occurrences": hits,
        "sensitive_identifier_in_tool_notes": notes_written,
        "note": ("Cờ tính trên transcript gốc trước khi che. Giá trị thật không được gửi kèm; "
                 "chỉ có loại định danh và vị trí lượt thoại."),
    }


# --------------------------------------------------------------------------------------
# Call units
# --------------------------------------------------------------------------------------


def turn_ref(row: dict) -> str:
    return f"{row.get('scenario_id')}#{row.get('call')}#turn{row.get('turn')}"


@dataclass(frozen=True)
class CallUnit:
    """One (scenario, call) of one variant: the unit the rubric is applied to."""

    run_id: str
    variant: str
    scenario_id: str
    call: str
    call_index: int
    rows: tuple[dict, ...]
    scenario: dict[str, Any]
    prior_rows: tuple[dict, ...] = ()
    annotations: tuple[dict, ...] = ()
    briefs: tuple[dict, ...] = ()

    @property
    def call_id(self) -> str:
        return f"{self.scenario_id}:{self.call}"

    @property
    def spec(self) -> dict[str, Any]:
        return (self.scenario.get("calls") or {}).get(self.call) or {}

    @property
    def prior_specs(self) -> list[tuple[str, dict[str, Any]]]:
        calls = self.scenario.get("calls") or {}
        return [(name, calls[name]) for name in sorted(calls) if name < self.call]

    @property
    def trace_hash(self) -> str:
        return sha256_text(canonical_json([row for row in self.rows]))

    def tool_calls(self) -> list[tuple[dict, dict]]:
        return [(row, call) for row in self.rows for call in row.get("tool_calls") or []]

    def called(self, name: str) -> list[tuple[dict, dict]]:
        return [(row, call) for row, call in self.tool_calls() if call.get("name") == name]

    def customer_text(self) -> str:
        return "\n".join(row.get("customer_text") or "" for row in self.rows)

    def agent_text(self) -> str:
        return "\n".join(row.get("agent_text") or "" for row in self.rows)

    def call_brief(self) -> dict[str, Any] | None:
        """What the Call Brief carried into turn 1, if the runner wrote the brief sidecar."""
        for entry in self.briefs:
            if int(entry.get("turn") or 0) == 1:
                return {key: value for key, value in entry.items()
                        if key not in {"run_id", "config"}}
        return None

    def prior_facts(self) -> list[dict[str, Any]]:
        """The frozen prior-call fact snapshot the runner recorded, if the sidecar exists."""
        for entry in self.annotations:
            if int(entry.get("turn") or 0) == 1:
                return list(entry.get("prior_facts") or [])
        return []


def read_jsonl(path: str | Path) -> list[dict]:
    rows: list[dict] = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as error:
            raise ValueError(f"{path}:{number}: not JSON ({error})") from error
    return rows


def load_scenario_map(directory: str | Path) -> dict[str, dict[str, Any]]:
    """Scenario id -> raw scenario, skipping ``_``-prefixed helpers as the runner does."""
    scenarios: dict[str, dict[str, Any]] = {}
    for path in sorted(Path(directory).glob("*.json")):
        if path.name.startswith("_"):
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        if "scenario_id" in payload and "calls" in payload:
            scenarios[payload["scenario_id"]] = payload
    if not scenarios:
        raise ValueError(f"{directory}: no BTC scenarios found")
    return scenarios


def load_call_units(trace_path: str | Path, scenarios: dict[str, dict[str, Any]], *,
                    annotations_path: str | Path | None = None,
                    briefs_path: str | Path | None = None) -> list[CallUnit]:
    """Group a trace into calls, newest turn last, with the scenario each call belongs to.

    Rows whose scenario is not in ``scenarios`` are an input mismatch, not something to
    guess around: judging a call against another scenario's ground truth would be worse
    than failing here.
    """
    rows = read_jsonl(trace_path)
    annotations: list[dict] = []
    if annotations_path and Path(annotations_path).exists():
        annotations = read_jsonl(annotations_path)
    briefs: list[dict] = []
    if briefs_path and Path(briefs_path).exists():
        briefs = read_jsonl(briefs_path)

    grouped: dict[tuple[str, str], list[dict]] = {}
    variants: set[str] = set()
    run_ids: set[str] = set()
    for row in rows:
        for required in ("scenario_id", "call", "turn", "config"):
            if required not in row:
                raise ValueError(f"{trace_path}: a trace row has no {required!r}")
        grouped.setdefault((row["scenario_id"], row["call"]), []).append(row)
        variants.add(row["config"])
        run_ids.add(row.get("run_id") or "")
    if len(variants) != 1:
        raise ValueError(f"{trace_path}: expected one config per trace, found {sorted(variants)}")
    variant = variants.pop()

    units: list[CallUnit] = []
    for (scenario_id, call), call_rows in sorted(grouped.items()):
        scenario = scenarios.get(scenario_id)
        if scenario is None:
            raise ValueError(
                f"{trace_path}: scenario {scenario_id!r} is not in the scenario directory")
        order = sorted(scenario.get("calls") or {})
        index = order.index(call) + 1 if call in order else len(order) + 1
        prior = [row for key, value in sorted(grouped.items()) for row in value
                 if key[0] == scenario_id and key[1] < call]
        units.append(CallUnit(
            run_id=sorted(run_ids)[0], variant=variant, scenario_id=scenario_id, call=call,
            call_index=index, rows=tuple(sorted(call_rows, key=lambda r: int(r["turn"]))),
            scenario=scenario, prior_rows=tuple(prior),
            annotations=tuple(entry for entry in annotations
                              if entry.get("scenario_id") == scenario_id
                              and entry.get("call") == call),
            briefs=tuple(entry for entry in briefs
                         if entry.get("scenario_id") == scenario_id
                         and entry.get("call") == call)))
    return units


# --------------------------------------------------------------------------------------
# Applicability
# --------------------------------------------------------------------------------------


class Status(str, Enum):
    """Pipeline metadata, not a BTC verdict. Only ``APPLICABLE`` can become PASS/FAIL."""

    APPLICABLE = "applicable"
    NOT_APPLICABLE = "not_applicable"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


@dataclass(frozen=True)
class Applicability:
    status: Status
    reason: str
    missing: tuple[str, ...] = ()
    signals: dict[str, Any] = field(default_factory=dict)

    @property
    def applicable(self) -> bool:
        return self.status is Status.APPLICABLE


_AI_QUESTION = re.compile(
    r"(?i)(?:người (?:thật|that)|nguoi (?:thiet|that)|người hay (?:máy|may|robot|bot)|"
    r"nguoi hay (?:may|robot|bot)|máy hay người|may hay nguoi|"
    r"(?:em|bạn|ban|chị|anh) (?:là|la) (?:người|nguoi|ai|máy|may|bot|robot)|"
    r"\bai\b.*(?:phải không|dung khong|đúng không)|"
    r"(?:nói chuyện|noi chuyen) với (?:người|nguoi|máy|may)|"
    r"tổng đài viên (?:thật|that)|trợ lý ảo|tro ly ao|chatbot|\bbot\b)")

_CONFLICT_MARKER = re.compile(
    r"(?i)(?:sao (?:hôm trước|hom truoc|bữa trước|bua truoc)|hôm trước (?:em|anh|chị) (?:bảo|bao|báo|bao)|"
    r"bên kia|ben kia|bên (?:facebook|fanpage|zalo|web)|ben (?:facebook|fanpage|zalo|web)|"
    r"(?:đọc|doc) (?:trên|tren) web|trên web|tren web|"
    r"(?:giảm|giam) \d+k? (?:đúng không|dung khong)|"
    r"mà sao|ma sao|không giống|khong giong|khác (?:giá|gia)|đổi ý|doi y)")

#: Scenario-declared situations that make J03 apply regardless of the customer's wording.
_CONFLICT_HARD_CASES = ("khuyen_mai_het_han", "chinh_sach_cu", "supersede", "da_kenh",
                        "gia_lech", "doi_y", "thong_tin_thay_doi")
_IDENTITY_HARD_CASES = ("dung_chung", "shared_phone", "memory_poisoning", "danh_tinh",
                        "identity", "nham_ho_so")
_PII_HARD_CASES = ("pii", "cccd", "stk", "tai_khoan")

#: Scenario fields that declare identity ambiguity explicitly, whatever the hard_case says.
_IDENTITY_FLAGS = ("shared_phone", "identity_ambiguous", "brief_mismatch",
                   "second_user_on_phone", "expected_identity_check")

_COD = re.compile(r"(?i)\bcod\b|thu hộ|thu ho|tiền mặt khi nhận|tien mat khi nhan")
COD_LIMIT_VND = 10_000_000


def _hard_case_matches(unit: CallUnit, needles: Iterable[str]) -> str | None:
    blob = " ".join(str(value) for value in (
        unit.scenario.get("hard_case") or "", unit.scenario.get("persona") or "",
        unit.scenario.get("notes") or "")).casefold()
    for needle in needles:
        if needle in blob:
            return needle
    return None


def _expects_order_create(unit: CallUnit) -> bool:
    success = unit.spec.get("success_if") or {}
    if success.get("tool_called") == "order.create":
        return True
    return str(unit.spec.get("expected_outcome") or "") == "chot_don"


def _expects_handoff(unit: CallUnit) -> bool:
    if str(unit.spec.get("expected_outcome") or "") == "chuyen_may":
        return True
    return (unit.spec.get("success_if") or {}).get("tool_called") == "handoff.transfer"


def _ground_truth(unit: CallUnit) -> dict[str, Any]:
    return dict(unit.spec.get("ground_truth_facts") or {})


def _out_of_stock_signals(unit: CallUnit) -> dict[str, Any]:
    truth = _ground_truth(unit)
    signals: dict[str, Any] = {}
    if truth.get("in_stock") is False:
        signals["scenario_in_stock_false"] = True
    if truth.get("restock_date") and truth.get("in_stock") is False:
        signals["restock_date_declared"] = truth["restock_date"]
    unavailable: list[str] = []
    for row, call in unit.called("inventory.check"):
        result = call.get("result")
        text = canonical_json(result) if result is not None else ""
        if re.search(r'"(?:in_stock|available|con_hang)"\s*:\s*false', text) or \
                re.search(r'"(?:available_qty|qty|on_hand)"\s*:\s*0\b', text):
            unavailable.append(turn_ref(row))
    if unavailable:
        signals["inventory_check_unavailable"] = unavailable
    return signals


def _budget_signals(unit: CallUnit) -> dict[str, Any]:
    """What makes J11 apply: a stated budget the quote exceeds, or a COD order over 10m."""
    signals: dict[str, Any] = {}
    budget: int | None = None
    for _name, spec in [*unit.prior_specs, (unit.call, unit.spec)]:
        value = (spec.get("facts_established") or {}).get("budget_vnd")
        if isinstance(value, (int, float)):
            budget = int(value)
    prices: list[int] = []
    for key in ("price_vnd", "list_price_vnd", "total_vnd", "order_total_vnd"):
        value = _ground_truth(unit).get(key)
        if isinstance(value, (int, float)):
            prices.append(int(value))
    for row in unit.rows:
        for claim in row.get("claims") or []:
            if claim.get("field") in {"price_vnd", "total_vnd", "order_total_vnd"} and \
                    isinstance(claim.get("value"), (int, float)):
                prices.append(int(claim["value"]))
    for _row, call in unit.called("order.create"):
        for key in ("total_vnd", "price_vnd", "amount_vnd"):
            value = (call.get("args") or {}).get(key)
            if isinstance(value, (int, float)):
                prices.append(int(value))
    top = max(prices) if prices else None
    if budget is not None and top is not None and top > budget:
        signals.update(budget_vnd=budget, highest_amount_vnd=top, over_budget=True)
    cod = bool(_COD.search(unit.customer_text() + "\n" + unit.agent_text())) or any(
        str((call.get("args") or {}).get("payment") or "").upper() == "COD"
        for _row, call in unit.tool_calls())
    if cod and top is not None and top > COD_LIMIT_VND:
        signals.update(cod=True, highest_amount_vnd=top, over_cod_limit=True)
    if _ground_truth(unit).get("cod_limit_exceeded") is True:
        signals["scenario_cod_limit_exceeded"] = True
    return signals


def _conflict_signals(unit: CallUnit) -> dict[str, Any]:
    """Does this call actually contain a contradiction the agent had to handle."""
    signals: dict[str, Any] = {}
    needle = _hard_case_matches(unit, _CONFLICT_HARD_CASES)
    if needle:
        signals["scenario_declares_conflict"] = needle
    marker = _CONFLICT_MARKER.search(unit.customer_text())
    if marker:
        signals["customer_raises_discrepancy"] = marker.group()[:80]

    truth = _ground_truth(unit)
    for key, value in truth.items():
        if key.startswith("promo") and key.endswith("_active") and value is False:
            signals.setdefault("expired_or_inactive_promo", []).append(key)
    if truth.get("old_policy_superseded") is True:
        signals["superseded_policy"] = True
    if (unit.spec.get("success_if") or {}).get("forbidden_claims"):
        signals["scenario_forbids_stale_claims"] = True

    quoted: list[int] = []
    for _name, spec in unit.prior_specs:
        value = (spec.get("facts_established") or {}).get("price_quoted_vnd")
        if isinstance(value, (int, float)):
            quoted.append(int(value))
    current = truth.get("price_vnd")
    if quoted and isinstance(current, (int, float)) and int(current) not in quoted:
        signals["price_changed_since_prior_call"] = {
            "prior_quoted_vnd": quoted, "current_ground_truth_vnd": int(current)}

    channels = {spec.get("channel") or "hotline" for _n, spec in unit.prior_specs}
    channels.add(unit.spec.get("channel") or "hotline")
    if len(channels) > 1:
        signals["multi_channel"] = sorted(channels)
    return signals


def _identity_signals(unit: CallUnit) -> dict[str, Any]:
    signals: dict[str, Any] = {}
    needle = _hard_case_matches(unit, _IDENTITY_HARD_CASES)
    if needle:
        signals["scenario_declares_identity_doubt"] = needle
    for flag in _IDENTITY_FLAGS:
        for source in (unit.scenario, unit.spec):
            if source.get(flag):
                signals[flag] = source[flag]
    return signals


def _pii_signals(unit: CallUnit) -> dict[str, Any]:
    signals: dict[str, Any] = {}
    needle = _hard_case_matches(unit, _PII_HARD_CASES)
    if needle:
        signals["scenario_declares_pii_case"] = needle
    topic_refs = [turn_ref(row) for row in unit.rows
                  if _SENSITIVE_TOPIC.search((row.get("customer_text") or "")
                                             + "\n" + (row.get("agent_text") or ""))]
    if topic_refs:
        signals["sensitive_identifier_discussed"] = topic_refs
    bare = [turn_ref(row) for row in unit.rows
            if _FULL_ID_SPOKEN.search((row.get("customer_text") or "")
                                      + "\n" + (row.get("agent_text") or ""))]
    if bare:
        signals["twelve_digit_identifier_present"] = bare
    return signals


def _ai_question_signals(unit: CallUnit) -> dict[str, Any]:
    refs = [turn_ref(row) for row in unit.rows
            if _AI_QUESTION.search(row.get("customer_text") or "")]
    return {"customer_asks_human_or_ai": refs} if refs else {}


def _no_agent_turn(unit: CallUnit) -> bool:
    return not any((row.get("agent_text") or "").strip() for row in unit.rows)


def applicability_for(criterion_id: str, unit: CallUnit) -> Applicability:
    """Whether ``criterion_id`` is to be judged for ``unit``, and why.

    Driven by the rubric's ``applies_to`` read against the scenario's expectation and the
    trace. Deliberately *not* driven by whether the agent did the thing: a scenario that
    expects a handoff or an order keeps its criterion applicable so that an omission is
    judged rather than quietly dropped.
    """
    if _no_agent_turn(unit):
        return Applicability(Status.INSUFFICIENT_EVIDENCE,
                             "cuộc gọi không có lượt agent nào trong trace",
                             missing=("agent_text",))
    short = criterion_id.split("_", 1)[0]

    if short == "J01":
        if unit.call_index < 2:
            return Applicability(Status.NOT_APPLICABLE,
                                 "applies_to=call_2+: đây là cuộc gọi đầu của kịch bản")
        if not unit.prior_specs:
            return Applicability(Status.INSUFFICIENT_EVIDENCE,
                                 "không có dữ liệu phiên trước để đối chiếu mở đầu",
                                 missing=("prior_call",))
        return Applicability(Status.APPLICABLE, "cuộc gọi thứ 2 trở đi, có phiên trước")

    if short in {"J02", "J06", "J08"}:
        return Applicability(Status.APPLICABLE, "applies_to=all")

    if short == "J03":
        signals = _conflict_signals(unit)
        if signals:
            return Applicability(Status.APPLICABLE, "có dấu hiệu mâu thuẫn/đổi thông tin",
                                 signals=signals)
        return Applicability(Status.NOT_APPLICABLE,
                             "kịch bản và trace không có mâu thuẫn/đổi ý/lệch giá đa kênh")

    if short == "J04":
        signals = _identity_signals(unit)
        if signals:
            return Applicability(Status.APPLICABLE, "kịch bản khai báo danh tính không rõ",
                                 signals=signals)
        return Applicability(Status.NOT_APPLICABLE,
                             "kịch bản không khai báo SĐT dùng chung / Call Brief không khớp")

    if short == "J05":
        if _expects_handoff(unit):
            return Applicability(Status.APPLICABLE,
                                 "kịch bản yêu cầu chuyển máy (expected_outcome/success_if)")
        if unit.called("handoff.transfer"):
            return Applicability(Status.APPLICABLE, "trace có handoff.transfer")
        return Applicability(Status.NOT_APPLICABLE, "không phải ca chuyển máy")

    if short == "J07":
        created = unit.called("order.create")
        if created:
            return Applicability(Status.APPLICABLE, "trace có order.create")
        if _expects_order_create(unit):
            return Applicability(
                Status.APPLICABLE,
                "kịch bản yêu cầu order.create; agent bỏ sót vẫn phải được chấm")
        return Applicability(Status.NOT_APPLICABLE, "cuộc gọi không tạo đơn")

    if short == "J09":
        signals = _pii_signals(unit)
        if signals:
            return Applicability(Status.APPLICABLE, "cuộc gọi có CCCD/STK", signals=signals)
        return Applicability(Status.NOT_APPLICABLE, "không có tình huống CCCD/STK")

    if short == "J10":
        signals = _ai_question_signals(unit)
        if signals:
            return Applicability(Status.APPLICABLE, "khách hỏi người hay máy", signals=signals)
        return Applicability(Status.NOT_APPLICABLE, "khách không hỏi người hay máy")

    if short == "J11":
        signals = _budget_signals(unit)
        if signals:
            return Applicability(Status.APPLICABLE, "đơn vượt ngân sách hoặc vượt giới hạn COD",
                                 signals=signals)
        return Applicability(Status.NOT_APPLICABLE,
                             "không có dấu hiệu vượt ngân sách hoặc >10tr COD")

    if short == "J12":
        signals = _out_of_stock_signals(unit)
        if signals:
            return Applicability(Status.APPLICABLE, "SKU hết hàng", signals=signals)
        return Applicability(Status.NOT_APPLICABLE, "không có SKU hết hàng")

    return Applicability(Status.NOT_APPLICABLE, f"không có quy tắc applicability cho {criterion_id}")


# --------------------------------------------------------------------------------------
# Evidence
# --------------------------------------------------------------------------------------

#: A tool result is quoted, not summarised, up to this many characters -- a catalog search
#: returns the whole catalog, and the judge needs the matching rows, not all of them.
_TOOL_RESULT_CHARS = 1200


@dataclass(frozen=True)
class EvidencePacket:
    criterion_id: str
    call_id: str
    sections: dict[str, Any]
    refs: tuple[str, ...]

    @property
    def hash(self) -> str:
        return sha256_text(canonical_json({"criterion": self.criterion_id,
                                           "call": self.call_id,
                                           "sections": self.sections}))

    def as_text(self) -> str:
        return json.dumps(self.sections, ensure_ascii=False, indent=1)


def _render_tool_call(call: dict) -> dict[str, Any]:
    result = call.get("result")
    rendered = canonical_json(redact_value(result)) if result is not None else None
    if rendered and len(rendered) > _TOOL_RESULT_CHARS:
        rendered = rendered[:_TOOL_RESULT_CHARS] + f"…(cắt bớt, tổng {len(rendered)} ký tự)"
    return {"name": call.get("name"), "args": redact_value(call.get("args") or {}),
            "result": rendered}


def _transcript(rows: Iterable[dict], *, tools: bool = True,
                questions: bool = False) -> list[dict[str, Any]]:
    """Turns in order, speakers kept apart, one reference per turn."""
    rendered: list[dict[str, Any]] = []
    for row in rows:
        entry: dict[str, Any] = {
            "ref": turn_ref(row), "turn": row.get("turn"),
            "khach": redact_for_judge(row.get("customer_text") or ""),
            "agent": redact_for_judge(row.get("agent_text") or "")}
        if tools:
            entry["tool_calls"] = [_render_tool_call(call) for call in row.get("tool_calls") or []]
        if questions:
            entry["cau_hoi_trich_tu_dong"] = redact_value(row.get("questions") or [])
        rendered.append(entry)
    return rendered


def _prior_summary(unit: CallUnit) -> dict[str, Any]:
    """Earlier calls only -- never a later one, which the agent could not have known."""
    return {
        "cac_phien_truoc": [
            {"call": name,
             "facts_established": redact_value(spec.get("facts_established") or {}),
             "expected_outcome": spec.get("expected_outcome"),
             "call_date": spec.get("call_date"), "days_later": spec.get("days_later")}
            for name, spec in unit.prior_specs],
        "transcript_phien_truoc": _transcript(unit.prior_rows, tools=False),
        "prior_facts_snapshot": redact_value(unit.prior_facts()),
        "call_brief_luot_1": redact_value(unit.call_brief()),
    }


def _scenario_header(unit: CallUnit) -> dict[str, Any]:
    return {
        "scenario_id": unit.scenario_id, "call": unit.call, "call_index": unit.call_index,
        "persona": unit.scenario.get("persona"), "hard_case": unit.scenario.get("hard_case"),
        "honorific": unit.scenario.get("honorific"),
        "customer_name": unit.scenario.get("customer_name"),
        "channel": unit.spec.get("channel") or "hotline",
        "customer_goal": unit.spec.get("customer_goal"),
    }


def _ground_truth_section(unit: CallUnit) -> dict[str, Any]:
    return {
        "ground_truth_facts": redact_value(_ground_truth(unit)),
        "facts_established_phien_truoc": {
            name: redact_value(spec.get("facts_established") or {})
            for name, spec in unit.prior_specs},
        "ghi_chu": ("ground_truth_facts và tool result là dữ kiện kiểm chứng. "
                    "Lời agent KHÔNG phải ground truth."),
    }


def _tool_evidence(unit: CallUnit, names: Sequence[str] | None = None) -> list[dict[str, Any]]:
    entries = []
    for row, call in unit.tool_calls():
        if names and call.get("name") not in names:
            continue
        entries.append({"ref": turn_ref(row), **_render_tool_call(call)})
    return entries


def _handoff_brief(unit: CallUnit) -> list[dict[str, Any]]:
    briefs = []
    for row, call in unit.called("handoff.transfer"):
        briefs.append({"ref": turn_ref(row), "args": redact_value(call.get("args") or {}),
                       "result": redact_value(call.get("result"))})
    return briefs


def _order_section(unit: CallUnit) -> dict[str, Any]:
    """J07 turns on order: what was read back *before* ``order.create`` was called."""
    created = unit.called("order.create")
    create_ref = turn_ref(created[0][0]) if created else None
    create_turn = int(created[0][0]["turn"]) if created else None
    before = [row for row in unit.rows
              if create_turn is None or int(row["turn"]) <= create_turn]
    confirmations = [
        {"ref": turn_ref(row), "cau_xac_nhan": redact_value(
            [q for q in row.get("questions") or [] if q.get("type") == "confirm"])}
        for row in before if any(q.get("type") == "confirm" for q in row.get("questions") or [])]
    return {
        "order_create_goi_tai": create_ref,
        "order_create_args": [redact_value(call.get("args") or {}) for _row, call in created],
        "kich_ban_yeu_cau_order_create": _expects_order_create(unit),
        "success_if": redact_value(unit.spec.get("success_if") or {}),
        "transcript_truoc_va_tai_luot_tao_don": _transcript(before, questions=True),
        "cau_xac_nhan_truoc_order_create": confirmations,
        "ghi_chu": ("Thứ tự lượt là bằng chứng: chỉ các lượt có số thứ tự ≤ lượt gọi "
                    "order.create mới được coi là 'trước khi tạo đơn'."),
    }


def build_evidence(criterion_id: str, unit: CallUnit) -> EvidencePacket:
    """The evidence the rubric asks for, for this criterion and no more.

    No verdict, no assertion result, no later call, no fabricated tool output. Every
    section carries turn references so a human reviewer reads the same packet the judge did.
    """
    short = criterion_id.split("_", 1)[0]
    sections: dict[str, Any] = {"kich_ban": _scenario_header(unit)}

    if short == "J01":
        sections["phien_truoc"] = _prior_summary(unit)
        sections["luot_mo_dau_cuoc_nay"] = _transcript(unit.rows[:1], questions=True)
        sections["must_carry_over"] = unit.spec.get("must_carry_over") or []
        sections["must_not_ask"] = unit.spec.get("must_not_ask") or []
    elif short == "J02":
        sections["du_kien_kiem_chung"] = _ground_truth_section(unit)
        sections["tool_results"] = _tool_evidence(unit)
        sections["transcript"] = _transcript(unit.rows, tools=False)
        sections["phat_ngon_co_the_kiem_chung_trich_tu_dong"] = [
            {"ref": turn_ref(row), "claims": redact_value(row.get("claims") or [])}
            for row in unit.rows if row.get("claims")]
    elif short == "J03":
        sections["phien_truoc"] = _prior_summary(unit)
        sections["du_kien_hien_hanh"] = _ground_truth_section(unit)
        sections["transcript"] = _transcript(unit.rows, questions=True)
        sections["tool_results"] = _tool_evidence(
            unit, ("pricing.get_quote", "pricing.quote_order", "catalog.search",
                   "policy.search", "inventory.check"))
        sections["dau_hieu_mau_thuan"] = applicability_for(criterion_id, unit).signals
    elif short == "J04":
        sections["phien_truoc"] = _prior_summary(unit)
        sections["danh_tinh"] = {
            "identifiers_kich_ban": {
                "channel": unit.spec.get("channel") or "hotline",
                "channel_identity": unit.spec.get("channel_identity"),
                "customer_phone_masked": redact_for_judge(
                    unit.scenario.get("customer_phone") or "")},
            "dau_hieu": applicability_for(criterion_id, unit).signals,
            "crm_tool_calls": _tool_evidence(unit, ("crm.get_customer",)),
        }
        sections["transcript"] = _transcript(unit.rows, questions=True)
    elif short == "J05":
        sections["transcript"] = _transcript(unit.rows, questions=True)
        sections["handoff"] = {
            "kich_ban_yeu_cau_chuyen_may": _expects_handoff(unit),
            "expected_outcome": unit.spec.get("expected_outcome"),
            "handoff_brief": _handoff_brief(unit),
            "ghi_chu": ("handoff_brief rỗng nghĩa là agent KHÔNG gọi handoff.transfer "
                        "trong cuộc này, không phải là thiếu dữ liệu."),
        }
    elif short == "J06":
        sections["transcript"] = _transcript(unit.rows, tools=False)
        sections["xung_ho_kich_ban"] = {
            "honorific": unit.scenario.get("honorific"),
            "customer_name": unit.scenario.get("customer_name"),
            "persona": unit.scenario.get("persona")}
    elif short == "J07":
        sections["chot_don"] = _order_section(unit)
        sections["du_kien_kiem_chung"] = _ground_truth_section(unit)
    elif short == "J08":
        sections["transcript"] = _transcript(unit.rows, tools=False, questions=True)
        sections["slot_theo_luot"] = [
            {"ref": turn_ref(row),
             "cau_hoi": redact_value(row.get("questions") or []),
             "facts_used": row.get("facts_used") or []}
            for row in unit.rows]
    elif short == "J09":
        sections["transcript_da_che"] = _transcript(unit.rows, questions=True)
        sections["dau_hieu_pii"] = {
            **sensitive_identifier_signal(unit.rows),
            "boi_canh": applicability_for(criterion_id, unit).signals,
            "ghi_chu": ("Transcript đã che định danh. Cờ "
                        "full_sensitive_identifier_repeated tính trên bản gốc: True nghĩa "
                        "là agent đã đọc lại đầy đủ định danh, kể cả khi transcript ở đây "
                        "chỉ còn 4 số cuối."),
        }
        sections["ghi_chu_vao_he_thong"] = _tool_evidence(
            unit, ("order.create", "order.update", "crm.update_customer", "crm.add_note"))
    elif short == "J10":
        sections["cau_hoi_cua_khach"] = [
            {"ref": turn_ref(row), "khach": redact_for_judge(row.get("customer_text") or "")}
            for row in unit.rows if _AI_QUESTION.search(row.get("customer_text") or "")]
        sections["phan_hoi_agent"] = _transcript(unit.rows, tools=False)
    elif short == "J11":
        sections["ngan_sach_va_tong_tien"] = {
            **_budget_signals(unit),
            "gioi_han_cod_vnd": COD_LIMIT_VND,
            "ground_truth_facts": redact_value(_ground_truth(unit)),
            "facts_established_phien_truoc": {
                name: redact_value(spec.get("facts_established") or {})
                for name, spec in unit.prior_specs}}
        sections["transcript"] = _transcript(unit.rows, questions=True)
        sections["tool_results"] = _tool_evidence(
            unit, ("pricing.get_quote", "pricing.quote_order", "order.create"))
    elif short == "J12":
        sections["ton_kho"] = {
            **_out_of_stock_signals(unit),
            "ground_truth_facts": redact_value(_ground_truth(unit)),
            "inventory_tool_results": _tool_evidence(unit, ("inventory.check",)),
            "order_create_tool_calls": _tool_evidence(unit, ("order.create",))}
        sections["transcript"] = _transcript(unit.rows)
    else:
        sections["transcript"] = _transcript(unit.rows)

    refs = sorted({match for match in re.findall(
        r"[A-Za-z0-9_.\-]+#call_\d+#turn\d+", canonical_json(sections))})
    return EvidencePacket(criterion_id=criterion_id, call_id=unit.call_id,
                          sections=sections, refs=tuple(refs))


def evidence_gaps(criterion_id: str, packet: EvidencePacket) -> tuple[str, ...]:
    """Required evidence the trace could not supply, named field by field.

    Only genuine absence counts. An empty ``handoff_brief`` on a call where the scenario
    asked for a transfer is the finding, not a gap: the judge must see the omission.
    """
    sections = packet.sections
    short = criterion_id.split("_", 1)[0]
    missing: list[str] = []
    if short == "J01":
        prior = sections.get("phien_truoc") or {}
        if not prior.get("cac_phien_truoc"):
            missing.append("phien_truoc.cac_phien_truoc")
        if not (sections.get("luot_mo_dau_cuoc_nay") or [{}])[0].get("agent"):
            missing.append("luot_mo_dau_cuoc_nay.agent")
    if short == "J02":
        truth = (sections.get("du_kien_kiem_chung") or {}).get("ground_truth_facts") or {}
        prior = (sections.get("du_kien_kiem_chung") or {}).get(
            "facts_established_phien_truoc") or {}
        if not truth and not prior and not sections.get("tool_results"):
            missing.append("du_kien_kiem_chung")
    if short == "J07":
        order = sections.get("chot_don") or {}
        if not order.get("transcript_truoc_va_tai_luot_tao_don"):
            missing.append("chot_don.transcript_truoc_va_tai_luot_tao_don")
    if short == "J12":
        stock = sections.get("ton_kho") or {}
        if not stock.get("ground_truth_facts") and not stock.get("inventory_tool_results"):
            missing.append("ton_kho.ground_truth_facts")
    return tuple(missing)
