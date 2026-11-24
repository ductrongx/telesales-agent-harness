"""Bring the team's ``seed_history`` to the organisers' format.

The organisers (BTC answers, part 2, question 2) give each earlier session as ``session_id``,
``date``, ``channel``, ``summary``, ``outcome`` and, optionally, ``facts``: the facts already
extracted from it, each with the date it was recorded (``as_of``). The hidden set has both forms:
a session with facts, and one with none, whose facts the system must read out of the summary.

This script rewrites the seed sessions of the team's test sets that way. For each seed session it
reads the real transcript the session was generated from and asks the project's own model helper
for (a) the summary a CRM clerk would write and (b) the facts the customer stated. A fact is kept
only when the quote the model gives as its evidence appears word for word in what the customer
said, and its value passes the same normalisers perception uses. About half of the sessions keep
``facts`` (the rest get an empty or absent list and a summary that carries the facts instead);
which half is decided by a hash of the session id, so a re-run changes nothing.

    uv run python scripts/dataset/add_seed_facts.py \
        --scenarios dataset/generated/test_set/public --scenarios dataset/generated/test_set/private

Nothing is written without ``--write``; the model's answers are cached in ``--cache`` so a
second run, or one after a failure, does not ask again.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dataset/genaration"))
sys.path.insert(0, str(ROOT / "src"))

from llm import JsonLLM, get_llm_config  # noqa: E402

from ecommerce_callcenter_agent.perception.entity_schema import (  # noqa: E402
    BLOCKERS, catalog_candidates, normalize_blocker, normalize_color, normalize_payment,
    normalize_size,
)

SEED_PREFIX = "SEED-"
FIELDS = ("interest_sku", "budget_vnd", "room_area_m2", "has_children", "size", "color",
          "payment", "address", "blocker", "competitor_price_vnd", "price_quoted_vnd",
          "promo_code")
OUTCOMES = ("hen_goi_lai", "chot_don", "tu_choi", "chuyen_may", "khac")


class Fact(BaseModel):
    field: Literal[FIELDS]  # type: ignore[valid-type]
    value: str | int | bool
    evidence: str = Field(description="câu khách nói nguyên văn, đủ để rút ra fact này")


class SessionRead(BaseModel):
    summary: str
    outcome: Literal[OUTCOMES]  # type: ignore[valid-type]
    facts: list[Fact] = []


SYSTEM = """Bạn là nhân viên CRM ghi lại một cuộc gọi/chat đã diễn ra của một shop bán đồ gia dụng, \
thời trang, mẹ và bé. Đọc hội thoại, viết `summary` và liệt kê `facts` khách đã NÓI TRONG PHIÊN NÀY.

summary: 1-2 câu tiếng Việt, ngôi thứ ba ("Khách hỏi...", "Khách chốt..."), giống một dòng ghi chú CRM.
Không ghi số điện thoại hay tên khách. Chỉ ghi điều có trong hội thoại.

