"""The memory MCP server: the published contract, and the guard that makes it safe.

The property that matters most is negative. Every tool here takes a ``customer_ref`` and acts
on that person's memory, so a model able to reach one could read or write someone else's.
There is no clever check for that — the whole defence is that all eight are published
``trusted`` and the client refuses a trusted tool without host-supplied context. So the first
test counts, and would fail the day someone adds a ninth tool and forgets.

Driven in process through ``fastmcp.Client`` for behaviour, with one real subprocess to prove
that stdout carries protocol frames only — a server that logged to stdout would corrupt every
response, and it would look like a transport bug.
"""
import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

if importlib.util.find_spec("fastmcp") is None:
    raise unittest.SkipTest("fastmcp is not installed")

from fastmcp import Client
from fastmcp.exceptions import ToolError

from ecommerce_callcenter_agent.mcp_servers import memory_server as ms
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

ROOT = Path(__file__).resolve().parents[3]
CUSTOMER = "C001"
PHONE = "0901234567"
SESSION = "sess-001"
DAY = "2026-10-15"
LATER = "2026-10-18"
SUMMARY = "Khách hỏi điều hòa cho phòng ngủ 22m2, đã báo giá, hẹn gọi lại sau."


def call(tool: str, **arguments):
    """One tool call against the in-process server, returning the parsed payload."""

    async def run():
        async with Client(ms.mcp) as client:
            result = await client.call_tool(tool, arguments)
            if result.content and getattr(result.content[0], "text", None):
                return json.loads(result.content[0].text)
            return result.data

    return asyncio.run(run())


def call_error(tool: str, **arguments) -> str:
    """The message from a call that must fail, or an assertion if it succeeded.

    A refused argument comes back as an MCP ``ToolError``, which the client raises rather
    than returning as data — so a test checking a refusal has to catch it. Written as its own
    helper so that a call which unexpectedly *succeeds* fails loudly instead of quietly
    passing a test that was looking for an error string.
    """
    try:
        answer = call(tool, **arguments)
    except ToolError as error:
        return str(error)
    raise AssertionError(f"{tool} was expected to fail, returned {answer!r}")


class PublishedContractTests(unittest.TestCase):
    def tools(self) -> dict:
        async def run():
            async with Client(ms.mcp) as client:
                return {tool.name: tool for tool in await client.list_tools()}

        return asyncio.run(run())

    def test_every_published_tool_is_trusted_only(self):
        """The whole defence. A model-visible memory tool would be a cross-customer read."""
        published = self.tools()
        self.assertEqual(set(published), set(ms.BUSINESS))
        for name, tool in published.items():
            with self.subTest(tool=name):
                self.assertEqual((tool.meta or {}).get("visibility"), "trusted")
                self.assertIn("TRUSTED PATH ONLY", tool.description)

    def test_the_trusted_set_is_listed_rather_than_derived_from_nothing(self):
        self.assertEqual(ms.TRUSTED, frozenset(ms.BUSINESS))

    def test_the_config_declares_the_same_tools_the_server_publishes(self):
        """A config that disagreed would let the client mislabel a tool's visibility."""
        config = json.loads((ROOT / "configs" / "mcp.json").read_text(encoding="utf-8"))
        self.assertIn("memory", config["mcpServers"])
        declared = config["mcpServers"]["memory"]["tools"]
        self.assertEqual(set(declared), set(ms.BUSINESS))
        for name, spec in declared.items():
            with self.subTest(tool=name):
                self.assertEqual(spec["visibility"], "trusted")
                self.assertEqual(spec["business_name"], ms.BUSINESS[name])

    def test_the_config_records_that_the_server_does_not_authenticate_its_caller(self):
        """CD-01B must be visible where someone deploys this, not only in the docs."""
        config = json.loads((ROOT / "configs" / "mcp.json").read_text(encoding="utf-8"))
        notes = " ".join(config["mcpServers"]["memory"]["notes"]).lower()
        self.assertIn("does not authenticate its caller", notes)
        self.assertIn("cd-01b", notes)

    def test_every_business_name_is_dotted_and_distinct(self):
        names = list(ms.BUSINESS.values())
        self.assertEqual(len(names), len(set(names)))
        for name in names:
            with self.subTest(name=name):
                self.assertTrue(name.startswith("memory."))


class ServerTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "memory.sqlite3")
        self.store.migrate()
        ms.set_store(self.store)
        self.addCleanup(ms.set_store, None)
        self.addCleanup(self.store.close)


