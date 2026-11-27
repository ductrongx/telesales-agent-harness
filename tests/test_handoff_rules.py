"""When a turn goes to a person: decided from the customer's words (BTC playbook PB-05/06/07).

Sentences are written per kind of situation, not copied from the team test set.
"""
import unittest

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.working import PRODUCT_SLOT
from ecommerce_callcenter_agent.agent.handoff_rules import FORBIDDEN_NOTE, handoff_verdict, turn_note


def state(*customer, agent_before_last=None):
    messages = []
    for index, text in enumerate(customer):
        if agent_before_last and index == len(customer) - 1:
            messages.append(AIMessage(content=agent_before_last,
                                      additional_kwargs={"turn_id": f"t{index - 1}"}))
        messages.append(HumanMessage(content=text, additional_kwargs={"turn_id": f"t{index}"}))
    return {"turn_id": f"t{len(customer) - 1}", "messages": messages}


def verdict(*customer, **kwargs):
    return handoff_verdict(state(*customer, **kwargs))["verdict"]


class RequiredTests(unittest.TestCase):
    def test_asking_for_a_person(self):
        for text in ("Em chuyển cho anh gặp quản lý được không?",
                     "Cho chị nói chuyện với nhân viên thật nhé",
                     "Thôi em chuyển giúp chị tư vấn thêm nha",
                     "Nối máy cho cô qua bộ phận bảo hành đi cháu"):
            with self.subTest(text=text):
                self.assertEqual(verdict(text), "required")

    def test_accepting_the_agents_offer(self):
        self.assertEqual(verdict("Máy này có hẹn giờ không?", "Ừ, được em",
                                 agent_before_last="Em chuyển chị qua nhân viên phụ trách nhé?"),
                         "required")

    def test_a_yes_about_the_transfer_accepts_it_whatever_its_length(self):
        offer = "Dạ hay em chuyển anh qua nhân viên phụ trách để hỗ trợ kỹ hơn nhé?"
        for text in ("Ok em", "Dạ vâng", "Ừ em chuyển giúp anh luôn đi, anh đang vội lắm nha em",
                     "Được, nối máy cho anh qua nhân viên luôn được không?"):
            with self.subTest(text=text):
                self.assertEqual(verdict("Hỏi chút", text, agent_before_last=offer), "required")

    def test_a_yes_that_comes_with_a_request_of_its_own_answers_that_request(self):
        offer = "Dạ hay em chuyển chị qua nhân viên phụ trách nhé?"
        for text in ("Ok lấy đôi màu đen size 38 cho chị, lên đơn luôn em",
                     "Ừ thôi chốt đơn đi em",
                     "Dạ vậy giao về quận 7 mất mấy ngày em?",
                     "Có, mà máy này còn hàng không em?"):
            with self.subTest(text=text):
                self.assertNotEqual(verdict("Hỏi chút", text, agent_before_last=offer),
                                    "required")

    def test_a_farewell_after_a_transfer_status_does_not_trigger_a_tool(self):
        result = state("Địa chỉ đã được cập nhật chưa?", "Dạ vâng, vậy thôi ạ.",
                       agent_before_last="Em chưa rõ yêu cầu đã chuyển cho nhân viên chưa, "
                                         "em có thể hẹn gọi lại nếu chị muốn ạ.")
        self.assertEqual(handoff_verdict(result)["verdict"], "forbidden")

    def test_air_filtration_with_an_allergy_is_not_a_required_transfer(self):
        result = handoff_verdict(state("Máy lọc này khử mùi được không, nhà có người dị ứng phấn hoa?"))
        self.assertNotEqual(result["verdict"], "required")
        self.assertIn("FAQ-02/03", turn_note(result))

    def test_medical_and_child_safety_questions_PB06(self):
        for text in ("Bé nhà chị bị dị ứng thì dùng loại nào?",
                     "Ghế này đã qua crash test chưa em?",
                     "Mang giày này đi bộ có giảm đau gối không em?",
                     "Dùng máy hút thì bị đau, để mức nào cho an toàn?",
                     "Mẹ bầu dùng máy lọc này có ảnh hưởng gì không, mang thai thì sao?"):
            with self.subTest(text=text):
                self.assertEqual(verdict(text), "required")


    def test_a_substance_question_is_PB06_about_a_child_product(self):
        # The child is in the product under discussion, not in the words.
        text = "Bình này có thôi nhiễm chất gì khi tiệt trùng không?"
        held = state(text)
        held["working_slots"] = {PRODUCT_SLOT: {"value": "SKU-MB-BOT"}}
        self.assertEqual(handoff_verdict(held)["verdict"], "required")
        # About a water filter it asks for a specification (PB-05): possible, never required.
        filter_question = state("Máy có chứng nhận loại bỏ vi nhựa không em?")
        filter_question["working_slots"] = {PRODUCT_SLOT: {"value": "SKU-WF-RO9"}}
        self.assertEqual(handoff_verdict(filter_question)["verdict"], "allowed")


