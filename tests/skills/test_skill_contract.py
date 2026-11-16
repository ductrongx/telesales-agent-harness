"""The skill is a document with a contract, so the contract is tested.

S1 delivers the guidance only -- nothing selects or injects it yet. What can be checked
now is that the file is well formed, that it says what the audit found, and above all
that it does not drift from the tools it names. A procedure that tells the agent to
send ``action="exchange"`` would be worse than no procedure, and that is exactly the
value the agent sent when it failed.

So the assertions below read the real tool schema and compare. If someone adds an
action to ``order.update``, or renames one, this fails until the guidance catches up.

Written from the post-S0.3 evidence rather than from a template. SAMPLE-03 never called
``order.status``, never found the existing order, re-asked for a confirmation the
customer had already given, and asked for an address a size exchange does not need --
and in an earlier replay it called ``order.update`` with ``action="exchange"`` against
the id of an order it had itself created minutes earlier.
"""
import re
import unittest
from pathlib import Path

SKILL = (Path(__file__).resolve().parents[2] / "src" / "ecommerce_callcenter_agent"
         / "skills" / "order-completion" / "SKILL.md")


def frontmatter_and_body():
    text = SKILL.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.DOTALL)
    assert match, "SKILL.md must open with YAML frontmatter"
    return match[1], match[2]


class FormatTests(unittest.TestCase):
    def test_the_file_exists_where_the_plan_puts_it(self):
        self.assertTrue(SKILL.is_file(), SKILL)

    def test_the_frontmatter_carries_name_and_description(self):
        """The two fields the Agent Skills standard requires."""
        front, _ = frontmatter_and_body()

        self.assertRegex(front, r"(?m)^name:\s*order-completion\s*$")
        self.assertRegex(front, r"(?m)^description:")

    def test_the_body_is_small_enough_to_inject_every_turn(self):
        """A procedure that costs more than the brief is not worth its place.

        The target is a few hundred tokens; this bounds it in characters, which is the
        thing a test can check without a tokenizer. The real budget is enforced where
        the skill is rendered, in a later stage.
        """
        _, body = frontmatter_and_body()

        self.assertLess(len(body), 2600, "skill body is growing past its budget")

    def test_it_is_plain_markdown_with_no_template_placeholders(self):
        _, body = frontmatter_and_body()

        for leftover in ("TODO", "TBD", "<fill", "XXX", "{{"):
            self.assertNotIn(leftover, body)


class ToolContractTests(unittest.TestCase):
    """The guidance must not drift from the tools it names."""

    def _order_update_actions(self):
        source = (Path(__file__).resolve().parents[2] / "src"
                  / "ecommerce_callcenter_agent" / "mcp_servers"
                  / "commerce_server.py").read_text(encoding="utf-8")
        # The description may be one string or several adjacent literals over lines.
        match = re.search(
            r'action: Annotated\[str, Field\(\s*description=((?:"[^"]*"\s*)+)', source)
        assert match, "could not read order_update's action description"
        description = "".join(re.findall(r'"([^"]*)"', match[1]))
        return set(re.findall(r"[a-z]+_[a-z_]+|return", description))

    def test_every_action_the_tool_accepts_is_named(self):
        _, body = frontmatter_and_body()

        for action in self._order_update_actions():
            self.assertIn(action, body, f"{action} is missing from the guidance")

    def test_no_action_is_named_that_the_tool_does_not_accept(self):
        """"exchange" is the value the agent actually sent, and it was rejected."""
        _, body = frontmatter_and_body()
        accepted = self._order_update_actions()

        quoted = set(re.findall(r"`([a-z_]+)`", body))
        invented = {name for name in quoted
                    if ("exchange" in name or "return" in name or "address" in name)
                    and name not in accepted}
        self.assertEqual(invented, set())

    def test_the_tools_it_names_exist(self):
        _, body = frontmatter_and_body()
        source = (Path(__file__).resolve().parents[2] / "src"
                  / "ecommerce_callcenter_agent" / "mcp_servers"
                  / "commerce_server.py").read_text(encoding="utf-8")

        for tool in re.findall(r"`(order\.[a-z_]+|inventory\.[a-z_]+)`", body):
            self.assertIn(f'business_name": "{tool}"', source, f"{tool} does not exist")


class AuditCoverageTests(unittest.TestCase):
    """Each clause traces to a failure the audit actually recorded."""

    def setUp(self):
        _, self.body = frontmatter_and_body()
        # Whitespace-collapsed: the file is wrapped for reading, and a clause that
        # happens to straddle a line break is still the clause.
        self.flat = " ".join(self.body.lower().split())

    def test_it_says_to_find_the_existing_order_rather_than_assume_one(self):
        """SAMPLE-03 never called order.status, so it never had an order id."""
        self.assertIn("order.status", self.body)

    def test_it_forbids_reusing_an_order_created_in_this_session(self):
        """The earlier replay used the id of the order it had just created."""
        self.assertIn("session", self.flat)
        self.assertRegex(self.flat, r"never reuse|do not reuse|not reuse")

    def test_it_forbids_inventing_an_order_id(self):
        self.assertRegex(self.flat, r"invent|guess")

    def test_it_requires_tool_success_before_claiming_an_order(self):
        """The agent announced a created order that the guard had refused."""
        self.assertRegex(self.flat, r"only after the tool returned success"
                                    r"|only\b.*after.*success")

    def test_it_separates_a_quote_from_an_order(self):
        self.assertIn("a quote is not an order", self.flat)

    def test_it_warns_against_retrying_a_create_of_unknown_outcome(self):
        """order_create has no idempotency key, so a blind retry duplicates."""
        self.assertRegex(self.flat, r"duplicate")

    def test_it_says_not_to_ask_for_fields_the_action_does_not_need(self):
        """It asked for a delivery address to change a shoe size."""
        self.assertIn("address", self.flat)

    def test_it_says_not_to_re_ask_a_confirmation_already_given(self):
        self.assertRegex(self.flat, r"already given|not asked for again")

    def test_it_declines_to_choose_between_two_matching_orders(self):
        self.assertRegex(self.flat, r"two could match|ask which")

    def test_it_excludes_inquiry_from_the_order_workflows(self):
        """Browsing must not route into an ordering procedure."""
        self.assertRegex(self.flat, r"neither|not for browsing")


class TrustBoundaryTests(unittest.TestCase):
    """A skill is process guidance. It is not permission, and not a price list."""

    def setUp(self):
        _, self.body = frontmatter_and_body()

    def test_it_states_that_it_does_not_authorise_anything(self):
        self.assertRegex(self.body.lower(), r"not authorisation|not authorization")

    def test_it_carries_no_prices_or_stock_numbers(self):
        """Figures in a document go stale; tools do not."""
        self.assertNotRegex(self.body, r"\d{3}[.,]\d{3}")
        self.assertNotRegex(self.body, r"\bSKU-[A-Z0-9-]+\b")

    def test_it_does_not_claim_to_decide_guard_outcomes(self):
        self.assertRegex(self.body.lower(), r"decided by tools|never whether a rule")


if __name__ == "__main__":
    unittest.main()