class ConfigurationTests(unittest.TestCase):
    def test_a_missing_database_path_is_an_error_not_an_empty_database(self):
        """An invented database would look exactly like a customer with no history."""
        ms.set_store(None)
        self.addCleanup(ms.set_store, None)
        previous = os.environ.pop(ms.DB_PATH_ENV, None)
        self.addCleanup(lambda: os.environ.__setitem__(ms.DB_PATH_ENV, previous)
                        if previous is not None else None)
        self.assertIn("configuration_error",
                      call_error("memory_read_profile", customer_ref=CUSTOMER,
                                 call_date=DAY))


class WriteTests(ServerTestCase):
    def write(self, value=22, key="trait.room_area_m2", turn="turn3", confirmed=False,
              text="nhà em 22 mét vuông", call_date=DAY):
        return call("memory_write_fact", customer_ref=CUSTOMER, canonical_key=key,
                     value=value, session_ref=SESSION, operation_id=f"op-{turn}-{key}",
                     call_date=call_date, turn_ref=turn, source_text=text,
                     confirmed=confirmed, btc_call_ref="call_1")

    def test_a_first_write_creates_and_reports_its_op(self):
        answer = self.write()
        self.assertEqual(answer["op"], "create")
        self.assertEqual(answer["commit_status"], "committed")
        self.assertEqual(answer["revision"], 1)

    def test_the_same_value_again_is_a_no_op(self):
        self.write()
        answer = self.write(turn="turn5")
        self.assertEqual(answer["op"], "no_op")
        self.assertEqual(answer["reason_code"], "already_known")

    def test_the_same_value_confirmed_is_a_promotion(self):
        self.write()
        answer = self.write(turn="turn5", confirmed=True)
        self.assertEqual(answer["op"], "promote")
        self.assertEqual(answer["commit_status"], "committed")

    def test_a_different_value_supersedes(self):
        self.write()
        answer = self.write(value=30, turn="turn7", text="à 30 mét vuông")
        self.assertEqual(answer["op"], "supersede")

    def test_a_key_outside_the_registry_is_refused_at_this_boundary_too(self):
        """A caller here has not necessarily passed the harness's admission."""
        answer = self.write(key="trait.favourite_team", value="Hà Nội FC")
        self.assertEqual(answer["commit_status"], "rejected")
        self.assertEqual(answer["reason_code"], "key_not_in_registry")

    def test_a_quoted_number_is_refused_rather_than_coerced(self):
        answer = self.write(value="22")
        self.assertEqual(answer["reason_code"], "value_type_mismatch")

    def test_a_raw_identifier_in_the_value_is_refused(self):
        answer = self.write(key="need.color", value="xanh 0912345678",
                            text="màu xanh ạ")
        self.assertEqual(answer["reason_code"], "raw_identifier_in_value")

    def test_a_mask_token_in_the_value_is_refused(self):
        """A token means something only inside the vault that minted it."""
        answer = self.write(key="need.color", value="[[PRIVATE_1]]", text="màu đó ạ")
        self.assertEqual(answer["reason_code"], "masked_token_in_value")

    def test_an_unsafe_excerpt_loses_the_quote_and_keeps_the_fact(self):
        answer = self.write(text="nhà em 22 mét vuông, gọi 0912345678 nhé")
        self.assertEqual(answer["commit_status"], "committed")
        quotes = self.store._conn.execute(
            "SELECT quote FROM evidence_ref").fetchall()
        self.assertEqual([row["quote"] for row in quotes], [None])

    def test_a_blank_customer_is_refused(self):
        self.assertIn("invalid_argument",
                      call_error("memory_write_fact", customer_ref="  ",
                                 canonical_key="trait.room_area_m2", value=22,
                                 session_ref=SESSION, operation_id="op-x",
                                 call_date=DAY))

    def test_a_loose_date_is_refused(self):
        self.assertIn("call_date must be YYYY-MM-DD",
                      call_error("memory_write_fact", customer_ref=CUSTOMER,
                                 canonical_key="trait.room_area_m2", value=22,
                                 session_ref=SESSION, operation_id="op-x",
                                 call_date="15/10/2026"))

    def test_a_receipt_can_be_looked_up_after_the_fact(self):
        """For the caller whose client timed out and does not know what happened."""
        self.write()
        receipt = call("memory_receipt", operation_id="op-turn3-trait.room_area_m2")
        self.assertEqual(receipt["commit_status"], "committed")
        self.assertIsNone(call("memory_receipt", operation_id="never-sent"))