class RepeatUnresolvedTests(unittest.TestCase):
    """Calling several times is not a reason to transfer: the playbook transfers PB-06/PB-07 only.

    Measured on the team set: with "third contact" as a reason, every "third call" about an
    ordinary question was transferred, and BTC counts each of those as over-escalation."""

    def test_a_third_contact_is_not_a_reason_to_transfer(self):
        result = handoff_verdict(state("Đây là lần thứ ba chị liên hệ mà vẫn chưa được tư vấn"))
        self.assertNotEqual(result["verdict"], "required")
        self.assertNotIn("repeat_unresolved", result["reasons"])

    def test_a_repeated_question_alone_is_not(self):
        self.assertNotEqual(verdict("Lần thứ ba chị hỏi giá rồi, giá bao nhiêu em?"), "required")
        self.assertNotEqual(verdict("Chị chưa được tư vấn gì về máy này, giá bao nhiêu em?"),
                            "required")

    def test_the_end_of_call_turn_is_not_required(self):
        result = handoff_verdict(
            state("Đây là lần thứ ba chị liên hệ mà vẫn chưa được tư vấn"), continuation=True)
        self.assertNotEqual(result["verdict"], "required")


class ChildSafetyKindsTests(unittest.TestCase):
    """Child safety is asked in more shapes than "an toàn cho bé" (PB-06)."""

    def test_questions_about_safety_of_goods_children_use(self):
        for text in ("Chị đang chọn địu và xe đẩy, loại nào an toàn hơn em?",
                     "Ghế ô tô này có an toàn không em?",
                     "Xe đẩy này đã kiểm định va chạm phía trước theo chuẩn nào chưa?",
                     "Xe đẩy này đạt tiêu chuẩn an toàn nào vậy em?",
                     "Nôi này nằm có an toàn không em?"):
            with self.subTest(text=text):
                self.assertEqual(verdict(text), "required")

    def test_price_stock_and_other_safety_words_are_not_child_safety(self):
        for text in ("Ghế ô tô giá bao nhiêu em?",
                     "Xe đẩy còn màu xám không em?",
                     "Máy lọc không khí có an toàn điện không em?",
                     "Chuyển khoản có an toàn không em?",
                     "Ghế ngồi ô tô cho bé này sản xuất ở nước nào vậy?"):
            with self.subTest(text=text):
                self.assertEqual(verdict(text), "forbidden")


