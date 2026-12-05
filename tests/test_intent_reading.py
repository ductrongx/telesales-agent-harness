"""perception.intent: one reading of what the customer meant, used by every decision.

The first half feeds readings (probabilities) and checks how a reading becomes a decision --
thresholds, the unsure band, earlier turns of the call. The second half reads wording the tests
write themselves, each meaning said several ways (accents, no accents, shorthand, politeness),
so a rule that fits one spelling only fails here.
"""
import unittest
from unittest import mock

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.checkout import consent_refusal
from ecommerce_callcenter_agent.agent.handoff_rules import handoff_verdict
from ecommerce_callcenter_agent.agent.stage import signals_from_state
from ecommerce_callcenter_agent.agent.turn_kind import classify_turn
from ecommerce_callcenter_agent.perception import intent
from ecommerce_callcenter_agent.skills.selector import CREATE, MODIFY, select


def reading(**overrides):
    return {**intent.read("", ""), **overrides}


def state(*turns, readings=None, **extra):
    """turns: ("customer"|"agent", text); the last customer turn is the current one."""
    messages, turn = [], 0
    for speaker, text in turns:
        if speaker == "customer":
            turn += 1
            messages.append(HumanMessage(content=text, additional_kwargs={"turn_id": f"t{turn}"}))
        else:
            messages.append(AIMessage(content=text, additional_kwargs={"turn_id": f"t{turn}"}))
    return {"messages": messages, "turn_id": f"t{turn}", "intents": readings or {},
            "identity": {"status": "resolved"}, "call_brief": {}, "perception": {},
            "working_slots": {}, **extra}


TWO_TURNS = (("customer", "câu một"), ("agent", "Dạ em nghe ạ."), ("customer", "câu hai"))