class ReadTests(ServerTestCase):
    def seed(self, call_date=DAY):
        call("memory_write_fact", customer_ref=CUSTOMER,
             canonical_key="trait.room_area_m2", value=22, session_ref=SESSION,
             operation_id="op-1", call_date=call_date, turn_ref="turn3",
             source_text="nhà em 22 mét vuông", confirmed=True, btc_call_ref="call_1")

    def test_a_fact_comes_back_labelled_usable(self):
        self.seed()
        answer = call("memory_read_profile", customer_ref=CUSTOMER, call_date=DAY)
        self.assertEqual([f["btc_export_key"] for f in answer["facts"]],
                         ["room_area_m2"])
        self.assertEqual(answer["facts"][0]["status"], "usable")
        self.assertEqual(answer["must_not_ask"], ["room_area_m2"])

    def test_an_expired_fact_is_returned_as_stale_rather_than_hidden(self):
        """Hiding it would leave nothing to warn about and invite asking openly."""
        self.seed(call_date="2026-02-17")
        answer = call("memory_read_profile", customer_ref=CUSTOMER,
                      call_date="2027-06-01")
        self.assertEqual(answer["facts"][0]["status"], "stale")
        self.assertIn("room_area_m2", answer["must_not_ask"])
        self.assertEqual(len(answer["stale_warnings"]), 1)

    def test_another_customer_sees_nothing(self):
        self.seed()
        answer = call("memory_read_profile", customer_ref="C999", call_date=DAY)
        self.assertEqual(answer["facts"], [])

    def test_the_brief_comes_back_whole(self):
        self.seed()
        brief = call("memory_read_brief", customer_ref=CUSTOMER,
                     customer_phone=PHONE, call_date=LATER, customer_name="Khách A")
        for field in ("customer_phone", "is_returning", "n_previous_sessions",
                      "last_session", "products_advised", "open_blockers",
                      "must_not_ask", "suggested_opening", "generated_at",
                      "latency_ms"):
            with self.subTest(field=field):
                self.assertIn(field, brief)
        self.assertEqual(brief["customer_phone"], PHONE)

    def test_the_brief_takes_the_phone_from_the_caller_and_not_from_memory(self):
        self.seed()
        brief = call("memory_read_brief", customer_ref=CUSTOMER,
                     customer_phone=PHONE, call_date=LATER)
        self.assertEqual(brief["customer_phone"], PHONE)
        stored = self.store._conn.execute(
            "SELECT count(*) AS n FROM profile_fact WHERE value_json LIKE '%090%'"
        ).fetchone()["n"]
        self.assertEqual(stored, 0)


