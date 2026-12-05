"""Prefetch: read calls the host issues before the model's first pass, and nothing else."""
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent import prefetch
from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.prefetch import prefetch_plan
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.test_turn_contracts import conversation

WRITES = {"order_create", "order_update", "schedule_callback", "handoff_transfer"}
SKU_ENTITY = {"name": "sku", "value": "SKU-AP-X", "source_turn_id": "t1",
              "source_text": "AirPure X", "polarity": "assert"}


def state(text="Còn AirPure X giá sao em?", *, stage="S3", entities=(), cart=(), prefetched=False):
    base = conversation(("c", text))
    base.update(call_date="2026-10-15", stage=stage, cart=list(cart), working_slots={},
                perception={"entities": list(entities)}, call_brief={"is_returning": False})
    base["orchestration"] = {**base["orchestration"], "prefetched": prefetched,
                             "tool_outcomes": []}
    return base


READS = ["catalog_search", "pricing_get_quote", "inventory_check"]


def read(name, args):
    return {"name": name, "args": args, "ok": True, "turn_id": "t0"}


class PlanTests(unittest.TestCase):
    """What is read follows from the state of the call, never from the customer's phrasing."""

    def test_a_named_product_is_read_whatever_the_question(self):
        for text in ("Còn AirPure X giá sao em?", "AirPure X đang bán mấy tiền",
                     "Cho chị hỏi AirPure X", "AirPure X chạy có ồn không em"):
            plan = prefetch_plan(state(text, entities=[SKU_ENTITY]))
            self.assertEqual([c["name"] for c in plan], READS, text)
            self.assertEqual(plan[1]["args"], {"sku": "SKU-AP-X", "on": "2026-10-15"})
        self.assertEqual(len({c["id"] for c in plan}), 3)

    def test_a_price_objection_about_a_product_also_reads_what_else_fits(self):
        base = state("Đắt quá em ơi, AirPure X này", entities=[SKU_ENTITY])
        base["working_slots"] = {"session:self/budget_vnd": {"value": 4_000_000}}
        plan = prefetch_plan(base)
        self.assertEqual([c["name"] for c in plan], READS + ["catalog_search"])
        self.assertEqual(plan[-1]["args"]["max_price_vnd"], 4_400_000)
        # Without the objection the same state reads only the product.
        calm = state("AirPure X chạy có ồn không em", entities=[SKU_ENTITY])
        calm["working_slots"] = base["working_slots"]
        self.assertEqual([c["name"] for c in prefetch_plan(calm)], READS)

    def test_only_once_per_turn(self):
        self.assertEqual(prefetch_plan(state(entities=[SKU_ENTITY], prefetched=True)), [])

    def test_changing_the_quantity_requotes_the_selected_product(self):
        sku = "SKU-AP-X"
        price = 4_890_000
        for words, qty in (
            ("Giảm AirPure X xuống còn một máy nhé.", 1),
            ("Nâng AirPure X lên ba máy nhé.", 3),
        ):
            with self.subTest(words=words):
                base = state(words)
                base["messages"] = [
                    HumanMessage(content="Báo giá hai AirPure X giúp chị.", additional_kwargs={"turn_id": "quote"}),
                    AIMessage(content="", additional_kwargs={"turn_id": "quote"}, tool_calls=[{
                        "id": "cart", "name": "pricing_quote_order", "args": {"lines": [{"sku": sku, "qty": 2}]},
                    }]),
                    ToolMessage(tool_call_id="cart", content=json.dumps({"ok": True, "data": {
                        "total_vnd": price * 2,
                        "units": [{"sku": sku, "final_price_vnd": price}] * 2,
                    }})),
                    AIMessage(content="Tổng hai AirPure X là 9.780.000đ ạ.", additional_kwargs={"turn_id": "quote"}),
                    *base["messages"],
                ]
                plan = prefetch_plan(base)
                quote = next(call for call in plan if call["name"] == "pricing_quote_order")
                self.assertEqual(quote["args"]["lines"], [{"sku": sku, "qty": qty}])

    def test_never_a_write_tool_whatever_the_stage_or_words(self):
        words = ("Chốt đơn cho chị nhé", "Gọi lại cho chị lúc tám giờ", "Chuyển nhân viên giúp em",
                 "Đổi size đơn hôm trước", "Còn hàng không em, giá bao nhiêu")
        for stage in ("S1", "S2", "S3", "S4", "S5", "S6", "H1"):
            for text in words:
                plan = prefetch_plan(state(text, stage=stage, entities=[SKU_ENTITY],
                                           cart=[{"sku": "SKU-AP-X", "qty": 1}]))
                self.assertFalse({c["name"] for c in plan} & WRITES, (stage, text))

    def test_no_product_known_means_no_price_lookup(self):
        self.assertEqual(prefetch_plan(state("Giá bao nhiêu vậy em?")), [])

    def test_in_s5_the_whole_cart_is_quoted_and_each_item_checked(self):
        cart = [{"sku": "SKU-AP-X", "qty": 2}, {"sku": "SKU-AP-Y", "qty": 1}]
        plan = prefetch_plan(state("Ok em lên đơn nhé", stage="S5", cart=cart))
        self.assertEqual([c["name"] for c in plan],
                         ["pricing_quote_order", "inventory_check", "inventory_check"])
        self.assertEqual(plan[0]["args"]["lines"],
                         [{"sku": "SKU-AP-X", "qty": 2}, {"sku": "SKU-AP-Y", "qty": 1}])
        self.assertNotIn("customer_phone", json.dumps(plan))

    def test_the_cart_quote_is_capped_at_three_products(self):
        cart = [{"sku": f"SKU-{i}", "qty": 1} for i in range(5)]
        plan = prefetch_plan(state("Ok em lên đơn nhé", stage="S5", cart=cart))
        self.assertEqual(len(plan[0]["args"]["lines"]), 3)
        self.assertEqual(len(plan), 4)

    def test_the_product_just_suggested_is_read_not_the_one_quoted_before(self):
        # The checkout focus still points at the product quoted earlier; the agent has
        # since put another one forward and the customer takes it up without naming it.
        base = conversation(("c", "AirPure X giá sao em?"),
                            ("a", "Dạ em gợi ý chị mẫu AirPure Y, phòng 30m2 rất hợp ạ."),
                            ("c", "Ừ vậy lấy mẫu đó đi em"))
        base.update(call_date="2026-10-15", stage="S3", cart=[], working_slots={},
                    perception={"entities": []}, call_brief={"is_returning": False})
        base["orchestration"] = {**base["orchestration"], "prefetched": False}
        # The reading of the last reply (agent.advice) holds the product it advised.
        base["product_focus"] = {"sku": "SKU-AP-Y", "turn_id": "t0"}
        plan = prefetch_plan(base)
        self.assertEqual({c["args"]["sku"] for c in plan}, {"SKU-AP-Y"})

    def test_several_products_named_leave_the_choice_to_the_model(self):
        self.assertEqual(prefetch_plan(state("So sánh giúp chị AirPure Pro và Samsung AX40")), [])

    def test_the_product_being_chosen_is_read_once_per_call(self):
        old_focus = {"focus": {"parent_sku": "SKU-AP-X"}}
        with patch.object(prefetch, "checkout_view", return_value=old_focus):
            self.assertEqual([c["name"] for c in prefetch_plan(state("Ừ để chị tính", stage="S3"))],
                             READS)
            done = [read("catalog_search", {"sku": "SKU-AP-X"}),
                    read("pricing_get_quote", {"sku": "SKU-AP-X", "on": "2026-10-14"}),
                    read("inventory_check", {"sku": "SKU-AP-X", "on": "2026-10-14"})]
            with patch.object(prefetch, "tool_events", return_value=done):
                self.assertEqual(prefetch_plan(state("Ừ để chị tính", stage="S3")), [])

    def test_a_failed_read_is_made_again(self):
        failed = [{**read("pricing_get_quote", {"sku": "SKU-AP-X"}), "ok": False}]
        with patch.object(prefetch, "tool_events", return_value=failed):
            plan = prefetch_plan(state(entities=[SKU_ENTITY]))
        self.assertIn("pricing_get_quote", [c["name"] for c in plan])

    def test_outside_choosing_an_old_focus_is_not_read(self):
        old_focus = {"focus": {"parent_sku": "SKU-AP-X"}}
        with patch.object(prefetch, "checkout_view", return_value=old_focus):
            self.assertEqual(prefetch_plan(state("Chào em", stage="S1")), [])


