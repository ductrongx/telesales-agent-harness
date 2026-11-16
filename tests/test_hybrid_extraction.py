"""Consumer-visible regressions at schema, evidence and hybrid merge boundaries."""
import json
import unittest

from jsonschema import Draft202012Validator
from litellm import ModelResponse

from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.perception.evidence import EvidenceIndex
from ecommerce_callcenter_agent.perception.extract import _response_format
from ecommerce_callcenter_agent.perception.pipeline import RecordingTurn, prepare_recording


def fact(name, value, quote):
    return {"name": name, "value": value, "source_text": quote,
            "source_turn_id": "recording", "polarity": "assert"}


def result(*entities, rejections=None):
    return {"intent": "inquiry", "entities": list(entities), "uncertainties": [],
            "draft_rejections": rejections or []}


class Client:
    def __init__(self, factory):
        self.factory = factory
        self.calls = 0

    async def acompletion(self, *, messages, **kwargs):
        self.calls += 1
        payload = json.loads(messages[-1]["content"])
        response = self.factory(payload)
        return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps(response)}}])


class TypedSchemaTests(unittest.TestCase):
    def test_wire_rejects_wrong_types_unknown_slots_and_raw_phone(self):
        validator = Draft202012Validator(_response_format(["recording"])["json_schema"]["schema"])
        for item in (
            fact("in_stock", "true", "còn hàng"),
            fact("made_up_slot", "yes", "còn hàng"),
            fact("qty", True, "một cái"),
            fact("phone_ref", "0912345678", "[[PHONE_1]]"),
            fact("price_vnd", 0, "miễn phí"),
        ):
            with self.subTest(slot=item["name"]):
                self.assertFalse(validator.is_valid(result(item)))
        self.assertTrue(validator.is_valid(result(fact("in_stock", True, "còn hàng"))))
        self.assertTrue(validator.is_valid(result(fact("exchange_fee_vnd", 0, "đổi miễn phí"))))


class EvidenceMappingTests(unittest.TestCase):
    def test_itn_number_and_whitespace_quote_restore_original_source(self):
        index = EvidenceIndex("Giá năm triệu đồng, chưa chốt", "Giá 5000000 đồng, chưa chốt")
        self.assertEqual(index.restore("GIÁ 5000000 đồng chưa chốt"), "Giá năm triệu đồng, chưa chốt")
        self.assertIsNone(index.restore("Giá 6000000 đồng chưa chốt"))

    def test_numeric_punctuation_and_pii_tokens_are_not_fuzzy_matched(self):
        index = EvidenceIndex("Size 42,5 và [[PHONE_1]]", "Size 42,5 và [[PHONE_1]]")
        for quote in ("Size 425", "Size 42", "[[PHONE_2]]", "PHONE_1"):
            with self.subTest(quote=quote):
                self.assertIsNone(index.restore(quote))