class ConsentTests(unittest.TestCase):
    def test_tight_fit_is_not_a_family_deferral(self):
        text = "Đôi đang mang hơi bó mũi rồi em, đổi lần hai lên size 39 màu xám giúp anh."
        result = intent.read("", text)
        self.assertIsNone(result["deferral"])
        self.assertEqual(result["order_topic"], "thay_doi")
        self.assertGreaterEqual(result["acts_now"], intent.YES)
        self.assertEqual(intent.read("", "Để em hỏi bố rồi chốt nhé.")["deferral"], "hoi_nguoi_nha")

    def test_colloquial_checkout_instructions_survive_chat_normalization(self):
        from ecommerce_callcenter_agent.perception.normalize import normalize

        for text, purchase in (
            ("ok b oi len don ngay quat nay cho minh nha", True),
            ("nghe hop ly rui chot lien hai tui giup minh", True),
            ("Thấy hợp lý rồi, chốt luôn cho anh.", True),
            ("nghe hop ly rui chot gia thoi", False),
            ("ok b oi len don ngay neu con qua nhe", False),
            ("nghe hop ly rui cho minh xem phi ship truoc", False),
        ):
            with self.subTest(text=text):
                reading = intent.read("", normalize(text), typed=text)
                self.assertEqual(reading["acts_now"] >= intent.YES, purchase)

    def test_purchase_interest_needs_a_request_before_it_creates_an_order(self):
        for words in ("Anh muốn đặt ghế này, giá trên web em nhé", "Chị muốn mua một máy lọc không khí"):
            with self.subTest(words=words):
                self.assertEqual(intent.read("", words)["acts_now"], 0)
        self.assertGreaterEqual(intent.read("", "Chị muốn đặt luôn một máy, giúp chị nhé.")["acts_now"], intent.YES)

    def test_exchange_request_preserves_scope_and_trusted_speaker(self):
        for words, allowed in (
            ("Chị Linh đổi lên size 42 nhé.", True),
            ("Em tạo yêu cầu đổi đơn sang size 42.", True),
            ("Hỗ trợ mình đổi lần đầu sang cỡ 42 nha.", True),
            ("Em chuyển đôi này từ 40 lên cỡ 42 nhé.", True),
            ("Chị Linh đổi lên size 42 có được không?", False),
            ("Nếu còn hàng mới đổi sang size 42 nhé.", False),
            ("Chị Mai đổi lên size 42 nhé.", False),
            ("Chưa đổi size giúp mình.", False),
        ):
            with self.subTest(words=words):
                result = intent.read("", words, speaker_name="Nguyễn Linh")
                self.assertEqual(result["acts_now"] >= intent.YES, allowed)
                if allowed:
                    self.assertEqual(result["order_topic"], "thay_doi")

    def test_only_the_trusted_speakers_name_can_be_read_as_self_reference(self):
        for words, expected in (
            ("Linh chốt thành 3 bộ, lấy luôn nhé.", True),
            ("Nguyễn Linh đặt 3 bộ nhé.", True),
            ("Mai chốt thành 3 bộ nhé.", False),
            ("Linh chốt 3 bộ được không?", False),
            ("Linh chưa chốt 3 bộ đâu.", False),
        ):
            with self.subTest(words=words):
                self.assertEqual(intent.read("", words, speaker_name="Nguyễn Linh")["acts_now"] >= intent.YES, expected)

    def test_price_acknowledgement_only_counts_with_a_purchase_instruction(self):
        from ecommerce_callcenter_agent.perception.normalize import normalize

        for text, acts in (
            ("gia nay on dat lun cho anh mot may nhe", True),
            ("Giá này ổn, đặt luôn cho anh một máy nhé.", True),
            ("Giá này ổn. Phí giao về Huế bao nhiêu em?", False),
            ("Gia nay on, neu con qua thi dat lun nhe", False),
            ("Giá này ổn. Kiểm tra hàng lúc nhận được không?", False),
        ):
            with self.subTest(text=text):
                reading = intent.read("", normalize(text), typed=text)
                self.assertEqual(reading["acts_now"] >= intent.YES, acts)
                if acts:
                    self.assertEqual(reading["order_topic"], "dat_moi")

    def test_address_confirmation_does_not_confirm_purchase(self):
        for text in ("Chốt tạm địa chỉ nhé", "Chốt lại địa chỉ này giúp chị", "chot truoc dia chi nay nha"):
            with self.subTest(text=text):
                self.assertEqual(intent.read("", text)["acts_now"], 0)
        for text in ("Chốt luôn đơn này nhé", "Thôi chốt luôn đôi giày màu đen, trả COD giúp anh."):
            with self.subTest(text=text):
                self.assertGreaterEqual(intent.read("", text)["acts_now"], intent.YES)

    def test_only_a_clear_go_ahead_lets_an_order_through(self):
        for acts_now, expected in ((0.95, None), (0.7, None),
                                   (0.69, "customer_confirmation_required"),
                                   (0.5, "customer_confirmation_required"),
                                   (0.05, "customer_confirmation_required")):
            with self.subTest(acts_now=acts_now):
                s = state(*TWO_TURNS, readings={"t2": reading(acts_now=acts_now)})
                self.assertEqual(consent_refusal(s), expected)

    def test_the_go_ahead_has_to_be_for_this_kind_of_act(self):
        # Telling the shop to change an address is not telling it to place an order.
        change = state(*TWO_TURNS, readings={"t2": reading(acts_now=0.95, order_topic="thay_doi")})
        self.assertEqual(consent_refusal(change), "customer_confirmation_required")
        self.assertIsNone(consent_refusal(change, changing=True))
        new = state(*TWO_TURNS, readings={"t2": reading(acts_now=0.95, order_topic="dat_moi")})
        self.assertIsNone(consent_refusal(new))
        self.assertEqual(consent_refusal(new, changing=True), "customer_confirmation_required")

    def test_an_earlier_go_ahead_does_not_count_for_this_turn(self):
        s = state(*TWO_TURNS, readings={"t1": reading(acts_now=0.99), "t2": reading(acts_now=0.1)})
        self.assertEqual(consent_refusal(s), "customer_confirmation_required")


