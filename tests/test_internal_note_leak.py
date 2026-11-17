"""A host note the model copied into its answer never reaches the customer."""
import unittest

from ecommerce_callcenter_agent.agent.nodes.respond import finalize_reply
from ecommerce_callcenter_agent.agent.persona import closing_line, strip_internal_notes
from tests.test_turn_contracts import conversation

LEAK = ("CHUYỂN NHÂN VIÊN. [handoff-transfer reason: customer says third contact without being "
        "advised; escalation required for repeated unresolved contact. C029 identity resolved; "
        "do not send customer_phone/customer_name.]")


class InternalNoteLeakTests(unittest.TestCase):
    def test_the_leaked_note_is_removed_entirely(self):
        out = strip_internal_notes(LEAK)
        for fragment in ("[", "CHUYỂN NHÂN VIÊN", "customer_phone", "reason"):
            self.assertNotIn(fragment, out)
        self.assertEqual(out.strip(), "")

    def test_a_note_after_a_real_sentence_leaves_the_sentence(self):
        out = strip_internal_notes("Dạ em đã ghi nhận ạ. " + LEAK)
        self.assertEqual(out, "Dạ em đã ghi nhận ạ.")

    def test_pii_tokens_survive(self):
        text = "Em sẽ gọi lại số [[PHONE_1]] cho [[NAME_2]] nhé."
        self.assertEqual(strip_internal_notes(text), text)

    def test_ordinary_sentences_with_staff_wording_are_unchanged(self):
        text = "Dạ, em đã gửi yêu cầu để nhân viên tiếp nối tư vấn cho chị ạ."
        self.assertEqual(strip_internal_notes(text), text)

    def test_all_capitals_label_with_a_colon_is_dropped(self):
        out = strip_internal_notes("CHUYỂN NHÂN VIÊN: BẮT BUỘC trong lượt này. Dạ em chào chị ạ.")
        self.assertEqual(out, "Dạ em chào chị ạ.")

    def test_short_capitals_are_not_labels(self):
        text = "Dạ máy này có HEPA H13 ạ."
        self.assertEqual(strip_internal_notes(text), text)

    def test_finalize_reply_of_only_a_note_on_a_continuation_is_the_closing_line(self):
        state = conversation(("c", "Đây là lần thứ ba chị liên hệ"))
        self.assertEqual(finalize_reply(LEAK, state, continuation=True), closing_line(state))

    def test_finalize_reply_of_only_a_note_on_a_normal_turn_is_a_checking_line(self):
        state = conversation(("c", "Đây là lần thứ ba chị liên hệ"))
        self.assertIn("kiểm tra lại", finalize_reply(LEAK, state))


if __name__ == "__main__":
    unittest.main()
