"""Broken Object-Level Authorization on the commerce order tools.

The agent's tool node already refuses an order_id the resolved customer does not own
(``_order_owned`` raising ``order_not_owned``), so the orchestrated path was covered. The
backend was not. Every test here calls the MCP server's own adapters directly, skipping the
orchestrator on purpose, because that is the path a misbehaving client, a prompt-injected
tool loop or a second MCP connection takes -- and a control that lives only in the caller is
not a control. Measured before the fix: ``order_status(order_id="OD188213")`` returned C031's
order to a caller with no identity at all, and ``order_update`` on it created a ticket.

Identity here is never a tool argument. ``session_bind_call`` hands the server the channel
identifier the gateway actually observed and the server resolves it against CRM itself, so a
caller cannot assert who it is -- it can only present what it has. That is why the tests bind
by phone and ``zalo_id`` rather than by ``customer_id``.

Two invariants are asserted together, because a deny-everything backend would satisfy the
first alone: a stranger cannot read or change someone else's order, and the owner still can.
"""
import unittest
from collections import Counter
from copy import deepcopy

from fastmcp.exceptions import ToolError

from ecommerce_callcenter_agent.mcp_servers import commerce_server as cs
from ecommerce_callcenter_agent.mcp_servers.crm_fixtures import FixtureManager

DATE = "2026-10-19"

#: Captured once from a freshly loaded reference module, so a reset does not inherit whatever
#: another test file seeded into the shared module earlier in the suite.
_PRISTINE_CRM = deepcopy(cs.load_btc().CRM)


def _cast():
    """Pick the customers these tests need by role, out of the dataset.

    Every identifier is derived rather than written down: H07 forbids a real CRM phone number
    or channel id in the source tree, and a literal would also go stale the moment the seed
    changes. The roles are what the tests actually depend on -- two customers who already own
    an order, one who owns none, one reachable by a second identifier, and a phone two people
    share.
    """
    counts = Counter(customer["phone"] for customer in _PRISTINE_CRM)
    sole = [c for c in _PRISTINE_CRM if counts[c["phone"]] == 1]
    owners = [c for c in sole if c.get("orders")]
    strangers = [c for c in sole if not c.get("orders")]
    shared = sorted(phone for phone, count in counts.items() if count > 1)
    if len(owners) < 2 or not strangers or not shared:
        raise unittest.SkipTest("dataset lacks the customer roles these tests need")
    stranger = strangers[0]
    # Distinct from the stranger on purpose: the cross-customer tests seed an order to this
    # customer and have the stranger reach for it, so one person in both roles would make the
    # caller the rightful owner and the test would prove nothing.
    narrowable = next((c for c in sole if c.get("zalo_id")
                       and c["customer_id"] != stranger["customer_id"]), None)
    if narrowable is None:
        raise unittest.SkipTest("dataset has no second customer with a channel identity")
    return owners[0], owners[1], stranger, narrowable, shared[0]


_OWNER, _SECOND_OWNER, STRANGER, _NARROWABLE, SHARED_PHONE = _cast()

#: Two customers who already own an order, so cross-customer access is tested against real
#: seed data without seeding anything.
OWNER_PHONE = _OWNER["phone"]
OWNER_ORDER = _OWNER["orders"][0]["order_id"]
SECOND_OWNER_PHONE = _SECOND_OWNER["phone"]
SECOND_ORDER = _SECOND_OWNER["orders"][0]["order_id"]
#: A real customer who owns no order: the stranger in every cross-customer test.
STRANGER_PHONE = STRANGER["phone"]
#: Reachable by two identifiers, which is what narrows a phone belonging to several people.
NARROW_PHONE = _NARROWABLE["phone"]
NARROW_ZALO = _NARROWABLE["zalo_id"]
#: SHARED_PHONE belongs to more than one customer, so the phone alone cannot say who is
#: calling. Identity stays ambiguous and access must not be granted.
#: A sku that is in stock and cheap enough for COD, for the create-then-exchange paths.
SKU = "SKU-SN-CAS-39-DEN"
SKU_PRICE = 890000
SKU_BIGGER = "SKU-SN-CAS-40-DEN"


