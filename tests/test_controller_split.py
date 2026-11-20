"""The controller (``orchestrator``) routes in code; the model is called only in ``agent``."""
import inspect
import unittest

from langgraph.checkpoint.memory import InMemorySaver

from ecommerce_callcenter_agent.agent.harness import build_graph
from ecommerce_callcenter_agent.agent.nodes import agent as agent_module
from ecommerce_callcenter_agent.agent.nodes import orchestrator as controller_module


class ControllerSplitTests(unittest.TestCase):
    def test_the_controller_never_talks_to_the_model(self):
        source = inspect.getsource(controller_module)
        for forbidden in ("acompletion", "build_request", "stream_completion", "ModelResponse"):
            self.assertNotIn(forbidden, source, forbidden)

    def test_the_model_call_lives_in_the_agent_node(self):
        source = inspect.getsource(agent_module)
        self.assertIn("acompletion", source)
        self.assertTrue(inspect.iscoroutinefunction(agent_module.agent_node))

    def test_the_graph_has_both_nodes_and_the_loop_returns_to_the_controller(self):
        # The edges are conditional, which LangGraph cannot draw without a path map, so the
        # routing functions are asked directly.
        from unittest.mock import patch
        from ecommerce_callcenter_agent.agent import harness

        nodes = set(build_graph(InMemorySaver()).get_graph().nodes)
        self.assertTrue({"orchestrator", "agent"} <= nodes)

        def at(action, outcomes=()):
            return {"orchestration": {"next_action": action, "tool_outcomes": list(outcomes)}}

        with patch.object(harness, "_active", return_value=True):
            self.assertEqual(harness._after_orchestrator(at("agent")), "agent")
            self.assertEqual(harness._after_orchestrator(at("tools")), "dispatch")
            self.assertEqual(harness._after_agent(at("tools")), "dispatch")
            self.assertEqual(harness._after_agent(at("respond")), "respond")
            # Nothing but the controller reaches the agent: the agent never routes to itself
            # and the other branches go back through the controller.
            self.assertNotEqual(harness._after_agent(at("agent")), "agent")
            self.assertEqual(harness._after_capability_result(at(None)), "orchestrator")
            self.assertEqual(harness._next_node("orchestrator")(at(None)), "orchestrator")
            for action in ("identity", "retrieval", "tools", None):
                self.assertNotEqual(harness._after_dispatch(at(action)), "agent")


if __name__ == "__main__":
    unittest.main()
