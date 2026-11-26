"""Filler composer, event schema and TTFA clock."""
import re
import unittest

from ecommerce_callcenter_agent.voice.events import EventError, make_event
from ecommerce_callcenter_agent.voice.filler import (
    APOLOGY_FRAMES, BRIEF_ACK_FRAMES, FRAMES, LONG_WAIT_FRAMES, FillerComposer, FillerContext, address_title,
    all_frames, is_complaint, is_conversational_turn, topic_of,
)
from ecommerce_callcenter_agent.voice.metrics import TurnClock

# Words that would turn a filler into a claim or a promise about the result.
CLAIM_WORDS = re.compile(
    r"còn\s+hàng\s+(?:ạ|nhé)|hết\s+hàng\s+(?:ạ|rồi)|giá\s+là|đã\s+(?:tạo|đặt|ghi|hủy)|sẽ\s+(?:được|có)|"
    r"chắc\s+chắn|đảm\s+bảo|miễn\s+phí|được\s+giảm", re.I)


class FrameLibraryTests(unittest.TestCase):
    def test_no_frame_carries_a_claim(self):
        for frame in all_frames():
            with self.subTest(frame=frame):
                self.assertNotRegex(frame, r"\d", "a filler must hold no number")
                self.assertIsNone(CLAIM_WORDS.search(frame))

    def test_every_frame_starts_in_the_shops_register(self):
        for frame in all_frames():
            with self.subTest(frame=frame):
                self.assertTrue(frame.startswith("Dạ"))

    def test_every_frame_formats_with_a_product(self):
        for frame in all_frames():
            with self.subTest(frame=frame):
                out = frame.format(who="chị Hoa", product="máy lọc X")
                self.assertNotIn("{", out)


    def test_no_filler_holds_up_the_answer(self):
        """The answer is spoken after the filler, so a long filler is a long wait (measured: 3-5 s)."""
        fillers = [f for group in FRAMES.values() for f in group] + list(APOLOGY_FRAMES) + list(LONG_WAIT_FRAMES)
        for frame in fillers:
            if "{product}" not in frame:
                with self.subTest(frame=frame):
                    self.assertLessEqual(len(frame.split()), 13)

    def test_a_filler_says_the_title_not_the_name(self):
        self.assertEqual(address_title("chị Hoa"), "chị")
        self.assertEqual(address_title("anh"), "anh")
        self.assertEqual(address_title("anh chị"), "anh")
        self.assertEqual(address_title("  "), "chị")


class TopicTests(unittest.TestCase):
    def test_topics_by_cue_not_by_sentence(self):
        cases = {
            "price": ["cái này giá bao nhiêu vậy em", "có khuyến mãi gì không", "bên kia bán rẻ hơn nhiều",
                      "em báo giá lại giúp chị"],
            "stock": ["màu trắng còn hàng không em", "bên em có sẵn size M không", "kiểm tra tồn kho giúp anh"],
            "order_status": ["đơn của chị giao tới đâu rồi", "cho anh hỏi vận đơn", "bao giờ nhận được hàng em"],
            "order_change": ["chị muốn đổi size", "em hoàn tiền giúp chị", "anh muốn hủy đơn"],
            "callback": ["lát nữa gọi lại cho chị nhé", "em hẹn gọi lại giúp anh"],
            "policy": ["bên em bảo hành bao lâu", "chính sách như nào em", "phí ship bao nhiêu vậy"],
            "generic": ["alo", "ừ em nói đi", "chị đang nghe đây"],
        }
        for kind, texts in cases.items():
            for text in texts:
                with self.subTest(kind=kind, text=text):
                    self.assertEqual(topic_of(text), kind)

    def test_complaint_cues(self):
        self.assertTrue(is_complaint("sao đơn của chị chưa tới, chậm quá"))
        self.assertTrue(is_complaint("hàng bị hỏng rồi em"))
        self.assertFalse(is_complaint("chị muốn hỏi giá"))

    def test_conversational_turns_distinguished_from_lookups(self):
        for social in (
            "alo",
            "dạ vâng cảm ơn em nhé",
            "dạ chị nắm rồi để chị hỏi chồng rồi chị gọi lại em sau nha",
            "ừ em nói đi",
        ):
            with self.subTest(social=social):
                self.assertTrue(is_conversational_turn(social))
        for lookup in (
            "máy này giá bao nhiêu vậy em",
            "còn hàng không em",
            "lên đơn giúp chị nhé",
            "em hẹn gọi lại cho anh lúc 9h sáng mai nhé",
            "sao đơn của chị chậm quá",
        ):
            with self.subTest(lookup=lookup):
                self.assertFalse(is_conversational_turn(lookup))
        out = FillerComposer().compose(FillerContext(transcript="cảm ơn em", who="chị"), brief_ack=True)
        self.assertIn(out, [f.format(who="chị") for f in BRIEF_ACK_FRAMES])