class HybridExtractionTests(unittest.IsolatedAsyncioTestCase):
    async def prepare(self, texts, factory):
        client = Client(factory)
        prepared = await prepare_recording(
            [RecordingTurn(f"t{i}", text) for i, text in enumerate(texts)],
            "recording", "2026-10-15", client=client, vault=PIIVault(),
        )
        self.assertEqual(client.calls, 1)
        return prepared

    async def test_model_reviews_local_price_draft_as_customer_budget(self):
        def review(payload):
            draft = next(e for e in payload["deterministic_entities"] if e["name"] == "price_vnd")
            return result(fact("budget_vnd", draft["value"], draft["source_text"]))
        prepared = await self.prepare(["Giá 5 triệu"], review)
        self.assertEqual([(e.name, e.value) for e in prepared.perception.entities], [("budget_vnd", 5000000)])

    async def test_explicit_budget_draft_repairs_wrong_price_label(self):
        prepared = await self.prepare(["Ngân sách tối đa 5 triệu"], lambda _: result(
            fact("price_vnd", 5000000, "Ngân sách tối đa 5 triệu")))
        values = [(e.name, e.value) for e in prepared.perception.entities]
        self.assertIn(("budget_vnd", 5000000), values)
        self.assertNotIn(("price_vnd", 5000000), values)

    async def test_separate_mentions_keep_price_and_budget_even_when_values_equal(self):
        prepared = await self.prepare(["Giá 5 triệu; ngân sách 5 triệu"], lambda _: result(
            fact("price_vnd", 5000000, "Giá 5 triệu"),
            fact("budget_vnd", 5000000, "ngân sách 5 triệu")))
        self.assertEqual({(e.name, e.value) for e in prepared.perception.entities},
                         {("price_vnd", 5000000), ("budget_vnd", 5000000)})

    async def test_semantic_fact_survives_canonical_number_quote(self):
        source = "Giá năm triệu đồng vượt dự tính của tôi"
        prepared = await self.prepare([source], lambda p: result(
            fact("blocker", "vuot ngan sach", p["cleaned_text"])))
        blocker = next(e for e in prepared.perception.entities if e.name == "blocker")
        self.assertEqual(blocker.source_text, source)
        self.assertEqual(blocker.source_turn_id, "t0")

    async def test_unmatched_quote_does_not_mark_unrelated_turn_as_failed(self):
        prepared = await self.prepare(["Giá 5 triệu", "Cảm ơn"], lambda _: result(
            fact("outcome", "confirmed", "không có trong nguồn")))
        self.assertNotIn("outcome", {e.name for e in prepared.perception.entities})
        self.assertTrue(any("entity 0" in n for n in prepared.turns["t0"].perception.uncertainties))
        self.assertEqual(prepared.turns["t1"].perception.uncertainties, [])

    async def test_words_from_separate_turns_are_not_combined_into_money_evidence(self):
        prepared = await self.prepare(["Giá hai triệu", "đồng"], lambda _: result(
            fact("price_vnd", 2000000, "Giá hai triệu đồng")))
        self.assertTrue(all(e.source_text in prepared.turns[e.source_turn_id].source_text
                            for e in prepared.perception.entities))
        self.assertTrue(any("unattributable" in n for n in prepared.perception.uncertainties))

    async def test_later_literal_model_is_recovered_without_guessing_bare_brand(self):
        prepared = await self.prepare(["Đổi đôi RunLite", "RunLite 2 Pro còn hàng"], lambda _: result(
            fact("sku", "SKU-SN-RUN1", "đôi RunLite")))
        sku = [e for e in prepared.perception.entities if e.name == "sku"]
        self.assertEqual([(e.value, e.source_turn_id) for e in sku], [("SKU-SN-RUN2", "t1")])

    async def test_free_delivery_model_value_is_not_rejected_as_invalid_zero(self):
        prepared = await self.prepare(["Phí giao hàng miễn phí"], lambda _: result(
            fact("delivery_fee_vnd", 0, "Phí giao hàng miễn phí")))
        self.assertIn(("delivery_fee_vnd", 0), [(e.name, e.value) for e in prepared.perception.entities])

    async def test_model_can_remove_a_draft_that_is_only_a_payment_question(self):
        def review(payload):
            draft = next(e for e in payload["deterministic_entities"] if e["name"] == "payment")
            return result(rejections=[{
                "draft_id": draft["draft_id"], "source_text": payload["text"],
                "reason": "not_asserted",
            }])
        prepared = await self.prepare(["Thanh toán COD được không?"], review)
        self.assertNotIn("payment", {e.name for e in prepared.perception.entities})

    async def test_unsupported_rejection_cannot_erase_an_explicit_fact(self):
        def review(payload):
            draft = next(e for e in payload["deterministic_entities"] if e["name"] == "payment")
            return result(rejections=[{
                "draft_id": draft["draft_id"], "source_text": "câu không có trong recording",
                "reason": "not_asserted",
            }])
        prepared = await self.prepare(["Thanh toán COD"], review)
        self.assertIn(("payment", "COD"), [(e.name, e.value) for e in prepared.perception.entities])

    async def test_malformed_model_envelope_cannot_erase_drafts_by_review(self):
        def malformed(payload):
            draft = next(e for e in payload["deterministic_entities"] if e["name"] == "payment")
            return {"intent": "inquiry", "uncertainties": [], "draft_rejections": [{
                "draft_id": draft["draft_id"], "source_text": payload["text"], "reason": "not_asserted",
            }]}
        prepared = await self.prepare(["Thanh toán COD"], malformed)
        self.assertIn(("payment", "COD"), [(e.name, e.value) for e in prepared.perception.entities])

    async def test_candidate_canonical_name_alone_can_backfill_misheard_sku(self):
        prepared = await self.prepare(
            ["máy hâm sữa phát bốn chức năng"],
            lambda _: result(fact("product_name", "Máy hâm sữa Fatz 4 chức năng",
                                  "máy hâm sữa phát bốn chức năng")))
        self.assertIn(("sku", "SKU-MB-MON"), [(e.name, e.value) for e in prepared.perception.entities])

    async def test_duration_values_require_explicit_compatible_time_units(self):
        prepared = await self.prepare(
            ["Giày không bảo hành; bảo hành máy hai năm; đổi trả từ 7 đến 14 ngày"],
            lambda _: result(
                fact("warranty_months", 1, "Giày không bảo hành"),
                fact("warranty_months", 24, "bảo hành máy hai năm"),
                fact("return_days", 14, "đổi trả từ 7 đến 14 ngày")))
        values = {(e.name, e.value) for e in prepared.perception.entities}
        self.assertNotIn(("warranty_months", 1), values)
        self.assertIn(("warranty_months", 24), values)
        self.assertIn(("return_days", 14), values)
