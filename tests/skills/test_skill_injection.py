"""What the model is shown in each mode, read off a real request.

These replace the two structural tests that guarded shadow mode. Those asserted the
prompt builder knew nothing about skills, which was the whole guarantee while nothing
was injected -- and the guarantee that had to stop holding at S3. Deleting the
assertion would have left the question untested, so it is asked per mode instead: in
``off`` and ``shadow`` the request must carry no procedure, and in ``active`` it must
carry exactly the one that was selected.

Driven through the runtime with a scripted model rather than by calling the builder
directly, because the question is what reaches the model on a real turn. The model is
fake so the comparison is exact: with sampling in the loop, two runs differ anyway and
"the request did not change" could not be shown at all.
"""
import os
import unittest
from unittest.mock import patch

from ecommerce_callcenter_agent.agent.request import SKILL_BLOCK_HEADER
from ecommerce_callcenter_agent.skills import runtime as skill_runtime


def _json_response(payload, raw=False):
    """A real ModelResponse: the orchestrator type-checks for one, and rightly so."""
    import json

    from litellm import ModelResponse

    content = payload if raw else json.dumps(payload, ensure_ascii=False)
    return ModelResponse(choices=[{"message": {"role": "assistant",
                                               "content": content}}])


class Scripted:
    """A model that answers once and keeps every request it was sent."""

    def __init__(self, entities=()):
        self.histories = []
        self._entities = list(entities)

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            return _json_response({"intent": "dat hang", "uncertainties": [],
                                   "entities": self._entities})
        self.histories.append(messages)
        return _json_response("Dạ em ghi nhận ạ.", raw=True)


async def send(said, *, entities=(), turn="t1"):
    """Run one real turn and return the requests the model received."""
    from ecommerce_callcenter_agent.agent.contracts import AgentRequest
    from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
    from ecommerce_callcenter_agent.rag.schemas import SearchResult

    client = Scripted(entities)
    runtime = AgentRuntime(client,
                           policy_search=lambda *a, **k: SearchResult("no_result"))
    response = await runtime.run(AgentRequest(
        session_id=f"skills-{turn}", turn_id=turn, message=said, channel="web_chat",
        call_date="2026-10-20", identifiers={}))
    assert response.status == "completed", response.error
    return client.histories


def procedures(messages) -> list[str]:
    """Every procedure block in one request."""
    return [m["content"] for m in messages
            if m.get("role") == "system" and SKILL_BLOCK_HEADER.strip() in m["content"]]


ORDER = "Ừ em lên đơn cho chị đi."
CHANGE = "Đổi size đơn hôm trước giúp anh."


class OffModeTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_procedure_reaches_the_model(self):
        with patch.dict(os.environ, {}, clear=True):
            histories = await send(ORDER)

        self.assertTrue(histories)
        self.assertEqual(procedures(histories[-1]), [])

    async def test_the_request_is_what_it_was_before_skills_existed(self):
        """Off is the control arm, so it must pay nothing at all -- not even a trace."""
        import tempfile

        handle = tempfile.NamedTemporaryFile(suffix=".jsonl", delete=False)
        handle.close()
        self.addCleanup(lambda: os.path.exists(handle.name) and os.unlink(handle.name))

        with patch.dict(os.environ, {"SUDO_CAPTURE_TRACE": handle.name}, clear=True):
            await send(ORDER)

        with open(handle.name, encoding="utf-8") as trace:
            self.assertNotIn('"stage": "skill"', trace.read())


class ShadowModeTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_selection_is_recorded_but_nothing_is_injected(self):
        import json
        import tempfile

        handle = tempfile.NamedTemporaryFile(suffix=".jsonl", delete=False)
        handle.close()
        self.addCleanup(lambda: os.path.exists(handle.name) and os.unlink(handle.name))

        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "shadow",
                                     "SUDO_CAPTURE_TRACE": handle.name}):
            histories = await send(ORDER)

        self.assertEqual(procedures(histories[-1]), [])
        rows = [json.loads(line) for line in open(handle.name, encoding="utf-8")]
        skills = [r for r in rows if r.get("stage") == "skill"]
        self.assertTrue(skills)
        self.assertTrue(all(r["should_inject"] is False for r in skills))

    async def test_the_request_matches_the_off_request_exactly(self):
        """The claim that makes a shadow arm a valid control, now measurable.

        Compared with the policy block's ``search_ms`` normalised away. That field is a
        measured duration, so it differs between any two runs -- including two runs
        with skills off -- and leaving it in would make this assert the clock rather
        than the content.
        """
        import re

        def stable(messages):
            return [re.sub(r'"search_ms":\s*[0-9.]+', '"search_ms": 0',
                           message["content"])
                    for message in messages]

        with patch.dict(os.environ, {}, clear=True):
            without = await send(ORDER, turn="t-off")
        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "shadow"}):
            with_shadow = await send(ORDER, turn="t-off")

        self.assertEqual(stable(without[-1]), stable(with_shadow[-1]))


class ActiveModeTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_create_workflow_is_injected_for_an_order_request(self):
        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "active"}):
            histories = await send(ORDER)

        blocks = procedures(histories[-1])
        self.assertEqual(len(blocks), 1)
        self.assertIn("Creating an order", blocks[0])
        self.assertNotIn("Changing an order", blocks[0])

    async def test_the_modify_workflow_is_injected_for_a_change_request(self):
        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "active"}):
            histories = await send(CHANGE, turn="t2")

        blocks = procedures(histories[-1])
        self.assertEqual(len(blocks), 1)
        self.assertIn("Changing an order", blocks[0])
        self.assertNotIn("Creating an order", blocks[0])

    async def test_the_stopping_conditions_travel_with_either_workflow(self):
        """The clauses that say not to claim an order before a tool confirms it."""
        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "active"}):
            created = procedures((await send(ORDER))[-1])
            changed = procedures((await send(CHANGE, turn="t3"))[-1])

        for block in (created[0], changed[0]):
            self.assertIn("Stopping conditions", block)
            self.assertIn("only after the tool returned success", block)

    async def test_nothing_is_injected_when_the_turn_is_not_about_an_order(self):
        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "active"}):
            histories = await send("Có size 41 màu đen không em?", turn="t4")

        self.assertEqual(procedures(histories[-1]), [])

    async def test_the_block_is_marked_as_internal_and_not_for_the_customer(self):
        """A catalog hint was once paraphrased to a customer; this says not to."""
        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "active"}):
            histories = await send(ORDER)

        self.assertIn("không đọc cho khách", procedures(histories[-1])[0])

    async def test_the_procedure_is_not_duplicated_within_one_request(self):
        with patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": "active"}):
            histories = await send(ORDER)

        for messages in histories:
            self.assertLessEqual(len(procedures(messages)), 1)


class BudgetTests(unittest.TestCase):
    """The procedure is instruction; the brief and the policy carry the evidence."""

    def _skill(self):
        from ecommerce_callcenter_agent.skills import registry

        return registry.load()["order-completion"]

    def test_each_workflow_fits_its_own_budget(self):
        from ecommerce_callcenter_agent.agent.brief import model_token_counter
        from ecommerce_callcenter_agent.skills.render import (
            SKILL_BUDGET_TOKENS, measure,
        )

        counter = model_token_counter()
        for workflow in ("create", "modify"):
            with self.subTest(workflow=workflow):
                cost = measure(self._skill(), workflow, counter)
                self.assertGreater(cost, 0)
                self.assertLessEqual(cost, SKILL_BUDGET_TOKENS)

    def test_the_budget_is_smaller_than_the_brief_and_the_policy(self):
        from ecommerce_callcenter_agent.agent.brief import BRIEF_BUDGET_TOKENS
        from ecommerce_callcenter_agent.agent.policy_budget import POLICY_BUDGET_TOKENS
        from ecommerce_callcenter_agent.skills.render import SKILL_BUDGET_TOKENS

        self.assertLess(SKILL_BUDGET_TOKENS, POLICY_BUDGET_TOKENS)
        self.assertLess(SKILL_BUDGET_TOKENS, BRIEF_BUDGET_TOKENS)

    def test_an_oversized_workflow_is_refused_rather_than_truncated(self):
        """Truncation would drop the stopping conditions, which are the safety half."""
        from ecommerce_callcenter_agent.skills.render import render

        self.assertIsNone(render(self._skill(), "modify", lambda text: 10_000))

    def test_an_unknown_workflow_renders_nothing(self):
        from ecommerce_callcenter_agent.skills.render import render

        self.assertIsNone(render(self._skill(), "something-else"))

    def test_a_workflow_missing_its_sections_renders_nothing(self):
        """If the document and the renderer drift, run without guidance."""
        from ecommerce_callcenter_agent.skills.render import render

        stripped = self._skill().__class__(
            name="order-completion", description="x",
            body="# Order completion\n\nno sections here\n", digest="0" * 64)
        self.assertIsNone(render(stripped, "modify"))


class ModeTests(unittest.TestCase):
    def test_the_three_modes_are_the_only_ones(self):
        for value, expected in (("", "off"), ("0", "off"), ("off", "off"),
                                ("shadow", "shadow"), ("active", "active"),
                                ("1", "off"), ("inject", "off"), ("ACTIVE", "active")):
            with self.subTest(value=value), \
                    patch.dict(os.environ, {"SUDO_SKILL_RUNTIME": value}):
                self.assertEqual(skill_runtime.mode(), expected)

    def test_off_does_not_even_select(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(skill_runtime.turn_context({"turn_id": "t1"}))


if __name__ == "__main__":
    unittest.main()
