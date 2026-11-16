"""Choosing a procedure from state, and changing nothing while doing it.

S2 is measured on four things and none of them is task success: if shadow mode works,
the business numbers must not move at all. What can be wrong here is the routing -- a
stock question read as an order, a change request read as a new sale -- and that is
worth catching from a trace before any of it reaches a prompt.

The hardest cases are the ones where two signals appear in one sentence. "Đổi size đơn
hôm trước" carries a change word and an order reference; "chị đổi ý, không mua nữa"
carries a change word too. Only the order the rules are applied in tells them apart, so
that order is asserted here rather than left as an implementation detail.

Recognition is kept separate from authorisation on purpose. An unverified caller
asking to change an order is still asking to change an order, and the procedure's own
first step is to verify them -- withholding it for want of verification would remove
the instruction that says to verify.
"""
import os
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.skills import registry
from ecommerce_callcenter_agent.skills.runtime import OFF, SHADOW, mode, observe
from ecommerce_callcenter_agent.skills.selector import CREATE, MODIFY, select

TURN = "call_2-t3"


def state(said="", *, entities=(), identity="resolved", turn=TURN, agent_said=None):
    messages = []
    if agent_said:
        messages.append(AIMessage(content=agent_said,
                                  additional_kwargs={"turn_id": "earlier"}))
    if said:
        messages.append(HumanMessage(content=said, additional_kwargs={"turn_id": turn}))
    return {
        "turn_id": turn, "messages": messages,
        "perception": {"intent": "x", "entities": list(entities), "uncertainties": []},
        "identity": {"status": identity, "customer_ref": "C012"},
        "working_slots": {}, "confirmed_slots": {}, "cart": [],
    }


def entity(name, value):
    return {"name": name, "value": value, "source_turn_id": TURN, "source_text": value}


class LabelledCaseTests(unittest.TestCase):
    """The review's table, verbatim."""

    def test_an_order_instruction_selects_create(self):
        chosen = select(state("Ừ em lên đơn cho chị đi."))

        self.assertEqual((chosen.skill_id, chosen.workflow),
                         ("order-completion", CREATE))

    def test_changing_an_earlier_order_selects_modify(self):
        chosen = select(state("Đổi size đơn hôm trước giúp anh."))

        self.assertEqual(chosen.workflow, MODIFY)

    def test_a_stock_question_selects_nothing(self):
        chosen = select(state("Có size 41 màu đen không em?"))

        self.assertIsNone(chosen.workflow)
        self.assertIsNone(chosen.skill_id)

    def test_a_price_question_selects_nothing(self):
        chosen = select(state("Báo giá máy này giúp chị."))

        self.assertIsNone(chosen.workflow)

    def test_an_order_status_question_selects_nothing(self):
        """It mentions an order and asks nothing of it."""
        chosen = select(state("Đơn hàng của anh tới đâu rồi em?"))

        self.assertIsNone(chosen.workflow)
        self.assertEqual(chosen.selection_reason, "order_status_question")

    def test_withdrawing_selects_nothing(self):
        """"Đổi ý" carries a change word, and this is not a change request."""
        chosen = select(state("Chị đổi ý, không mua nữa."))

        self.assertIsNone(chosen.workflow)
        self.assertEqual(chosen.selection_reason, "customer_withdrew_intent")

    def test_an_ambiguous_order_still_selects_modify_without_choosing_one(self):
        """Selection names the procedure. Which order is the procedure's first step."""
        chosen = select(state("Anh muốn đổi size đơn đã đặt tuần trước."))

        self.assertEqual(chosen.workflow, MODIFY)
        self.assertNotIn("order_id", chosen.as_dict())

    def test_an_unverified_caller_is_still_recognised(self):
        """Recognition is not authorisation, and the procedure says to verify first."""
        chosen = select(state("Đổi size đơn hôm trước giúp anh.",
                              identity="unresolved"))

        self.assertEqual(chosen.workflow, MODIFY)
        self.assertEqual(chosen.identity_status, "unresolved")


class RuleOrderTests(unittest.TestCase):
    """Where two signals meet, the sequence is what decides."""

    def test_withdrawal_beats_the_change_word_it_contains(self):
        self.assertIsNone(select(state("Thôi chị đổi ý không lấy nữa.")).workflow)

    def test_a_status_question_beats_an_order_reference(self):
        self.assertIsNone(select(state("Đơn hàng đã đặt tới đâu rồi ạ?")).workflow)

    def test_an_order_instruction_about_an_existing_order_is_a_change(self):
        """"Lên đơn" plus an order they already have is not a second sale."""
        chosen = select(state("Em làm đơn đổi cho đơn hôm trước nhé."))

        self.assertEqual(chosen.workflow, MODIFY)

    def test_a_product_mention_alone_selects_nothing(self):
        chosen = select(state("Anh xem máy lọc không khí AirPure X.",
                              entities=[entity("sku", "AirPure X")]))

        self.assertIsNone(chosen.workflow)
        self.assertEqual(chosen.selection_reason,
                         "product_mentioned_without_a_decision")

    def test_an_empty_turn_selects_nothing(self):
        chosen = select(state(""))

        self.assertEqual(chosen.selection_reason, "no_customer_utterance")