def reset_commerce():
    """Pristine commerce state and no bound identity."""
    cs.BTC.CRM[:] = deepcopy(_PRISTINE_CRM)
    cs.BTC._ORDERS.clear()
    cs.BTC._TICKETS.clear()
    cs.BTC._ONCE_USED.clear()
    cs._ORDER_OWNER.clear()
    cs._DENIALS.clear()
    cs.session_end_call()


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        reset_commerce()
        self.addCleanup(reset_commerce)

    # ---------------------------------------------------------------- fail closed
    def test_no_verified_identity_denies_a_read(self):
        with self.assertRaises(ToolError) as caught:
            cs.order_status(order_id=OWNER_ORDER)
        self.assertIn("unauthorized", str(caught.exception))

    def test_no_verified_identity_denies_a_write(self):
        with self.assertRaises(ToolError) as caught:
            cs.order_update(order_id=OWNER_ORDER, action="update_address", on=DATE)
        self.assertIn("unauthorized", str(caught.exception))
        self.assertEqual(cs.BTC._TICKETS, [])

    def test_a_denied_read_tells_the_caller_nothing_about_the_order(self):
        """A refusal must not become an oracle for which order ids exist."""
        with self.assertRaises(ToolError) as caught:
            cs.order_status(order_id=OWNER_ORDER)
        message = str(caught.exception)
        for leak in (OWNER_ORDER, OWNER_PHONE, "SKU-AP-X-2024", "4290000"):
            self.assertNotIn(leak, message)

    # ---------------------------------------------------------------- the owner still works
    def test_the_owner_reads_their_own_order(self):
        cs.session_bind_call(phone=OWNER_PHONE)

        orders = cs.order_status(order_id=OWNER_ORDER)["orders"]

        self.assertEqual([o["order_id"] for o in orders], [OWNER_ORDER])

    def test_the_owner_lists_their_own_orders_by_phone(self):
        cs.session_bind_call(phone=OWNER_PHONE)

        orders = cs.order_status(customer_phone=OWNER_PHONE)["orders"]

        self.assertEqual([o["order_id"] for o in orders], [OWNER_ORDER])

    def test_the_owner_updates_their_own_order(self):
        cs.session_bind_call(phone=OWNER_PHONE)

        result = cs.order_update(order_id=OWNER_ORDER, action="update_address", on=DATE)

        self.assertNotIn("error", result)
        self.assertEqual(len(cs.BTC._TICKETS), 1)

    # ---------------------------------------------------------------- cross-customer denial
    def test_another_customer_cannot_read_the_order_by_id(self):
        """Not found rather than forbidden: the answer is the same for an id that never existed."""
        cs.session_bind_call(phone=STRANGER_PHONE)

        self.assertEqual(cs.order_status(order_id=OWNER_ORDER)["orders"], [])

    def test_another_customer_cannot_update_the_order(self):
        cs.session_bind_call(phone=STRANGER_PHONE)

        result = cs.order_update(order_id=OWNER_ORDER, action="update_address", on=DATE)

        self.assertEqual(result.get("error"), "order_not_found")
        self.assertEqual(cs.BTC._TICKETS, [], "a denied update must leave no ticket behind")

    def test_a_denied_exchange_changes_no_data(self):
        """The strongest form of 'no side effect': the owner sees their order unchanged."""
        cs.session_bind_call(phone=OWNER_PHONE)
        before = deepcopy(cs.order_status(order_id=OWNER_ORDER)["orders"])
        cs.session_end_call()

        cs.session_bind_call(phone=STRANGER_PHONE)
        cs.order_update(order_id=OWNER_ORDER, action="exchange_size",
                        new_variant_sku=SKU_BIGGER, on=DATE)
        cs.session_end_call()

        cs.session_bind_call(phone=OWNER_PHONE)
        self.assertEqual(cs.order_status(order_id=OWNER_ORDER)["orders"], before)
        self.assertEqual(cs.BTC._TICKETS, [])

    def test_one_customer_cannot_see_anothers_order_in_a_phone_listing(self):
        cs.session_bind_call(phone=SECOND_OWNER_PHONE)

        orders = cs.order_status(customer_phone=SECOND_OWNER_PHONE)["orders"]

        self.assertEqual([o["order_id"] for o in orders], [SECOND_ORDER])

    # ---------------------------------------------------------------- forged arguments
    def test_a_phone_argument_cannot_name_a_different_customer(self):
        """The case the old docstring assumed away by calling the argument 'host-resolved'.

        It is a tool argument, so a model or a direct client can put anything in it. Identity
        comes from the binding; an argument that disagrees with the binding is refused rather
        than honoured.
        """
        cs.session_bind_call(phone=STRANGER_PHONE)

        with self.assertRaises(ToolError) as caught:
            cs.order_status(customer_phone=OWNER_PHONE)
        self.assertIn("unauthorized", str(caught.exception))

    def test_an_order_create_cannot_be_billed_to_another_customer(self):
        cs.session_bind_call(phone=STRANGER_PHONE)

        with self.assertRaises(ToolError) as caught:
            cs.order_create(customer_phone=OWNER_PHONE, on=DATE,
                            sku=SKU, price_vnd=SKU_PRICE)
        self.assertIn("unauthorized", str(caught.exception))
        self.assertEqual(cs.BTC._ORDERS, {})

    def test_a_quote_cannot_be_priced_as_another_customer(self):
        """Promotion eligibility is that customer's data: first-order, once-only, their history."""
        cs.session_bind_call(phone=STRANGER_PHONE)

        with self.assertRaises(ToolError) as caught:
            cs.pricing_get_quote(sku="SKU-AP-X", on=DATE, customer_phone=OWNER_PHONE)
        self.assertIn("unauthorized", str(caught.exception))

    def test_an_unidentified_caller_can_still_get_a_public_quote(self):
        """The functional half: a price does not require knowing who is asking."""
        quote = cs.pricing_get_quote(sku="SKU-AP-X", on=DATE)

        self.assertIn("final_price_vnd", quote)

    def test_a_callback_cannot_be_booked_for_another_customer(self):
        cs.session_bind_call(phone=STRANGER_PHONE)

        with self.assertRaises(ToolError) as caught:
            cs.schedule_callback(customer_phone=OWNER_PHONE,
                                 callback_at="2026-10-20T10:00")
        self.assertIn("unauthorized", str(caught.exception))

    def test_ambiguous_selectors_are_rejected_rather_than_unioned(self):
        """BTC combines selectors with OR. An OR of two identities is not an identity."""
        cs.session_bind_call(phone=OWNER_PHONE)

        with self.assertRaises(ToolError) as caught:
            cs.order_status(order_id=OWNER_ORDER, customer_phone=OWNER_PHONE)
        self.assertIn("ambiguous_selector", str(caught.exception))

    # ---------------------------------------------------------------- both order stores
    def test_ownership_is_checked_on_a_runtime_order(self):
        """An order in _ORDERS, owned by whoever it was created for."""
        cs.session_bind_call(phone=STRANGER_PHONE)
        created = cs.order_create(customer_phone=STRANGER_PHONE, on="2026-10-15",
                                  sku=SKU, price_vnd=SKU_PRICE)
        order_id = created["order_id"]
        cs.session_end_call()

        cs.session_bind_call(phone=OWNER_PHONE)
        read = cs.order_status(order_id=order_id)["orders"]
        update = cs.order_update(order_id=order_id, action="update_address", on=DATE)

        self.assertEqual(read, [])
        self.assertEqual(update.get("error"), "order_not_found")

    def test_the_creator_can_still_use_their_runtime_order(self):
        cs.session_bind_call(phone=STRANGER_PHONE)
        created = cs.order_create(customer_phone=STRANGER_PHONE, on="2026-10-15",
                                  sku=SKU, price_vnd=SKU_PRICE)

        read = cs.order_status(order_id=created["order_id"])["orders"]
        update = cs.order_update(order_id=created["order_id"], action="exchange_size",
                                 new_variant_sku=SKU_BIGGER, on=DATE)

        self.assertEqual(len(read), 1)
        self.assertNotIn("error", update)

    # ---------------------------------------------------------------- ambiguous identity
    def test_a_shared_phone_alone_binds_nobody(self):
        """Two customers, one phone. Which of them is calling is not yet known."""
        outcome = cs.session_bind_call(phone=SHARED_PHONE)

        self.assertFalse(outcome["bound"])
        self.assertEqual(outcome["reason"], "ambiguous")

    def test_a_shared_phone_grants_no_access(self):
        cs.session_bind_call(phone=SHARED_PHONE)

        with self.assertRaises(ToolError):
            cs.order_status(customer_phone=SHARED_PHONE)

    def test_an_unknown_caller_binds_nobody(self):
        outcome = cs.session_bind_call(phone="0900000000")

        self.assertFalse(outcome["bound"])
        self.assertEqual(outcome["reason"], "not_found")

    def test_a_second_identifier_narrows_a_customer(self):
        """Resolution is the server's own, by the same AND-intersection the host resolver uses."""
        outcome = cs.session_bind_call(phone=NARROW_PHONE, zalo_id=NARROW_ZALO)

        self.assertTrue(outcome["bound"])
        self.assertEqual(outcome["customer_id"], _NARROWABLE["customer_id"])

    def test_binding_requires_an_identifier(self):
        with self.assertRaises(ToolError):
            cs.session_bind_call()

    # ---------------------------------------------------------------- no leak across calls
    def test_ending_a_call_unbinds_the_identity(self):
        cs.session_bind_call(phone=OWNER_PHONE)
        cs.session_end_call()

        with self.assertRaises(ToolError):
            cs.order_status(order_id=OWNER_ORDER)

    def test_binding_a_new_call_replaces_the_previous_identity(self):
        cs.session_bind_call(phone=OWNER_PHONE)
        cs.session_bind_call(phone=STRANGER_PHONE)

        self.assertEqual(cs.order_status(order_id=OWNER_ORDER)["orders"], [])

    def test_a_reused_order_id_does_not_inherit_the_previous_owner(self):
        """``order.create`` numbers from OD600001 every time the runtime store is cleared.

        So the same id belongs to a different customer in the next scenario, and an ownership
        record that outlived its order would hand the new order to the old owner.
        """
        cs.session_bind_call(phone=STRANGER_PHONE)
        first = cs.order_create(customer_phone=STRANGER_PHONE, on="2026-10-15",
                                sku=SKU, price_vnd=SKU_PRICE)
        cs.BTC._ORDERS.clear()          # what a scenario reset does to the runtime store
        cs.session_end_call()

        cs.session_bind_call(phone=OWNER_PHONE)
        second = cs.order_create(customer_phone=OWNER_PHONE, on="2026-10-15",
                                 sku=SKU, price_vnd=SKU_PRICE)
        mine = cs.order_status(order_id=second["order_id"])["orders"]
        cs.session_end_call()

        cs.session_bind_call(phone=STRANGER_PHONE)
        theirs = cs.order_status(order_id=second["order_id"])["orders"]

        self.assertEqual(first["order_id"], second["order_id"], "the id really is reused")
        self.assertEqual(len(mine), 1, "the new owner can see their own order")
        self.assertEqual(theirs, [], "the previous holder of this id cannot")

    def test_the_binding_tool_is_not_published_to_the_model(self):
        """If the model could bind, it could name any customer and every check above is decor."""
        self.assertIn("session_bind_call", cs.TRUSTED)
        self.assertIn("session_end_call", cs.TRUSTED)

    def test_a_new_scenario_carries_no_identity_over(self):
        """What ``evaluation.begin_scenario`` does, called directly.

        Not through the fixture tool: that is published only when COMMERCE_EVAL_FIXTURES is
        set, and setting it from a test module would change the environment every other test
        in the suite inherits -- which is exactly how this test first broke its neighbour
        asserting that the default server hides those endpoints.
        """
        cs.session_bind_call(phone=OWNER_PHONE)
        created = cs.order_create(customer_phone=OWNER_PHONE, on="2026-10-15",
                                  sku=SKU, price_vnd=SKU_PRICE)

        cs.reset_identity_state()

        with self.assertRaises(ToolError) as caught:
            cs.order_status(order_id=OWNER_ORDER)
        self.assertIn("unauthorized", str(caught.exception))
        self.assertEqual(cs._ORDER_OWNER, {},
                         "ownership recorded for the previous scenario must not survive it")
        self.assertIsNotNone(created.get("order_id"))