class EpisodeTests(ServerTestCase):
    def open(self, session=SESSION):
        return call("memory_open_episode", customer_ref=CUSTOMER, session_ref=session,
                     channel="hotline", call_date=DAY, btc_call_ref="call_1")

    def test_one_session_is_one_episode(self):
        first = self.open()
        self.assertEqual(first["receipt"]["commit_status"], "committed")
        again = self.open()
        self.assertEqual(again["episode_id"], first["episode_id"])
        self.assertEqual(again["receipt"]["reason_code"], "session_already_open")

    def test_an_episode_cannot_be_opened_without_a_customer(self):
        self.assertIn("invalid_argument",
                      call_error("memory_open_episode", customer_ref="   ",
                                 session_ref="sess-x", channel="hotline",
                                 call_date=DAY))

    def test_an_event_needs_its_episode_first(self):
        self.assertIn("memory_open_episode",
                      call_error("memory_append_event", session_ref="sess-nope",
                                 kind="objection", actor_kind="customer",
                                 call_date=DAY, operation_id="op-e1"))

    def test_an_event_is_appended_with_its_ordinal(self):
        self.open()
        answer = call("memory_append_event", session_ref=SESSION, kind="objection",
                      actor_kind="customer", call_date=DAY, operation_id="op-e1",
                      payload={"note": "đắt quá"}, turn_ref="turn4")
        self.assertTrue(answer["appended"])
        self.assertEqual(answer["seq"], 1)

    def test_the_same_event_twice_appends_once(self):
        self.open()
        for operation in ("op-e1", "op-e2"):
            answer = call("memory_append_event", session_ref=SESSION, kind="objection",
                          actor_kind="customer", call_date=DAY,
                          operation_id=operation, payload={"note": "đắt quá"},
                          turn_ref="turn4")
        self.assertFalse(answer["appended"])
        self.assertEqual(answer["reason_code"], "already_recorded")

    def test_a_timeout_cannot_be_recorded_as_a_confirmation(self):
        """The tool contract: a timeout means undecided, not failed, and never success."""
        self.open()
        self.assertIn("invalid_argument",
                      call_error("memory_append_event", session_ref=SESSION,
                                 kind="tool_confirmed", actor_kind="tool",
                                 call_date=DAY, operation_id="op-e1",
                                 tool_call_ref="c9", tool_outcome="unknown"))

    def test_an_unknown_outcome_is_recorded_as_unknown(self):
        self.open()
        answer = call("memory_append_event", session_ref=SESSION,
                      kind="tool_unknown", actor_kind="tool", call_date=DAY,
                      operation_id="op-e1", tool_call_ref="c9",
                      tool_outcome="unknown", payload={"topic": "order"})
        self.assertTrue(answer["appended"])

    def test_an_explicit_close_is_final_and_a_timeout_close_is_provisional(self):
        self.open()
        answer = call("memory_close_episode", session_ref=SESSION, call_date=DAY,
                      close_mode="explicit", summary_text=SUMMARY,
                      outcome="hen_goi_lai", unresolved_items=["chốt màu"])
        self.assertEqual(answer["summary_state"], "final")

        self.open(session="sess-002")
        timed_out = call("memory_close_episode", session_ref="sess-002",
                         call_date=DAY, close_mode="timeout", summary_text=SUMMARY)
        self.assertEqual(timed_out["summary_state"], "provisional")

    def test_a_summary_the_handoff_brief_could_not_carry_is_refused(self):
        self.open()
        self.assertIn("invalid_argument",
                      call_error("memory_close_episode", session_ref=SESSION,
                                 call_date=DAY, close_mode="explicit",
                                 summary_text="ngắn"))

    def test_an_invented_outcome_is_refused(self):
        self.open()
        self.assertIn("invalid_argument",
                      call_error("memory_close_episode", session_ref=SESSION,
                                 call_date=DAY, close_mode="explicit",
                                 summary_text=SUMMARY, outcome="vi_sao_cung_duoc"))


class EraseTests(ServerTestCase):
    def test_erasure_clears_the_store_and_names_what_it_cannot_reach(self):
        call("memory_open_episode", customer_ref=CUSTOMER, session_ref=SESSION,
             channel="hotline", call_date=DAY, btc_call_ref="call_1")
        call("memory_write_fact", customer_ref=CUSTOMER,
             canonical_key="trait.room_area_m2", value=22, session_ref=SESSION,
             operation_id="op-1", call_date=DAY, turn_ref="turn3",
             source_text="nhà em 22 mét vuông")

        answer = call("memory_erase", customer_ref=CUSTOMER, reason="customer request")
        self.assertTrue(answer["store_is_clear"])
        self.assertGreater(answer["before"]["profile_fact"], 0)
        self.assertEqual(answer["after"]["evidence_ref"], 0)
        self.assertEqual(answer["sessions"], [SESSION])

    def test_it_says_it_cannot_clear_the_callers_own_vault(self):
        """The vault is on the other side of this boundary, so the report must say so."""
        answer = call("memory_erase", customer_ref=CUSTOMER, reason="customer request")
        joined = " ".join(answer["unreachable"]).lower()
        self.assertIn("vault", joined)
        self.assertIn("crm seed", joined)


class SubprocessTests(unittest.TestCase):
    def test_stdout_carries_protocol_frames_only(self):
        """A server that logged to stdout would corrupt every response.

        The failure would present as a transport bug far from the print that caused it, which
        is why this spawns the real process rather than trusting the logging setup.
        """
        with tempfile.TemporaryDirectory() as tmp:
            environment = {
                **os.environ,
                ms.DB_PATH_ENV: str(Path(tmp) / "memory.sqlite3"),
                "PYTHONPATH": str(ROOT / "src"),
                "PYTHONIOENCODING": "utf-8",
            }
            process = subprocess.run(
                [sys.executable, "-m",
                 "ecommerce_callcenter_agent.mcp_servers.memory_server"],
                input="", capture_output=True, text=True, timeout=60,
                # Explicit, because the default on Windows is cp1252 and FastMCP's startup
                # banner draws a box: decoding would fail and leave stderr as None, which
                # reads as "the server printed nothing".
                encoding="utf-8", errors="replace",
                cwd=str(ROOT / "src"), env=environment)
        self.assertEqual(process.stdout, "",
                         f"stdout must stay empty, got {process.stdout!r}")
        self.assertIn("trusted memory tools over stdio", process.stderr)


if __name__ == "__main__":
    unittest.main()
