"""A need that spans calls, and the states it is not allowed to claim.

A journey is an Episodic entity, not a fourth memory tier: it says which calls were about the
same thing, where that thing stands, and what the next call has to pick up.

Two rules do most of the work here and both are refusals. A journey is joined on evidence of
the same need, never on ``customer_ref`` -- a customer asking about a new purifier while
chasing an old order has two needs, and merging them would answer each with the other's
history. And a status is only as strong as the evidence for it: with no ``order.create`` and
no ``schedule.callback`` published, ``ordered`` and ``callback_scheduled`` are unreachable, so
"em lên đơn cho chị" closes a call at ``ordering`` and a promise to ring back is not a booking.
"""
import json
import unittest
from types import SimpleNamespace

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.memory import MemoryServices, need_scope_for
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.settled import settled
from ecommerce_callcenter_agent.memory.models import CloseMode, EpisodeOutcome, JourneyStatus
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CUSTOMER = "C001"
PHONE = "0901234567"
CALL_A = "2026-10-20"
CALL_B = "2026-10-24"
MUCH_LATER = "2027-03-01"


class Commerce:
    """Resolves one phone number and publishes the pricing tool.

    A journey's need scope is a sku a tool accepted, so the fixture has to let one run: a
    scripted entity cannot stand in for commerce agreeing the product exists.
    """

    def __init__(self):
        self.priced = []

    async def list_tools(self):
        return [SimpleNamespace(
            mcp_name="pricing_get_quote", business_name="pricing.get_quote",
            description="Giá một đơn vị theo ngày nghiệp vụ.",
            input_schema={"type": "object", "additionalProperties": False, "properties": {
                "sku": {"type": "string"}, "on": {"type": "string"}},
                "required": ["sku", "on"]})]

    async def call_tool(self, name, arguments, **kwargs):
        if "pricing" not in name:
            return SimpleNamespace(ok=True, error=None, data={
                "found": True, "customer_id": CUSTOMER,
                "customer": {"customer_id": CUSTOMER, "name": "Khách A", "phone": PHONE},
                "sessions": []}, as_tool_call=lambda: {
                    "name": "crm.get_customer", "args": dict(arguments)})
        self.priced.append(dict(arguments))
        data = {"sku": arguments["sku"], "list_price_vnd": 4890000,
                "final_price_vnd": 4890000, "applied_promos": [],
                "expired_promos": [], "ineligible_promos": [],
                "not_applied_exclusive": []}
        return SimpleNamespace(ok=True, error=None, data=data, as_tool_call=lambda: {
            "name": "pricing.get_quote", "args": dict(arguments), "result": data})


class Script:
    """One scripted step per turn: a tool call first if asked for, then a reply."""

    def __init__(self, *turns):
        self.turns = list(turns)
        self.index = -1

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            payload = json.loads(messages[-1]["content"])
            self.index += 1
            step = self.turns[min(self.index, len(self.turns) - 1)]
            entities = [dict(item, source_turn_id=payload["turn_id"])
                        for item in step.get("entities", ())]
            return _reply(json.dumps({"intent": "tu_van", "entities": entities,
                                      "uncertainties": []}, ensure_ascii=False))
        step = self.turns[min(self.index, len(self.turns) - 1)]
        pending = step.get("calls")
        if pending and not step.get("called"):
            step["called"] = True
            return ModelResponse(choices=[{"message": {
                "role": "assistant", "tool_calls": [{
                    "id": "provider-1", "type": "function",
                    "function": {"name": "pricing_get_quote",
                                 "arguments": json.dumps(pending)}}]}}])
        return _reply(step.get("reply", "Dạ em ghi nhận ạ."))


def _reply(content):
    return ModelResponse(choices=[{"message": {"role": "assistant", "content": content}}])


def asks_about(sku, *, date=CALL_A):
    """A turn in which commerce is asked about one sku, which is what scopes the need."""
    return {"calls": {"sku": sku, "on": date}, "reply": f"Dạ em đã tra {sku} ạ."}


def ask(message, *, session, turn, call_date, phone=PHONE):
    return AgentRequest(session_id=session, turn_id=turn, message=message,
                        channel="hotline", call_date=call_date,
                        identifiers={"phone": phone} if phone else {})


class JourneyRuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "m.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.services = MemoryServices(store=self.store)
        self.commerce = Commerce()

    def runtime(self, script):
        return settled(AgentRuntime(script, crm_client=self.commerce, memory=self.services,
                                    turn_timeout=60))

    async def _call(self, session, sku, *, date=CALL_A, turn="t0", phone=PHONE):
        runtime = self.runtime(Script(asks_about(sku, date=date)))
        response = await runtime.run(ask(f"Chị hỏi {sku} nhé.", session=session, turn=turn,
                                         call_date=date, phone=phone))
        self.assertEqual(response.status, "completed", response.error)
        return runtime

    def journeys(self, call_date=CALL_B):
        return self.services.recall_engine(call_date).open_journeys(CUSTOMER, limit=8)

    # ------------------------------------------------------------------ linking

    async def test_two_calls_about_the_same_need_are_one_journey(self):
        await self._call("call-a", "SKU-AP-X")
        await self._call("call-b", "SKU-AP-X", date=CALL_B)
        journeys = self.journeys()
        self.assertEqual(len(journeys), 1)
        self.assertEqual(journeys[0].need_scope, "product:SKU-AP-X")
        self.assertEqual(sorted(journeys[0].episode_ids),
                         ["ep-call-a", "ep-call-b"])

    async def test_two_independent_needs_are_not_merged(self):
        """The rule that matters most. One customer, two products, two journeys."""
        await self._call("call-a", "SKU-AP-X")
        await self._call("call-b", "SKU-SHOE-Y", date=CALL_B)
        scopes = sorted(j.need_scope for j in self.journeys())
        self.assertEqual(scopes, ["product:SKU-AP-X", "product:SKU-SHOE-Y"])
        for journey in self.journeys():
            self.assertEqual(len(journey.episode_ids), 1)

    async def test_a_session_with_no_confirmed_product_links_nothing(self):
        """Browsing is not a need. An episode with no evidence of what it is about stays
        unlinked rather than joining whichever journey happens to be open.
        """
        # Something worth remembering, so the episode opens -- but no tool lookup, so
        # nothing identifies which product the call is about.
        runtime = self.runtime(Script({
            "entities": [{"name": "room_area_m2", "value": 25,
                          "source_text": "Phòng 25 mét vuông"}],
            "reply": "Dạ em ghi nhận ạ."}))
        await runtime.run(ask("Phòng 25 mét vuông em nhé.", session="call-a", turn="t0",
                              call_date=CALL_A))
        self.assertEqual(self.journeys(), ())
        self.assertIsNotNone(self.store.load_episode_by_session("call-a"))

    async def test_an_unidentified_caller_links_no_journey(self):
        await self._call("call-x", "SKU-AP-X", phone=None)
        self.assertEqual(self.journeys(), ())

    async def test_replaying_a_turn_does_not_link_the_episode_twice(self):
        runtime = await self._call("call-a", "SKU-AP-X")
        await runtime.run(ask("Chị lấy SKU-AP-X nhé.", session="call-a", turn="t0",
                              call_date=CALL_A))
        self.assertEqual(self.journeys()[0].episode_ids, ("ep-call-a",))

    def test_need_scope_is_the_sku_a_tool_accepted(self):
        """Not the product name perception emitted. Keying on the name split one need in
        two across the public scenarios -- ``product:AirPure X`` and ``product:Máy lọc
        không khí AirPure X`` are the same purifier -- because a transcribed name is not an
        identifier. A sku a commerce tool accepted is.
        """
        self.assertEqual(need_scope_for({"final_response": "Dạ AirPure X hợp phòng mình ạ.",
                                         "tool_calls": [
            {"name": "catalog.search", "args": {"query": "máy lọc"}},
            {"name": "pricing.get_quote", "args": {"sku": "SKU-AP-X", "on": CALL_A}}]}),
            "product:SKU-AP-X")

    def test_a_turn_that_priced_two_products_identifies_no_need(self):
        """Lookup order inside a turn says nothing about what was chosen.

        Taking the last lookup was wrong on a real call: the agent priced AirPure Y, then
        Xiaomi 4 Lite, then checked stock on both, so "last" was the product the customer
        did not choose -- and the callback outcome landed on that journey. An ambiguous turn
        now identifies nothing and the next unambiguous one does.
        """
        self.assertIsNone(need_scope_for({"final_response": "Dạ em so hai máy ạ.",
                                          "tool_calls": [
            {"name": "pricing.get_quote", "args": {"sku": "SKU-AP-Y"}},
            {"name": "pricing.get_quote", "args": {"sku": "SKU-XM-4L"}},
            {"name": "inventory.check", "args": {"sku": "SKU-AP-Y"}},
            {"name": "inventory.check", "args": {"sku": "SKU-XM-4L"}}]}))

    def test_the_same_product_looked_up_twice_is_still_one_need(self):
        self.assertEqual(need_scope_for({"final_response": "Dạ SKU-AP-X còn hàng ạ.",
                                         "tool_calls": [
            {"name": "pricing.get_quote", "args": {"sku": "SKU-AP-X"}},
            {"name": "inventory.check", "args": {"sku": "SKU-AP-X"}}]}),
            "product:SKU-AP-X")

    def test_a_product_looked_up_but_not_told_is_not_the_need(self):
        """The reply advises another machine than the one priced: the priced one is not
        the customer's interest, and the next call must not resume on it."""
        state = {"final_response": "Dạ em gợi ý máy khác có khóa trẻ em, giá 5.200.000đ ạ.",
                 "tool_calls": [{"name": "pricing.get_quote", "args": {"sku": "SKU-XM-4L"},
                                 "result": {"sku": "SKU-XM-4L", "final_price_vnd": 2990000}}]}
        self.assertIsNone(need_scope_for(state))

    def test_the_product_whose_price_was_read_out_is_the_need(self):
        state = {"final_response": "Dạ máy này giá hôm nay 5.200.000đ ạ.",
                 "tool_calls": [
                     {"name": "pricing.get_quote", "args": {"sku": "SKU-XM-4L"},
                      "result": {"sku": "SKU-XM-4L", "final_price_vnd": 2990000}},
                     {"name": "pricing.get_quote", "args": {"sku": "SKU-AP-Y"},
                      "result": {"sku": "SKU-AP-Y", "final_price_vnd": 5200000}}]}
        self.assertEqual(need_scope_for(state), "product:SKU-AP-Y")

    def test_a_call_with_no_tool_verified_sku_is_not_a_need_scope(self):
        self.assertIsNone(need_scope_for({"tool_calls": []}))
        self.assertIsNone(need_scope_for({"tool_calls": [
            {"name": "catalog.search", "args": {"query": "máy lọc không khí"}}]}))

    # ------------------------------------------------------------------ lifecycle

    async def test_a_new_need_opens_at_consulting(self):
        await self._call("call-a", "SKU-AP-X")
        self.assertEqual(str(self.journeys()[0].status), "consulting")

    async def test_closing_an_episode_does_not_close_the_journey(self):
        """A call ending is not a need ending. "Để chị hỏi chồng" is a finished call and an
        open need, which is the pair a journey exists to hold.
        """
        runtime = await self._call("call-a", "SKU-AP-X")
        runtime.close_session(await runtime.session_state("call-a"),
                              outcome=EpisodeOutcome.HEN_GOI_LAI,
                              summary_text="Khách cần hỏi người nhà rồi gọi lại.",
                              close_mode=CloseMode.EXPLICIT)
        journeys = self.journeys()
        self.assertEqual(len(journeys), 1, "the journey was closed with the episode")
        self.assertEqual(str(journeys[0].status), "waiting_decision")
        self.assertIsNone(journeys[0].closed_at)

    async def test_a_transition_names_the_event_that_caused_it(self):
        runtime = await self._call("call-a", "SKU-AP-X")
        runtime.close_session(await runtime.session_state("call-a"),
                              outcome=EpisodeOutcome.HEN_GOI_LAI,
                              summary_text="Khách hẹn gọi lại sau.",
                              close_mode=CloseMode.EXPLICIT)
        source = self.journeys()[0].transition_source
        self.assertIn("episode_outcome:ep-call-a", source)
        self.assertIn("hen_goi_lai", source)

    async def test_a_closed_order_reaches_ordering_and_never_ordered(self):
        """``chot_don`` says the conversation got there. Without ``order.create`` nothing
        confirms an order exists, and recording one would promise the customer a purchase
        no system made.
        """
        runtime = await self._call("call-a", "SKU-AP-X")
        runtime.close_session(await runtime.session_state("call-a"),
                              outcome=EpisodeOutcome.CHOT_DON,
                              summary_text="Khách đồng ý lên đơn trong cuộc gọi.",
                              close_mode=CloseMode.EXPLICIT)
        journey = self.journeys()[0]
        self.assertEqual(journey.status, JourneyStatus.ORDERING)
        self.assertNotEqual(journey.status, JourneyStatus.ORDERED)
        self.assertIn("đối soát", journey.pending_action)

    async def test_an_outcome_that_says_nothing_about_the_need_leaves_the_status_alone(self):
        # A separate need per outcome, so the two cases cannot affect each other and the
        # store never has to be emptied between them.
        for outcome, sku in ((EpisodeOutcome.KHAC, "SKU-A"),
                             (EpisodeOutcome.CHUYEN_MAY, "SKU-B")):
            with self.subTest(outcome=outcome):
                session = f"call-{sku}"
                runtime = await self._call(session, sku)
                runtime.close_session(await runtime.session_state(session),
                                      outcome=outcome, summary_text="Cuộc gọi đã kết thúc.",
                                      close_mode=CloseMode.EXPLICIT)
                journey = next(j for j in self.journeys()
                               if j.need_scope == f"product:{sku}")
                self.assertEqual(str(journey.status), "consulting")

    async def test_declining_records_the_decline_without_closing_the_row(self):
        runtime = await self._call("call-a", "SKU-AP-X")
        runtime.close_session(await runtime.session_state("call-a"),
                              outcome=EpisodeOutcome.TU_CHOI,
                              summary_text="Khách quyết định không mua nữa.",
                              close_mode=CloseMode.EXPLICIT)
        self.assertEqual(str(self.journeys()[0].status), "declined")

    # ------------------------------------------------------------------ recall

    async def test_a_new_call_is_told_the_open_need_and_what_to_pick_up(self):
        runtime_a = await self._call("call-a", "SKU-AP-X")
        runtime_a.close_session(await runtime_a.session_state("call-a"),
                                outcome=EpisodeOutcome.HEN_GOI_LAI,
                                summary_text="Khách cần hỏi người nhà rồi gọi lại.",
                                close_mode=CloseMode.EXPLICIT)

        runtime_b = self.runtime(Script({"reply": "Dạ em chào chị ạ."}))
        await runtime_b.run(ask("Alo, chị gọi lại về máy hôm trước.", session="call-b",
                                turn="b0", call_date=CALL_B))
        commerce = (await runtime_b.session_state("call-b"))[
            "retrieval_context"]["commerce"]
        self.assertEqual(len(commerce["journeys"]), 1)
        journey = commerce["journeys"][0]
        self.assertEqual(journey["need_scope"], "product:SKU-AP-X")
        self.assertEqual(journey["status"], "waiting_decision")
        self.assertIn("tiếp nối", journey["pending_action"])
        self.assertFalse(journey["is_stale"])

    async def test_two_open_needs_are_both_offered_to_the_next_call(self):
        await self._call("call-a", "SKU-AP-X")
        await self._call("call-b", "SKU-SHOE-Y", date=CALL_B)
        runtime_c = self.runtime(Script({"reply": "Dạ em chào chị ạ."}))
        await runtime_c.run(ask("Alo chị gọi lại.", session="call-c", turn="c0",
                                call_date=CALL_B))
        journeys = (await runtime_c.session_state("call-c"))[
            "retrieval_context"]["commerce"]["journeys"]
        self.assertEqual(sorted(j["need_scope"] for j in journeys),
                         ["product:SKU-AP-X", "product:SKU-SHOE-Y"])

    async def test_a_need_nobody_touched_for_a_quarter_is_offered_as_stale(self):
        """Not deleted and not silently current: the agent is told the need is old so it
        re-confirms rather than resuming a plan the customer may have abandoned.
        """
        await self._call("call-a", "SKU-AP-X")
        runtime_b = self.runtime(Script({"reply": "Dạ em chào chị ạ."}))
        await runtime_b.run(ask("Alo chị gọi lại.", session="call-late", turn="l0",
                                call_date=MUCH_LATER))
        journeys = (await runtime_b.session_state("call-late"))[
            "retrieval_context"]["commerce"]["journeys"]
        self.assertTrue(journeys[0]["is_stale"])

    async def test_another_customers_journey_is_never_offered(self):
        await self._call("call-a", "SKU-AP-X")
        self.assertEqual(
            self.services.recall_engine(CALL_B).open_journeys("C999", limit=8), ())

    async def test_a_speaker_change_leaves_the_recalled_journey_behind(self):
        """``retrieval_context`` is reset wholesale at an identity boundary, so a journey
        recalled for the previous caller cannot survive into the new one's context.
        """
        from ecommerce_callcenter_agent.identity.context import invalidate_private_context

        await self._call("call-a", "SKU-AP-X")
        runtime_b = self.runtime(Script({"reply": "Dạ em chào chị ạ."}))
        await runtime_b.run(ask("Alo chị gọi lại.", session="call-b", turn="b0",
                                call_date=CALL_B))
        state = await runtime_b.session_state("call-b")
        self.assertTrue(state["retrieval_context"]["commerce"]["journeys"])
        update = invalidate_private_context(state, "b1")
        self.assertEqual(update["retrieval_context"]["commerce"]["journeys"], [])


if __name__ == "__main__":
    unittest.main()
