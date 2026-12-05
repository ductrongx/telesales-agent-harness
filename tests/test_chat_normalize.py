"""Messaging spelling is an interpretation view, never replacement evidence."""
import json
import unicodedata
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.memory import MemoryServices
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.guardrails.input import mask_input
from ecommerce_callcenter_agent.guardrails.pii import PIIVault, TOKEN
from ecommerce_callcenter_agent.perception.normalize import normalize
from ecommerce_callcenter_agent.perception.numbers import money_values
from ecommerce_callcenter_agent.perception.pipeline import prepare_and_perceive
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from ecommerce_callcenter_agent.rag.schemas import SearchResult


def response(*entities):
    return {"intent": "inquiry", "entities": list(entities), "uncertainties": [], "draft_rejections": []}


class Client:
    def __init__(self, factory=None):
        self.factory = factory or (lambda _: response())
        self.payloads = []

    async def acompletion(self, *, messages, **kwargs):
        payload = json.loads(messages[-1]["content"])
        self.payloads.append(payload)
        return ModelResponse(choices=[{"message": {
            "role": "assistant", "content": json.dumps(self.factory(payload)),
        }}])


class SalesClient(Client):
    def __init__(self):
        super().__init__()
        self.prompts = []

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            return await super().acompletion(messages=messages, **kwargs)
        self.prompts.append(messages)
        return ModelResponse(choices=[{"message": {
            "role": "assistant", "content": "Dạ em đã ghi nhận ạ.",
        }}])


class MessagingNormalizationTests(unittest.TestCase):
    def test_live_chat_shorthand_preserves_business_meaning(self):
        from ecommerce_callcenter_agent.perception.datetimes import Slot, callback_slot
        from ecommerce_callcenter_agent.perception.intent import read

        order = normalize("e chot 1c airpure x cod nhe")
        self.assertIn("em chốt 1 cái", order)
        self.assertEqual(read("", order)["acts_now"], 1.0)
        for text in ("mai 9h30 call lai e nha", "goi lai e 9r sang mai"):
            normalized = normalize(text)
            self.assertEqual(read("", normalized)["callback_agreed"], 1.0)
            self.assertEqual(callback_slot(normalized, "2026-12-04"), Slot("2026-12-05T09:30"))
        self.assertEqual(read("", normalize("chi se goi lai luc 9h"))["callback_agreed"], 0.0)
        self.assertIn("OD600001 sang 20", normalize("doi dia chi don OD600001 sang 20 Thai Ha"))
        self.assertIn("địa chỉ", normalize("giao qua d/c moi dc k"))
        self.assertIn("bảo hành bao nhiêu tháng", normalize("sp nay doi tra ntn, bh bn thang"))
        for text, amount in (("ngan sach 4tr9", 4_900_000), ("gia 4tr090", 4_090_000),
                             ("gia 4 cu 9", 4_900_000)):
            self.assertEqual(money_values(normalize(text)), {amount})
        self.assertIn("https://shop.test/d/c", normalize("xem https://shop.test/d/c"))

    def test_common_social_message_spellings_preserve_negation(self):
        cases = {
            "shop còn sp ko? ib e giá bn nhé": "shop còn sản phẩm không? nhắn tin em giá bao nhiêu nhé",
            "e mún mua sp, ngan sach toi da 5trieu": "em muốn mua sản phẩm, ngân sách tối đa 5 triệu",
            "gia bn? freeship ko, bh 12 thang, doi tra ntn?": "giá bao nhiêu? miễn phí vận chuyển không, bảo hành 12 tháng, đổi trả như thế nào?",
            "hỏi ck; hỏi vk; thanh toán ck": "hỏi chồng; hỏi vợ; thanh toán chuyển khoản",
            "k mua, dc k?": "không mua, được không?",
            "kooo đượccc khônggg": "không được không",
            "sz42 szM sizel": "size 42 size M size L",
            "hnay rep giúp e, hqua ib rùi": "hôm nay trả lời giúp em, hôm qua nhắn tin rồi",
            "chuyen bd giao ve dchi cu, tra tm": "chuyển bưu điện giao về địa chỉ cũ, trả tiền mặt",
            "chọn ck hay quet qr": "chọn chuyển khoản hay quét qr",
        }
        for original, expected in cases.items():
            with self.subTest(text=original):
                self.assertEqual(normalize(original), expected)
                self.assertEqual(normalize(expected), expected)

    def test_ambiguous_short_forms_units_and_models_are_not_blanket_rewritten(self):
        original = "k ck bh bn kg 4K 2 kg size M chị Bảo Hành"
        self.assertEqual(normalize(original), original)
        self.assertEqual(normalize("giá 500k, TV 4K, giá 2,5tr"),
                         "giá 500 nghìn, TV 4K, giá 2,5 triệu")
        self.assertEqual(normalize("500k 5tr5"), "500k 5tr5")
        self.assertEqual(money_values("500k"), {500000})
        self.assertEqual(money_values("4 trieu 890"), set())
        self.assertEqual(money_values("2,5trieu"), {2500000})
        self.assertEqual(money_values("MODEL-5TR"), set())

    def test_codes_links_and_handles_survive_even_when_they_contain_chat_aliases(self):
        original = ('SKU-SP-01 ORDER-DC-9 mã:SP mã: \'KO\' AX40 RunLite2Pro '
                    '@shop.ko #sp https://example.test/sp?ko=dc `sp ko`')
        self.assertEqual(normalize(original), original)
        self.assertEqual(normalize("mã SP; model sz42; mã:CK; size M"),
                         "mã SP; model sz42; mã:CK; size M")
        vault = PIIVault()
        self.assertEqual(mask_input(vault, "mã SKU-DC: ko"), "mã SKU-DC: ko")

    def test_unicode_whitespace_and_emoji_do_not_change_sensitive_tokens(self):
        original = unicodedata.normalize("NFD", "  sp\u00a0\u00a0ko\t[[PHONE_1]]\n👩‍👩‍👧  ")
        self.assertEqual(normalize(original), "sản phẩm không [[PHONE_1]] 👩‍👩‍👧")
        fake_token = "[[PH\u200bONE_1]]"
        self.assertEqual(normalize(fake_token), fake_token)
        self.assertIsNone(TOKEN.search(normalize(fake_token)))
        with self.assertRaises(ValueError):
            normalize("số 0\u200b912345678")

    def test_explicit_address_aliases_are_vaulted_before_interpretation(self):
        for label in ("dc", "đc", "đ/c", "dia chi"):
            with self.subTest(label=label):
                vault = PIIVault()
                safe = mask_input(vault, label + ": 12 Sample Road; ko đổi")
                self.assertNotIn("Sample Road", safe)
                self.assertIn("[[ADDR_", safe)
                self.assertNotIn("Sample Road", normalize(safe))
        self.assertEqual(normalize(mask_input(PIIVault(), "dc ko?")), "được không?")

    def test_grouped_phone_with_repeated_spaces_is_masked_before_model(self):
        raw = "0  912  345  678"
        safe = mask_input(PIIVault(), "sđt: " + raw)
        self.assertNotIn(raw, safe)
        self.assertIn("[[PHONE_", safe)
        self.assertIn("[[PHONE_", normalize(safe))


