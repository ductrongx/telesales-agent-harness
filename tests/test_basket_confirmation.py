import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.basket import basket_refusal, disclosed_basket, resumed_basket
from ecommerce_callcenter_agent.agent.checkout import consent_refusal
from ecommerce_callcenter_agent.agent.memory import MemoryServices, _basket_candidate
from ecommerce_callcenter_agent.agent.prefetch import prefetch_plan
from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.models import CloseMode
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from ecommerce_callcenter_agent.perception.intent import YES, read


def quote_messages():
    lines = [{"sku": "SKU-AP-X", "qty": 1}, {"sku": "SKU-AP-Y", "qty": 1}]
    return [
        AIMessage(content="", additional_kwargs={"turn_id": "offer"}, tool_calls=[
            {"id": "q", "name": "pricing_quote_order", "args": {"lines": lines}}]),
        ToolMessage(tool_call_id="q", content=json.dumps({"ok": True, "data": {
            "total_vnd": 10_090_000, "units": [
                {"sku": "SKU-AP-X", "final_price_vnd": 4_890_000},
                {"sku": "SKU-AP-Y", "final_price_vnd": 5_200_000},
            ]}})),
        AIMessage(content="Giỏ AirPure X và AirPure Y tổng 10.090.000đ, thanh toán chuyển khoản. Anh chốt giỏ này nhé?",
                  additional_kwargs={"turn_id": "offer"}),
    ]


def buyer(text):
    return HumanMessage(content=text, additional_kwargs={"turn_id": "buyer"})


