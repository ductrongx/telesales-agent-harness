"""Recording extraction preserves source attribution despite malformed model output."""
import json
import unittest

from litellm import ModelResponse

from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.perception.pipeline import RecordingTurn, prepare_recording


class Client:
    def __init__(self, factory):
        self.factory = factory
        self.calls = 0

    async def acompletion(self, *, messages, **kwargs):
        self.calls += 1
        value = self.factory(json.loads(messages[-1]["content"]))
        if isinstance(value, Exception):
            raise value
        return ModelResponse(choices=[{"message": {
            "role": "assistant", "content": value if isinstance(value, str) else json.dumps(value),
        }}])


def row(*entities):
    return {"intent": "inquiry", "entities": list(entities), "uncertainties": [], "draft_rejections": []}


def entity(turn, name, value, evidence):
    return {"name": name, "value": value, "source_turn_id": turn, "source_text": evidence,
            "polarity": "assert"}


class RecordingRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def prepare(self, client, batch_size=12):
        return await prepare_recording(
            [RecordingTurn("t1", "Giá năm triệu đồng. SKU-AP-X"),
             RecordingTurn("t2", "Số điện thoại 0912345678")],
            "recording", "2026-10-15", client=client, vault=PIIVault(), batch_size=batch_size,
        )

    async def test_provider_or_json_failure_recovers_every_turn_without_retry(self):
        for response in (RuntimeError("private provider failure"), "truncated {"):
            with self.subTest(response=type(response).__name__):
                client = Client(lambda _: response)
                result = await self.prepare(client)
                self.assertEqual(client.calls, 1)
                self.assertIn(("price_vnd", 5000000), [(e.name, e.value) for e in result.turns["t1"].perception.entities])
                phone = next(e for e in result.turns["t2"].perception.entities if e.name == "phone_ref")
                self.assertEqual(result.vault.resolve(phone.value, "PHONE"), "0912345678")
                self.assertEqual(phone.source_turn_id, "t2")
                self.assertNotIn("0912345678", result.perception.model_dump_json())
                self.assertTrue(any("regex fallback" in note for note in result.perception.uncertainties))

    async def test_bad_entity_does_not_erase_valid_sibling(self):
        client = Client(lambda _: row(
            entity("recording", "category", "air purifier", "SKU-AP-X"),
            entity("recording", "qty", {"count": 1}, "SKU-AP-X"),
        ))
        result = await self.prepare(client)
        values = [(e.name, e.value) for e in result.turns["t1"].perception.entities]
        self.assertIn(("category", "air purifier"), values)
        self.assertIn(("price_vnd", 5000000), values)
        self.assertNotIn("qty", {name for name, _ in values})

    async def test_wrong_scalar_types_do_not_enter_recording_entities(self):
        invalid = [
            entity("recording", "room_area_m2", "25", "SKU-AP-X"),
            entity("recording", "in_stock", "true", "SKU-AP-X"),
            entity("recording", "return_days", True, "SKU-AP-X"),
            entity("recording", "category", {"name": "air purifier"}, "SKU-AP-X"),
        ]
        result = await self.prepare(Client(lambda _: row(*invalid)))
        names = {e.name for e in result.turns["t1"].perception.entities}
        self.assertTrue(names.isdisjoint({"room_area_m2", "in_stock", "return_days", "category"}))
        self.assertIn("price_vnd", names)

    async def test_reordered_entities_keep_requested_chronology_and_sources(self):
        client = Client(lambda _: row(
            entity("recording", "phone_ref", "[[PHONE_1]]", "[[PHONE_1]]"),
            entity("recording", "category", "air purifier", "SKU-AP-X"),
        ))
        result = await self.prepare(client)
        self.assertEqual(list(result.turns), ["t1", "t2"])
        category = next(e for e in result.perception.entities if e.name == "category")
        phone = next(e for e in result.perception.entities if e.name == "phone_ref")
        self.assertEqual(category.source_turn_id, "t1")
        self.assertEqual(phone.source_turn_id, "t2")
        self.assertEqual(result.vault.resolve(phone.value, "PHONE"), "0912345678")

    async def test_unattributable_entity_preserves_siblings_and_recovers_missing_turn(self):
        client = Client(lambda _: row(
            entity("recording", "category", "air purifier", "SKU-AP-X"),
            entity("recording", "outcome", "confirmed", "không có trong recording"),
        ))
        result = await self.prepare(client)
        self.assertIn(("category", "air purifier"), [
            (e.name, e.value) for e in result.turns["t1"].perception.entities])
        self.assertNotIn("outcome", {e.name for e in result.perception.entities})
        phone = next(e for e in result.turns["t2"].perception.entities if e.name == "phone_ref")
        self.assertEqual(result.vault.resolve(phone.value, "PHONE"), "0912345678")

    async def test_failed_batch_does_not_block_later_batch(self):
        client = Client(lambda payload: "bad JSON" if "SKU-AP-X" in payload["text"] else row(
            entity("recording", "category", "contact", "[[PHONE_1]]"),
        ))
        result = await self.prepare(client, batch_size=1)
        self.assertEqual(client.calls, 2)
        self.assertTrue(any(e.name == "sku" for e in result.turns["t1"].perception.entities))
        category = next(e for e in result.turns["t2"].perception.entities if e.name == "category")
        self.assertEqual(category.value, "contact")
        self.assertEqual(category.source_turn_id, "t2")

    async def test_llm_sku_is_kept_without_literal_code_in_speech(self):
        client = Client(lambda _: row(
            entity("recording", "sku", "SKU-AP-X", "máy lọc không khí AirPure X"),
        ))
        result = await prepare_recording(
            [RecordingTurn("t1", "Anh hỏi máy lọc không khí AirPure X")],
            "recording", "2026-10-15", client=client, vault=PIIVault(),
        )
        self.assertIn(("sku", "SKU-AP-X"), [
            (e.name, e.value) for e in result.perception.entities])

    async def test_llm_recovers_order_without_regex_label(self):
        client = Client(lambda _: row(
            entity("recording", "order_id", "AB1234", "Về đơn AB1234 giúp tôi"),
        ))
        result = await prepare_recording(
            [RecordingTurn("t1", "Về đơn AB1234 giúp tôi")],
            "recording", "2026-10-15", client=client, vault=PIIVault(),
        )
        order = next(e for e in result.perception.entities if e.name == "order_id")
        self.assertEqual(order.value, "AB1234")
        self.assertEqual(order.source_turn_id, "t1")