facts: liệt kê ĐẦY ĐỦ mọi dữ kiện thuộc các field dưới đây mà hội thoại có nêu; bỏ sót là sai như bịa.
Mỗi fact kèm `evidence` là một câu chép nguyên văn từ hội thoại (đúng từng chữ). Dữ kiện do khách nói thì
evidence là câu của khách. Riêng price_quoted_vnd và promo_code do nhân viên báo thì evidence là câu của
nhân viên. Luôn đưa interest_sku khi khách hỏi hoặc quan tâm một sản phẩm trong `candidate_skus`
(evidence là câu khách nhắc tới sản phẩm đó). Không có câu để trích thì không đưa fact.
Giá trị theo định dạng:
- interest_sku: mã SKU (chọn trong `candidate_skus`).
- budget_vnd, competitor_price_vnd, price_quoted_vnd: số nguyên đồng (price_quoted_vnd là giá nhân viên đã báo).
- room_area_m2: số nguyên m2. has_children: true/false.
- size: size khách chọn ("39", "M"). color: màu khách chọn.
- payment: COD, bank, momo hoặc zalopay.
- address: địa chỉ giao khách nói đầy đủ.
- blocker: một trong `blocker_codes` nếu khách nêu lý do chưa chốt.
- promo_code: mã khuyến mãi đã được nhắc (chọn trong `candidate_promos`).
`outcome`: kết quả phiên (hen_goi_lai, chot_don, tu_choi, chuyen_may, khac).
{mode}"""

MODE_FACTS = ("Phiên này sẽ đi kèm `facts` riêng, nên summary chỉ cần nêu chủ đề và kết quả, "
              "không cần liệt kê hết dữ kiện.")
MODE_SUMMARY = ("Phiên này KHÔNG có `facts` riêng: summary phải tự nêu các dữ kiện quan trọng khách "
                "đã nói (sản phẩm quan tâm, ngân sách, diện tích, địa điểm giao, lý do chưa chốt) "
                "để người đọc không cần xem hội thoại.")


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower()).replace("đ", "d")
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", text)).strip()


def keeps_facts(session_id: str, share: float) -> bool:
    digest = hashlib.sha256(session_id.encode("utf-8")).digest()
    return digest[0] / 256 < share


def empty_form(session_id: str) -> str:
    """A session without facts: ``facts: []`` or no key at all, by the same hash."""
    return "empty" if hashlib.sha256(session_id.encode()).digest()[1] % 2 else "absent"


def clean_value(field: str, value: Any, skus: set[str], promos: set[str]) -> Any | None:
    """The value in the registry's own form, or None when it cannot be that."""
    try:
        if field == "interest_sku":
            return value if isinstance(value, str) and value in skus else None
        if field in {"budget_vnd", "competitor_price_vnd", "price_quoted_vnd"}:
            number = int(value)
            return number if 10_000 <= number <= 500_000_000 else None
        if field == "room_area_m2":
            number = int(value)
            return number if 3 <= number <= 500 else None
        if field == "has_children":
            return value if isinstance(value, bool) else {"true": True, "false": False}.get(str(value).lower())
        if field == "size":
            return normalize_size(str(value))
        if field == "color":
            return normalize_color(str(value))
        if field == "payment":
            return normalize_payment(str(value))
        if field == "blocker":
            code = normalize_blocker(str(value)) if not isinstance(value, str) or value not in BLOCKERS else value
            return code if code in BLOCKERS else None
        if field == "promo_code":
            return value if isinstance(value, str) and value in promos else None
        if field == "address":
            return value.strip() if isinstance(value, str) and len(value.strip()) >= 8 else None
    except (TypeError, ValueError):
        return None
    return None


def load_sessions(path: Path) -> dict[str, dict]:
    found: dict[str, dict] = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            record = json.loads(line)
            for session in record.get("sessions", []):
                found[session["session_id"]] = {**session, "_customer": record["customer_id"]}
    return found


def transcript(session: dict) -> tuple[list[dict], str, str]:
    turns = [{"speaker": "khách" if t["speaker"] == "C" else "nhân viên", "text": t["text"]}
             for t in session["turns"]]
    said = " ".join(t["text"] for t in session["turns"] if t["speaker"] == "C")
    everything = " ".join(t["text"] for t in session["turns"])
    return turns, said, everything


STAFF_SAID = {"price_quoted_vnd", "promo_code"}


def grounded(fact: Fact, customer_said: str, everything_said: str) -> bool:
    """The evidence is a word-for-word quote of the right speaker (the shop for a quote)."""
    quote = fold(fact.evidence)
    source = everything_said if fact.field in STAFF_SAID else customer_said
    return len(quote) >= 3 and quote in fold(source)


def anchored_interest(oracle: dict, source: dict, products: dict[str, dict]) -> Fact | None:
    """The product the session was built around, when the customer names it.

    The generator gave each session a ``target_sku``. It becomes ``interest_sku`` only when one
    of the customer's own sentences names that product (its brand, and the catalogue's best match
    for the sentence is that SKU), so the fact is something the customer said, not the design.
    """
    sku = oracle.get("target_sku")
    product = products.get(sku)
    if product is None:
        return None
    brand = fold(product.get("brand", ""))
    for turn in source["turns"]:
        if turn["speaker"] != "C" or not brand or brand not in fold(turn["text"]):
            continue
        best = catalog_candidates(turn["text"])
        if best and best[0]["sku"] == sku:
            return Fact(field="interest_sku", value=sku, evidence=turn["text"])
    return None


