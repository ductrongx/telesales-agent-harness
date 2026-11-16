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
    return {"intent": intent, "entities": list(entities), "uncertainties": uncertainties or [],
            "draft_rejections": []}


def entity(name, value, text, turn="t1"):
    return {"name": name, "value": value, "source_turn_id": turn, "source_text": text,
            "polarity": "assert"}


class RecordingClient:
    def __init__(self, response_factory=None):
        self.response_factory = response_factory
        self.messages = None

    async def acompletion(self, *, messages, **kwargs):
        self.messages = deepcopy(messages)
        payload = json.loads(messages[-1]["content"])
        result = self.response_factory(payload) if self.response_factory else {"turns": []}
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": json.dumps(result)}}])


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

    def test_grouped_digit_amounts_after_cue_or_approximation_are_money(self):
        from ecommerce_callcenter_agent.perception.numbers import money_values
        self.assertEqual(money_values("giá 590.000"), {590000})
        self.assertEqual(money_values("tổng tiền về gần 560.000"), {560000})
        # Non-grouped or non-money contexts must stay unparsed.
        self.assertEqual(money_values("khoảng 3 ngày"), set())
        self.assertEqual(money_values("gần 5 km"), set())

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
        from ecommerce_callcenter_agent.perception.pipeline import RecordingTurn, prepare_recording
        text = "Giá 4 triệu 890.000 đồng, cao hơn 310."
        client = RecordingClient(lambda payload: output(
            entity("price_vnd", 4890000, "4 triệu 890.000 đồng", "recording"),
            entity("price_difference_vnd", 310000, "cao hơn 310", "recording"),
        ))
        result = await prepare_recording(
            [RecordingTurn("t1", text)], "recording", "2026-10-15",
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

    async def test_uuid_metadata_does_not_allow_raw_pii_in_entity_or_id(self):
        raw = "0" + "9" * 9
        with self.assertRaises(ValueError):
            await perceive("SKU-AP-X", [], raw, "2026-10-25",
                           client=ExtractionClient(output(entity("sku", "SKU-AP-X", "SKU-AP-X", raw))))
        result = await perceive("SKU-AP-X", [], "t1", "2026-10-25",
                               client=ExtractionClient(output(entity("private", raw, "SKU-AP-X"))))
        self.assertNotIn(raw, result.model_dump_json())
        self.assertTrue(any("regex fallback" in note for note in result.uncertainties))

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

    async def test_cleaned_chat_quote_restores_original_evidence(self):
        result = await perceive("sp", [], "t1", "2026-10-15", client=ExtractionClient(
            output(entity("category", "product", "sản phẩm"))))
        self.assertEqual([(e.name, e.value, e.source_text) for e in result.entities],
                         [("category", "product", "sp")])

    async def test_invalid_schema_and_model_failure_use_explicit_regex_recovery(self):
        for response in ("not JSON", output(entity("sku", None, "SKU")), RuntimeError("unavailable")):
            with self.subTest(response=type(response).__name__):
                result = await perceive("SKU-AP-X", [], "t1", "2026-10-15",
                                        client=ExtractionClient(response))
                self.assertEqual([(item.name, item.value) for item in result.entities],
                                 [("sku", "SKU-AP-X")])
                self.assertTrue(any("regex fallback" in note for note in result.uncertainties))
        with self.assertRaises(ValueError):
            await perceive("hello", [], "t1", "2026-02-30", client=ExtractionClient(output()))

    async def test_context_without_source_or_with_raw_pii_rejected_before_call(self):
        for history in ([HumanMessage(content="old text")],
                        [HumanMessage(content="0" + "7" * 9, additional_kwargs={"turn_id": "t0"})]):
            client = ExtractionClient(output())
            with self.assertRaises(ValueError):
                await perceive("hello", history, "t1", "2026-10-15", client=client)
            self.assertIsNone(client.messages)
    async def test_direct_perceive_limits_context_to_three_distinct_turns(self):
        history = []
        for index in range(5):
            history.extend([
                HumanMessage(content=f"khách {index}", additional_kwargs={"turn_id": f"t{index}"}),
                AIMessage(content=f"agent {index}", additional_kwargs={"turn_id": f"t{index}"}),
            ])
        client = ExtractionClient(output())
        original = deepcopy(history)
        await perceive("mẫu đó", history, "current", "2026-10-15", client=client)
        context = json.loads(client.messages[-1]["content"])["recent_context"]
        self.assertEqual({item["turn_id"] for item in context}, {"t2", "t3", "t4"})
        self.assertEqual(history, original)

    async def test_chat_money_must_match_deterministic_explicit_amount(self):
        result = await perceive(
            "ngân sách 5 triệu", [], "t1", "2026-10-15",
            client=ExtractionClient(output(entity("budget_vnd", 7000000, "5 triệu"))))
        self.assertEqual([(e.name, e.value) for e in result.entities], [("budget_vnd", 5000000)])
        self.assertTrue(result.uncertainties)

    async def test_recording_batch_masks_phone_before_one_request_and_preserves_turns(self):
        from ecommerce_callcenter_agent.perception.pipeline import RecordingTurn, prepare_recording
        raw_phone = "0912345678"
        def response(payload):
            return {"intent": "inquiry",
                    "entities": [entity("category", "product", "AirPure X", "recording")],
                    "uncertainties": []}
        client = RecordingClient(response)
        prepared = await prepare_recording(
            [RecordingTurn("r1", f"Số của tôi {raw_phone}"),
             RecordingTurn("r2", "Mẫu máy lọc AirPure X")],
            "recording", "2026-10-15", client=client, vault=PIIVault())
        sent = client.messages[-1]["content"]
        self.assertNotIn(raw_phone, sent)
        self.assertIn("[[PHONE_1]]", sent)
        self.assertEqual(set(prepared.turns), {"r1", "r2"})
        # "AirPure X" lives in r2's text, so deterministic attribution lands there.
        self.assertEqual(prepared.turns["r2"].perception.entities[0].source_turn_id, "r2")
        self.assertEqual(len(client.messages), 2)

    async def test_recording_batch_injects_candidates_and_accepts_candidate_sku(self):
        from ecommerce_callcenter_agent.perception.pipeline import RecordingTurn, prepare_recording
        captured = {}
        def response(payload):
            captured["candidates"] = payload.get("catalog_candidates", [])
            # A SKU valid only via the candidate list (mangled evidence "EPX").
            return {"intent": "inquiry",
                    "entities": [entity("product_name", "EPX", "EPX", "recording"),
                                 entity("sku", "SKU-AP-X", "EPX", "recording")],
                    "uncertainties": []}
        client = RecordingClient(response)
        prepared = await prepare_recording(
            [RecordingTurn("r1", "máy lọc không khí EPX")],
            "recording", "2026-10-15", client=client, vault=PIIVault())
        self.assertTrue(captured["candidates"])
        self.assertIn("SKU-AP-X", {row["sku"] for row in captured["candidates"]})
        names = [(e.name, e.value) for e in prepared.turns["r1"].perception.entities]
        self.assertIn(("sku", "SKU-AP-X"), names)

    async def test_recording_canonical_product_name_from_candidate_is_grounded(self):
        from ecommerce_callcenter_agent.perception.pipeline import RecordingTurn, prepare_recording
        def response(payload):
            return {"intent": "inquiry",
                    "entities": [entity("product_name", "Pigeon", "Pison PPSU", "recording"),
                                 entity("sku", "SKU-MB-BOT", "Pison PPSU", "recording")],
                    "uncertainties": []}
        client = RecordingClient(response)
        prepared = await prepare_recording(
            [RecordingTurn("r1", "bình sữa Pison PPSU 240ml")],
            "recording", "2026-10-15", client=client, vault=PIIVault())
        names = [(e.name, e.value) for e in prepared.turns["r1"].perception.entities]
        self.assertIn(("sku", "SKU-MB-BOT"), names)
        self.assertIn(("product_name", "Pigeon"), names)

    async def test_recording_batch_attributes_evidence_to_its_own_turn(self):
        from ecommerce_callcenter_agent.perception.pipeline import RecordingTurn, prepare_recording
        def response(payload):
            return {"intent": "inquiry",
                    "entities": [entity("category", "product", "AirPure X", "recording")],
                    "uncertainties": []}
        client = RecordingClient(response)
        prepared = await prepare_recording(
            [RecordingTurn("r1", "AirPure X"), RecordingTurn("r2", "chào bạn")],
            "recording", "2026-10-15", client=client, vault=PIIVault())
        # "AirPure X" is only in r1, so the entity must land in r1, never r2.
        self.assertTrue(prepared.turns["r1"].perception.entities)
        self.assertEqual(prepared.turns["r2"].perception.entities, [])

    async def test_unique_catalog_name_resolves_sku_without_fuzzy_top_one(self):
        client = ExtractionClient(output(entity(
            "sku", "SKU-AP-X", "Máy lọc không khí AirPure X")))
        result = await perceive("Máy lọc không khí AirPure X", [], "t1",
                                "2026-10-15", client=client)
        self.assertEqual([(item.name, item.value) for item in result.entities],
                         [("sku", "SKU-AP-X")])

    async def test_address_and_social_refs_require_correct_typed_tokens(self):
        for item in (entity("address_ref", "[[PHONE_1]]", "[[PHONE_1]]"),
                     entity("zalo_id_ref", "arbitrary", "arbitrary"),
                     entity("address", "123 Fake Road", "123 Fake Road")):
            result = await perceive(item["source_text"], [], "t1", "2026-10-15",
                                    client=ExtractionClient(output(item)))
            expected = [("phone_ref", "[[PHONE_1]]")] if item["value"] == "[[PHONE_1]]" else []
            self.assertEqual([(e.name, e.value) for e in result.entities], expected)

    async def test_assistant_price_cannot_be_reclassified_as_customer_budget(self):
        history = [AIMessage(content="Giá 5 triệu", additional_kwargs={"turn_id": "old"})]
        result = await perceive(
            "Tôi sẽ xem thêm", history, "t1", "2026-10-15",
            client=ExtractionClient(output(entity("budget_vnd", 5000000, "5 triệu", "old"))))
        self.assertEqual(result.entities, [])

    async def test_live_audio_does_not_enable_recording_only_slots(self):
        from ecommerce_callcenter_agent.perception.pipeline import prepare_and_perceive
        result = await prepare_and_perceive(
            "Giá 5 triệu", "t1", "2026-10-15", source="audio", recent_context=[],
            client=ExtractionClient(output(entity("price_quoted_vnd", 5000000, "5 triệu"))),
            vault=PIIVault())
        self.assertEqual(result.perception.entities, [])

    async def test_fabricated_product_and_unsupported_quantity_are_dropped(self):
        for invalid in (entity("product_name", "AirPure Z", "Máy lọc AirPure X"),
                        entity("qty", 9, "hai sản phẩm"),
                        entity("has_children", 1, "có con")):
            result = await perceive(
                invalid["source_text"], [], "t1", "2026-10-15",
                client=ExtractionClient(output(invalid)))
            expected = [("qty", 2)] if invalid["name"] == "qty" else []
            self.assertEqual([(e.name, e.value) for e in result.entities], expected)
            self.assertTrue(result.uncertainties)

    async def test_identifier_prefix_is_not_evidence_for_a_different_code(self):
        for name, value, text in (
            ("sku", "SKU-AP-X", "SKU-AP-XX"),
            ("order_id", "ORDER-12", "ORDER-123"),
        ):
            with self.subTest(name=name):
                result = await perceive(
                    text, [], "t1", "2026-10-15",
                    client=ExtractionClient(output(entity(name, value, text))))
                self.assertEqual([(e.name, e.value) for e in result.entities], [(name, text)])
                self.assertTrue(result.uncertainties)
