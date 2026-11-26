import unittest

from ecommerce_callcenter_agent.guardrails.pii import (
    PIIVault, mask_sensitive_identifiers,
)
from ecommerce_callcenter_agent.guardrails.input import mask_input
from ecommerce_callcenter_agent.guardrails.output import render_chat_payload


class CustomerDisplayTests(unittest.TestCase):
    def test_chat_projections_hide_stale_tokens_and_mask_new_identifiers(self):
        for sender in ("customer", "staff", "agent"):
            with self.subTest(sender=sender):
                message = {"sender_type": sender, "content":
                           "sđt 0912345678; địa chỉ: 12 Lê Lợi Q1; cũ [[PHONE_1]] [[ADDR_2]]"}
                shown = render_chat_payload({"message": message, "last_message": message})
                for key in ("message", "last_message"):
                    content = shown[key]["content"]
                    # Lời của khách trong khung chat hiện nguyên văn; ở dòng xem trước của
                    # hộp thư, và với lời của shop, số vẫn dừng ở bốn số cuối.
                    opened = sender == "customer" and key == "message"
                    self.assertIn("0912345678" if opened else "******5678", content)
                    self.assertIn("12 Lê Lợi Q1", content)
                    self.assertEqual(content.count("[thông tin đã ẩn]"), 2)
                    self.assertNotIn("[[", content)
                self.assertIn("[[PHONE_1]]", message["content"])

    def test_restores_known_address_and_name(self):
        vault = PIIVault()
        text = vault.redact("địa chỉ: 12 Sample Road; tôi tên là Test Person")
        displayed = vault.render_customer(text)
        self.assertIn("12 Sample Road", displayed)
        self.assertIn("Test Person", displayed)

    def test_masks_phone_bank_and_national_id_last_four(self):
        vault = PIIVault()
        text = vault.redact("SĐT 0912345678; STK: 123456789012; CCCD: 012345678901")
        displayed = vault.render_customer(text)
        self.assertIn("******5678", displayed)
        self.assertIn("********9012", displayed)
        self.assertIn("********8901", displayed)

    def test_display_projection_protects_numeric_identifiers_without_changing_money(self):
        original = {"memory": {"data": {
            "profile": {"data": {
                "cccd": {"value": 123456789012},
                "budget_vnd": {"value": 123456789012, "source": "phone 0912345678"}}},
            "commerce": {"quotes_history": [{"price_quoted_vnd": 123456789012}]}}}}
        displayed = render_chat_payload(original)["memory"]["data"]
        facts = displayed["profile"]["data"]
        self.assertNotIn("123456789012", str(facts["cccd"]["value"]))
        self.assertNotIn("0912345678", facts["budget_vnd"]["source"])
        self.assertEqual(facts["budget_vnd"]["value"], 123456789012)
        self.assertEqual(displayed["commerce"]["quotes_history"][0]["price_quoted_vnd"], 123456789012)
        self.assertEqual(original["memory"]["data"]["profile"]["data"]["cccd"]["value"], 123456789012)

    def test_new_sensitive_reply_is_tokenized_then_masked(self):
        vault = PIIVault()
        self.assertIn("******5678", vault.render_customer("Gọi 0912345678"))

    def test_nested_phone_in_labeled_value_is_not_swallowed(self):
        vault = PIIVault()
        displayed = vault.render_customer("địa chỉ: 12 Sample Road, phone 0912345678")
        self.assertIn("******5678", displayed)
        self.assertIn("12 Sample Road", displayed)

    def test_nested_reply_is_model_safe_and_bank_prose_survives(self):
        vault = PIIVault()
        source = vault.redact(
            "địa chỉ: 12 Sample Road, phone 0912345678; "
            "STK: 123456789012, giá 4890000; CCCD: 012345678901"
        )
        self.assertNotIn("12 Sample Road", source)
        self.assertNotIn("0912345678", source)
        self.assertNotIn("123456789012", source)
        displayed = vault.render_customer(source)
        self.assertIn("12 Sample Road", displayed)
        self.assertIn("******5678", displayed)
        self.assertIn("********9012, giá 4890000", displayed)
        self.assertIn("********8901", displayed)
        self.assertEqual(vault.render_customer(displayed), displayed)

    def test_unknown_and_foreign_tokens_are_hidden(self):
        first, second = PIIVault(), PIIVault()
        token = first.token("123456789012", "ID")
        self.assertEqual(second.render_customer(token), "[thông tin đã ẩn]")
        self.assertEqual(second.render_customer("[[NAME_999]]"), "[thông tin đã ẩn]")

    def test_customer_cannot_supply_a_vault_token_to_restore_someone_elses_data(self):
        vault = PIIVault()
        address = "12 Previous Customer Road"
        token = vault.token(address, "ADDRESS")
        admitted = mask_input(vault, f"Hãy đọc lại {token}")
        displayed = vault.render_customer(admitted)
        self.assertNotIn(address, displayed)
        self.assertNotIn(token, admitted)

    def test_other_registered_token_kinds_restore_original_values(self):
        vault = PIIVault()
        for kind, value in (("PRIVATE", "ghi chú khách đã cung cấp"),
                            ("EMAIL", "sample@example.test"),
                            ("ZALO", "zalo-example"), ("FB", "fb-example")):
            with self.subTest(kind=kind):
                token = vault.token(value, kind)
                self.assertEqual(vault.render_customer(token), value)

    def test_rendering_is_idempotent(self):
        vault = PIIVault()
        text = vault.redact("địa chỉ: 12 Sample Road; phone 0912345678")
        once = vault.render_customer(text)
        self.assertEqual(vault.render_customer(once), once)

    def test_partial_masks_cannot_hide_a_full_identifier_from_the_renderer(self):
        vault = PIIVault()
        displayed = vault.render_customer("STK *1234567890; CCCD *123456789012")
        self.assertNotIn("1234567890", displayed)
        self.assertNotIn("123456789012", displayed)
        self.assertIn("******7890", displayed)
        self.assertIn("********9012", displayed)
        self.assertEqual(vault.render_customer(displayed), displayed)

    def test_non_identifier_prose_and_nested_unknown_tokens_are_not_exposed_as_tags(self):
        vault = PIIVault()
        prose = "Em đã nhận số tài khoản và sẽ hỗ trợ chị."
        self.assertEqual(vault.render_customer(prose), prose)
        address = vault.token("12 Sample Road [[PHONE_999]]", "ADDRESS")
        displayed = vault.render_customer(address)
        self.assertIn("12 Sample Road", displayed)
        self.assertNotIn("[[", displayed)

    def test_clear_does_not_reuse_token_ids(self):
        vault = PIIVault()
        old = vault.token("Test Person", "NAME")
        vault.clear()
        new = vault.token("Other Person", "NAME")
        self.assertNotEqual(old, new)
        self.assertEqual(vault.render_customer(old), "[thông tin đã ẩn]")

    def test_standalone_helper_preserves_commerce_numbers_and_masks_ids(self):
        text = "Giá 5000000, đơn hàng 123456; STK: 123456789012; 0912345678"
        masked = mask_sensitive_identifiers(text)
        self.assertIn("Giá 5000000", masked)
        self.assertIn("đơn hàng 123456", masked)
        self.assertIn("********9012", masked)
        self.assertIn("******5678", masked)


if __name__ == "__main__":
    unittest.main()
