"""Profile memory candidates must describe catalog products actually quoted."""
from datetime import date
import unittest
from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.memory import candidates_for_turn, quote_candidates
from ecommerce_callcenter_agent.memory.keys import accepts_source, spec_for_canonical
from ecommerce_callcenter_agent.memory.models import SourceKind
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from ecommerce_callcenter_agent.agent.memory import MemoryServices
from ecommerce_callcenter_agent.memory.admission import SessionSubject

class ProductCandidateTests(unittest.TestCase):
    def setUp(self):
        self.source = TurnSource("session", "turn-1", date(2026, 11, 15))
        resolver = default_resolver()
        self.variant = next(
            variant for product in resolver.products.values()
            for variant in (product.get("variants") or [])
            if variant.get("size") and variant.get("color"))
        self.parent = resolver.parent_of(self.variant["variant_sku"])

    def state(self, sku, *, reply=None, customer_message="", promos=None):
        price = 1234567
        customer = HumanMessage(content=customer_message,
                                additional_kwargs={"turn_id": "turn-1"})
        return {
            "session_id": "session", "turn_id": "turn-1", "call_date": "2026-11-15",
            "final_response": reply if reply is not None else f"Giá {price} đồng ạ.",
            "messages": [customer], "perception": {"entities": []},
            "orchestration": {"tool_outcomes": []},
            "tool_calls": [{"name": "pricing.get_quote", "id": "price-call-1",
                            "args": {"sku": sku}, "result": {"sku": sku,
                            "final_price_vnd": price, "applied_promos": promos or []}}],
        }

    def test_disclosed_variant_quote_proposes_catalog_profile_facts_from_tool(self):
        sku = self.variant["variant_sku"]
        state = self.state(sku, promos=[
            {"promo_code": "ZERO", "discount_vnd": 0},
            {"promo_code": "SAVE", "discount_vnd": 30000},
            {"promo_code": "MORE", "discount_vnd": 50000},
        ])
        candidates = quote_candidates(state, self.source)
        facts = {c.canonical_key: c for c in candidates if c.target == "profile_fact"}
        self.assertEqual(facts["need.product_interest"].value, self.parent)
        self.assertEqual(facts["commerce.variant_sku"].value, sku)
        self.assertEqual(facts["trait.size"].value, str(self.variant["size"]))
        self.assertEqual(facts["need.color"].value, self.variant["color"])
        self.assertEqual(facts["quote.promo_code"].value, "MORE")
        for key, candidate in facts.items():
            self.assertTrue(accepts_source(spec_for_canonical(key), SourceKind.TOOL_RESULT))
            self.assertEqual(candidate.provenance.source_kind, SourceKind.TOOL_RESULT)
            self.assertEqual(candidate.provenance.tool_outcome.value, "committed")
            self.assertEqual(candidate.actor_kind, "agent")

        store = SqliteMemoryStore(":memory:")
        store.migrate()
        self.addCleanup(store.close)
        services = MemoryServices(store=store)
        subject = SessionSubject(status="resolved", customer_ref="customer")
        result = services.write_engine("2026-11-15").write_turn(
            candidates=facts.values(), subject=subject, source=self.source)
        self.assertTrue(all(outcome.committed for outcome in result.outcomes),
                        [(outcome.candidate_id, outcome.reason_code) for outcome in result.outcomes])
        recalled = services.recall_engine("2026-11-15").profile_view("customer").facts
        recalled_values = {fact.canonical_key: fact.value for fact in recalled}
        self.assertEqual({key: recalled_values[key] for key in facts},
                         {key: candidate.value for key, candidate in facts.items()})

    def test_undisclosed_price_proposes_nothing(self):
        candidates = quote_candidates(self.state(
            self.variant["variant_sku"], reply="Em đang kiểm tra ạ."), self.source)
        self.assertEqual(candidates, [])

    def test_current_explicit_rejection_proposes_nothing(self):
        candidates = quote_candidates(self.state(
            self.variant["variant_sku"], customer_message="Không, chị không lấy sản phẩm này."), self.source)
        self.assertEqual(candidates, [])

    def test_invalid_entity_sku_and_promo_like_value_are_rejected(self):
        state = self.state(self.parent)
        state["perception"]["entities"] = [
            {"name": "sku", "value": "PROMO-ONLY-908", "source_turn_id": "turn-1",
             "source_text": "mã ưu đãi PROMO-ONLY-908"},
            {"name": "product_advised", "value": "PROMO-ONLY-908", "source_turn_id": "turn-1",
             "source_text": "mã ưu đãi PROMO-ONLY-908"},
        ]
        found = candidates_for_turn(state, self.source)
        product_facts = [c for c in found if c.target == "profile_fact"
                         and c.canonical_key == "need.product_interest"]
        self.assertTrue(all(c.value != "PROMO-ONLY-908" for c in product_facts))
        self.assertTrue(all(default_resolver().parent_of(c.value) for c in product_facts))

    def test_invalid_variant_entity_is_rejected(self):
        state = self.state(self.parent)
        state["perception"]["entities"] = [{
            "name": "variant_sku", "value": "PROMO-ONLY-908", "source_turn_id": "turn-1",
            "source_text": "PROMO-ONLY-908",
        }]
        found = candidates_for_turn(state, self.source)
        self.assertFalse(any(c.target == "profile_fact" and c.canonical_key == "commerce.variant_sku"
                             and c.value == "PROMO-ONLY-908" for c in found))

    def test_invalid_quote_sku_and_promo_as_variant_do_not_create_profile_products(self):
        self.assertEqual(quote_candidates(self.state("PROMO-ONLY-908"), self.source), [])
        state = self.state(self.parent)
        state["perception"]["entities"] = [{
            "name": "variant_sku", "value": "PROMO-ONLY-908",
            "source_turn_id": "turn-1", "source_text": "ưu đãi PROMO-ONLY-908",
        }]
        found = candidates_for_turn(state, self.source)
        self.assertFalse(any(c.target == "profile_fact" and c.canonical_key == "commerce.variant_sku"
                             for c in found))


if __name__ == "__main__":
    unittest.main()
