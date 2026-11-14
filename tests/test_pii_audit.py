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


if __name__ == "__main__":
    unittest.main()