class HandoffTests(unittest.TestCase):
    def verdict(self, **values):
        return handoff_verdict(state(*TWO_TURNS, readings={"t2": reading(**values)}))

    def test_a_clear_request_or_health_question_requires_a_transfer(self):
        self.assertEqual(self.verdict(asks_person=0.9), {"verdict": "required", "reasons": ["customer_asked"]})
        self.assertEqual(self.verdict(health=0.95)["reasons"], ["safety_PB06"])
        # Calling several times is not a reason to transfer (PB-06/PB-07 only).
        self.assertEqual(self.verdict(repeat_unresolved=0.8)["verdict"], "forbidden")

    def test_an_unsure_reading_lets_the_model_judge_with_the_rule_in_hand(self):
        from ecommerce_callcenter_agent.agent.handoff_rules import UNSURE_NOTE, turn_note

        result = self.verdict(asks_person=0.5)
        self.assertEqual(result, {"verdict": "allowed", "reasons": ["unsure"]})
        self.assertEqual(turn_note(result), UNSURE_NOTE)
        # An earlier clear reason is not "unsure": no note, the model sends it when it gets there.
        earlier = handoff_verdict(state(*TWO_TURNS, readings={"t1": reading(asks_person=0.9),
                                                              "t2": reading(asks_person=0.5)}))
        self.assertEqual(turn_note(earlier), "")

    def test_nothing_read_forbids_a_transfer(self):
        self.assertEqual(self.verdict(asks_person=0.1, health=0.1)["verdict"], "forbidden")

    def test_a_request_made_at_an_earlier_turn_still_allows_one(self):
        s = state(*TWO_TURNS, readings={"t1": reading(asks_person=0.9), "t2": reading()})
        self.assertEqual(handoff_verdict(s), {"verdict": "allowed", "reasons": ["customer_asked"]})

    def test_at_the_end_of_the_call_earlier_readings_are_what_counts(self):
        s = state(*TWO_TURNS, readings={"t1": reading(), "t2": reading(health=0.9)})
        self.assertEqual(handoff_verdict(s, continuation=True)["verdict"], "allowed")


class TurnAndStageTests(unittest.TestCase):
    def test_turn_kind_follows_the_reading(self):
        cases = [(dict(acts_now=0.9), "decision"), (dict(deferral="hoi_nguoi_nha"), "deferral"),
                 (dict(objection="doi_thu"), "objection"), (dict(asks=0.8), "question"),
                 (dict(closing=0.9), "closing"), (dict(), "statement")]
        for values, kind in cases:
            with self.subTest(kind=kind):
                s = state(*TWO_TURNS, readings={"t2": reading(**values)})
                self.assertEqual(classify_turn(s)["kind"], kind)

    def test_a_deferral_asks_for_the_callback_procedure(self):
        s = state(*TWO_TURNS, readings={"t2": reading(deferral="can_nhac")})
        self.assertTrue(classify_turn(s)["callback_intent"])

    def test_stage_signals_come_from_the_reading(self):
        s = state(*TWO_TURNS, readings={"t2": reading(deferral="hoi_nguoi_nha", objection="phan_doi_gia",
                                                      revokes=0.9, repeat_unresolved=0.8,
                                                      order_topic="thay_doi")})
        signals = signals_from_state(s)
        self.assertEqual((signals.deferral_kind, signals.objection_kind), ("hoi_nguoi_nha", "phan_doi_gia"))
        self.assertTrue(signals.rejection and signals.order_revoked and signals.impatient)
        self.assertFalse(signals.post_sale)  # walking away is not an after-sales request

    def test_order_procedure_follows_the_reading(self):
        def chosen(**values):
            return select(state(*TWO_TURNS, readings={"t2": reading(**values)})).workflow
        self.assertEqual(chosen(order_topic="thay_doi"), MODIFY)
        self.assertEqual(chosen(order_topic="dat_moi", acts_now=0.9), CREATE)
        self.assertIsNone(chosen(order_topic="dat_moi", acts_now=0.4))
        self.assertIsNone(chosen(order_topic="tinh_trang"))
        self.assertIsNone(chosen(order_topic="dat_moi", acts_now=0.9, revokes=0.9))


class WorkingNodeTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_reading_per_turn(self):
        from ecommerce_callcenter_agent.agent.nodes import working

        calls = []

        def fake(previous, customer, typed=None, *, speaker_name=None):
            calls.append(customer)
            return reading()
        runtime = mock.Mock(context=mock.Mock(final_continuation=False))
        s = state(*TWO_TURNS)
        with mock.patch.object(working, "read_intent", fake):
            patch = await working.working_node(s, runtime)
            self.assertIn("t2", patch["intents"])
            await working.working_node({**s, **patch}, runtime)
        self.assertEqual(calls, ["câu hai"])


def say(text, previous=""):
    """The reading production makes: the customer's words through perception, then the rules."""
    from ecommerce_callcenter_agent.perception.normalize import normalize

    return intent.read(previous, normalize(text), typed=text)


def typed(text):
    from ecommerce_callcenter_agent.perception.accents import fold

    return [text, fold(text), fold(text).replace("khong", "ko")]


ACTS = [
    "Chốt đơn cho chị nhé", "Em lên đơn giúp anh", "Đặt hàng luôn đi em", "Chị lấy cái này, em chốt đơn giúp chị",
    "Mua luôn em ơi", "Tạo đơn giúp tôi nhé", "Đổi giúp chị sang size 42 được không em?",
    # The same act, worded around the verb in other ways:
    "Chốt giúp anh luôn", "Anh chốt một máy nhé", "Anh lấy hai máy nhé", "Em tiến hành tách hai đơn nha",
    "Chị muốn xác nhận đặt máy, giao về quận ba", "Ừ vậy chị đặt luôn", "Giá hợp lý nên anh chốt luôn",
]
HOLDS_BACK = [
    "Chốt đơn thì có được tặng quà không em?", "Để chị hỏi chồng rồi chốt sau nhé", "Nếu đặt hôm nay thì giao khi nào em?",
    "Chị chưa chốt đâu, để chị xem thêm", "Giá bao nhiêu em", "Chị không lấy nữa", "Đừng đặt vội nhé",
    "Gửi về Đà Lạt phí ship bao nhiêu, tổng cộng bao nhiêu em", "Chị muốn đổi màu, quá bảy ngày rồi còn đổi được không em",
    "Em báo giúp chị giá, chị đang tính đặt hai cái",
    "Tôi muốn mua 1 máy lọc không khí Xiaomi Smart 4 Lite. Shop báo tổng tiền và phí giao hàng trước nhé.",
    "Chị chỉ chốt đơn ngày hai mươi ba thôi, có giữ quà được không", "Chờ tới hôm đó chị mới đặt nhé",
    # Each line is one way an operator or the sentence's shape takes the verb out of "do it now":
    "Chị mới xác nhận địa chỉ thôi, chưa nhờ lên đơn đâu",           # negation with a word between
    "Ưu đãi mua hai máy thì không hợp, chị chỉ mua một máy",         # the verb inside a noun phrase
    "Bản chính sách chọn theo ngày tạo đơn, đúng không em?",         # a noun use, in a question
    "Chị muốn lấy máy này, còn hàng không em?",                      # wanting, while still asking
    "Em tạo đơn trước mới giữ hàng được hay sao?",                   # an alternative
    "Anh định đặt hai cái, em báo giá giúp anh",                     # intention
    "Vậy em tách hai đơn nha. Mỗi đơn thanh toán COD được không em?",  # a decision that waits on a condition
]
DEFERS_TO_FAMILY = ["Để chị hỏi chồng đã", "Anh hỏi vợ rồi báo lại em nhé", "Để mình bàn với gia đình"]
DEFERS_TO_THINK = ["Để chị suy nghĩ thêm", "Để anh cân nhắc đã nhé", "Cho mình thời gian suy nghĩ"]
PRICE_OBJECTIONS = ["Giá hơi đắt so với chị nghĩ", "Giảm thêm chút nữa được không em", "Mắc quá em ơi"]
COMPETITOR = ["Bên kia bán rẻ hơn em", "Chỗ khác họ bán rẻ hơn đó", "Chị đang so sánh với shop khác"]
CALLBACKS = ["Chiều mai gọi lại cho chị nhé", "Em gọi lại cho anh lúc ba giờ chiều", "Gọi lại sau năm giờ giúp tôi"]
STATUS = ["Đơn hàng của chị giao tới đâu rồi", "Kiểm tra giúp anh tình trạng đơn hôm trước", "Chị chưa nhận được hàng"]
CHANGES = ["Chị muốn đổi size cho đơn đã nhận", "Cho anh trả lại đôi giày này", "Huỷ đơn giúp chị"]


