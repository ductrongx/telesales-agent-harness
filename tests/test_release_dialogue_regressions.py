"""Release checks for transactions and factual replies without paid model calls."""
import json
import unittest
from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.action_claims import ground_actions
from ecommerce_callcenter_agent.agent.checkout import consent_refusal
from ecommerce_callcenter_agent.agent.nodes.orchestrator import _callback_moment, orchestrator_node
from ecommerce_callcenter_agent.agent.nodes.respond import respond_node
from ecommerce_callcenter_agent.agent.streaming import check_sentence
from ecommerce_callcenter_agent.agent.turn_kind import order_acknowledgement
from ecommerce_callcenter_agent.agent.prefetch import prefetch_plan
from ecommerce_callcenter_agent.agent.promotions import verified_gift_status
from ecommerce_callcenter_agent.agent.verifier import bound_reply
from ecommerce_callcenter_agent.perception.intent import YES, read


def state(text, *history, date="2026-10-23"):
    return {"turn_id": "current", "call_date": date, "stage": "S3",
            "identity": {"status": "resolved"}, "orchestration": {},
            "messages": [*history, HumanMessage(content=text,
                                               additional_kwargs={"turn_id": "current"})]}


def result(name, args, payload, *, turn="previous"):
    return [
        AIMessage(content="", tool_calls=[{"id": "price", "name": name, "args": args}],
                  additional_kwargs={"turn_id": turn}),
        ToolMessage(content=json.dumps({"ok": True, "data": payload}), tool_call_id="price"),
    ]