class Model:
    def __init__(self, entities=()):
        self.entities, self.answers = list(entities), 0

    async def acompletion(self, **kwargs):
        if kwargs.get("response_format"):
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "intent": "x", "entities": self.entities, "uncertainties": [],
                "draft_rejections": []})}}])
        self.answers += 1
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": "Dạ AirPure X còn hàng, giá 4.890.000đ ạ."}}])


class Commerce:
    def __init__(self):
        self.calls = []

    async def list_tools(self):
        def spec(mcp, business, props):
            return SimpleNamespace(
                mcp_name=mcp, business_name=business, description=business,
                input_schema={"type": "object", "properties": props, "additionalProperties": False})
        return [spec("pricing_get_quote", "pricing.get_quote",
                     {"sku": {"type": "string"}, "on": {"type": "string"}}),
                spec("inventory_check", "inventory.check",
                     {"sku": {"type": "string"}, "on": {"type": "string"}})]

    async def call_tool(self, name, arguments, **kwargs):
        self.calls.append(name)
        data = ({"sku": arguments["sku"], "final_price_vnd": 4890000, "applied_promos": []}
                if name == "pricing_get_quote" else {"sku": arguments["sku"], "on_hand": 5})
        return SimpleNamespace(ok=True, error=None, data=data, as_tool_call=lambda: {
            "name": name.replace("_", ".", 1), "args": dict(arguments), "result": data})


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def run_turn(self):
        model, commerce = Model([SKU_ENTITY]), Commerce()
        runtime = AgentRuntime(model, crm_client=commerce, turn_timeout=60)
        response = await runtime.run(AgentRequest(
            session_id="pf", turn_id="t1", message="Còn AirPure X giá sao em?",
            channel="hotline", call_date="2026-10-15", identifiers={}))
        state_ = await runtime.session_state("pf")
        return model, commerce, response, state_

    async def test_a_price_turn_is_answered_in_one_model_call_with_the_tools_traced(self):
        model, commerce, response, state_ = await self.run_turn()
        self.assertEqual(response.status, "completed")
        self.assertEqual(model.answers, 1)
        self.assertEqual({c["name"] for c in response.tool_calls},
                         {"pricing.get_quote", "inventory.check"})
        self.assertEqual(state_["orchestration"]["tool_rounds"], 0)     # not the model's rounds
        self.assertEqual(sorted(commerce.calls), ["inventory_check", "pricing_get_quote"])


