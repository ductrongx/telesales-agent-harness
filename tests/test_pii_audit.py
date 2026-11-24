import unittest

from ecommerce_callcenter_agent.guardrails.pii import PIIVault


class AuditRenderingTests(unittest.TestCase):
    def test_audit_view_uses_stars_not_vault_tokens_or_raw_pii(self):
        vault = PIIVault()
        phone = vault.token("0912345678", "PHONE")
        bank = vault.token("1234567890", "BANK")
        national_id = vault.token("123456789012", "ID")
        name = vault.token("Nguyen Van A", "NAME")
        address = vault.token("12 Duong Mau", "ADDRESS")
        email = vault.token("a@example.com", "EMAIL")

        rendered = vault.render_audit(
            f"{phone} {bank} {national_id} {name} {address} {email}")

        self.assertEqual(rendered, "******5678 ******7890 ********9012 **** **** ****")
        for value in ("0912345678", "1234567890", "123456789012", "Nguyen Van A",
                      "12 Duong Mau", "a@example.com", "[["):
            self.assertNotIn(value, rendered)

    def test_audit_view_recurses_through_tool_trace(self):
        vault = PIIVault()
        phone = vault.token("0912345678", "PHONE")
        rendered = vault.render_audit_data({"args": {"customer_phone": phone}})
        self.assertEqual(rendered, {"args": {"customer_phone": "******5678"}})


class LabelledValueTests(unittest.TestCase):
    """A labelled value is what the label names; the rest of the message stays readable."""

    def test_an_address_ends_with_its_sentence(self):
        cases = {
            "Dạ với địa chỉ số 25 Nguyễn Xí, Bình Thạnh nhé. Đơn này được miễn phí vận chuyển ạ.":
                ("số 25 Nguyễn Xí, Bình Thạnh", "Đơn này được miễn phí vận chuyển ạ."),
            "địa chỉ: 12 Lê Lợi, P. Bến Nghé, Q. 1, TP. HCM. Máy này giá bao nhiêu?":
                ("12 Lê Lợi, P. Bến Nghé, Q. 1, TP. HCM", "Máy này giá bao nhiêu?"),
            "địa chỉ số 5 đường Hoa Sữa, quận 3. Giao mấy ngày em?":
                ("số 5 đường Hoa Sữa, quận 3", "Giao mấy ngày em?"),
        }
        for text, (address, rest) in cases.items():
            with self.subTest(text=text):
                vault = PIIVault()
                audit = vault.render_audit(text)
                self.assertIn(address, vault._values.values())
                self.assertTrue(audit.endswith(rest), audit)
                self.assertNotIn(address, audit)

    def test_a_name_ends_at_its_comma(self):
        vault = PIIVault()
        audit = vault.render_audit("tôi tên là Minh, cho hỏi máy này còn hàng không?")
        self.assertEqual(list(vault._values.values()), ["Minh"])
        self.assertTrue(audit.endswith(", cho hỏi máy này còn hàng không?"), audit)


if __name__ == "__main__":
    unittest.main()