class ReleaseDialogueTests(unittest.TestCase):
    def test_missed_voice_callback_reads_the_old_schedule_without_booking(self):
        from ecommerce_callcenter_agent.agent.nodes.orchestrator import _callback_status
        from ecommerce_callcenter_agent.agent.state import initial_orchestration

        request = state("Hôm qua hẹn gọi lại mà em chưa thấy ai gọi.")
        request["identity"]["customer_ref"] = "qa"
        request["orchestration"] = initial_orchestration()
        trust = SimpleNamespace(open_callbacks=lambda customer_ref: [{"callback_at": "2026-10-24T09:30"}])
        context = SimpleNamespace(final_continuation=False, output_mode="speech", trust=trust)
        reply = _callback_status(request, context)
        self.assertEqual(reply["orchestration"]["next_action"], "respond")
        self.assertIn("09:30", reply["messages"][0].content)
        self.assertFalse(reply["messages"][0].tool_calls)

        request["messages"][-1].content = "Hôm qua hẹn gọi lại mà chưa thấy ai gọi. Hẹn lại ngày mai giúp chị."
        self.assertIsNone(_callback_status(request, context))

    def test_a_clock_repetition_uses_same_call_customer_context(self):
        text = "Ok em, 8h gọi anh nhé."
        self.assertIsNone(_callback_moment(state(text)))
        offer = HumanMessage(content="toi tam 8h e goi lai cho a nha",
                             additional_kwargs={"turn_id": "earlier"})
        # 24-hour convention: "8h" is 08:00, never 20:00, and neither turn names a day, so
        # there is no moment to book until the customer gives one.
        self.assertIsNone(_callback_moment(state(text, offer)))

    def test_a_requested_window_can_be_booked_without_asking_for_an_arbitrary_minute(self):
        text = "Chiều nay 3 tới 5 giờ chị tiện nghe máy nha em."
        self.assertEqual(_callback_moment(state(text)), "2026-10-23T15:00")
        self.assertIsNone(_callback_moment(state("Chiều nay 3 tới 5 chị bận nha em.")))
        self.assertIsNone(_callback_moment(state("Chiều nay 3 tới 5 chị không tiện nghe máy nha em.")))
        offer = AIMessage(content="Chị tiện giờ nào để em gọi lại ạ?")
        self.assertEqual(_callback_moment(state(text, offer)), "2026-10-23T15:00")

    def test_uncommitted_callback_is_not_promised(self):
        reply = "Em sẽ gọi lại lúc 20:00 hôm nay ạ."
        self.assertEqual(ground_actions(reply, state("Gọi anh lúc tám giờ nhé."))[1], ["callback"])

    def test_a_previous_order_cannot_prove_a_different_order_receipt(self):
        request = state("Chị còn cân nhắc, em hẹn gọi lại ngày mai nhé.",
                        *result("order_create", {"sku": "SKU-AP-X"}, {"order_id": "OD700003"}))
        stale, blocked = ground_actions("Dạ, em đã lên đơn OD600001 cho chị ạ.", request)
        self.assertEqual(blocked, ["ordered"])
        self.assertNotIn("OD600001", stale)
        self.assertEqual(ground_actions("Dạ, em đã lên đơn OD700003 cho chị ạ.", request)[1], [])

    def test_explicit_reminder_is_a_callback_but_self_return_and_decline_are_not(self):
        self.assertEqual(_callback_moment(state("Ok em, để mai 10h nhắc anh nha.")), "2026-10-24T10:00")
        self.assertIsNone(_callback_moment(state("Mai 10h anh tự gọi lại nha.")))
        self.assertIsNone(_callback_moment(state("mai 10h dung nhac anh nha.")))
        self.assertIsNone(_callback_moment(state("Nhắc lại giá trước cho anh nha.")))

    def test_deferral_does_not_reserve_a_price_or_a_promotion(self):
        reply, kinds = ground_actions("Mai chị chốt thì em giữ nguyên giá và ưu đãi cho chị nhé.",
                                     state("Để chị cân nhắc rồi báo em nha."))
        self.assertEqual(kinds, ["offer_hold"])
        self.assertIn("kiểm tra lại giá và ưu đãi", reply)

    def test_bare_price_followup_recalls_only_the_quote_for_the_current_product(self):
        from ecommerce_callcenter_agent.agent.request import resume_plan

        brief = {"is_returning": True, "products_advised": [
            {"sku": "SKU-AP-X", "price_quoted_vnd": 4_390_000, "quoted_on": "2026-10-12"}]}
        followup = state("Vẫn giá đó không em?")
        followup["call_brief"] = brief
        self.assertEqual(resume_plan(followup)["price_quoted_before_vnd"], 4_390_000)
        new_product = state("AirPure Y vẫn giá đó không em?")
        new_product["call_brief"] = brief
        self.assertIsNone(resume_plan(new_product))

    def test_purchase_for_two_rooms_still_needs_confirmation_when_customer_asks_quote_first(self):
        command = "Chị mua cho hai phòng, tính trước hai cái quạt Senko TS16 nha."
        self.assertLess(read("", command)["acts_now"], YES)

    def test_quote_for_requested_quantity_does_not_accept_an_order(self):
        request = state("Tính trước hai cái Senko TS16 cho chị nha.")
        self.assertLess(read("", request["messages"][-1].content)["acts_now"], YES)
        quote = next(c for c in prefetch_plan(request) if c["name"] == "pricing_quote_order")
        self.assertEqual(quote["args"]["lines"], [{"sku":"SKU-FAN-SEN","qty":2}])

    def test_short_purchase_reply_requires_a_purchase_question(self):
        approval = "Okie chị lấy."
        self.assertGreaterEqual(read("Chị xác nhận giúp em là lên đơn một nồi COD nhé?", approval)["acts_now"], YES)
        self.assertLess(read("Chị xác nhận size 43 giúp em ạ?", "Ừ em.")["acts_now"], YES)
        self.assertLess(read("Chị xác nhận giúp em là lên đơn một nồi COD nhé?",
                             "Okie chị lấy nếu vẫn giảm giá nha.")["acts_now"], YES)

    def test_the_merchant_offer_defines_what_okie_authorizes(self):
        for prompt, order_refused, change_refused in (
            ("Em lên đơn một máy COD cho chị nhé?", False, True),
            ("Dạ, em lên đơn một máy cho chị luôn nhé.", False, True),
            ("Chị xác nhận giúp em là mình lên đơn nhé.", False, True),
            ("Chị có muốn để em đổi sang size 42 không ạ?", True, False),
            ("Chị xác nhận đã nhận hàng rồi đúng không ạ?", True, True),
            ("Chị muốn em giải thích cách lên đơn không ạ?", True, True),
            ("Chị xác nhận giúp em nhé?", True, True),
        ):
            with self.subTest(prompt=prompt):
                request = state("Okie em.", AIMessage(content=prompt))
                self.assertEqual(consent_refusal(request) is not None, order_refused)
                self.assertEqual(consent_refusal(request, changing=True) is not None, change_refused)
        self.assertIsNone(consent_refusal(state("Okie em lên đơn cho chị luôn nha.")))

    def test_polite_agreement_with_an_open_condition_is_not_an_order(self):
        prompt = AIMessage(content="Em lên đơn cho chị nhé?")
        for words in (
            "Ok em, mai chị quyết nha.",
            "Ok em, chị lấy nếu giao trước thứ Bảy nha.",
            "Lên đơn cho chị nhé, miễn là được freeship.",
            "Ừ, chị chờ nhận hàng nha.",
        ):
            with self.subTest(words=words):
                self.assertIsNotNone(consent_refusal(state(words, prompt)))

    def test_information_only_does_not_turn_into_an_order_or_callback_pitch(self):
        request = state("Hỏi thông tin thôi, đừng tạo gì nha.")
        answer = "Dạ em báo để chị tham khảo ạ."
        for offer in ("Chị có muốn em lên đơn không ạ?", "Chị có muốn em gọi lại không ạ?",
                      "Để em gọi lại tư vấn thêm cho chị nhé."):
            with self.subTest(offer=offer):
                self.assertEqual(bound_reply(f"{answer} {offer}", request), answer)
                self.assertEqual(check_sentence(offer, request), "unsolicited_sale")

    def test_cancel_or_exchange_questions_are_relevant_only_when_customer_raises_them(self):
        order = result("order_create", {"sku": "SKU-AP-X"}, {"order_id": "OD600001"})
        invite = "Chị muốn đổi hay trả hàng ạ?"
        ordinary = state("Đơn này khi nào giao vậy em?", *order)
        self.assertEqual(check_sentence(invite, ordinary), "unneeded_order_offer")
        returning = state("Đơn hàng hôm qua của chị đã giao chưa em?")
        self.assertEqual(check_sentence(invite, returning), "unneeded_order_offer")
        change = state("Chị muốn đổi màu của đơn này.", *order)
        self.assertIsNone(check_sentence(invite, change))

    def test_acknowledgement_needs_a_receipt_and_no_unanswered_question(self):
        order = result("order_create", {"sku": "SKU-AP-X"}, {"order_id": "OD600001"})
        receipt = AIMessage(content="Dạ em lên đơn rồi, mã OD600001 ạ.")
        self.assertEqual(order_acknowledgement(state("Ok, chị chờ nhận hàng nha.", *order, receipt)),
                         "Dạ vâng ạ.")
        self.assertIsNone(order_acknowledgement(state("Ok, chị chờ hàng nha.", receipt)))
        self.assertIsNone(order_acknowledgement(state("Ok, khi nào nhận được em?", *order, receipt)))
        self.assertIsNone(order_acknowledgement(state(
            "Okie.", *order, AIMessage(content="Đơn OD600001 của chị, chị cho em xin địa chỉ ạ?"))))

    def test_confirming_exchange_cannot_create_a_new_sale_for_the_replacement(self):
        from ecommerce_callcenter_agent.agent.checkout import order_refusal

        words = "Ừ em làm luôn cho chị nha, chị chốt đổi sang Lock&Lock 4L."
        self.assertEqual(read("", words)["order_topic"], "thay_doi")
        args = {"sku":"SKU-AF-4L","qty":1,"price_vnd":1890000,"payment":"COD"}
        self.assertEqual(order_refusal(state(words), args), "customer_confirmation_required")
        history = result("order_update", {"action":"exchange_product","new_variant_sku":"SKU-AF-4L"},
                         {"order_id":"OD600001","status":"requested"})
        self.assertEqual(order_refusal(state("Chốt cho chị luôn nha.", *history), args),
                         "exchange_is_not_new_purchase")
        self.assertNotEqual(order_refusal(state("Chị mua thêm một nồi Lock&Lock 4L cho bạn nhé.", *history), args),
                            "exchange_is_not_new_purchase")

    def test_typed_product_questions_do_not_start_an_old_order_workflow(self):
        self.assertIsNone(read("", "Urban Classic cỡ 40, trắng với xám giá một đôi có lệch nhau hông?")["order_topic"])
        self.assertIsNone(read("", "Máy Spectra S1 chạy liên tục bao lâu, hãng xác nhận chưa?")["order_topic"])
        self.assertEqual(read("", "Đơn Lock&Lock hôm qua anh đặt đã chuyển cho shipper chưa?")["order_topic"],
                         "tinh_trang")

    def test_gift_date_belongs_to_the_qualifying_machine(self):
        text = "Quà màng lọc của AirPure X còn áp dụng không em?"
        data = {"sku": "SKU-AP-X", "final_price_vnd": 4890000, "expired_promos": ["GIFT-FILTER"]}
        request = state(text, *result("pricing_get_quote", {"sku":"SKU-AP-X"}, data, turn="current"))
        self.assertIn("22/10", verified_gift_status(request))
        draft = "Chương trình quà còn áp dụng tới 14/12."
        self.assertIn("hết hạn", bound_reply(draft, request))
        self.assertNotIn("14/12", bound_reply(draft, request))
        accessory = state("Báo riêng giá màng lọc AirPure X.")
        reads = prefetch_plan(accessory)
        self.assertTrue(any(r["args"].get("sku") == "SKU-AP-FLT-X" for r in reads))
        self.assertIsNone(verified_gift_status(accessory))

    def test_current_quote_answers_no_replacement_without_promising_followup(self):
        data = {"sku": "SKU-AP-X", "final_price_vnd": 4890000,
                "applied_promos": [{"promo_code": "COD-0", "type": "freecod"}],
                "expired_promos": ["GIFT-FILTER"],
                "ineligible_promos": [{"promo_code": "AIR-2ND-50", "reason": "min_qty"}]}
        quote = result("pricing_get_quote", {"sku": "SKU-AP-X"}, data, turn="current")
        request = state("AirPure X mua một máy có ưu đãi nào thay thế không em?", *quote)
        answer = bound_reply("Chị chốt một máy thì em lên đơn luôn nhé?", request)
        self.assertIn("không có ưu đãi thay thế", answer)
        self.assertNotIn("lên đơn", answer)
        rejected = state("Ưu đãi mua hai máy không phù hợp rồi, chị chỉ cần một máy. "
                         "AirPure X có ưu đãi nào khác không em?", *quote)
        self.assertIn("không có ưu đãi thay thế", bound_reply("Chị muốn lên đơn không ạ?", rejected))
        data["applied_promos"].append({"promo_code": "GIFT-FILTER", "type": "gift"})
        live = state("AirPure X mua một máy có ưu đãi nào khác không em?",
                     *result("pricing_get_quote", {"sku": "SKU-AP-X"}, data, turn="current"))
        self.assertNotIn("không có ưu đãi thay thế", bound_reply("Dạ có quà tặng.", live))

    def test_shipping_promotion_is_not_a_cod_fee(self):
        data = {"sku": "SKU-AP-X", "final_price_vnd": 4890000,
                "applied_promos": [{"promo_code": "NAM-SHIP0", "type": "freeship"},
                                   {"promo_code": "COD-0", "type": "freecod"}]}
        for code in ("NAM-SHIP0", "Nam Ship không"):
            with self.subTest(code=code):
                text = f"AirPure X giao TP.HCM có được miễn phí vận chuyển theo mã {code} không em?"
                request = state(text, *result("pricing_get_quote", {"sku": "SKU-AP-X"}, data, turn="current"))
                answer = bound_reply("Dạ có ạ, phí thu hộ COD là 0đ.", request)
                self.assertIn("NAM-SHIP0", answer)
                self.assertIn("miễn phí vận chuyển", answer)
                self.assertNotIn("thu hộ", answer)

    def test_existing_purchase_gift_needs_order_evidence(self):
        request = state("Chị đặt AirPure X hôm qua rồi, quà tặng đâu em?")
        answer = bound_reply("Dạ, chương trình quà tặng đã hết hạn rồi ạ.", request)
        self.assertIn("chưa có thông tin xác nhận đơn", answer)
        self.assertIn("mã đơn", answer)
        self.assertEqual(prefetch_plan(request), [])

    def test_explaining_a_previous_discount_reports_its_current_status(self):
        from ecommerce_callcenter_agent.evaluation.speech_rules import extract_claims

        data = {"sku": "SKU-SN-RUN2", "final_price_vnd": 1740000,
                "expired_promos": ["RUN2-SALE"], "applied_promos": []}
        quote = result("pricing_get_quote", {"sku": "SKU-SN-RUN2", "on": "2026-10-16"}, data)
        request = state("Sao giá RunLite 2 Pro hôm nay khác giá trước vậy em?", *quote, date="2026-10-16")
        request["call_brief"] = {"products_advised": [
            {"sku": "SKU-SN-RUN2", "price_quoted_vnd": 1392000, "price_quoted_on": "2026-10-05"}]}
        draft = ("Hôm 05/10 giá 1.392.000đ vì lúc đó mã RUN2-SALE còn hiệu lực, "
                 "mã này đã hết hạn rồi ạ.")
        answer = bound_reply(draft, request)
        self.assertIn("1.392.000đ", answer)
        self.assertIn("1.740.000đ", answer)
        statuses = [claim["value"] for claim in extract_claims(answer)
                    if claim["field"] == "promo_RUN2-SALE_active"]
        self.assertEqual(statuses, [False])

    def test_battery_spec_does_not_authorize_maximum_continuous_runtime(self):
        request = state("Spectra S1 chạy liên tục tối đa mấy giờ?")
        request["retrieval_context"] = {"policy":{"items":[{"content":"Spectra S1 dùng pin sạc 3 giờ."}]}}
        draft = "Spectra S1 chạy liên tục tối đa 2 giờ."
        self.assertIn("chưa có thông tin", bound_reply(draft, request))
        self.assertNotIn("2 giờ", bound_reply(draft, request))

    def test_shipping_fee_question_supplies_region_for_quote_only(self):
        from ecommerce_callcenter_agent.agent.checkout import quote_address, stated_delivery_address

        request = state("Giao về Lê Chân, Hải Phòng có mất phí không em?")
        self.assertEqual(quote_address(request), "Lê Chân, Hải Phòng")
        self.assertIsNone(stated_delivery_address(request))

    def test_change_one_item_quotes_a_complete_basket(self):
        previous = result("pricing_quote_order", {"lines": [{"sku":"SKU-FAN-SEN","qty":2}]}, {"total_vnd":1180000})
        request = state("Một cái đổi sang Panasonic F-409, cái còn lại giữ nguyên Senko TS16.", *previous)
        read_calls = prefetch_plan(request)
        quote = next(r for r in read_calls if r["name"] == "pricing_quote_order")
        self.assertEqual(quote["args"]["lines"], [{"sku":"SKU-FAN-SEN","qty":1},
                                                 {"sku":"SKU-FAN-DC1","qty":1}])

    def test_each_count_comes_from_its_own_item_even_when_two_models_are_named(self):
        from ecommerce_callcenter_agent.agent.basket import counted_basket_refusal

        request = state("Tính giúp chị 2 quạt Panasonic F-409 và 3 cái Lock&Lock 4L, hết bao nhiêu?")
        quote = next(call for call in prefetch_plan(request) if call["name"] == "pricing_quote_order")
        self.assertEqual(quote["args"]["lines"], [{"sku": "SKU-FAN-DC1", "qty": 2},
                                                 {"sku": "SKU-AF-4L", "qty": 3}])
        reversed_counts = {"lines": [{"sku": "SKU-FAN-DC1", "qty": 3}, {"sku": "SKU-AF-4L", "qty": 2}]}
        self.assertEqual(counted_basket_refusal(request, reversed_counts, quote=True), "quote_items_changed")
        self.assertIsNone(counted_basket_refusal(request, quote["args"], quote=True))

    def test_an_unresolved_item_keeps_the_other_quantity_and_blocks_a_guessed_total(self):
        from ecommerce_callcenter_agent.agent.basket import counted_basket, counted_basket_refusal

        previous = result("pricing_quote_order", {"lines": [{"sku": "SKU-FAN-SEN", "qty": 4},
                                                            {"sku": "SKU-AF-XM", "qty": 1}]}, {})
        words = "Alo chị lấy 3 cái quạt thôi với cái nồi chiên 4L. Thế là bao nhiêu tất cả?"
        request = state(words, *previous)
        self.assertEqual(counted_basket(request).quantities, {"SKU-FAN-SEN": 3})
        self.assertEqual(counted_basket(request).missing, (("noi chien 4l", 1),))
        self.assertNotIn("pricing_quote_order", {call["name"] for call in prefetch_plan(request)})
        wrong = {"lines": [{"sku": "SKU-AF-XM", "qty": 3}]}
        self.assertEqual(counted_basket_refusal(request, wrong, quote=True), "basket_product_unresolved")
        line = "Tổng là 4.770.000đ, giao miễn phí ạ. Chị chốt luôn đơn này nhé?"
        self.assertNotIn("4.770.000đ", bound_reply(line, request))
        self.assertEqual(check_sentence("Chị chốt luôn đơn này nhé?", request), "unquoted_basket_offer")

        earlier = HumanMessage(content=words, additional_kwargs={"turn_id": "prior"})
        ask = AIMessage(content="Chị muốn chọn mẫu nồi chiên nào ạ?", additional_kwargs={"turn_id": "prior"})
        # The question asks for the missing model. The next turn only supplies that model.
        clarified = state("Nồi Lock&Lock 4L nha em.", *previous, earlier, ask)
        quote = next(call for call in prefetch_plan(clarified) if call["name"] == "pricing_quote_order")
        self.assertEqual(quote["args"]["lines"], [{"sku": "SKU-FAN-SEN", "qty": 3},
                                                 {"sku": "SKU-AF-4L", "qty": 1}])