class ComposerTests(unittest.TestCase):
    def ctx(self, text, **kw):
        return FillerContext(transcript=text, who=kw.pop("who", "chị Hoa"), **kw)

    def test_the_kind_and_the_address_come_from_the_turn(self):
        out = FillerComposer().compose(self.ctx("giá cái này bao nhiêu em"))
        self.assertIn("giá", out)
        self.assertIn("chị Hoa", out)

    def test_a_product_is_named_when_the_voice_layer_resolved_one(self):
        composer = FillerComposer()
        seen = {composer.compose(self.ctx("giá bao nhiêu", product="máy lọc X")) for _ in range(5)}
        self.assertTrue(any("máy lọc X" in line for line in seen if line))

    def test_a_frame_that_needs_a_product_is_skipped_without_one(self):
        composer = FillerComposer()
        for _ in range(8):
            out = composer.compose(self.ctx("giá bao nhiêu"))
            if out is None:
                break
            self.assertNotIn("{", out)
            self.assertNotIn("  ", out)

    def test_a_sentence_is_never_said_twice_in_a_call(self):
        composer = FillerComposer()
        said = []
        for text in ["giá bao nhiêu", "còn hàng không", "đơn giao tới đâu", "alo", "giá khuyến mãi", "ừ"]:
            line = composer.compose(self.ctx(text, product="máy lọc X"))
            if line:
                said.append(line)
        self.assertEqual(len(said), len(set(said)))
        self.assertGreaterEqual(len(said), 5)

    def test_when_every_line_was_used_they_come_again_never_twice_in_a_row(self):
        composer = FillerComposer()
        lines = [composer.compose(self.ctx("alo")) for _ in range(len(FRAMES["generic"]) * 4)]
        self.assertNotIn(None, lines, "a long call must not run out of fillers and go silent")
        for before, after in zip(lines, lines[1:]):
            self.assertNotEqual(before, after)
        first_round = lines[:len(FRAMES["generic"])]
        self.assertEqual(len(first_round), len(set(first_round)), "no line comes again before all were used")

    def test_the_long_wait_lines_never_apologise_or_promise_an_end(self):
        for frame in LONG_WAIT_FRAMES:
            with self.subTest(frame=frame):
                self.assertNotRegex(frame, r"xin lỗi|rất tiếc|sắp xong|xong ngay|xong rồi")

    def test_a_plain_question_never_gets_an_apology(self):
        composer = FillerComposer()
        for text in ("giá bao nhiêu", "còn hàng không", "lên đơn cho mình", "alo", "ừ"):
            for long_wait in (False, True):
                line = composer.compose(self.ctx(text), long_wait=long_wait)
                self.assertNotRegex(line, r"xin lỗi|rất tiếc")

    def test_a_complaint_is_met_with_an_apology_first(self):
        out = FillerComposer().compose(self.ctx("sao đơn của chị chưa tới, chậm quá"))
        self.assertRegex(out, r"xin lỗi|rất tiếc")

    def test_an_impatient_customer_gets_the_shortest_frame(self):
        patient = FillerComposer().compose(self.ctx("giá bao nhiêu", product="máy lọc X"))
        rushed = FillerComposer().compose(self.ctx("giá bao nhiêu", product="máy lọc X", patience=0.2))
        self.assertLessEqual(len(rushed), len(patient))

    def test_a_long_wait_filler_differs_from_the_first(self):
        composer = FillerComposer()
        first = composer.compose(self.ctx("giá bao nhiêu"))
        second = composer.compose(self.ctx("giá bao nhiêu"), long_wait=True)
        self.assertNotEqual(first, second)
        self.assertRegex(second, r"chờ|đợi|xong")

    def test_an_empty_address_falls_back_to_a_neutral_one(self):
        out = FillerComposer().compose(FillerContext(transcript="alo", who="  "))
        self.assertIn("chị", out)