class RuntimeMessagingTests(unittest.IsolatedAsyncioTestCase):
    async def test_zalo_and_facebook_runtime_recover_budget_from_normalized_draft(self):
        for channel in ("zalo_oa", "chat_fanpage"):
            with self.subTest(channel=channel):
                client = Client()
                runtime = AgentRuntime(client=client)
                original = "ngan sach toi da 5trieu"
                result = await runtime.run(AgentRequest(
                    session_id="chat-" + channel, turn_id="t1", message=original,
                    channel=channel, call_date="2026-11-14", identifiers={},
                ), perceive_only=True)
                budget = next(e for e in result.entities if e.name == "budget_vnd")
                self.assertEqual(budget.value, 5000000)
                self.assertIn(budget.source_text, original)
                self.assertEqual(client.payloads[0]["text"], original)
                self.assertEqual(client.payloads[0]["cleaned_text"], "ngân sách tối đa 5 triệu")
                self.assertEqual(len(client.payloads), 1)

    async def test_canonical_model_quote_is_restored_to_original_chat_evidence(self):
        original = "ngan sach toi da 5trieu"
        client = Client(lambda p: response({
            "name": "budget_vnd", "value": 5000000, "source_turn_id": p["turn_id"],
            "source_text": p["cleaned_text"],
        }))
        prepared = await prepare_and_perceive(
            original, "t1", "2026-11-14", source="chat", recent_context=[],
            client=client, vault=PIIVault())
        budget = next(e for e in prepared.perception.entities if e.name == "budget_vnd")
        self.assertEqual(budget.source_text, original)
        self.assertEqual(budget.value, 5000000)
        self.assertEqual(prepared.source_text, original)

    async def test_chat_address_is_not_leaked_to_model_on_either_channel(self):
        for channel in ("zalo_oa", "chat_fanpage"):
            client = Client()
            result = await AgentRuntime(client=client).run(AgentRequest(
                session_id="address-" + channel, turn_id="t1", message="đc: 12 Sample Road; ib e nhé",
                channel=channel, call_date="2026-11-14", identifiers={},
            ), perceive_only=True)
            sent = json.dumps(client.payloads, ensure_ascii=False)
            self.assertNotIn("Sample Road", sent)
            self.assertIn("[[ADDR_", sent)
            self.assertTrue(any(e.name == "address_ref" for e in result.entities))

    async def test_audio_preparation_does_not_apply_chat_slang_rules(self):
        client = Client()
        prepared = await prepare_and_perceive(
            "sp ko", "t1", "2026-11-14", source="audio", recent_context=[],
            client=client, vault=PIIVault())
        self.assertEqual(prepared.canonical_text, "sp ko")
        self.assertEqual(client.payloads[0]["cleaned_text"], "sp ko")

    async def test_hotline_transcript_uses_audio_itn_without_chat_rewrites_or_asr(self):
        client = Client()
        with patch("ecommerce_callcenter_agent.audio.recognition.LocalRecognizer.transcribe",
                   side_effect=AssertionError("Text input must not invoke ASR")):
            result = await AgentRuntime(client=client).run(AgentRequest(
                session_id="hotline-text", turn_id="t1",
                message="sp ko; ngân sách năm triệu; gọi lại ngày mai",
                channel="hotline", call_date="2026-11-14", identifiers={},
            ), perceive_only=True)
        self.assertEqual(client.payloads[0]["cleaned_text"],
                         "sp ko; ngân sách 5000000 đồng; gọi lại 2026-11-15")
        budget = next(e for e in result.entities if e.name == "budget_vnd")
        self.assertEqual(budget.value, 5000000)
        self.assertIn(budget.source_text, client.payloads[0]["text"])

    async def test_input_mode_not_channel_decides_text_or_speech_rules(self):
        """A typed hotline call takes chat rules; ASR text on a chat channel takes speech ITN."""
        cases = [("hotline", "text", "sản phẩm không"), ("zalo_oa", "speech", "sp ko"),
                 ("hotline", None, "sp ko"), ("zalo_oa", None, "sản phẩm không")]
        for channel, mode, cleaned in cases:
            with self.subTest(channel=channel, mode=mode):
                client = Client()
                request = AgentRequest(session_id=f"mode-{channel}-{mode}", turn_id="t1",
                                       message="sp ko", channel=channel, call_date="2026-11-14",
                                       identifiers={}, input_mode=mode)
                self.assertEqual(request.spoken(), cleaned == "sp ko")
                await AgentRuntime(client=client).run(request, perceive_only=True)
                self.assertEqual(client.payloads[0]["cleaned_text"], cleaned)

    async def test_spoken_identity_and_budget_survive_hotline_to_social_memory_recall(self):
        phone = "0" + "123456789"

        class CRM:
            def __init__(self):
                self.lookups = []

            async def list_tools(self):
                return []

            async def call_tool(self, name, arguments, **kwargs):
                self.lookups.append(arguments)
                found = arguments in ({"phone": phone}, {"fb_id": "social-test"})
                return SimpleNamespace(ok=True, data={
                    "found": found, "customer_id": "C-CHANNEL",
                    "customer": {"customer_id": "C-CHANNEL", "phone": phone},
                    "sessions": [],
                })

        with SqliteMemoryStore(":memory:") as store:
            store.migrate()
            services = MemoryServices(store=store)
            crm = CRM()
            first_client = SalesClient()
            first = AgentRuntime(first_client, crm_client=crm, memory=services,
                                 turn_timeout=30)
            with patch("ecommerce_callcenter_agent.rag.selected.search_rag",
                       return_value=SearchResult("no_result")), patch(
                    "ecommerce_callcenter_agent.audio.recognition.LocalRecognizer.transcribe",
                    side_effect=AssertionError("Text input must not invoke ASR")):
                response_one = await first.run(AgentRequest(
                    session_id="hotline-first", turn_id="t1",
                    message="số điện thoại không một hai ba bốn năm sáu bảy tám chín; ngân sách năm triệu",
                    channel="hotline", call_date="2026-11-14", identifiers={},
                ))
                self.assertEqual(response_one.status, "completed")
                self.assertEqual(response_one.identity_status, "resolved")
                self.assertIn({"phone": phone}, crm.lookups)
                first_state = await first.session_state("hotline-first")
                self.assertNotIn("không một hai ba bốn", str(first_state))
                self.assertNotIn(phone, json.dumps(first_client.prompts, ensure_ascii=False))
                first.close_session(first_state)

                second_client = SalesClient()
                second = AgentRuntime(second_client, crm_client=crm, memory=services,
                                      turn_timeout=30)
                response_two = await second.run(AgentRequest(
                    session_id="social-second", turn_id="t1", message="sp ko?",
                    channel="chat_fanpage", call_date="2026-11-15",
                    identifiers={"fb_id": "social-test"},
                ))
            self.assertEqual(response_two.status, "completed")
            self.assertEqual(second_client.payloads[0]["cleaned_text"], "sản phẩm không?")
            view = await second.session_state("social-second")
            self.assertEqual(view["call_brief"]["profile_facts"]["budget_vnd"]["value"],
                             5000000)
