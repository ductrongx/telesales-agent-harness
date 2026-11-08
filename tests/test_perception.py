"""Source-grounded extraction and normalization boundary regressions (no live model)."""
import json
import unittest
from copy import deepcopy

from langchain_core.messages import AIMessage, HumanMessage
from litellm import ModelResponse

from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.perception.normalize import normalize
from ecommerce_callcenter_agent.perception.perceive import perceive


class ExtractionClient:
    def __init__(self, result):
        self.result = result
        self.messages = None

    async def acompletion(self, *, messages, **kwargs):
        self.messages = deepcopy(messages)
        if isinstance(self.result, Exception):
            raise self.result
        content = self.result if isinstance(self.result, str) else json.dumps(self.result)
        return ModelResponse(choices=[{"message": {"role": "assistant", "content": content}}])


def output(*entities, intent="product_search", uncertainties=None):
    return {"intent": intent, "entities": list(entities), "uncertainties": uncertainties or []}


def entity(name, value, text, turn="t1"):
    return {"name": name, "value": value, "source_turn_id": turn, "source_text": text}


class NormalizationTests(unittest.TestCase):
    def test_normalization_preserves_identifiers_numbers_and_tokens(self):
        text = "  sp  SKU-SP-01 ko quá 5 triệu [[PHONE_1]]  "
        self.assertEqual(normalize(text), "sản phẩm SKU-SP-01 không quá 5 triệu [[PHONE_1]]")

    def test_reject_raw_phone_before_model(self):
        raw = "0" + "9" * 9
        with self.assertRaises(ValueError):
            normalize("Số của tôi " + raw)


    def test_audio_spoken_phone_is_tokenized_before_model(self):
        from ecommerce_callcenter_agent.perception.audio_text import prepare_audio_text
        vault = PIIVault()
        original, canonical = prepare_audio_text("Gọi tôi số không chín tám bảy sáu năm bốn ba hai một", vault, "2026-01-01")
        self.assertNotIn("không chín", original)
        self.assertIn("[[PHONE_1]]", original)
        self.assertIn("[[PHONE_1]]", canonical)

    def test_audio_money_normalizes_explicit_units_without_inventing_missing_ones(self):
        from ecommerce_callcenter_agent.perception.audio_text import prepare_audio_text
        _, canonical = prepare_audio_text("Giá 2.5 triệu, không quá 5000000", PIIVault(), "2026-01-01")
        self.assertEqual(canonical, "Giá 2500000 đồng, không quá 5000000")

    def test_audio_money_composes_explicit_magnitudes_and_preserves_uncertain_units(self):
        from ecommerce_callcenter_agent.perception.numbers import normalize_money
        text = ("dưới bốn triệu tám trăm chín mươi nghìn đồng; "
                "hai trăm bốn chín k; 4,89 triệu; 4 triệu 890.000 đồng; "
                "hai triệu năm trăm; 500000000 đồng")
        self.assertEqual(
            normalize_money(text),
            "dưới 4890000 đồng; 249000 đồng; 4890000 đồng; 4890000 đồng; "
            "hai triệu năm trăm; 500000000 đồng",
        )

    def test_audio_incomplete_phone_is_private_and_alias_resolves_to_canonical_digits(self):
        from ecommerce_callcenter_agent.perception.audio_text import prepare_audio_text
        vault = PIIVault()
        raw = "không chín tám hai ba bốn năm sáu bảy tám"
        source, _ = prepare_audio_text(f"Số điện thoại {raw}", vault, "2026-01-01")
        token = source.split()[-1]
        self.assertEqual(vault.resolve(token, "PHONE"), "0982345678")
        self.assertEqual(vault.redact(raw), token)
        source, canonical = prepare_audio_text("điện thoại không chín tám", vault, "2026-01-01")
        self.assertNotIn("không chín tám", source)
        self.assertNotIn("không chín tám", canonical)
        self.assertIn("[[PRIVATE_", source)

    def test_audio_incomplete_compound_amount_is_not_partially_normalized(self):
        from ecommerce_callcenter_agent.perception.numbers import normalize_money
        self.assertEqual(normalize_money("giá 4 triệu 890"), "giá 4 triệu 890")

    def test_audio_negation_is_preserved(self):
        from ecommerce_callcenter_agent.perception.audio_text import prepare_audio_text
        _, canonical = prepare_audio_text("Tôi không mua hôm nay", PIIVault(), "2026-01-01")
        self.assertIn("không mua", canonical)
    def test_vault_is_stable_and_does_not_store_raw_in_repr(self):
        raw = "0" + "8" * 9
        vault = PIIVault()
        token = vault.redact(raw)
        self.assertEqual(token, vault.redact(raw))
        self.assertEqual(vault.redact(token), token)
        self.assertEqual(vault.resolve(token, "PHONE"), raw)
        self.assertIsNone(vault.resolve(token, "FB"))
        self.assertNotIn(raw, repr(vault))
        self.assertEqual(vault.redact("Ngân sách 5000000"), "Ngân sách 5000000")

    def test_labeled_address_and_name_are_redacted(self):
        vault = PIIVault()
        self.assertNotIn("Sample Road", vault.redact("địa chỉ: 123 Sample Road"))
        self.assertNotIn("Test Person", vault.redact("tôi tên là Test Person"))


