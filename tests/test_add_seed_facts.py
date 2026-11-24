"""scripts/dataset/add_seed_facts.py: the team's seed sessions in the organisers' format.

The model's answers are given here as fixed data; only the code around them is tested: which
facts are kept, how a session ends up with facts, an empty list or none, and that a re-run is
stable. Sentences are written for these tests.
"""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "add_seed_facts", ROOT / "scripts/dataset/add_seed_facts.py")
tool = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tool  # pydantic resolves the models' annotations through it
spec.loader.exec_module(tool)

SKUS = {"SKU-AP-X", "SKU-AP-Y"}
PROMOS = {"GIFT-FILTER"}
ENTRY = {"session_id": "SEED-S1-1", "date": "2026-10-18", "channel": "hotline",
         "summary": "cũ", "outcome": "hen_goi_lai"}
CUSTOMER = "Chị muốn lấy máy AirPure X cho phòng 25 mét vuông, ngân sách khoảng 5 triệu"
SHOP = "Dạ máy AirPure X giá 4.890.000đ, đang có quà tặng màng lọc ạ"


def fact(field, value, evidence):
    return tool.Fact(field=field, value=value, evidence=evidence)


def read(*facts, outcome="hen_goi_lai"):
    return tool.SessionRead(summary="Khách hỏi máy lọc.", outcome=outcome, facts=list(facts))


def convert(entry, session_read, *, with_facts=True, extra=()):
    return tool.convert_entry(entry, session_read, CUSTOMER, f"{CUSTOMER} {SHOP}",
                              with_facts=with_facts, skus=SKUS, promos=PROMOS, extra=list(extra))


class FactSelectionTests(unittest.TestCase):
    def test_a_fact_the_customer_said_is_kept_with_the_session_date_as_as_of(self):
        out = convert(ENTRY, read(fact("room_area_m2", 25, "phòng 25 mét vuông")))
        self.assertEqual(out["facts"], [{"field": "room_area_m2", "value": 25,
                                         "as_of": "2026-10-18"}])

    def test_a_fact_whose_quote_is_not_in_the_words_said_is_dropped(self):
        out = convert(ENTRY, read(fact("room_area_m2", 25, "phòng rộng 25 mét vuông")))
        self.assertEqual(out.get("facts", []), [])

    def test_a_price_the_shop_quoted_is_checked_against_the_shops_words(self):
        quoted = read(fact("price_quoted_vnd", 4_890_000, "máy AirPure X giá 4.890.000đ"))
        self.assertEqual(convert(ENTRY, quoted)["facts"][0]["value"], 4_890_000)
        said_by_customer = read(fact("budget_vnd", 5_000_000, "máy AirPure X giá 4.890.000đ"))
        self.assertEqual(convert(ENTRY, said_by_customer).get("facts", []), [])

    def test_a_value_the_registry_cannot_hold_is_dropped(self):
        for bad in (fact("interest_sku", "SKU-NOT-IN-CATALOG", "máy AirPure X"),
                    fact("budget_vnd", 12, "ngân sách khoảng 5 triệu"),
                    fact("room_area_m2", 9999, "phòng 25 mét vuông"),
                    fact("promo_code", "NOPE", "quà tặng màng lọc")):
            with self.subTest(field=bad.field):
                self.assertEqual(convert(ENTRY, read(bad)).get("facts", []), [])

    def test_one_fact_per_field_and_the_first_wins(self):
        out = convert(ENTRY, read(fact("budget_vnd", 5_000_000, "ngân sách khoảng 5 triệu"),
                                  fact("budget_vnd", 6_000_000, "ngân sách khoảng 5 triệu")))
        self.assertEqual([f["value"] for f in out["facts"]], [5_000_000])

    def test_the_session_product_is_added_from_the_design_not_the_model(self):
        anchor = fact("interest_sku", "SKU-AP-X", CUSTOMER)
        out = convert(ENTRY, read(), extra=[anchor])
        self.assertEqual(out["facts"][0]["field"], "interest_sku")


class FormTests(unittest.TestCase):
    def test_a_session_without_facts_has_an_empty_list_or_none_by_a_fixed_rule(self):
        seen = set()
        for number in range(40):
            entry = {**ENTRY, "session_id": f"SEED-S{number}-1"}
            out = convert(entry, read(), with_facts=False)
            seen.add("facts" in out)
            self.assertEqual(out.get("facts", []), [])
            self.assertEqual(out, convert(entry, read(), with_facts=False))
        self.assertEqual(seen, {True, False}, "both forms occur, as in the hidden set")

    def test_sessions_are_split_by_a_hash_so_a_rerun_changes_nothing(self):
        ids = [f"SEED-S{n}-1" for n in range(200)]
        kept = [tool.keeps_facts(sid, 0.5) for sid in ids]
        self.assertEqual(kept, [tool.keeps_facts(sid, 0.5) for sid in ids])
        self.assertTrue(60 < sum(kept) < 140)
        self.assertTrue(all(tool.keeps_facts(sid, 1.0) for sid in ids))
        self.assertFalse(any(tool.keeps_facts(sid, 0.0) for sid in ids))

    def test_the_outcome_is_only_filled_when_missing(self):
        self.assertEqual(convert(ENTRY, read(outcome="chot_don"))["outcome"], "hen_goi_lai")
        bare = {k: v for k, v in ENTRY.items() if k != "outcome"}
        self.assertEqual(convert(bare, read(outcome="chot_don"))["outcome"], "chot_don")

    def test_the_summary_is_replaced_and_the_other_fields_kept(self):
        out = convert(ENTRY, read())
        self.assertEqual((out["session_id"], out["date"], out["channel"]),
                         (ENTRY["session_id"], ENTRY["date"], ENTRY["channel"]))
        self.assertEqual(out["summary"], "Khách hỏi máy lọc.")


if __name__ == "__main__":
    unittest.main()