def convert_entry(entry: dict, read: SessionRead, said: str, everything: str, *, with_facts: bool,
                  skus: set[str], promos: set[str], extra: list[Fact] = ()) -> dict:
    out = dict(entry)
    out["summary"] = read.summary.strip()
    if "outcome" not in out:
        out["outcome"] = read.outcome
    facts: list[dict] = []
    seen: set[str] = set()
    for fact in [*extra, *read.facts]:
        value = clean_value(fact.field, fact.value, skus, promos)
        if value is None or fact.field in seen or not grounded(fact, said, everything):
            continue
        seen.add(fact.field)
        facts.append({"field": fact.field, "value": value, "as_of": entry["date"]})
    out.pop("facts", None)
    if with_facts and facts:
        out["facts"] = facts
    elif empty_form(entry["session_id"]) == "empty":
        out["facts"] = []
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenarios", type=Path, action="append", required=True)
    parser.add_argument("--conversations", type=Path,
                        default=ROOT / "dataset/generated/conversation/conversations.jsonl")
    parser.add_argument("--cache", type=Path, default=ROOT / ".tmp/seed_facts_cache.json")
    parser.add_argument("--share-with-facts", type=float, default=0.5)
    parser.add_argument("--role", default="SALES", choices=("SALES", "CUSTOMER", "JUDGE"))
    parser.add_argument("--write", action="store_true", help="rewrite the scenario files")
    args = parser.parse_args(argv)

    sessions = load_sessions(args.conversations)
    products = json.loads((ROOT / "dataset/btc/catalog/products.json").read_text(encoding="utf-8"))
    products = products if isinstance(products, list) else next(
        v for v in products.values() if isinstance(v, list))
    skus = {p["sku"] for p in products} | {v["variant_sku"] for p in products
                                          for v in p.get("variants") or []}
    promo_file = ROOT / "dataset/btc/catalog/promotions.json"
    promos = set()
    if promo_file.exists():
        raw = json.loads(promo_file.read_text(encoding="utf-8"))
        rows = raw if isinstance(raw, list) else next((v for v in raw.values() if isinstance(v, list)), [])
        promos = {row.get("promo_code") for row in rows if isinstance(row, dict)} - {None}

    oracle = {}
    oracle_file = ROOT / "dataset/genaration/input_data/session.jsonl"
    for line in oracle_file.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            oracle[row["session_id"]] = row
    by_sku = {p["sku"]: p for p in products}
    cache: dict[str, dict] = {}
    if args.cache.exists():
        cache = json.loads(args.cache.read_text(encoding="utf-8"))
    llm = JsonLLM(get_llm_config(args.role))
    changed = skipped = asked = 0
    try:
        for directory in args.scenarios:
            for path in sorted(directory.glob("*.json")):
                scenario = json.loads(path.read_text(encoding="utf-8"))
                touched = False
                for call in (scenario.get("calls") or {}).values():
                    entries = call.get("seed_history") if isinstance(call, dict) else None
                    for index, entry in enumerate(entries or []):
                        sid = entry.get("session_id", "")
                        if not sid.startswith(SEED_PREFIX) or "facts" in entry:
                            continue
                        source = sessions.get(sid[len(SEED_PREFIX):])
                        if source is None:
                            print(f"skip {path.name}: no transcript for {sid}")
                            skipped += 1
                            continue
                        with_facts = keeps_facts(sid, args.share_with_facts)
                        if sid not in cache:
                            turns, said, _ = transcript(source)
                            payload = {
                                "call_date": entry["date"], "channel": entry["channel"],
                                "transcript": turns,
                                "candidate_skus": sorted({source.get("target_sku"),
                                                          *(source.get("related_skus") or [])} - {None}),
                                "candidate_promos": sorted(source.get("promotion_refs") or []),
                                "blocker_codes": sorted(BLOCKERS),
                            }
                            system = SYSTEM.replace("{mode}", MODE_FACTS if with_facts else MODE_SUMMARY)
                            cache[sid] = llm.complete_json(system, payload, SessionRead).model_dump()
                            args.cache.parent.mkdir(parents=True, exist_ok=True)
                            args.cache.write_text(json.dumps(cache, ensure_ascii=False, indent=1),
                                                  encoding="utf-8")
                            asked += 1
                        _, said, everything = transcript(source)
                        skus_here = skus
                        entries[index] = convert_entry(
                            entry, SessionRead.model_validate(cache[sid]), said, everything,
                            with_facts=with_facts, skus=skus_here, promos=promos,
                            extra=[f for f in [anchored_interest(
                                oracle.get(sid[len(SEED_PREFIX):], {}), source, by_sku)] if f])
                        touched = True
                        changed += 1
                        if not args.write:
                            print(path.name, json.dumps(entries[index], ensure_ascii=False))
                if touched and args.write:
                    path.write_text(json.dumps(scenario, ensure_ascii=False, indent=2) + "\n",
                                    encoding="utf-8")
    finally:
        llm.close()
    print(f"sessions converted: {changed}, skipped: {skipped}, model calls: {asked}"
          + ("" if args.write else "  (dry run, nothing written; pass --write)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
