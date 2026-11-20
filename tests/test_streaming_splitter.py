"""Cutting a token stream into sentences without cutting numbers, abbreviations or codes."""
import unittest

from ecommerce_callcenter_agent.agent.streaming import MAX_SENTENCE_CHARS, SentenceSplitter


def feed_all(text, step=1):
    splitter, out = SentenceSplitter(), []
    for i in range(0, len(text), step):
        out += splitter.feed(text[i:i + step])
    tail = splitter.flush()
    return out + ([tail] if tail else [])


class SplitterTests(unittest.TestCase):
    def test_two_sentences_char_by_char_and_the_number_stays_whole(self):
        self.assertEqual(feed_all("Dạ giá 4.890.000đ ạ. Chị cần thêm gì không?"),
                         ["Dạ giá 4.890.000đ ạ.", "Chị cần thêm gì không?"])

    def test_the_same_text_split_by_any_token_size(self):
        text = "Dạ giá 4.890.000đ ạ. Máy chạy êm lắm! Chị cần thêm gì không?"
        expected = feed_all(text)
        for step in (2, 3, 5, 7, 11):
            with self.subTest(step=step):
                self.assertEqual(feed_all(text, step), expected)

    def test_an_abbreviation_is_not_a_stop(self):
        self.assertEqual(feed_all("Giao tới TP. HCM trong hai ngày. Dạ."),
                         ["Giao tới TP. HCM trong hai ngày.", "Dạ."])
        self.assertEqual(feed_all("Giao tới TP.HCM trong hai ngày. Dạ."),
                         ["Giao tới TP.HCM trong hai ngày.", "Dạ."])

    def test_a_decimal_is_not_a_stop(self):
        self.assertEqual(feed_all("Máy nặng 2.5 kg ạ. Chị xem nhé."),
                         ["Máy nặng 2.5 kg ạ.", "Chị xem nhé."])

    def test_a_hyphenated_code_followed_by_more_words_is_not_a_stop(self):
        self.assertEqual(feed_all("Mẫu SKU-AP-X. còn hàng ạ. Chị cần gì thêm?"),
                         ["Mẫu SKU-AP-X. còn hàng ạ.", "Chị cần gì thêm?"])

    def test_a_url_is_not_cut(self):
        self.assertEqual(feed_all("Xem tại www. shop.vn nhé. Dạ."),
                         ["Xem tại www. shop.vn nhé.", "Dạ."])

    def test_a_newline_ends_a_sentence(self):
        self.assertEqual(feed_all("Dạ vâng\nChị cần gì nữa ạ?"), ["Dạ vâng", "Chị cần gì nữa ạ?"])

    def test_a_token_ending_on_the_stop_waits_for_the_next_character(self):
        splitter = SentenceSplitter()
        self.assertEqual(splitter.feed("Dạ giá rẻ."), [])
        self.assertEqual(splitter.feed(" Chị"), ["Dạ giá rẻ."])
        self.assertEqual(splitter.flush(), "Chị")
        self.assertIsNone(splitter.flush())

    def test_a_long_run_with_no_stop_is_cut_at_a_comma(self):
        text = ", ".join(f"mẫu số {i} rất phù hợp cho gia đình nhỏ" for i in range(8))
        self.assertGreater(len(text), 250)
        pieces = feed_all(text)
        self.assertGreater(len(pieces), 1)
        self.assertTrue(all(len(p) <= MAX_SENTENCE_CHARS for p in pieces), [len(p) for p in pieces])
        self.assertEqual(" ".join(pieces).replace(",", ""), text.replace(",", ""))

    def test_a_long_run_with_no_comma_is_left_whole(self):
        text = "x" * 300
        self.assertEqual(feed_all(text), [text])

    def test_nothing_in_nothing_out(self):
        self.assertEqual(feed_all(""), [])


if __name__ == "__main__":
    unittest.main()