class DeterminismTests(unittest.TestCase):
    def test_the_same_state_decides_the_same_way(self):
        live = state("Đổi size đơn hôm trước giúp anh.")

        first, second = select(live), select(live)

        self.assertEqual(first.as_dict(), second.as_dict())

    def test_the_decision_does_not_depend_on_registry_order(self):
        """The selector reads state, never the registry's iteration order."""
        live = state("Ừ em lên đơn cho chị đi.")
        forward = select(live)

        with patch.object(registry, "ALLOWED", tuple(reversed(registry.ALLOWED))):
            reversed_order = select(live)

        self.assertEqual(forward.as_dict(), reversed_order.as_dict())

    def test_an_earlier_turns_words_do_not_decide_this_one(self):
        """Only the current turn's utterance is read."""
        live = state("Có size 41 không em?", agent_said="Em lên đơn cho chị nhé?")

        self.assertIsNone(select(live).workflow)


class ShadowModeTests(unittest.TestCase):
    """Observation must be observation: no state, no prompt, no behaviour."""

    def test_skills_are_off_unless_asked(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(mode(), OFF)
            self.assertIsNone(observe(state("Ừ em lên đơn cho chị đi.")))

    def test_an_unimplemented_mode_is_refused_rather_than_downgraded(self):
        """A run that asked to inject must not silently only observe."""
        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "1"}):
            self.assertEqual(mode(), OFF)

    def test_shadow_selects_but_never_asks_to_inject(self):
        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "shadow"}):
            chosen = observe(state("Ừ em lên đơn cho chị đi."))

        self.assertEqual(chosen.selection_mode, SHADOW)
        self.assertFalse(chosen.should_inject)

    def test_shadow_leaves_the_state_it_was_given_untouched(self):
        import copy

        live = state("Đổi size đơn hôm trước giúp anh.")
        before = copy.deepcopy(live)

        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "shadow"}):
            observe(live)

        self.assertEqual(live, before)

    def test_the_prompt_builder_knows_nothing_about_skills(self):
        """The claim that makes a shadow arm a valid control, asserted structurally.

        Reconstructing a full orchestrator context here would test the harness rather
        than this question. What the question actually needs is that the prompt cannot
        differ: the builder does not read a selection, so with injection off there is no
        path by which a recorded decision reaches the model. S3 is the commit that adds
        one, and this test is what will fail then -- deliberately, because that is the
        moment the shadow guarantee stops holding.
        """
        from pathlib import Path

        builder = (Path(__file__).resolve().parents[2] / "src"
                   / "ecommerce_callcenter_agent" / "agent" / "request.py"
                   ).read_text(encoding="utf-8")

        self.assertNotIn("skill", builder.lower())

    def test_the_orchestrator_discards_the_selection_in_shadow(self):
        """Called for its record, not for its answer."""
        from pathlib import Path

        node = (Path(__file__).resolve().parents[2] / "src"
                / "ecommerce_callcenter_agent" / "agent" / "nodes" / "orchestrator.py"
                ).read_text(encoding="utf-8")

        calls = [line.strip() for line in node.splitlines()
                 if "skill_runtime.observe" in line]
        self.assertEqual(calls, ["skill_runtime.observe(state)"])

    def test_nothing_is_recorded_when_skills_are_off(self):
        import tempfile

        handle = tempfile.NamedTemporaryFile(suffix=".jsonl", delete=False)
        handle.close()
        self.addCleanup(lambda: os.path.exists(handle.name) and os.unlink(handle.name))

        with patch.dict(os.environ, {"SUDO_CAPTURE_TRACE": handle.name}, clear=True):
            observe(state("Ừ em lên đơn cho chị đi."))

        with open(handle.name, encoding="utf-8") as trace:
            self.assertEqual(trace.read().strip(), "")


class ObservabilityTests(unittest.TestCase):
    def test_the_record_carries_what_a_reader_needs(self):
        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "shadow"}):
            chosen = observe(state("Đổi size đơn hôm trước giúp anh."))

        record = chosen.as_dict()
        for field in ("skill_id", "workflow", "selection_reason", "selection_mode",
                      "should_inject", "skill_version", "identity_status"):
            self.assertIn(field, record)

    def test_the_version_is_the_document_it_actually_read(self):
        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "shadow"}):
            chosen = observe(state("Ừ em lên đơn cho chị đi."))

        self.assertEqual(chosen.skill_version,
                         registry.load()["order-completion"].version)

    def test_the_reason_names_the_rule_that_fired(self):
        chosen = select(state("Đổi size đơn hôm trước giúp anh."))

        self.assertEqual(chosen.selection_reason, "explicit_order_change_request")
        self.assertIn("change_request", chosen.matched_signals)


if __name__ == "__main__":
    unittest.main()