class WordingTests(unittest.TestCase):
    def test_confirmation_question_does_not_negate_the_following_order(self):
        self.check((
            "Giá vẫn vậy đúng không, lên đơn cho chị COD nhé.",
            "Giá vẫn vậy đúng không em? Lên đơn giúp chị.",
            "Giá sau giảm là 7.590.000đ đúng không, lên đơn giúp chị giao về địa chỉ cũ.",
        ), lambda result: self.assertEqual(
            (result["acts_now"], result["revokes"], result["order_topic"]), (1.0, 0.0, "dat_moi")))
        self.check((
            "Giá vẫn vậy đúng không? Chưa lên đơn cho chị nhé.",
            "Giá vẫn vậy đúng không? Không lên đơn cho chị nhé.",
            "Giá vẫn vậy đúng không? Nếu có quà thì lên đơn giúp chị.",
            "Không, lên đơn cho chị COD nhé.",
        ), lambda result: self.assertLess(result["acts_now"], intent.YES))

    def test_explicit_purchase_of_previously_stated_terms(self):
        accepted = "Tôi xác nhận đặt 1 máy Xiaomi Smart 4 Lite với thông tin và tổng tiền vừa nêu."
        conditional = "Tôi xác nhận đặt 1 máy Xiaomi Smart 4 Lite nếu được miễn phí giao hàng."
        self.assertEqual(intent.read("", accepted)["acts_now"], 1.0)
        self.assertEqual(intent.read("", conditional)["acts_now"], 0.0)

    def check(self, texts, test):
        for text in texts:
            for form in typed(text):
                with self.subTest(form=form):
                    test(say(form))

    def test_an_order_is_a_go_ahead_only_when_nothing_is_left_open(self):
        self.check(ACTS, lambda r: self.assertGreaterEqual(r["acts_now"], intent.YES))
        self.check(HOLDS_BACK, lambda r: self.assertLess(r["acts_now"], intent.YES))

    def test_a_yes_to_a_confirmation_question_is_a_go_ahead(self):
        for yes in ("Ừ", "Dạ đúng rồi", "Ok em", "vâng"):
            with self.subTest(yes=yes):
                self.assertGreaterEqual(say(yes, "Em lên đơn cho chị nhé?")["acts_now"], intent.YES)
        self.assertLess(say("Ừ", "Chị cần size nào ạ?")["acts_now"], intent.YES)

    def test_a_yes_that_brings_its_own_request_answers_that_request(self):
        offer = "Anh có muốn đặt hàng ngay không ạ?"
        for form in typed("Đúng rồi, em kiểm tra giúp anh còn hàng hôm nay nha"):
            with self.subTest(form=form):
                self.assertLess(say(form, offer)["acts_now"], intent.YES)
        for form in typed("Đúng rồi em, đặt luôn giúp anh nhé"):
            with self.subTest(form=form):
                self.assertGreaterEqual(say(form, offer)["acts_now"], intent.YES)

    def test_confirming_who_is_speaking_is_not_a_go_ahead(self):
        offer = "Dạ em xác nhận lại đơn: 1 áo size L, giao về quận 3. Anh đồng ý để em tạo đơn nhé?"
        for text in ("Đúng rồi em, anh Tú đây.", "Vâng, chị Hoa đây em", "Dạ đúng, tôi là Minh"):
            for form in typed(text):
                with self.subTest(form=form):
                    self.assertLess(say(form, offer)["acts_now"], intent.YES)

    def test_a_callback_asked_for_with_a_check_is_agreed(self):
        for text in ("Em gọi lại cho chị chiều mai được không?",
                     "Sau hai ngày em gọi lại báo anh kết quả được không em?"):
            with self.subTest(text=text):
                self.assertGreaterEqual(say(text)["callback_agreed"], intent.YES)

    def test_deferral_names_who_is_asked(self):
        self.check(DEFERS_TO_FAMILY, lambda r: self.assertEqual(r["deferral"], "hoi_nguoi_nha"))
        self.check(DEFERS_TO_THINK, lambda r: self.assertEqual(r["deferral"], "can_nhac"))

    def test_objections(self):
        self.check(PRICE_OBJECTIONS, lambda r: self.assertEqual(r["objection"], "phan_doi_gia"))
        self.check(COMPETITOR, lambda r: self.assertEqual(r["objection"], "doi_thu"))
        self.assertIsNone(say("Giá bao nhiêu vậy em")["objection"])

    def test_a_callback_is_agreed_not_asked_about(self):
        self.check(CALLBACKS, lambda r: self.assertGreaterEqual(r["callback_agreed"], intent.YES))
        self.assertLess(say("Gọi lại được không em?")["callback_agreed"], intent.YES)
        self.assertLess(
            say("Chị gọi lại vụ đổi màu, em xem có kết quả chưa?")["callback_agreed"], intent.YES)

    def test_the_topic_of_an_order(self):
        self.check(STATUS, lambda r: self.assertEqual(r["order_topic"], "tinh_trang"))
        self.check(CHANGES, lambda r: self.assertEqual(r["order_topic"], "thay_doi"))
        self.assertEqual(say("Chốt đơn cho chị nhé")["order_topic"], "dat_moi")
        self.assertIsNone(say("Máy này giá bao nhiêu em")["order_topic"])

    def test_direct_variant_exchange_without_origin_size_reads_as_order_change(self):
        for text in (
            "Áo khoác chật vai quá em, chuyển qua bản to XL màu đen nhé.",
            "Chuyển sang size 42 giúp anh nha.",
            "Nâng lên cỡ L màu xám cho chị nhé.",
            "Nhích lên size bốn mươi hai giúp em nha.",
            "Lên size XL cho mình đi em.",
        ):
            for form in typed(text):
                with self.subTest(form=form):
                    r = say(form)
                    self.assertGreaterEqual(r["acts_now"], intent.YES)
                    self.assertEqual(r["order_topic"], "thay_doi")

    def test_questions_closings_and_earlier_contacts(self):
        self.assertGreaterEqual(say("Máy này còn hàng không em")["asks"], intent.YES)
        self.assertLess(say("Chị cảm ơn em nhé")["asks"], intent.YES)
        self.assertGreaterEqual(say("Cảm ơn em, chào em")["closing"], intent.YES)
        self.assertGreaterEqual(say("Hôm trước chị có hỏi cái máy lọc")["returning"], intent.YES)
        self.assertGreaterEqual(say("Giá bao nhiêu vậy em")["asks_price_stock"], intent.YES)

    def test_a_reading_is_the_same_every_time(self):
        self.assertEqual(say("Chốt đơn cho chị nhé"), say("Chốt đơn cho chị nhé"))


if __name__ == "__main__":
    unittest.main()
