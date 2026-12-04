"""A name that starts with "La"/"Là" is not the word "là": "chị tên Lan" masks "Lan", not "n"."""
import unittest

from ecommerce_callcenter_agent.guardrails.pii import PIIVault


class NameLabelBoundaryTests(unittest.TestCase):
    def masked(self, text):
        vault = PIIVault()
        return vault.redact(text), list(vault._values.values())

    def test_name_beginning_with_la_is_kept_whole(self):
        for text, name in [("Shop ơi chị tên Lan, chị cần máy lọc", "Lan"),
                           ("em ten Lan", "Lan"), ("mình tên Lâm", "Lâm"),
                           ("họ và tên Lam Thi Ha", "Lam Thi Ha")]:
            with self.subTest(text=text):
                _, values = self.masked(text)
                self.assertEqual(values, [name])

    def test_explicit_la_still_works(self):
        for text, name in [("chị tên là Lan nhé", "Lan"), ("anh ten la Nguyen Van An", "Nguyen Van An")]:
            with self.subTest(text=text):
                self.assertEqual(self.masked(text)[1], [name])

    def test_later_words_are_not_masked_letter_by_letter(self):
        vault = PIIVault()
        vault.redact("chị tên Lan")
        self.assertEqual(vault.redact("cho tôi gặp nhân viên"), "cho tôi gặp nhân viên")


if __name__ == "__main__":
    unittest.main()
