"""The delivery address a customer gives is kept as said, for the next call.

The organisers allow the profile to hold the real address. An ID or account number inside
it, or an address the host could not read, is not kept. Sentences are written for these tests.
"""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.memory import address_candidates
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.clock import FixedClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.projections import memory_writes_from
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CALL_DATE = date(2026, 11, 24)


def source() -> TurnSource:
    return TurnSource(business_session_ref="sess-1", source_turn_ref="t1",
                      call_date=CALL_DATE, btc_call_ref="call_1")


def turn(vault: PIIVault, said: str, *, restorer=True) -> dict:
    guarded = vault.redact(said)
    state = {"turn_id": "t1", "messages": [
        HumanMessage(content=guarded, additional_kwargs={"turn_id": "t1"})]}
    if restorer:
        state["_restore_private"] = vault.restore
    return state


class AddressCandidateTests(unittest.TestCase):
    def test_a_labelled_address_is_remembered_as_said(self):
        found = address_candidates(
            turn(PIIVault(), "địa chỉ: 25 Nguyễn Huệ, Quận 1, TP HCM"), source())
        self.assertEqual([c.value for c in found], ["25 Nguyễn Huệ, Quận 1, TP HCM"])
        self.assertEqual(found[0].canonical_key, "logistics.address")

    def test_an_address_said_straight_after_the_verb_is_remembered(self):
        said = {
            "chốt thì giao 66 Trần Hưng Đạo, quận 7 cho chị, chị chuyển khoản": "66 Trần Hưng Đạo, quận 7",
            "ship 14/2 Lê Duẩn, Hải Châu, Đà Nẵng nha": "14/2 Lê Duẩn, Hải Châu, Đà Nẵng",
            "giao về 9 Phạm Văn Đồng, Cầu Giấy, Hà Nội": "9 Phạm Văn Đồng, Cầu Giấy, Hà Nội",
        }
        for text, address in said.items():
            with self.subTest(text=text):
                found = address_candidates(turn(PIIVault(), text), source())
                self.assertEqual([c.value for c in found], [address])

    def test_a_quantity_after_the_verb_is_not_an_address(self):
        for text in ("giao 2 cái máy về nhà chị nhé", "gửi 3 Chiếc cho chị", "giao 2 Bộ nhé"):
            with self.subTest(text=text):
                self.assertEqual(address_candidates(turn(PIIVault(), text), source()), [])

    def test_nothing_is_remembered_without_the_host_restorer(self):
        self.assertEqual(address_candidates(
            turn(PIIVault(), "địa chỉ: 25 Nguyễn Huệ, Quận 1", restorer=False), source()), [])

    def test_a_turn_without_an_address_remembers_none(self):
        self.assertEqual(address_candidates(turn(PIIVault(), "máy này giá bao nhiêu"), source()), [])


class AddressStoredTests(unittest.TestCase):
    def write(self, said):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = SqliteMemoryStore(Path(tmp.name) / "memory.sqlite3")
        self.addCleanup(store.close)
        store.migrate()
        engine = WriteEngine(store, FixedClock(CALL_DATE))
        episode, _ = engine.episodes.open(
            episode_id="ep-1", customer_ref="C1", business_session_ref="sess-1",
            channel="hotline", operation_id="op-ep", btc_call_ref="call_1")
        vault = PIIVault()
        result = engine.write_turn(
            candidates=address_candidates(turn(vault, said), source()),
            subject=SessionSubject(status="resolved", customer_ref="C1"),
            source=source(), episode=episode)
        return store, result

    def test_the_real_address_is_written_and_exported(self):
        store, result = self.write("địa chỉ: 25 Nguyễn Huệ, Quận 1, TP HCM")
        writes = memory_writes_from(store, result.receipts)
        self.assertEqual([(w["key"], w["value"]) for w in writes],
                         [("address", "25 Nguyễn Huệ, Quận 1, TP HCM")])

    def test_an_id_number_inside_the_address_is_refused(self):
        store, result = self.write("địa chỉ: 25 Nguyễn Huệ 034512345678")
        self.assertEqual(memory_writes_from(store, result.receipts), [])


class RecalledAddressTests(unittest.TestCase):
    """A remembered address reaches the model as a vault token, not as the address."""

    def test_the_prompt_gets_a_token_and_the_reply_gets_the_address_back(self):
        from types import SimpleNamespace

        from ecommerce_callcenter_agent.agent.nodes.retrieval import _address_as_token

        vault = PIIVault()
        context = SimpleNamespace(trust=SimpleNamespace(vault=vault))
        profile = {"data": {"address": {"value": "25 Nguyễn Huệ, Quận 1"},
                            "payment": {"value": "COD"}}}
        shown = _address_as_token(profile, context)
        token = shown["data"]["address"]["value"]
        self.assertNotIn("Nguyễn Huệ", token)
        self.assertEqual(shown["data"]["payment"], {"value": "COD"})
        self.assertIn("25 Nguyễn Huệ, Quận 1", vault.render_customer(f"giao về {token}"))

    def test_a_profile_without_an_address_is_unchanged(self):
        from ecommerce_callcenter_agent.agent.nodes.retrieval import _address_as_token

        profile = {"data": {"payment": {"value": "COD"}}}
        self.assertEqual(_address_as_token(profile, None), profile)


if __name__ == "__main__":
    unittest.main()