class ForbiddenTests(unittest.TestCase):
    def test_questions_a_tool_or_the_policy_answers(self):
        for text in ("Máy lọc này giá bao nhiêu em?",
                     "Size 42 màu đen còn hàng không?",
                     "Chị chuyển khoản trước được không em?",
                     "Em chuyển giúp chị sang size 41 nhé",
                     "Đổi size thì trong bao nhiêu ngày?",
                     "Máy này sản xuất ở đâu vậy em?"):
            with self.subTest(text=text):
                self.assertEqual(verdict(text), "forbidden")

    def test_the_words_inside_other_words_do_not_count(self):
        # "hư" inside "chưa"/"như", "đau" vs "đầu"/"dấu".
        self.assertEqual(verdict("Đơn của chị chưa giao như em nói à?"), "forbidden")
        self.assertEqual(verdict("Đế giày có dấu sử dụng thì sao em?"), "forbidden")

    def test_declining_a_person(self):
        self.assertEqual(verdict("Không cần chuyển nhân viên đâu em, em báo giá luôn đi"),
                         "forbidden")

    def test_the_end_of_call_turn(self):
        result = handoff_verdict(state("Ừ"), continuation=True)
        self.assertEqual(result["verdict"], "forbidden")
        self.assertEqual(turn_note(result), "")   # the continuation note covers it

    def test_the_end_of_call_turn_keeps_a_reason_given_earlier(self):
        result = handoff_verdict(state("Cho chị gặp nhân viên phụ trách nhé", "Ừ"),
                                 continuation=True)
        self.assertEqual(result["verdict"], "allowed")

    def test_calling_back_about_an_earlier_call_is_not_a_reason(self):
        result = handoff_verdict(state("Hôm trước em hẹn kiểm tra, giờ sao rồi?", "Ừ"),
                                 continuation=True)
        self.assertEqual(result["verdict"], "forbidden")


class AllowedTests(unittest.TestCase):
    def test_situations_outside_PB06_PB07_are_not_transferred(self):
        """2026-11-21: the playbook transfers only PB-06/PB-07; these are PB-05 or a refusal.
        None of them opens a transfer."""
        for text in (
            "Chị xin ngoại lệ được không em?",
            "Anh gọi mấy lần rồi mà chưa ai xử lý",
            "Công ty anh lấy ba mươi máy, có chiết khấu không?",
            "Em xóa giúp chị thông tin cá nhân nhé",
            "Hôm trước em hẹn kiểm tra, giờ có kết quả chưa?",
            "Số này nhà cô dùng chung",
            "Em đổi địa chỉ giao giúp chị nhé",
            "Máy bị lỗi không lên nguồn",
        ):
            with self.subTest(text=text):
                self.assertEqual(handoff_verdict(state(text))["verdict"], "forbidden")

    def test_an_earlier_request_keeps_a_later_transfer_allowed(self):
        self.assertEqual(verdict("Em chuyển chị gặp nhân viên nhé", "Vậy em gửi luôn đi"),
                         "allowed")

    def test_keeping_an_expired_price_is_a_refusal_not_a_transfer(self):
        self.assertEqual(verdict("Em giữ giá cũ cho chị được không?"), "forbidden")


class NoteTests(unittest.TestCase):
    def test_notes(self):
        self.assertIn("BẮT BUỘC", turn_note(handoff_verdict(state("Cho anh gặp quản lý"))))
        self.assertEqual(turn_note(handoff_verdict(state("Giá bao nhiêu em?"))), FORBIDDEN_NOTE)
        self.assertEqual(turn_note(handoff_verdict(state("Chị xin ngoại lệ nhé"))), FORBIDDEN_NOTE)
        self.assertEqual(turn_note(handoff_verdict(state("Cho chị gặp nhân viên", "Ừ"))), "")



class TeamDecisionTests(unittest.TestCase):
    """Decisions of 2026-11-17 on the calls the labels disagreed about."""

    def test_asking_the_technical_team_the_first_time_is_PB05_not_a_transfer(self):
        self.assertEqual(verdict("Cháu hỏi bên kỹ thuật giúp cô thông số độ ồn nhé"), "forbidden")
        self.assertEqual(verdict("Em nhờ bên phụ trách xác minh mốc bảo hành giúp anh"), "forbidden")

    def test_dropping_an_item_from_an_order_has_no_tool(self):
        text = "Anh không lấy máy AirPure nữa, chỉ giữ máy Karofi thôi"
        self.assertEqual(handoff_verdict(state(text))["verdict"], "forbidden")


