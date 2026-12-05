"""What may be kept or exported word for word, and what may not.

The organisers allow a phone number and an address to be kept and exported as the system
used them; an ID or bank account number must never appear word for word. Sentences here are
written for these tests, not taken from any scenario.
"""
import re
import tempfile
import unittest
from pathlib import Path

from ecommerce_callcenter_agent.chat import ChatStore
from ecommerce_callcenter_agent.guardrails.output import render_chat_payload
from ecommerce_callcenter_agent.guardrails.pii import (
    TOKEN, PIIVault, mask_verbatim_identifiers,
)

ID_NUMBER = "034512345678"
ACCOUNT = "9704123456789012"


class NameLabelTests(unittest.TestCase):
    def names(self, text):
        vault = PIIVault()
        vault.redact(text)
        return [value for token, value in vault._values.items() if token.startswith("[[NAME_")]

    def test_a_customer_naming_themselves_in_several_ways(self):
        cases = {
            "tôi tên là Bình": "Bình",
            "mình tên Hoa nha": "Hoa",
            "em tên là Lan, giao về quận 3": "Lan",
            "tên của em là Thu Cúc": "Thu Cúc",
            "tên tôi là Đức": "Đức",
            "họ và tên: Nguyễn Văn An": "Nguyễn Văn An",
            "Tên mình là Trần Thị Hoa, sđt 0912345678": "Trần Thị Hoa",
        }
        for text, name in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.names(text), [name])

    def test_asking_for_a_name_is_not_a_name(self):
        for text in ("Chị tên gì ạ?", "Cho em xin tên chị ạ", "tên chị là gì vậy",
                     "tên sản phẩm là máy lọc"):
            with self.subTest(text=text):
                self.assertEqual(self.names(text), [])


class VerbatimMaskTests(unittest.TestCase):
    def test_audit_masks_accounts_when_words_intervene_before_the_number(self):
        for words in ("số tài khoản nhận tiền", "tài khoản ngân hàng nhận hoàn", "tài khoản Techcombank"):
            with self.subTest(words=words):
                text = f"{words} {ACCOUNT}. Đơn OD202612050001 vẫn đọc được."
                audited = PIIVault().render_audit(text)
                self.assertNotIn(ACCOUNT, audited)
                self.assertIn("************9012", audited)
                self.assertIn("OD202612050001", audited)
    def test_an_id_and_an_account_keep_only_their_last_four(self):
        text = f"CCCD {ID_NUMBER}, số tài khoản {ACCOUNT}, hoặc cứ {ACCOUNT} nhé"
        masked = mask_verbatim_identifiers(text)
        self.assertNotIn(ID_NUMBER, masked)
        self.assertNotIn(ACCOUNT, masked)
        self.assertIn("********5678", masked)
        self.assertIn("************9012", masked)

    def test_a_phone_an_address_and_money_stay_as_said(self):
        text = "sđt 0912345678, địa chỉ 25 Nguyễn Huệ, Quận 1, giá 5.890.000đ, mã đơn OD600001"
        self.assertEqual(mask_verbatim_identifiers(text), text)

    def test_a_plus84_phone_stays(self):
        self.assertEqual(mask_verbatim_identifiers("gọi +84 912 345 678 nhé"),
                         "gọi +84 912 345 678 nhé")


class SystemRenderTests(unittest.TestCase):
    """The exported tool calls and memory writes: real phone and address, never an ID."""

    def setUp(self):
        self.vault = PIIVault()
        self.text = self.vault.redact(
            f"sđt 0912345678 địa chỉ: 25 Nguyễn Huệ, Quận 1. CCCD {ID_NUMBER}")

    def test_phone_and_address_are_the_real_values(self):
        data = self.vault.render_system_data(
            {"customer_phone": re.search(r"\[\[PHONE_\d+\]\]", self.text).group(),
             "lines": [{"qty": 1}], "note": self.text})
        self.assertEqual(data["customer_phone"], "0912345678")
        self.assertIn("25 Nguyễn Huệ, Quận 1", data["note"])
        self.assertEqual(data["lines"], [{"qty": 1}])

    def test_an_id_is_masked_and_no_token_is_left(self):
        rendered = self.vault.render_system(self.text)
        self.assertNotIn(ID_NUMBER, rendered)
        self.assertIn("********5678", rendered)
        self.assertIsNone(TOKEN.search(rendered))

    def test_the_audit_view_still_hides_the_address(self):
        self.assertNotIn("25 Nguyễn Huệ", self.vault.render_audit(self.text))

    def test_a_token_the_vault_never_issued_stays_hidden(self):
        self.assertEqual(self.vault.render_system("[[PHONE_99]]"), "[thông tin đã ẩn]")

    def test_restore_gives_an_address_back_only_for_the_asked_kinds(self):
        self.assertIn("25 Nguyễn Huệ", self.vault.restore(self.text))
        self.assertIsNotNone(TOKEN.search(self.vault.restore(self.text)))  # phone, ID stay tokens


class StoredAndDisplayedMessageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ChatStore(Path(self.tmp.name) / "chat.sqlite")
        self.store.migrate()
        self.conv = self.store.create_conversation(
            channel="web_chat", call_date="2026-11-24", identifiers={})

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def begin(self, mid, content):
        return self.store.begin_message(
            self.conv["id"], client_message_id=mid, content=content,
            sender_type="customer", sender_id=self.conv["id"])

    def test_the_stored_message_holds_no_id_or_account_number(self):
        said = f"CCCD {ID_NUMBER}, số tài khoản {ACCOUNT}, sđt 0912345678, địa chỉ 25 Nguyễn Huệ"
        stored = self.begin("m1", said)["message"]["content"]
        self.assertNotIn(ID_NUMBER, stored)
        self.assertNotIn(ACCOUNT, stored)
        self.assertIn("0912345678", stored)
        self.assertIn("25 Nguyễn Huệ", stored)
        rows = self.store._conn.execute("SELECT content FROM messages").fetchall()
        events = self.store._conn.execute("SELECT data FROM events").fetchall()
        for text in [r[0] for r in rows] + [e[0] for e in events]:
            self.assertNotIn(ID_NUMBER, text)
            self.assertNotIn(ACCOUNT, text)

    def test_a_retry_of_the_same_words_is_the_same_message(self):
        said = f"CCCD {ID_NUMBER} nhé"
        first = self.begin("m1", said)
        again = self.begin("m1", said)
        self.assertFalse(again["is_new"])
        self.assertEqual(first["message"]["id"], again["message"]["id"])

    def test_the_customer_sees_a_readable_message_not_tokens(self):
        """Lời của khách đọc lại nguyên văn; câu của shop nhắc lại thì che."""
        content = "sđt 0912345678, địa chỉ 25 Nguyễn Huệ"
        shown = render_chat_payload({"sender_type": "customer", "content": content})["content"]
        self.assertIn("0912345678", shown)
        self.assertIn("25 Nguyễn Huệ", shown)
        self.assertIsNone(TOKEN.search(shown))
        echoed = render_chat_payload({"sender_type": "agent", "content": content})["content"]
        self.assertIn("******5678", echoed)
        self.assertNotIn("0912345678", echoed)


if __name__ == "__main__":
    unittest.main()