class BasketConfirmationTests(unittest.TestCase):
    def test_listing_one_discounted_item_in_a_total_question_preserves_the_whole_quote(self):
        from ecommerce_callcenter_agent.agent.basket import basket_total_reply

        messages = quote_messages()
        state = {"turn_id": "buyer", "call_date": "2026-10-15", "messages": [*messages,
            buyer("Chiếc AirPure X trong giỏ đúng không, tổng đơn hết bao nhiêu và giao COD cho anh nhé.")]}
        plan = prefetch_plan(state)
        self.assertEqual([call["name"] for call in plan], ["pricing_quote_order"])
        self.assertEqual(plan[0]["args"]["lines"], [{"sku": "SKU-AP-X", "qty": 1}, {"sku": "SKU-AP-Y", "qty": 1}])
        fresh = messages[0].model_copy(update={"additional_kwargs": {"turn_id": "buyer"}})
        state["messages"].extend((fresh, messages[1]))
        reply = basket_total_reply(state)
        self.assertIn("10.090.000đ", reply)
        self.assertIn("vượt hạn mức COD", reply)

    def test_an_address_and_payment_bind_an_explicitly_revised_verified_qty(self):
        from ecommerce_callcenter_agent.agent.basket import revised_basket_order

        sku, price = "SKU-MB-MON", 490_000
        unit = {"sku": sku, "final_price_vnd": price}
        text = ("Anh Sơn chốt thành 2 món Máy hâm sữa Fatz 4 chức năng, tổng 980.000đ. "
                "Giao COD tại số 52 đường Lê Lợi, Phú Hội, Huế nhé.")
        state = {"turn_id": "buyer", "call_date": "2026-10-15", "messages": [
            AIMessage(content="", additional_kwargs={"turn_id": "offer"}, tool_calls=[
                {"id": "old", "name": "pricing_get_quote", "args": {"sku": sku}}]),
            ToolMessage(tool_call_id="old", content=json.dumps({"ok": True, "data": unit})),
            AIMessage(content="Máy hâm sữa Fatz 4 chức năng giá 490.000đ một chiếc.",
                      additional_kwargs={"turn_id": "offer"}),
            buyer(text),
        ]}
        self.assertIsNone(revised_basket_order(state))
        state["messages"] += [
            AIMessage(content="", additional_kwargs={"turn_id": "buyer"}, tool_calls=[
                {"id": "group", "name": "pricing_quote_order", "args": {"lines": [{"sku": sku, "qty": 2}]}}]),
            ToolMessage(tool_call_id="group", content=json.dumps({"ok": True, "data": {
                "units": [unit, unit], "total_vnd": 980_000,
            }})),
        ]
        order = revised_basket_order(state)
        self.assertIsNotNone(order)
        self.assertEqual(order["lines"], [{"sku": sku, "price_vnd": price, "qty": 2}])
        self.assertIsNone(basket_refusal(state, order))
        state["messages"][3] = buyer(text.replace("980.000đ", "900.000đ"))
        self.assertIsNone(revised_basket_order(state))

    def test_selecting_another_count_requotes_and_requires_readback_if_the_total_is_unsaid(self):
        from ecommerce_callcenter_agent.agent.checkout import stated_purchase_qty

        sku, price, qty = "SKU-AP-MINI", 2_190_000, 6
        unit = {"sku": sku, "final_price_vnd": price}
        offer = [
            AIMessage(content="", additional_kwargs={"turn_id": "offer"}, tool_calls=[
                {"id": "basket", "name": "pricing_quote_order", "args": {"lines": [{"sku": sku, "qty": 4}]}}]),
            ToolMessage(tool_call_id="basket", content=json.dumps({"ok": True, "data": {
                "total_vnd": price * 4, "units": [unit] * 4,
            }})),
            AIMessage(content="Dạ bốn máy AirPure Mini tổng 8.760.000đ. Chị chốt 4 máy không ạ?",
                      additional_kwargs={"turn_id": "offer"}),
        ]
        decision = "Vậy xuất thanh toán chuyển khoản ngân hàng 6 máy AirPure Mini. Lên đơn giúp chị."
        state = {"turn_id": "buyer", "call_date": "2026-10-15", "messages": [*offer, buyer(decision)],
                 "orchestration": {"tool_outcomes": []}}
        self.assertEqual(stated_purchase_qty(decision), qty)
        requests = [call["args"]["lines"] for call in prefetch_plan(state) if call["name"] == "pricing_quote_order"]
        self.assertEqual(requests, [[{"sku": sku, "qty": qty}]])

        args = {"lines": [{"sku": sku, "qty": qty - 1, "price_vnd": price},
                          {"sku": sku, "qty": 1, "price_vnd": price // 2}], "payment": "bank"}
        self.assertEqual(basket_refusal(state, args), "basket_items_changed")
        fresh = {"name": "pricing_quote_order", "payload": {"ok": True, "data": {
            "units": [unit] * (qty - 1) + [{**unit, "final_price_vnd": price // 2}], "total_vnd": 12_045_000,
        }}}
        state["orchestration"]["tool_outcomes"].append(fresh)
        self.assertEqual(basket_refusal(state, args), "basket_confirmation_required")
        self.assertEqual(basket_refusal(state, {**args, "lines": [{"sku": sku, "qty": qty, "price_vnd": price}]}),
                         "basket_items_changed")
        state["messages"][-1] = buyer(f"{decision} Tổng 12.045.000đ nhé.")
        self.assertIsNone(basket_refusal(state, args))

    def test_a_customer_can_decide_for_the_replacement_already_quoted(self):
        sku, price = "SKU-AP-MINI", 2_190_000
        offer = [
            AIMessage(content="", additional_kwargs={"turn_id": "offer"}, tool_calls=[
                {"id": "q", "name": "pricing_get_quote", "args": {"sku": sku}}]),
            ToolMessage(tool_call_id="q", content=json.dumps({"ok": True, "data": {
                "sku": sku, "final_price_vnd": price,
            }})),
            AIMessage(content="Dạ AirPure Mini đang có hàng, giá 2.190.000đ.",
                      additional_kwargs={"turn_id": "offer"}),
        ]
        args = {"sku": sku, "qty": 1, "price_vnd": price, "payment": "COD"}
        for words, requested, allowed in (
            ("Đổi sang chốt luôn AirPure Mini, trả COD nhé.", args, True),
            ("Đổi sang chốt luôn AirPure Mini, trả COD nhé.", {**args, "price_vnd": price + 10_000}, False),
            ("Đổi sang chốt luôn AirPure X, trả COD nhé.", args, False),
        ):
            with self.subTest(words=words, requested=requested):
                state = {"messages": [*offer, buyer(words)], "turn_id": "buyer"}
                self.assertEqual(basket_refusal(state, requested),
                                 None if allowed else "basket_confirmation_required")

    def test_quantity_revision_requires_the_buyers_exact_total_and_a_fresh_quote(self):
        sku, price = "SKU-MB-BAG", 119_000
        unit = {"sku": sku, "final_price_vnd": price}
        lines = [{"sku": sku, "qty": 5, "price_vnd": price}]
        old = [
            AIMessage(content="", additional_kwargs={"turn_id": "offer"}, tool_calls=[
                {"id": "q", "name": "pricing_get_quote", "args": {"sku": sku}}]),
            ToolMessage(tool_call_id="q", content=json.dumps({"ok": True, "data": unit})),
            AIMessage(content="Túi trữ sữa Sunmum giá 119.000đ một gói.",
                      additional_kwargs={"turn_id": "offer"}),
        ]
        for text, fresh, current_price, allowed in (
            ("Chốt 5 gói Túi trữ sữa Sunmum, tổng 595.000đ nhé.", True, price, True),
            ("Chốt 5 gói Túi trữ sữa Sunmum, tổng 595.000đ nhé.", False, price, False),
            ("Chốt 5 gói Túi trữ sữa Sunmum, tổng 595.000đ nhé.", True, price + 1, False),
            ("Chốt 5 gói Túi trữ sữa Sunmum, tổng 550.000đ nhé.", True, price, False),
            ("Tính thử 5 gói Túi trữ sữa Sunmum, tổng 595.000đ nhé?", True, price, False),
        ):
            with self.subTest(text=text, fresh=fresh, current_price=current_price):
                state = {"messages": [*old, buyer(text)], "turn_id": "buyer"}
                if fresh:
                    state["orchestration"] = {"tool_outcomes": [{
                        "name": "pricing_quote_order", "payload": {"ok": True, "data": {"units": [
                            {**unit, "final_price_vnd": current_price} for _ in range(5)]}},
                    }]}
                self.assertEqual(basket_refusal(state, {"lines": lines}),
                                 None if allowed else "basket_items_changed")

    def test_acknowledgement_with_a_lookup_request_does_not_authorize_purchase(self):
        for text in ("OK em kiểm tra rồi báo anh nhé.", "Dạ, kiểm lại rồi nhắn chị nhé.", "OK em, báo lại sau nha."):
            self.assertLess(read("Chị có muốn em lên đơn không?", text)["acts_now"], YES)
            self.assertEqual(consent_refusal({"messages": [*quote_messages(), buyer(text)]}),
                             "customer_confirmation_required")
        self.assertGreaterEqual(read("Chị có muốn em lên đơn không?", "Dạ được em.")["acts_now"], YES)

    def test_the_disclosed_basket_binds_quantities_prices_and_payment(self):
        state = {"call_date": "2026-10-15", "turn_id": "buyer",
                 "messages": [*quote_messages(), buyer("Vâng, lên đơn cho anh.")]}
        shown = disclosed_basket(state)
        self.assertEqual(shown["payment"], "bank")
        args = {"lines": shown["lines"], "payment": "bank"}
        self.assertIsNone(basket_refusal(state, args))
        self.assertEqual(basket_refusal(state, {**args, "payment": "COD"}), "basket_confirmation_required")
        self.assertEqual(basket_refusal(state, {**args, "lines": [shown["lines"][0]]}), "basket_items_changed")
        changed = [{**shown["lines"][0], "price_vnd": 4_900_000}, shown["lines"][1]]
        self.assertEqual(basket_refusal(state, {**args, "lines": changed}), "basket_confirmation_required")

    def test_normal_purchase_address_is_not_a_cart_change(self):
        state = {"turn_id": "buyer", "messages": [
            *quote_messages(), buyer("Chị lấy cả giỏ, chuyển khoản, lên đơn giúp chị.")]}
        shown = disclosed_basket(state)
        self.assertIsNone(basket_refusal(state, {"lines": shown["lines"], "payment": "bank"}))
        state["messages"][-1] = buyer("Chỉ lấy AirPure X thôi em.")
        self.assertEqual(basket_refusal(state, {"lines": shown["lines"][:1], "payment": "bank"}),
                         "basket_confirmation_required")

    def test_short_assent_applies_to_the_current_order_question_only(self):
        self.assertGreaterEqual(read("Anh chốt giúp em hai máy giao COD đúng không ạ?", "Ừ em.")["acts_now"], YES)
        self.assertGreaterEqual(read("Anh chốt thì em lên đơn giao đến nhà anh luôn ạ.",
                                     "Ừ em.")["acts_now"], YES)
        self.assertLess(read("Em lên đơn khi anh chốt. Anh xác nhận địa chỉ giúp em ạ?", "Ừ em.")["acts_now"], YES)
        self.assertGreaterEqual(read("Hai quạt tổng 1.180.000đ. Anh chốt đơn giao tới địa chỉ cũ",
                                     "Ừ em.")["acts_now"], YES)
        for question in ("Chị muốn em giữ màu nào để lên đơn, hay chị cân nhắc thêm?",
                         "Chị xác nhận địa chỉ giúp em để em lên đơn?",
                         "Em lên đơn nhé, chị cho em địa chỉ giao ở đâu?"):
            self.assertLess(read(question, "Ừ em.")["acts_now"], YES, question)
        self.assertLess(read("Anh chốt giúp em hai máy giao COD đúng không ạ?",
                             "Ok để anh hỏi vợ rồi tính.")["acts_now"], YES)

    def test_purchase_interest_can_reserve_creation_until_confirmation(self):
        intent = "Em muốn lấy một nồi, COD tới nhà em. Báo tổng và hỏi em một câu chốt rồi hẵng lên."
        self.assertLess(read("", intent)["acts_now"], YES)
        self.assertGreaterEqual(read("Tổng là 1.890.000đ. Chị muốn em lên đơn luôn không?",
                                     "Okie em.")["acts_now"], YES)

    def test_cannot_recreate_an_unverified_old_basket_from_one_remembered_product(self):
        from ecommerce_callcenter_agent.agent.checkout import order_refusal
        from ecommerce_callcenter_agent.agent.basket import historical_basket_unverified

        state = {"turn_id": "buyer", "messages": [
            buyer("Hôm trước chị hỏi hai cái quạt. Chị chốt như lần cuối nha.")],
            "call_brief": {"is_returning": True, "profile_facts": {"product_advised": "SKU-FAN-SEN"}}}
        args = {"lines": [{"sku": "SKU-FAN-SEN", "qty": 2, "price_vnd": 590_000}], "payment": "COD"}
        self.assertEqual(order_refusal(state, args), "historical_basket_needs_confirmation")
        state["messages"].extend([AIMessage(content="Chị xác nhận giúp em các mẫu đã chọn nhé."),
                                  buyer("Ừ, lên đơn giúp chị.")])
        self.assertEqual(order_refusal(state, args), "historical_basket_needs_confirmation")
        state["messages"] = [buyer("Chị lên đơn Xiaomi 4 Lite như lần trước nhé.")]
        self.assertFalse(historical_basket_unverified(state))

    def test_stored_basket_is_requoted_as_a_group_and_survives_questions_about_one_item(self):
        basket = disclosed_basket({"call_date": "2026-10-15", "messages": quote_messages()})
        state = {"call_date": "2026-10-18", "turn_id": "buyer", "identity": {"status": "resolved"},
                 "call_brief": {"is_returning": True, "previous_basket": basket},
                 "messages": [buyer("Lên đơn giỏ lần trước cho anh nhé."),
                              buyer("AirPure X dùng phòng 25 mét có được không?")]}
        self.assertEqual(resumed_basket(state), basket)
        plan = prefetch_plan(state)
        self.assertEqual([call["name"] for call in plan], ["pricing_quote_order"])
        self.assertEqual(plan[0]["args"]["lines"], [
            {"sku": "SKU-AP-X", "qty": 1}, {"sku": "SKU-AP-Y", "qty": 1}])
        for edit in ("Chị chỉ lấy AirPure X thôi.", "AirPure Y thì bỏ đi em."):
            with self.subTest(edit=edit):
                revised = {**state, "messages": [*state["messages"], buyer(edit)]}
                self.assertIsNone(resumed_basket(revised))

    def test_a_model_quote_cannot_reconstruct_a_group_after_the_reference(self):
        from ecommerce_callcenter_agent.agent.basket import quote_basket_refusal
        from ecommerce_callcenter_agent.agent.checkout import order_refusal

        for words in ("Anh chốt lấy hai món đó nhé.", "Chị lấy 2 sản phẩm lúc nãy nha."):
            with self.subTest(words=words):
                state = {
                    "call_date": "2026-10-18", "turn_id": "buyer", "stage": "S5",
                    "identity": {"status": "resolved"},
                    "call_brief": {"is_returning": True, "profile_facts": {"product_advised": "SKU-AP-X"}},
                    "messages": [buyer(words), *quote_messages(), buyer("Ừ, em lên đơn giúp anh nhé.")],
                }
                args = {"lines": [{"sku": "SKU-AP-X", "qty": 2, "price_vnd": 4_890_000}]}
                self.assertEqual(quote_basket_refusal(state, args), "historical_basket_needs_confirmation")
                self.assertEqual(order_refusal(state, args), "historical_basket_needs_confirmation")
                self.assertEqual(prefetch_plan(state), [])

    def test_reference_can_keep_identical_units_when_the_original_quote_had_them(self):
        basket = {"lines": [{"sku": "SKU-FAN-SEN", "qty": 2, "price_vnd": 590_000}],
                  "total_vnd": 1_180_000, "payment": "COD"}
        state = {"turn_id": "buyer", "call_date": "2026-10-18",
                 "call_brief": {"previous_basket": basket},
                 "messages": [buyer("Anh chốt lấy hai món đó nhé.")]}
        self.assertEqual(resumed_basket(state), basket)

    def test_bank_fallback_only_applies_when_cod_is_unavailable(self):
        from ecommerce_callcenter_agent.agent.checkout import assemble_order_create

        state = {"turn_id": "buyer", "messages": [
            buyer("Anh muốn nhận hàng rồi thanh toán, nếu hông được thì anh chuyển khoản cũng được."),
            buyer("Ok em, lên đơn giúp anh nhé."),
        ]}
        lines = [{"sku": "SKU-AP-X", "qty": 1, "price_vnd": 4_890_000},
                 {"sku": "SKU-FAN-SEN", "qty": 1, "price_vnd": 590_000}]
        order = {"lines": lines, "payment": "bank"}
        self.assertEqual(assemble_order_create(state, order)["payment"], "COD")
        expensive = [{**lines[0], "qty": 2}, lines[1]]
        self.assertEqual(assemble_order_create(state, {**order, "lines": expensive})["payment"], "bank")
        state["messages"].append(buyer("Anh chuyển khoản luôn, khỏi COD nhé."))
        self.assertEqual(assemble_order_create(state, order)["payment"], "bank")

    def test_resumed_basket_handles_three_items_phrase_with_retracted_fourth_item(self):
        from ecommerce_callcenter_agent.agent.checkout import stated_multi_qty

        basket = {
            "lines": [
                {"sku": "SKU-MB-PUMP2", "qty": 1, "price_vnd": 5_990_000},
                {"sku": "SKU-MB-STER", "qty": 1, "price_vnd": 1_890_000},
                {"sku": "SKU-MB-MON", "qty": 1, "price_vnd": 490_000},
            ],
            "total_vnd": 8_370_000,
            "payment": "COD",
        }
        msg = "Alo em, anh chốt lại 3 món đó nha, còn xe đẩy thì bỏ đi, giao về 120 Lý Tự Trọng, quận 1, TP.HCM."
        self.assertIsNone(stated_multi_qty(msg))
        state = {
            "call_date": "2026-10-17",
            "turn_id": "buyer",
            "identity": {"status": "resolved"},
            "call_brief": {
                "is_returning": True,
                "previous_basket": basket,
                "products_advised": [
                    {"sku": "SKU-MB-PUMP2", "price_quoted_vnd": 5_990_000},
                    {"sku": "SKU-MB-STR2", "price_quoted_vnd": 6_790_000},
                ],
            },
            "messages": [buyer(msg)],
        }
        self.assertEqual(resumed_basket(state), basket)
        plan = prefetch_plan(state)
        self.assertEqual([c["name"] for c in plan], ["pricing_quote_order"])
        self.assertEqual(
            plan[0]["args"]["lines"],
            [{"sku": "SKU-MB-PUMP2", "qty": 1}, {"sku": "SKU-MB-STER", "qty": 1}, {"sku": "SKU-MB-MON", "qty": 1}],
        )

    def test_updated_price_requires_a_new_disclosure_and_approval(self):
        offer = quote_messages()
        original = disclosed_basket({"messages": offer})
        updated = quote_messages()
        result = json.loads(updated[1].content)
        result["data"]["total_vnd"] += 10_000
        result["data"]["units"][0]["final_price_vnd"] += 10_000
        updated[1].content = json.dumps(result)
        updated[2].content = updated[2].content.replace("10.090.000", "10.100.000")
        approved = buyer("Lên đơn giỏ lần trước cho anh nhé.")
        state = {"call_brief": {"previous_basket": original}, "messages": [approved]}
        args = {"lines": disclosed_basket({"messages": updated})["lines"], "payment": "bank"}
        self.assertEqual(basket_refusal(state, args), "basket_confirmation_required")
        state["messages"].extend([*updated, buyer("Vâng em, lên đơn cho anh nhé.")])
        self.assertIsNone(basket_refusal(state, args))

    def test_basket_is_stored_and_read_back_as_one_event(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        store = SqliteMemoryStore(Path(directory) / "basket.sqlite3")
        self.addCleanup(store.close)
        store.migrate()
        services = MemoryServices(store)
        when = date(2026, 10, 15)
        engine = services.write_engine(when)
        episode, _ = engine.episodes.open(episode_id="ep-offer", customer_ref="buyer",
                                          business_session_ref="first", channel="hotline",
                                          operation_id="open-offer")
        messages = quote_messages()
        source = TurnSource("first", "offer", when)
        candidate = _basket_candidate({"messages": messages, "call_date": when.isoformat(),
                                      "turn_id": "offer", "final_response": messages[-1].content}, source)
        self.assertIsNotNone(candidate)
        result = engine.write_turn(candidates=[candidate], source=source, episode=episode,
                                   subject=SessionSubject(status="resolved", customer_ref="buyer"))
        self.assertEqual(len(result.receipts), 1)
        engine.episodes.close(episode=episode, close_mode=CloseMode.EXPLICIT, operation_id="close-offer")
        recalled = services.load_episodic_snapshot("second", "buyer", "2026-10-19")
        self.assertEqual(recalled["previous_basket"], candidate.payload["basket"])

    def test_gift_mention_in_price_sentence_does_not_drop_disclosed_basket(self):
        from ecommerce_callcenter_agent.agent.checkout import exchange_destination

        offer = [
            AIMessage(content="", additional_kwargs={"turn_id": "offer"}, tool_calls=[
                {"id": "basket", "name": "pricing_quote_order", "args": {"lines": [
                    {"sku": "SKU-AP-X", "qty": 1}, {"sku": "SKU-AP-MINI", "qty": 1},
                ]}}]),
            ToolMessage(tool_call_id="basket", content=json.dumps({"ok": True, "data": {
                "total_vnd": 5_985_000,
                "units": [
                    {"sku": "SKU-AP-X", "final_price_vnd": 4_890_000},
                    {"sku": "SKU-AP-MINI", "final_price_vnd": 1_095_000},
                ],
            }})),
            AIMessage(
                content="Hôm nay lấy cả hai còn 5.985.000đ, được tặng kèm màng lọc thay thế AirPure X/Y và miễn phí ship ạ.",
                additional_kwargs={"turn_id": "offer"},
            ),
        ]
        basket = disclosed_basket({"messages": offer})
        self.assertIsNotNone(basket)
        self.assertEqual(basket["total_vnd"], 5_985_000)
        self.assertEqual(exchange_destination("Chuyển qua bản to XL màu đen cộng thêm 40.000đ nhé."), ("XL", "den"))