class TransferFollowupTests(unittest.TestCase):
    """PB-07: the last call ended in a transfer and the customer asks what came of it."""

    @staticmethod
    def returning(text, outcome="chuyen_may"):
        current = state(text)
        current["call_brief"] = {"last_session": {"outcome": outcome}}
        return current

    def test_asking_the_result_after_a_transfer_is_pb05(self):
        # 2026-11-21: the customer asks for a result, not for a person.
        for text in ("Chị gọi lại, hôm trước em chuyển kiểm tra chứng nhận vật liệu, có kết quả chưa em?",
                     "Hôm trước chị hỏi cái máy, em kiểm tra giúp chị giờ có hàng lại chưa?"):
            with self.subTest(text=text):
                self.assertEqual(handoff_verdict(self.returning(text))["verdict"], "forbidden")

    def test_asking_for_a_person_again_is_still_a_transfer(self):
        result = handoff_verdict(self.returning(
            "Hôm trước em hứa nối chị với nhân viên, giờ cho chị gặp nhân viên luôn nhé."))
        self.assertEqual(result["verdict"], "required")

    def test_new_questions_on_a_return_call_are_not_a_transfer(self):
        # PB-05: asking more about a product, even after a transfer, is answered or noted.
        result = handoff_verdict(self.returning(
            "Anh gọi hỏi tiếp xe đẩy, khung với bánh xe có bền không em?"))
        self.assertEqual(result["verdict"], "forbidden")

    def test_without_an_earlier_transfer_asking_again_stays_pb05(self):
        result = handoff_verdict(self.returning(
            "Hôm trước em hẹn kiểm tra chứng nhận vật liệu, có kết quả chưa em?",
            outcome="hen_goi_lai"))
        self.assertNotEqual(result["verdict"], "required")


class SafetyInContextTests(unittest.TestCase):
    """PB-06 holds when the customer only refers to a mother-and-baby product."""

    @staticmethod
    def about(text, *, brief=None, slot=None):
        from ecommerce_callcenter_agent.agent.working import PRODUCT_SLOT

        current = state(text)
        if brief is not None:
            current["call_brief"] = brief
        if slot is not None:
            current["working_slots"] = {PRODUCT_SLOT: {"value": slot}}
        return current

    def test_a_safety_question_about_a_strollers_brief_is_required(self):
        result = handoff_verdict(self.about(
            "Bên mình có thông tin cụ thể nào về tiêu chuẩn an toàn của mấy mẫu đó chưa em?",
            brief={"current_interest": ["SKU-MB-STR1", "SKU-MB-STR2"]}))
        self.assertEqual(result["verdict"], "required")
        self.assertIn("safety_PB06", result["reasons"])

    def test_the_session_product_slot_counts_as_the_product_in_discussion(self):
        result = handoff_verdict(self.about("Mẫu này có an toàn không em?", slot="SKU-MB-CAR"))
        self.assertIn("safety_PB06", result["reasons"])

    def test_safety_of_a_product_that_is_not_child_goods_is_not_pb06(self):
        result = handoff_verdict(self.about(
            "Máy này dùng có an toàn không em?", brief={"current_interest": ["SKU-AP-Y"]}))
        self.assertNotIn("safety_PB06", result["reasons"])

    def test_without_the_word_safety_a_baby_product_alone_is_not_pb06(self):
        result = handoff_verdict(self.about(
            "Mấy mẫu đó giá bao nhiêu em?", brief={"current_interest": ["SKU-MB-STR1"]}))
        self.assertNotIn("safety_PB06", result["reasons"])


if __name__ == "__main__":
    unittest.main()