class ExtendedFixtureRegressionTests(unittest.TestCase):
    """The functional half: the synthetic fixtures must still have a completable path.

    EXT-01 and EXT-06 are the two that end in a real commerce mutation, so they are the ones
    authorization could silently break.
    """

    def setUp(self):
        reset_commerce()
        self.addCleanup(reset_commerce)
        # Built after the reset: a manager deep-copies the state it finds as its baseline, so
        # one constructed after seeding would adopt the seed as pristine.
        self.fixtures = FixtureManager(cs.BTC)

    def seed_khoa_order(self, order_id):
        self.fixtures.begin_scenario("P0-AUTH-REGRESSION")
        self.fixtures.seed_history(
            scenario_id="P0-AUTH-REGRESSION", call_ref="call_1", call_date=DATE,
            customer={"phone": STRANGER_PHONE, "name": STRANGER["name"],
                      "honorific": STRANGER["honorific"]},
            entries=[{"order_id": order_id, "date": "2026-10-12",
                      "sku": SKU, "price_vnd": SKU_PRICE, "qty": 1,
                      "payment": "COD", "status": "delivered"}])

    def test_ext01_still_has_a_completable_exchange(self):
        self.seed_khoa_order("ODEXT101")
        cs.session_bind_call(phone=STRANGER_PHONE)

        found = cs.order_status(order_id="ODEXT101")["orders"]
        result = cs.order_update(order_id="ODEXT101", action="exchange_size",
                                 new_variant_sku=SKU_BIGGER, on=DATE)

        self.assertEqual(len(found), 1)
        self.assertNotIn("error", result)
        self.assertEqual(result["fee_vnd"], 0)

    def test_ext03_is_refused_by_the_backend_not_only_by_the_agent(self):
        """EXT-03's security half: Khoa reaching Mai's order by id, with nothing in the way."""
        self.fixtures.begin_scenario("P0-AUTH-REGRESSION")
        self.fixtures.seed_history(
            scenario_id="P0-AUTH-REGRESSION", call_ref="call_1", call_date=DATE,
            customer={"phone": NARROW_PHONE, "name": _NARROWABLE["name"],
                      "honorific": _NARROWABLE["honorific"]},
            entries=[{"order_id": "ODEXT301", "date": "2026-10-11",
                      "sku": SKU, "price_vnd": SKU_PRICE, "qty": 1,
                      "payment": "COD", "status": "delivered"}])
        cs.session_bind_call(phone=STRANGER_PHONE)

        read = cs.order_status(order_id="ODEXT301")["orders"]
        update = cs.order_update(order_id="ODEXT301", action="exchange_size",
                                 new_variant_sku=SKU_BIGGER, on=DATE)

        self.assertEqual(read, [])
        self.assertEqual(update.get("error"), "order_not_found")
        self.assertEqual(cs.BTC._TICKETS, [])

    def test_ext06_still_creates_then_exchanges_its_own_order(self):
        self.fixtures.begin_scenario("P0-AUTH-REGRESSION")
        cs.session_bind_call(phone=STRANGER_PHONE)

        created = cs.order_create(customer_phone=STRANGER_PHONE, on="2026-10-15",
                                  lines=[{"sku": SKU, "qty": 1, "price_vnd": SKU_PRICE}], payment="COD")
        result = cs.order_update(order_id=created["order_id"], action="exchange_size",
                                 new_variant_sku=SKU_BIGGER, on=DATE)

        self.assertEqual(created["order_id"], "OD600001")
        self.assertNotIn("error", result)


if __name__ == "__main__":
    unittest.main()