class NeedsSearchTests(unittest.TestCase):
    """Needs stated and no product yet: the products that meet them are read."""

    def names(self, plan):
        return [call["name"] for call in plan]

    def test_a_known_category_and_budget_narrow_the_search(self):
        base = state("Tầm 3 triệu thì nên lấy máy nào em?", stage="S3")
        base["working_slots"] = {"session:self/category": {"value": "gia-dung/may-loc-khong-khi"},
                                 "session:self/budget_vnd": {"value": 3000000}}
        plan = prefetch_plan(base)
        self.assertEqual(self.names(plan), ["catalog_search"])
        # The budget with the advisor's tolerance: a little over is still a candidate.
        self.assertEqual(plan[0]["args"], {"category": "gia-dung/may-loc-khong-khi",
                                           "max_price_vnd": 3300000})

    def test_the_room_area_the_customer_gave_narrows_the_search(self):
        base = state("Phòng nhà chị thì sao em?", stage="S3")
        base["working_slots"] = {"session:self/category": {"value": "gia-dung/may-loc-khong-khi"}}
        base["call_brief"] = {"profile_facts": {"room_area_m2": {"value": 30}}}
        self.assertEqual(prefetch_plan(base)[0]["args"].get("min_room_area_m2"), 30)

    def test_no_category_means_the_model_decides_what_to_search(self):
        self.assertEqual(prefetch_plan(state("Có mẫu nào rẻ hơn không em?", stage="S3")), [])

    def test_price_of_a_part_does_not_prefetch_the_remembered_machine(self):
        base = state("Màng lọc con này thay bao lâu, giá màng lọc bao nhiêu?", stage="S3")
        base["call_brief"] = {"is_returning": True, "profile_facts": {"product_advised": "SKU-AP-X"}}
        calls = prefetch_plan(base)
        self.assertTrue(all(call["args"].get("sku") != "SKU-AP-X" for call in calls))

    def test_the_customers_only_order_is_looked_up_when_they_refer_to_it(self):
        base = state("Em kiểm tra giúp chị đơn hôm trước nhé", stage="H1")
        base["call_brief"] = {"orders": [{"order_id": "OD1001", "sku": "SKU-SN-RUN2"}]}
        self.assertEqual(self.names(prefetch_plan(base)), ["order_status"])
        self.assertEqual(prefetch_plan(base)[0]["args"], {"order_id": "OD1001"})

    def test_an_order_not_on_record_is_not_looked_up(self):
        base = state("Đơn OD9999 của chị sao rồi?", stage="H1")
        base["perception"] = {"entities": [{"name": "order_id", "value": "OD9999",
                                            "source_turn_id": "t1"}]}
        base["call_brief"] = {"orders": [{"order_id": "OD1001"}]}
        self.assertNotIn("order_status", self.names(prefetch_plan(base)))

    def test_with_two_orders_and_none_named_nothing_is_guessed(self):
        base = state("Em xem giúp chị đơn hàng nhé", stage="H1")
        base["call_brief"] = {"orders": [{"order_id": "OD1"}, {"order_id": "OD2"}]}
        self.assertNotIn("order_status", self.names(prefetch_plan(base)))