class PerceptionTests(unittest.IsolatedAsyncioTestCase):
    async def test_recording_money_cannot_invent_a_missing_magnitude(self):
        from ecommerce_callcenter_agent.perception.pipeline import prepare_and_perceive
        text = "Giá 4 triệu 890.000 đồng, cao hơn 310."
        client = ExtractionClient(output(
            entity("price_vnd", 4890000, "4 triệu 890.000 đồng"),
            entity("price_difference_vnd", 310000, "cao hơn 310"),
        ))
        result = await prepare_and_perceive(
            text, "t1", "2026-10-15", source="audio", recent_context=[],
            client=client, vault=PIIVault(),
        )
        self.assertEqual([(e.name, e.value) for e in result.perception.entities],
                         [("price_vnd", 4890000)])

    async def test_cli_uuid_with_numeric_suffix_is_valid_current_source(self):
        origin = "00000000-0000-4000-8000-123456789012"
        client = ExtractionClient(output(entity("sku", "SKU-AP-X", "SKU-AP-X", origin)))
        result = await perceive("SKU-AP-X", [], origin, "2026-10-25", client=client)
        self.assertEqual(result.entities[0].source_turn_id, origin)

    async def test_cli_uuid_with_numeric_suffix_is_valid_historical_source(self):
        origin = "00000000-0000-4000-8000-123456789012"
        history = [AIMessage(content="Mẫu SKU-AP-X", additional_kwargs={"turn_id": origin})]
        client = ExtractionClient(output(entity("sku", "SKU-AP-X", "SKU-AP-X", origin)))
        result = await perceive("mẫu đó", history, "t1", "2026-10-25", client=client)
        self.assertEqual(result.entities[0].source_turn_id, origin)

    async def test_uuid_metadata_exception_does_not_allow_raw_pii_in_entity_or_id(self):
        raw = "0" + "9" * 9
        for origin, item in ((raw, entity("sku", "SKU-AP-X", "SKU-AP-X", raw)),
                             ("t1", entity("private", raw, "SKU-AP-X"))):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                await perceive("SKU-AP-X", [], origin, "2026-10-25",
                               client=ExtractionClient(output(item)))

    async def test_source_original_text_and_upper_bound_preserved(self):
        text = "sp dưới 5 triệu"
        client = ExtractionClient(output(entity("budget_vnd", 5000000, "dưới 5 triệu")))
        result = await perceive(text, [], "t1", "2026-10-15", client=client)
        self.assertEqual(result.entities[0].value, 5000000)
        sent = json.loads(client.messages[-1]["content"])
        self.assertEqual(sent["text"], text)
        self.assertEqual(sent["cleaned_text"], "sản phẩm dưới 5 triệu")

    async def test_references_keep_origin_and_do_not_mutate_context(self):
        history = [AIMessage(content="Mẫu SKU-AP-X", additional_kwargs={"turn_id": "t0"})]
        original = deepcopy(history)
        client = ExtractionClient(output(entity("sku", "SKU-AP-X", "SKU-AP-X", "t0")))
        result = await perceive("mẫu đó còn hàng?", history, "t1", "2026-10-15", client=client)
        self.assertEqual(result.entities[0].source_turn_id, "t0")
        self.assertEqual(history, original)

    async def test_ambiguity_without_invented_entity(self):
        client = ExtractionClient(output(intent="ask_about_earlier_options",
                                          uncertainties=["Chưa rõ mẫu nào"]))
        result = await perceive("mẫu đó", [], "t1", "2026-10-15", client=client)
        self.assertEqual(result.entities, [])
        self.assertTrue(result.uncertainties)

    async def test_fake_source_wrong_turn_and_noninteger_money_are_dropped(self):
        """An unusable entity is never kept. It no longer costs the turn either.

        Raising meant one wrong field produced an error message for the customer and left
        the turn with nothing at all -- no entities, so nothing reached memory. Dropping the
        field keeps the rest of the turn and records what was refused.
        """
        for item in (entity("sku", "invented", "không có trong nguồn"),
                     entity("budget_vnd", 5000000, "5 triệu", "t0"),
                     entity("budget_vnd", "5000000", "5 triệu")):
            with self.subTest(item=item):
                result = await perceive("5 triệu", [], "t1", "2026-10-15",
                                        client=ExtractionClient(output(item)))
                self.assertEqual(result.entities, [])
                self.assertTrue(any("bỏ entity" in note
                                    for note in result.uncertainties))

    async def test_a_usable_entity_survives_an_unusable_one_in_the_same_turn(self):
        good = entity("budget_vnd", 5000000, "5 triệu")
        bad = entity("sku", "invented", "không có trong nguồn")
        result = await perceive("5 triệu", [], "t1", "2026-10-15",
                                client=ExtractionClient(output(good, bad)))
        self.assertEqual([e.name for e in result.entities], ["budget_vnd"])

    async def test_a_slot_the_agent_produces_is_not_taken_from_speech(self):
        """A price we quoted is a tool result. Extracting it from a sentence would file it
        under ``customer_utterance`` and claim the customer said what we said.
        """
        result = await perceive("giá 5 triệu", [], "t1", "2026-10-15",
                                client=ExtractionClient(output(
                                    entity("price_quoted_vnd", 5000000, "5 triệu"))))
        self.assertEqual(result.entities, [])
        self.assertTrue(any("do agent/công cụ sinh ra" in note
                            for note in result.uncertainties))

    async def test_extraction_cannot_quote_the_cleaned_version_as_original(self):
        result = await perceive("sp", [], "t1", "2026-10-15", client=ExtractionClient(
            output(entity("category", "product", "sản phẩm"))))
        self.assertEqual(result.entities, [])

    async def test_invalid_schema_model_failure_and_bad_metadata_do_not_fake_success(self):
        for response in ("not JSON", output(entity("sku", None, "SKU")), RuntimeError("unavailable")):
            with self.subTest(response=type(response).__name__), self.assertRaises(Exception):
                await perceive("SKU", [], "t1", "2026-10-15", client=ExtractionClient(response))
        with self.assertRaises(ValueError):
            await perceive("hello", [], "t1", "2026-02-30", client=ExtractionClient(output()))

    async def test_context_without_source_or_with_raw_pii_rejected_before_call(self):
        for history in ([HumanMessage(content="old text")],
                        [HumanMessage(content="0" + "7" * 9, additional_kwargs={"turn_id": "t0"})]):
            client = ExtractionClient(output())
            with self.assertRaises(ValueError):
                await perceive("hello", history, "t1", "2026-10-15", client=client)
            self.assertIsNone(client.messages)