class EventTests(unittest.TestCase):
    def test_a_valid_event_gets_a_timestamp(self):
        event = make_event("call.state", state="listening")
        self.assertEqual(event["type"], "call.state")
        self.assertIsInstance(event["ts"], int)

    def test_the_schema_is_enforced_at_the_producer(self):
        with self.assertRaises(EventError):
            make_event("nope")
        with self.assertRaises(EventError):
            make_event("call.state")
        with self.assertRaises(EventError):
            make_event("call.state", state="dancing")
        with self.assertRaises(EventError):
            make_event("agent.sentence", turn_id="t1", seq=0, speaker="bot", kind="chatter", text="x")
        with self.assertRaises(EventError):
            make_event("barge_in", turn_id="t1", heard="a", unheard="b", **{"class": "shout"})

    def test_a_flush_has_no_required_fields(self):
        self.assertEqual(make_event("flush")["type"], "flush")


class FakeClock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t

    def advance(self, ms):
        self.t += ms / 1000


class TurnClockTests(unittest.TestCase):
    def test_ttfa_is_first_audio_minus_end_of_speech(self):
        clock = FakeClock()
        turn = TurnClock(clock=clock)
        turn.mark("speech_end")
        clock.advance(260); turn.mark("turn_commit")
        clock.advance(150); turn.mark("stt_final")
        clock.advance(700); turn.sentence("filler")
        clock.advance(300); turn.mark("tts_first_chunk")
        clock.advance(90); turn.audio_started("filler")
        self.assertEqual(turn.ttfa_ms, 1500)
        trace = turn.to_trace()
        self.assertEqual(trace["voice"]["turn_commit_ms"], 260)
        self.assertEqual(trace["voice"]["stt_final_ms"], 410)
        self.assertEqual(trace["voice"]["harness_first_sentence_ms"], 1110)
        self.assertEqual(trace["voice"]["first_sentence_kind"], "filler")

    def test_ttfa_content_waits_for_a_sentence_with_information(self):
        clock = FakeClock()
        turn = TurnClock(clock=clock)
        turn.mark("speech_end")
        clock.advance(1000); turn.sentence("filler"); turn.audio_started("filler")
        clock.advance(900); turn.sentence("content"); turn.audio_started("content")
        self.assertEqual(turn.ttfa_ms, 1000)
        self.assertEqual(turn.ttfa_content_ms, 1900)

    def test_the_first_mark_wins(self):
        clock = FakeClock()
        turn = TurnClock(clock=clock)
        turn.mark("speech_end")
        clock.advance(500); turn.audio_started("content")
        clock.advance(500); turn.audio_started("content")
        self.assertEqual(turn.ttfa_ms, 500)

    def test_missing_marks_are_none_not_zero(self):
        turn = TurnClock(clock=FakeClock())
        self.assertIsNone(turn.ttfa_ms)
        self.assertIsNone(turn.ttfa_content_ms)
        self.assertIsNone(turn.to_trace()["voice"]["turn_commit_ms"])

    def test_an_unknown_mark_is_refused(self):
        with self.assertRaises(ValueError):
            TurnClock(clock=FakeClock()).mark("whenever")


if __name__ == "__main__":
    unittest.main()