class PostSaleTests(unittest.TestCase):
    """A turn about an order the customer has reads that order, not the product's catalog."""

    def post_sale(self, text, *, orders, entities=()):
        base = state(text, stage="H1", entities=entities)
        base["stage_history"] = [{"turn_id": "t1", "phase": "pre", "from": "S1", "to": "H1",
                                  "rule": "R02_post_sale"}]
        base["call_brief"] = {"orders": orders}
        return base

    def test_an_order_id_in_the_customers_words_is_read_without_a_label(self):
        """Public J068: "đơn OD301177" (read out as "O D ba không một một bảy bảy") was never
        looked up; the product it held was, and its price and stock went into the answer."""
        base = self.post_sale("Chị muốn kiểm tra đơn OD301177, máy hút sữa Spectra S1 nhé.",
                              orders=[{"order_id": "OD301177", "sku": "SKU-MB-PUMP1"},
                                      {"order_id": "OD100001", "sku": "SKU-AP-X"}],
                              entities=[{**SKU_ENTITY, "value": "SKU-MB-PUMP1",
                                         "source_text": "Spectra S1"}])
        plan = prefetch_plan(base)
        self.assertEqual([c["name"] for c in plan], ["order_status"])
        self.assertEqual(plan[0]["args"], {"order_id": "OD301177"})

    def test_an_id_with_separators_matches_however_it_is_written(self):
        base = self.post_sale("Đơn SRC OD C019 01 của chị đã ghi nhận đổi chưa em?",
                              orders=[{"order_id": "SRC-OD-C019-01"}, {"order_id": "OD2"}])
        self.assertEqual(prefetch_plan(base)[0]["args"], {"order_id": "SRC-OD-C019-01"})

    def test_an_id_the_session_does_not_list_is_still_looked_up_for_a_known_customer(self):
        """An order from the CRM record is not one placed through the agent, so memory does not list
        it; the tool guard checks ownership, the host only has to look."""
        said = "Chị nhắn lại về cuộc gọi hôm trước của đơn giày SRC-OD-X001-01 nhé."
        known = self.post_sale(said, orders=[])
        known["identity"] = {"status": "resolved"}
        plan = prefetch_plan(known)
        self.assertEqual([c["name"] for c in plan], ["order_status"])
        self.assertEqual(plan[0]["args"], {"order_id": "SRC-OD-X001-01"})
        stranger = self.post_sale(said, orders=[])
        stranger["identity"] = {"status": "unresolved"}
        self.assertEqual(prefetch_plan(stranger), [])

    def test_an_order_pointed_back_at_without_its_id_is_read(self):
        base = state("Anh gọi lại về đơn hai cái máy em tư vấn hôm trước, tổng vẫn vậy đúng không em?")
        base["call_brief"] = {"orders": [{"order_id": "OD600001", "sku": "SKU-AP-X"}]}
        self.assertEqual([c["name"] for c in prefetch_plan(base)][:1], ["order_status"])
        # An earlier contact without an order is not a reason to read one.
        other = state("Hôm trước anh có hỏi máy lọc, giờ còn hàng không em?")
        other["call_brief"] = {"orders": [{"order_id": "OD600001", "sku": "SKU-AP-X"}]}
        self.assertNotIn("order_status", [c["name"] for c in prefetch_plan(other)])

    def test_a_post_sale_turn_with_one_order_reads_it_even_unnamed(self):
        base = self.post_sale("Giày nhận hôm qua hơi chật em ạ.",
                              orders=[{"order_id": "OD600001", "sku": "SKU-SN-CAS-39-DEN"}])
        self.assertEqual([c["name"] for c in prefetch_plan(base)], ["order_status"])

    def test_the_only_order_cannot_answer_for_a_different_named_product(self):
        base = self.post_sale("Em kiểm tra đơn máy lọc AirPure X đã giao chưa nhé.",
                              orders=[{"order_id": "OD600001", "sku": "SKU-SN-CAS-39-DEN"}])
        self.assertNotIn("order_status", [call["name"] for call in prefetch_plan(base)])

    def test_an_exchange_size_also_reads_the_replacements_stock(self):
        base = self.post_sale("Đổi lên size 40 được không em?",
                              orders=[{"order_id": "OD600001", "sku": "SKU-SN-CAS-39-DEN"}],
                              entities=[{"name": "size_new", "value": "40",
                                         "source_turn_id": "t1", "source_text": "size 40"}])
        plan = prefetch_plan(base)
        self.assertEqual([c["name"] for c in plan], ["order_status", "inventory_check"])
        self.assertEqual(plan[1]["args"]["sku"], "SKU-SN-CAS-40-DEN")


if __name__ == "__main__":
    unittest.main()
