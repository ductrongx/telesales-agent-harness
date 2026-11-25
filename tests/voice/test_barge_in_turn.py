"""Barge-in classification and end-of-turn rules."""
import unittest

from ecommerce_callcenter_agent.voice.barge_in import classify, is_backchannel, is_echo, split_heard
from ecommerce_callcenter_agent.voice.config import TurnConfig
from ecommerce_callcenter_agent.voice.turn import endpoint_wait_ms, hold_signal

BOT = "Dạ mẫu X hiện có giá bốn triệu tám trăm chín mươi nghìn đồng ạ"


class BackchannelTests(unittest.TestCase):
    def test_acknowledgements_in_different_forms(self):
        for text in ("dạ", "Vâng ạ.", "ừ ừ", "dạ vâng", "ờ", "được rồi", "ok", "Dạ dạ!", "ừm"):
            with self.subTest(text=text):
                self.assertTrue(is_backchannel(text))

    def test_anything_with_content_is_not(self):
        for text in ("khoan đã", "dạ nhưng giá cao quá", "cho chị hỏi cái này", "không", "chờ chút",
                     "dạ cho chị hỏi", "vâng em nói tiếp đi ạ"):
            with self.subTest(text=text):
                self.assertFalse(is_backchannel(text))

    def test_empty_is_not_a_backchannel(self):
        self.assertFalse(is_backchannel(""))
        self.assertFalse(is_backchannel("..."))


class EchoTests(unittest.TestCase):
    def test_the_bots_own_words_coming_back(self):
        self.assertTrue(is_echo("mẫu X hiện có giá bốn triệu", BOT))
        self.assertTrue(is_echo("giá bốn triệu tám trăm", BOT))
        self.assertTrue(is_echo("hiện có giá", BOT))

    def test_the_customers_words_are_not(self):
        self.assertFalse(is_echo("cho chị hỏi giá", BOT))
        self.assertFalse(is_echo("khoan đã", BOT))

    def test_nothing_to_compare_is_not_echo(self):
        self.assertFalse(is_echo("", BOT))
        self.assertFalse(is_echo("dạ", ""))


class ClassifyTests(unittest.TestCase):
    def test_noise_under_the_minimum_is_ignored(self):
        self.assertEqual(classify("khoan", speech_ms=120, recently_played=BOT), "ignore")

    def test_each_class(self):
        self.assertEqual(classify("giá bốn triệu tám trăm", speech_ms=500, recently_played=BOT), "echo")
        self.assertEqual(classify("vâng ạ", speech_ms=450, recently_played=BOT), "backchannel")
        self.assertEqual(classify("khoan đã em", speech_ms=500, recently_played=BOT), "interrupt")

    def test_speech_without_words_waits_then_interrupts(self):
        self.assertEqual(classify("", speech_ms=500, recently_played=BOT), "pending")
        self.assertEqual(classify("", speech_ms=900, recently_played=BOT), "interrupt")

    def test_a_question_that_starts_with_an_acknowledgement_is_an_interruption(self):
        self.assertEqual(classify("dạ vậy giá bao nhiêu", speech_ms=700, recently_played=BOT), "interrupt")


class SplitHeardTests(unittest.TestCase):
    SENTENCES = [("Dạ mẫu X giá bốn triệu.", 2000), ("Chị muốn em giữ đơn không ạ?", 2000)]

    def test_whole_sentences(self):
        self.assertEqual(split_heard(self.SENTENCES, 2000),
                         ("Dạ mẫu X giá bốn triệu.", "Chị muốn em giữ đơn không ạ?"))
        self.assertEqual(split_heard(self.SENTENCES, 4000), (
            "Dạ mẫu X giá bốn triệu. Chị muốn em giữ đơn không ạ?", ""))
        self.assertEqual(split_heard(self.SENTENCES, 0)[0], "")

    def test_a_sentence_cut_in_the_middle_is_cut_at_a_word(self):
        heard, unheard = split_heard(self.SENTENCES, 1000)
        self.assertEqual(heard, "Dạ mẫu X")
        self.assertEqual(unheard, "giá bốn triệu. Chị muốn em giữ đơn không ạ?")

    def test_heard_never_claims_more_than_was_played(self):
        for position in range(0, 4001, 250):
            heard, unheard = split_heard(self.SENTENCES, position)
            joined = (heard + " " + unheard).split()
            self.assertEqual(joined, " ".join(s for s, _ in self.SENTENCES).split())


class HoldSignalTests(unittest.TestCase):
    def test_a_thought_left_open(self):
        for text in ("chị muốn lấy cái màu đỏ nhưng mà", "giá thì được rồi với lại", "để chị",
                     "em cho chị hỏi là", "ờ", "chị thấy cái này ừm", "màu đỏ hay", "bên em có bảo hành và"):
            with self.subTest(text=text):
                self.assertEqual(hold_signal(text), "hold")

    def test_a_closed_sentence(self):
        for text in ("chị lấy màu trắng nhé", "giá bao nhiêu vậy em", "còn hàng không", "vâng ạ",
                     "để chị hỏi chồng đã nha", "thế thôi"):
            with self.subTest(text=text):
                self.assertEqual(hold_signal(text), "close")

    def test_neither(self):
        for text in ("chị lấy cái màu đỏ", "phòng khoảng hai mươi lăm mét vuông", ""):
            with self.subTest(text=text):
                self.assertEqual(hold_signal(text), "neutral")


class EndpointWaitTests(unittest.TestCase):
    CFG = TurnConfig(commit_confident_ms=200, commit_max_ms=1300, smart_turn_threshold=0.5)

    def test_a_hanging_thought_always_waits_the_longest(self):
        self.assertEqual(endpoint_wait_ms("hold", 0.95, self.CFG), 1300)

    def test_a_confident_model_commits_fast(self):
        self.assertEqual(endpoint_wait_ms("neutral", 0.9, self.CFG), 200)
        self.assertEqual(endpoint_wait_ms("close", 0.35, self.CFG), 200)

    def test_an_unsure_model_waits_longer_the_less_sure_it_is(self):
        waits = [endpoint_wait_ms("neutral", p, self.CFG) for p in (0.45, 0.3, 0.1, 0.0)]
        self.assertEqual(waits, sorted(waits))
        self.assertEqual(waits[-1], 1300)
        self.assertGreater(waits[0], 200)

    def test_no_model_output_yet_is_treated_as_unsure(self):
        self.assertGreaterEqual(endpoint_wait_ms("neutral", None, self.CFG), 200)

    def test_a_close_particle_does_not_override_a_very_unsure_model(self):
        self.assertGreater(endpoint_wait_ms("close", 0.05, self.CFG), 200)


if __name__ == "__main__":
    unittest.main()