class CallbackConfirmationTests(unittest.IsolatedAsyncioTestCase):
    async def test_short_acceptance_survives_late_greeting_only(self):
        from ecommerce_callcenter_agent.agent.nodes.agent import final_update
        from ecommerce_callcenter_agent.agent.nodes.orchestrator import _callback_workflow
        from ecommerce_callcenter_agent.agent.state import initial_orchestration

        proposal = AIMessage(content="Chị có đồng ý để em gọi lại lúc 09:30 ngày 24/10 không ạ?",
                             additional_kwargs={"turn_id": "proposal"})
        opening_state = state("")
        opening_state["orchestration"] = initial_orchestration()
        greeting = final_update(opening_state, SimpleNamespace(opening_call=True),
                                "Chào chị. Em hỗ trợ mình việc gì ạ?", "final")["messages"][0]
        identity = SimpleNamespace(identity_status="resolved", customer_ref="qa",
                                   matches=[{"phone": "0900000001"}])
        context = SimpleNamespace(crm_client=object(), final_continuation=False,
                                  trust=SimpleNamespace(open_callbacks=lambda _: [], identity=identity))

        async def advance(words, middle=greeting):
            request = state(words, proposal, middle)
            request["identity"]["customer_ref"] = "qa"
            request["orchestration"] = initial_orchestration()
            request["callback_plan"] = {"status": "awaiting_confirmation", "proposal_turn": "proposal",
                                        "operation": "create", "proposed_at": "2026-10-24T09:30"}
            return await _callback_workflow(request, context)

        for words in ("oke", "Ok e", "Dạ, đồng ý ạ.", "Oke chốt lịch đó nha."):
            with self.subTest(words=words):
                result = await advance(words)
                self.assertEqual(result["orchestration"]["next_action"], "tools")
                self.assertEqual(result["messages"][0].tool_calls[0]["args"]["callback_at"],
                                 "2026-10-24T09:30")
        self.assertIsNone(await advance("Oke, để chị hỏi lại đã."))
        declined = await advance("Oke nhưng chị chưa chốt.")
        self.assertEqual(declined["callback_plan"]["status"], "declined")
        self.assertFalse(declined["messages"][0].tool_calls)
        different_question = AIMessage(content="Chị cho em xin mã đơn nhé?",
                                       additional_kwargs={"turn_id": "other"})
        self.assertIsNone(await advance("oke", different_question))

        requested = state("Em đặt lịch gọi lại cho anh lúc 10:30 ngày 24/10/2026 để tư vấn máy lọc không khí nhé.")
        requested["identity"]["customer_ref"] = "qa"
        requested["orchestration"] = initial_orchestration()
        result = await _callback_workflow(requested, context)
        self.assertEqual(result["messages"][0].tool_calls[0]["args"]["callback_at"],
                         "2026-10-24T10:30")
        requested["messages"][-1].content = "Em đặt lịch gọi lại lúc 10:30 ngày 24/10/2026 để tư vấn được không?"
        result = await _callback_workflow(requested, context)
        self.assertEqual(result["callback_plan"]["status"], "awaiting_confirmation")


class OrderAcknowledgementFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_orchestrator_answers_a_social_turn_without_model_or_tools(self):
        order = result("order_create", {"sku": "SKU-AP-X"}, {"order_id": "OD600001"})
        receipt = AIMessage(content="Dạ em đã lên đơn, mã OD600001 ạ.", additional_kwargs={"turn_id": "previous"})
        earlier = HumanMessage(content="Anh lấy cái này nhé.", additional_kwargs={"turn_id": "previous"})
        request = state("Ok em.", earlier, *order, receipt)
        request["identity"].update(checked_revision=0, input_revision=0)
        request["orchestration"].update(identity_attempted_for_turn_id=None, step_count=0)
        runtime = SimpleNamespace(context=SimpleNamespace(final_continuation=False))
        next_step = await orchestrator_node(request, runtime)
        self.assertEqual(next_step["orchestration"]["next_action"], "respond")
        updated = {**request, **next_step, "messages": [*request["messages"], *next_step["messages"]]}
        reply = await respond_node(updated, runtime)
        self.assertEqual(reply["final_response"], "Dạ vâng ạ.")


if __name__ == "__main__":
    unittest.main()
