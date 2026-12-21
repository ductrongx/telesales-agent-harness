"""Offline checks for the small seed → dialogue → judge pipeline."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

GEN_DIR = Path(__file__).resolve().parents[1] / "dataset" / "generation"
sys.path.insert(0, str(GEN_DIR))
import generate_dataset as generation
from llm import JsonLLM, LLMConfig
from schemas import CustomerReply, HotlineReply, HotlineSalesReply, SalesReply
from generation_progress import GenerationProgress
from conversation_store import CONVERSATIONS_FILE


class QuietGenerationProgress(GenerationProgress):
    instances = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from io import StringIO
        from rich.console import Console
        self._tty = False
        self._console = Console(file=StringIO(), force_terminal=False)
        self.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeCustomer:
    def __init__(self):
        self.payloads = []

    def complete_json(self, system, payload, schema):
        self.payloads.append(payload)
        done = payload["turn_number"] > 1
        return schema.model_validate({
            "text": "Cảm ơn em, chị sẽ hỏi gia đình rồi liên hệ lại." if done else "Chào em, chị muốn hỏi AirPure X.",
            "done": done,
        })


class FakeSales:
    def __init__(self):
        self.payloads = []

    def complete_json(self, system, payload, schema):
        self.payloads.append(payload)
        done = payload["turn_number"] > 1
        return schema.model_validate({
            "text": "Dạ, khi cần chị liên hệ lại shop nhé." if done else "Dạ, máy giá bốn triệu tám trăm chín mươi nghìn đồng ạ.",
            "done": done, "handoff": False,
        })


class FakeJudge:
    def __init__(self, scores=None):
        self.scores = iter(scores or [])
        self.review_payloads = []
        self.close = Mock()

    def complete_json(self, system, payload, schema):
        assert system == generation.JUDGE_SYSTEM
        self.review_payloads.append(payload)
        score = next(self.scores, 5)
        return schema.model_validate({
            "score": score, "summary": "Đạt" if score >= 4 else "Cần chỉnh prompt",
            "issues": [] if score == 5 else ["Lượt 2: lời đáp chưa đủ rõ; yêu cầu trả lời trực tiếp nhu cầu khách."],
        })


@contextmanager
def mock_run(customer, sales, judge):
    def config(role):
        return LLMConfig(role.lower(), "openai", "test-model", "dummy", "https://api.openai.com/v1", 20, 0)

    def client(config):
        return {"customer": customer, "sales": sales, "judge": judge}[config.role]

    with patch.object(generation, "get_llm_config", side_effect=config), patch.object(generation, "JsonLLM", side_effect=client):
        yield

def saved_customer(output_dir, customer_id):
    rows = [row.model_dump() for row in generation.read_conversations(output_dir)
            if row.customer_id == customer_id]
    return {**rows[0], "sessions": sorted(
        [session for row in rows for session in row["sessions"]],
        key=lambda session: (session["call_date"], session["journey_id"], session["session_index"]))}



class GenerationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = generation.SeedData.load()

    def test_sales_does_not_see_private_scenario(self):
        session = self.data.sessions["S001-2"]
        customer = generation.customer_payload(self.data, session, [], [])
        sales = generation.sales_payload(self.data, session, [], [])
        self.assertIn("private_plan", customer)
        serialized = json.dumps(sales, ensure_ascii=False)
        self.assertNotIn("private_plan", serialized)
        self.assertNotIn("expected_outcome", serialized)
        self.assertNotIn(self.data.journey_for(session)["hidden_blocker"], serialized)

    def test_source_dates_prevent_future_inventory_and_promotions(self):
        facts = self.data.source_facts(self.data.sessions["S001-2"], [], [])
        self.assertTrue(all(p["start"] <= "2026-10-18" for p in facts["promotions"]))
        self.assertTrue(all(e["date"] <= "2026-10-18" for e in facts["inventory_timeline"]))
        self.assertIn("AP-SEP", {p["promo_code"] for p in facts["promotions"]})  # Expired facts allow comparison.
        self.assertNotIn("playbook-telesale.md", {p["name"] for p in facts["policies"]})

    def test_one_review_and_low_scores_are_retained(self):
        saved, _, review = generation.generate_session(
            self.data, self.data.sessions["S001-2"], [], FakeCustomer(), FakeSales(), judge := FakeJudge([2]), 3)
        self.assertEqual(review.score, 2)
        self.assertEqual(len(judge.review_payloads), 1)
        self.assertEqual(len(saved["turns"]), 4)

    def test_sales_done_does_not_skip_customer_followup(self):
        class ClosingSales(FakeSales):
            def complete_json(self, system, payload, schema):
                reply = super().complete_json(system, payload, schema)
                reply.done = True
                return reply

        customer, sales, judge = FakeCustomer(), ClosingSales(), FakeJudge()
        saved, visible, _ = generation.generate_session(
            self.data, self.data.sessions["S001-2"], [], customer, sales, judge, 3)
        self.assertEqual(len(saved["turns"]), 4)
        self.assertTrue(customer.payloads[1]["agent_proposed_closure"])
        self.assertEqual(visible["stop_reason"], "customer_done")
        self.assertEqual(customer.payloads[1]["remaining_pairs"], 2)

    def test_handoff_ends_after_agent_without_customer_followup_and_is_persistable(self):
        class TransferSales:
            def complete_json(self, system, payload, schema):
                return schema.model_validate({
                    "text": "Dạ, em chuyển chị sang nhân viên phụ trách hỗ trợ tiếp nha.",
                    "done": True, "handoff": True,
                })

        for sid in ("S001-1", "S001-2"):
            with self.subTest(session=sid):
                customer = FakeCustomer()
                judge = FakeJudge()
                saved, _, _ = generation.generate_session(
                    self.data, self.data.sessions[sid], [], customer, TransferSales(), judge, 3)
                self.assertEqual(saved["stop_reason"], "handoff")
                self.assertEqual([turn["speaker"] for turn in saved["turns"]], ["C", "A"])
                self.assertEqual(len(customer.payloads), 1)
                self.assertEqual(judge.review_payloads[0]["stop_reason"], "handoff")
                with tempfile.TemporaryDirectory() as directory:
                    args = generation.parse_args(["--customer", "C001", "--output-dir", directory])
                    identity = {key: self.data.customers["C001"].get(key)
                                for key in generation.ScenarioConversation.model_fields
                                if key not in {"journey_id", "sessions"}}
                    generation.save_customer(self.data, "C001", args, (
                        [{**identity, "journey_id": saved["journey_id"],
                          "sessions": [saved]}], [], None))
                    stored = generation.read_conversations(Path(directory))[0].sessions[0]
                    self.assertEqual(stored.stop_reason, "handoff")
                    self.assertEqual(stored.turns[-1].text, saved["turns"][-1]["text"])

    def test_handoff_requires_closure_and_preserves_hotline_number_validation(self):
        for schema in (SalesReply, HotlineSalesReply):
            with self.subTest(schema=schema.__name__), self.assertRaises(ValueError):
                schema.model_validate({"text": "Em chuyển chị nha.", "done": False, "handoff": True})
        with self.assertRaises(ValueError):
            HotlineSalesReply.model_validate({"text": "Chuyển máy 123.", "done": True, "handoff": True})

    def test_limit_is_reported_and_judge_has_no_expected_outcome(self):
        _, visible, _ = generation.generate_session(
            self.data, self.data.sessions["S001-2"], [], FakeCustomer(), FakeSales(), judge := FakeJudge(), 1)
        self.assertEqual(visible["stop_reason"], "max_pairs")
        self.assertNotIn("expected_outcome", json.dumps(judge.review_payloads, ensure_ascii=False))
        self.assertNotIn("expected_final_outcome", json.dumps(judge.review_payloads, ensure_ascii=False))


    def test_generate_writes_raw_conversations_and_reviews_without_ground_truth(self):
        customer, sales, judge = FakeCustomer(), FakeSales(), FakeJudge([5, 3, 4])
        with tempfile.TemporaryDirectory() as directory:
            args = generation.parse_args(["--customer", "C001", "--output-dir", directory, "--tag", "v1"])
            with mock_run(customer, sales, judge):
                self.assertEqual(generation.run(args), 0)
            output = Path(directory)
            saved = saved_customer(output, "C001")
            summary = json.loads((output / generation.REVIEW_SUMMARY).read_text(encoding="utf-8"))
            reviews = generation.read_jsonl(output / generation.REVIEW_LOG)
            self.assertEqual({s["channel"] for s in saved["sessions"]}, {"hotline", "facebook"})
            self.assertEqual(saved["honorific"], "chị")
            # Compared with the CRM seed itself: its identifiers stay in dataset/, never here.
            seed = self.data.customers["C001"]
            for key in ("phone", "fb_id", "zalo_id"):
                self.assertEqual(saved[key], seed[key], key)
            self.assertEqual(saved["address_detail"], "18 Thái Hà")
            for session in saved["sessions"]:
                self.assertEqual(set(session["turns"][0]), {"idx", "speaker", "text"})
                seed_session = self.data.sessions[session["session_id"]]
                journey = self.data.journey_for(seed_session)
                self.assertEqual(session["scenario_type"], journey["scenario_type"])
                self.assertEqual(session["persona_id"], journey["persona_id"])
                self.assertEqual((session["agent_gender"], session["agent_region"]), ("f", "nam"))
                self.assertEqual((session["customer_gender"], session["customer_region"]), ("f", "bac"))
                self.assertEqual([t["speaker"] for t in session["turns"]], ["C", "A", "C", "A"])
            self.assertFalse((output / "asr").exists())
            self.assertEqual(summary["failed_sessions"], ["S001-2"])
            self.assertEqual(summary["reviewed_sessions"], 3)
            self.assertEqual([r["tag"] for r in reviews], ["v1"] * 3)
            self.assertFalse(summary["all_passed"])
            generation.save_reviews(output, [], 5)
            strict = json.loads((output / generation.REVIEW_SUMMARY).read_text(encoding="utf-8"))
            self.assertEqual(strict["failed_sessions"], ["S001-2", "S001-3"])
            dataset_stats = json.loads((output / "dataset_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(dataset_stats["total_customers"], 1)
            self.assertEqual(dataset_stats["total_sessions"], 3)
            self.assertEqual(dataset_stats["sessions_per_customer"], {"3": 1})
            self.assertEqual(sum(dataset_stats["by_channel"].values()), 3)
            self.assertEqual(sum(dataset_stats["sessions_per_journey"].values()), dataset_stats["total_journeys"])
            self.assertNotIn("per_customer", dataset_stats)

    def test_skip_existing_then_overwrite_uses_latest_reviews(self):
        with tempfile.TemporaryDirectory() as directory:
            args = generation.parse_args(["--customer", "C001", "--output-dir", directory])
            with mock_run(FakeCustomer(), FakeSales(), FakeJudge([2, 2, 2])):
                generation.run(args)
            with patch.object(generation, "JsonLLM", side_effect=AssertionError("Skipped data needs no API")):
                generation.run(args)
            args.overwrite = True
            with mock_run(FakeCustomer(), FakeSales(), FakeJudge([5, 5, 5])):
                generation.run(args)
            output = Path(directory)
            self.assertEqual(len(generation.read_jsonl(output / generation.REVIEW_LOG)), 6)
            self.assertTrue(json.loads((output / generation.REVIEW_SUMMARY).read_text(encoding="utf-8"))["all_passed"])

    def test_review_existing_does_not_change_dataset_or_call_role_players(self):
        with tempfile.TemporaryDirectory() as directory:
            args = generation.parse_args(["--customer", "C001", "--output-dir", directory])
            with mock_run(FakeCustomer(), FakeSales(), FakeJudge([2, 2, 2])):
                generation.run(args)
            output = Path(directory)
            paths = [output / CONVERSATIONS_FILE]
            before = [path.read_bytes() for path in paths]
            args.review_existing = True
            customer, sales, judge = FakeCustomer(), FakeSales(), FakeJudge([5, 5, 5])
            with mock_run(customer, sales, judge):
                generation.run(args)
            self.assertEqual([path.read_bytes() for path in paths], before)
            self.assertEqual(customer.payloads + sales.payloads, [])
            self.assertEqual(len(judge.review_payloads), 3)
            judge.close.assert_called_once()

    def test_dry_run_does_not_call_api_or_create_output(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "new-output"
            args = generation.parse_args(["--full", "--dry-run", "--output-dir", str(output)])
            with patch.object(generation, "JsonLLM", side_effect=AssertionError("dry-run called API")):
                self.assertEqual(generation.run(args), 0)
            self.assertFalse(output.exists())

    def test_compact_customer_plan_and_context_work_across_entire_seed(self):
        for session in self.data.sessions.values():
            customer = generation.customer_payload(self.data, session, [], [])
            sales = generation.sales_payload(self.data, session, [], [])
            plan = customer["private_plan"]
            self.assertNotIn("session", plan)
            self.assertNotIn("journey", plan)
            self.assertNotIn("policy_refs", plan)
            self.assertEqual(plan["customer_constraints"], session["customer_constraints"])
            self.assertTrue(sales["source_facts"]["products"])
            self.assertNotIn("expected_outcome", json.dumps(sales, ensure_ascii=False))

    def test_customer_and_judge_use_same_style_with_session_overrides_and_crm_fallback(self):
        original = self.data.sessions["S003-2"]
        crm = self.data.customers[original["customer_id"]]
        for communication in (None, {"writing_style": "short_fragmented", "speaking_style": None,
                                     "regional_wording": "theo mô tả riêng của seed"}):
            constraints = {**original["customer_constraints"]}
            if communication is None:
                constraints.pop("communication", None)
            else:
                constraints["communication"] = communication
            session = {**original, "customer_constraints": constraints}
            customer, sales, judge = FakeCustomer(), FakeSales(), FakeJudge()
            generation.generate_session(self.data, session, [], customer, sales, judge, 3)
            profile = customer.payloads[0]["communication_profile"]
            self.assertEqual(profile, judge.review_payloads[0]["communication_profile"])
            self.assertEqual(profile["typo_frequency"], crm["typo_frequency"])
            self.assertEqual(profile["speaking_style"], crm["speaking_style"])
            self.assertEqual(profile["writing_style"], communication["writing_style"] if communication else crm["writing_style"])
            if communication:
                self.assertEqual(profile["regional_wording"], communication["regional_wording"])

    def test_chat_writing_survives_validation_history_judge_and_disk(self):
        text = "ko biet nua...\nđc thì báo tui nha  :))"

        class InformalCustomer(FakeCustomer):
            def complete_json(self, system, payload, schema):
                self.payloads.append(payload)
                return schema.model_validate({"text": "  " + text + "\n", "done": True})

        customer, sales, judge = InformalCustomer(), FakeSales(), FakeJudge()
        session = self.data.sessions["S003-2"]
        saved, history, _ = generation.generate_session(self.data, session, [], customer, sales, judge, 3)
        for turns in (saved["turns"], history["turns"], judge.review_payloads[0]["turns"],
                      sales.payloads[0]["visible_current_turns"]):
            self.assertEqual(turns[0]["text"], text)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "chat.json"
            generation.write_json(path, saved)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["turns"][0]["text"], text)
        with self.assertRaises(ValueError):
            CustomerReply.model_validate({"text": " \n\t ", "done": False})

    def test_catalog_prices_and_contacts_available_even_outside_anchor_or_channel(self):
        for session in self.data.sessions.values():
            sales = generation.sales_payload(self.data, session, [], [])
            self.assertEqual(sales["crm"]["phone"], self.data.customers[session["customer_id"]]["phone"])
            catalog = {p["sku"]: p for p in sales["source_facts"]["catalog_index"]}
            self.assertEqual(set(catalog), set(self.data.products))
            for sku, product in self.data.products.items():
                self.assertEqual(catalog[sku]["list_price_vnd"], product["list_price_vnd"])
                self.assertEqual(catalog[sku]["stock"], product["stock"])

    def test_shuffle_is_reproducible_without_changing_input_data(self):
        import io
        import contextlib
        outputs = []
        for seed in (42, 42, 43):
            args = generation.parse_args(["--dry-run", "--sample", "5", "--shuffle-seed", str(seed)])
            capture = io.StringIO()
            with contextlib.redirect_stdout(capture):
                generation.run(args)
            outputs.append(capture.getvalue())
        self.assertEqual(outputs[0], outputs[1])
        self.assertNotEqual(outputs[0], outputs[2])

    def test_session_budget_selects_whole_customers_reproducibly(self):
        before = self.data.customer_ids()
        args = generation.parse_args(["--sample-sessions", "20", "--shuffle-seed", "42"])
        selected = generation.select_customers(self.data, args)
        self.assertEqual(sum(len(self.data.sessions_for_customer(cid)) for cid in selected), 20)
        self.assertEqual(generation.select_customers(self.data, args), selected)
        self.assertEqual(self.data.customer_ids(), before)
        args.shuffle_seed = 43
        self.assertNotEqual(generation.select_customers(self.data, args), selected)
        args.sample_sessions = 1
        selected = generation.select_customers(self.data, args)
        self.assertLessEqual(sum(len(self.data.sessions_for_customer(cid)) for cid in selected), 1)
        args = generation.parse_args(["--customer", "C001", "--customer", "C001", "--customer", "C002"])
        args.sample_sessions = 6
        self.assertEqual(generation.select_customers(self.data, args), ["C001", "C002"])

    def test_parallel_workers_keep_history_and_save_without_losing_other_customers(self):
        for failing_customer in (None, "C001"):
            with self.subTest(failing_customer=failing_customer), tempfile.TemporaryDirectory() as directory:
                barrier = threading.Barrier(2, timeout=10)
                clients, writes = [], []
                main_thread = threading.get_ident()

                class ConcurrentCustomer(FakeCustomer):
                    waited = False

                    def complete_json(self, system, payload, schema):
                        if not self.waited:
                            self.waited = True
                            barrier.wait()  # Both workers must actually run at the same time.
                        if payload["identity"]["customer_id"] == failing_customer:
                            raise RuntimeError("Simulated API failure")
                        return super().complete_json(system, payload, schema)

                def client(config):
                    instance = {"customer": ConcurrentCustomer, "sales": FakeSales, "judge": FakeJudge}[config.role]()
                    instance.close = Mock()
                    clients.append(instance)
                    return instance

                original_write = generation.write_json

                def write(path, value):
                    writes.append(threading.get_ident())
                    original_write(path, value)

                args = generation.parse_args(["--customer", "C001", "--customer", "C002",
                                              "--workers", "2", "--output-dir", directory])
                with patch.object(generation, "get_llm_config", side_effect=lambda role: SimpleNamespace(role=role.lower())), \
                        patch.object(generation, "JsonLLM", side_effect=client), \
                        patch.object(generation, "write_json", side_effect=write), \
                        patch.object(generation, "GenerationProgress", QuietGenerationProgress):
                    self.assertEqual(generation.run(args), int(failing_customer is not None))
                progress = QuietGenerationProgress.instances[-1]
                expected_customers = {"C001", "C002"} - {failing_customer}
                output = Path(directory)
                self.assertEqual({row.customer_id for row in generation.read_conversations(output)}, expected_customers)
                expected_sessions = {s["session_id"] for cid in expected_customers
                                     for s in self.data.sessions_for_customer(cid)}
                reviews = generation.read_jsonl(output / generation.REVIEW_LOG)
                self.assertEqual({r["session_id"] for r in reviews}, expected_sessions)
                self.assertEqual(len(reviews), len(expected_sessions))
                self.assertTrue((output / CONVERSATIONS_FILE).exists())
                self.assertEqual(set(writes), {main_thread})
                self.assertEqual(progress.saved_count, len(expected_sessions))
                self.assertEqual(len(clients), 6)
                for instance in clients:
                    instance.close.assert_called_once()
                    if isinstance(instance, ConcurrentCustomer) and instance.payloads:
                        self.assertEqual(len({p["identity"]["customer_id"] for p in instance.payloads}), 1)
                        self.assertEqual([len(p["previous_visible_sessions"]) for p in instance.payloads],
                                         [0, 0, 1, 1, 2, 2])

    def test_progress_does_not_finish_before_cleanup_and_saving(self):
        entered_close, release_close = threading.Event(), threading.Event()
        customer, sales, judge = FakeCustomer(), FakeSales(), FakeJudge()

        def close():
            entered_close.set()
            if not release_close.wait(10):
                raise RuntimeError("Test cleanup timed out")

        customer.close = close
        with tempfile.TemporaryDirectory() as directory:
            args = generation.parse_args(["--customer", "C001", "--output-dir", directory])
            results = []
            with mock_run(customer, sales, judge), patch.object(generation, "GenerationProgress", QuietGenerationProgress):
                thread = threading.Thread(target=lambda: results.append(generation.run(args)))
                thread.start()
                try:
                    self.assertTrue(entered_close.wait(10))
                    progress = QuietGenerationProgress.instances[-1]
                    self.assertEqual(progress.saved_count, 0)
                    self.assertFalse((Path(directory) / CONVERSATIONS_FILE).exists())
                finally:
                    release_close.set()
                    thread.join(10)
                self.assertFalse(thread.is_alive())
                self.assertEqual(results, [0])
                self.assertEqual(progress.saved_count, 3)
            self.assertEqual(len(generation.read_jsonl(Path(directory) / generation.REVIEW_LOG)), 3)

    def test_generated_progress_advances_while_next_session_is_blocked_before_save(self):
        next_session, release = threading.Event(), threading.Event()

        class BlockNextCustomer(FakeCustomer):
            def complete_json(self, system, payload, schema):
                if len(payload["previous_visible_sessions"]) == 1 and payload["turn_number"] == 1:
                    next_session.set()
                    if not release.wait(10):
                        raise RuntimeError("Test next-session timeout")
                return super().complete_json(system, payload, schema)

        with tempfile.TemporaryDirectory() as directory:
            args = generation.parse_args(["--customer", "C001", "--output-dir", directory])
            results = []
            with mock_run(BlockNextCustomer(), FakeSales(), FakeJudge()), \
                    patch.object(generation, "GenerationProgress", QuietGenerationProgress):
                thread = threading.Thread(target=lambda: results.append(generation.run(args)))
                thread.start()
                try:
                    self.assertTrue(next_session.wait(10))
                    progress = QuietGenerationProgress.instances[-1]
                    self.assertEqual(progress.generated_count, 1)
                    self.assertEqual(progress.saved_count, 0)
                    self.assertFalse((Path(directory) / CONVERSATIONS_FILE).exists())
                finally:
                    release.set()
                    thread.join(10)
                self.assertFalse(thread.is_alive())
                self.assertEqual(results, [0])
                self.assertEqual((progress.generated_count, progress.saved_count), (3, 3))
            self.assertEqual(len(generation.read_jsonl(Path(directory) / generation.REVIEW_LOG)), 3)

    def test_api_failure_keeps_completed_sessions_and_resume_uses_saved_history(self):
        class FailingCustomer(FakeCustomer):
            def complete_json(self, system, payload, schema):
                if payload["previous_visible_sessions"]:
                    raise RuntimeError("API unavailable during next session")
                return super().complete_json(system, payload, schema)

        with tempfile.TemporaryDirectory() as directory:
            args = generation.parse_args(["--customer", "C001", "--output-dir", directory])
            with mock_run(FailingCustomer(), FakeSales(), FakeJudge()):
                self.assertEqual(generation.run(args), 1)
            output = Path(directory)
            saved = saved_customer(output, "C001")
            self.assertEqual([s["session_id"] for s in saved["sessions"]], ["S001-1"])
            self.assertEqual(len(generation.read_jsonl(output / generation.REVIEW_LOG)), 1)
            customer = FakeCustomer()
            with mock_run(customer, FakeSales(), FakeJudge()):
                self.assertEqual(generation.run(args), 0)
            self.assertEqual([len(p["previous_visible_sessions"]) for p in customer.payloads], [1, 1, 2, 2])
            self.assertEqual(len(generation.read_jsonl(output / generation.REVIEW_LOG)), 3)

    def test_client_cleanup_failure_does_not_lose_completed_dataset_or_skip_other_closes(self):
        customer, sales, judge = FakeCustomer(), FakeSales(), FakeJudge()
        customer.close = Mock(side_effect=RuntimeError("Cleanup failed"))
        sales.close = Mock()
        with tempfile.TemporaryDirectory() as directory:
            args = generation.parse_args(["--customer", "C001", "--output-dir", directory])
            with mock_run(customer, sales, judge):
                self.assertEqual(generation.run(args), 1)
            output = Path(directory)
            self.assertEqual(len(generation.read_jsonl(output / generation.REVIEW_LOG)), 3)
            self.assertEqual(len(saved_customer(output, "C001")["sessions"]), 3)
        customer.close.assert_called_once()
        sales.close.assert_called_once()
        judge.close.assert_called_once()

    def test_full_eight_worker_run_saves_every_session_before_progress_finishes(self):
        with tempfile.TemporaryDirectory() as directory:
            args = generation.parse_args(["--full", "--workers", "8", "--output-dir", directory])

            def client(config):
                return {"customer": FakeCustomer, "sales": FakeSales, "judge": FakeJudge}[config.role]()

            case = self

            class PersistedProgress(QuietGenerationProgress):
                def finish_customer(self, cid, session_ids, status, error=None):
                    if session_ids:
                        stored = saved_customer(Path(directory), cid)
                        reviewed = {r["session_id"] for r in generation.read_jsonl(Path(directory) / generation.REVIEW_LOG)}
                        case.assertTrue(set(session_ids) <= {s["session_id"] for s in stored["sessions"]})
                        case.assertTrue(set(session_ids) <= reviewed)
                    super().finish_customer(cid, session_ids, status, error)

            with patch.object(generation, "get_llm_config", side_effect=lambda role: SimpleNamespace(role=role.lower())), \
                    patch.object(generation, "JsonLLM", side_effect=client), \
                    patch.object(generation, "GenerationProgress", PersistedProgress):
                self.assertEqual(generation.run(args), 0)
                progress = QuietGenerationProgress.instances[-1]
            output = Path(directory)
            session_ids = {s.session_id for row in generation.read_conversations(output) for s in row.sessions}
            self.assertEqual(session_ids, set(self.data.sessions))
            self.assertEqual(progress.saved_count, len(session_ids))
            self.assertEqual({row.customer_id for row in generation.read_conversations(output)},
                             set(self.data.customer_ids()))

    def test_interrupt_saves_finished_sessions_and_resume_uses_their_history(self):
        review_in_flight, release_review = threading.Event(), threading.Event()

        class InterruptJudge(FakeJudge):
            def complete_json(self, system, payload, schema):
                result = super().complete_json(system, payload, schema)
                if system == generation.JUDGE_SYSTEM:
                    review_in_flight.set()
                    if not release_review.wait(10):
                        raise RuntimeError("Test review timed out")
                return result

        real_wait = generation.wait
        interrupted = False

        def interrupt_wait(*args, **kwargs):
            nonlocal interrupted
            if not interrupted:
                self.assertTrue(review_in_flight.wait(10))
                interrupted = True
                raise KeyboardInterrupt()
            release_review.set()
            return real_wait(*args, **kwargs)

        with tempfile.TemporaryDirectory() as directory:
            args = generation.parse_args(["--customer", "C001", "--output-dir", directory])
            customer, sales, judge = FakeCustomer(), FakeSales(), InterruptJudge()
            with mock_run(customer, sales, judge), patch.object(generation, "wait", side_effect=interrupt_wait), \
                    patch.object(generation, "GenerationProgress", QuietGenerationProgress):
                self.assertEqual(generation.run(args), 130)
                progress = QuietGenerationProgress.instances[-1]
                self.assertEqual(progress.saved_count, 1)
            output = Path(directory)
            saved = saved_customer(output, "C001")
            self.assertEqual([s["session_id"] for s in saved["sessions"]], ["S001-1"])
            self.assertEqual(len(customer.payloads), 2)
            self.assertEqual(len(judge.review_payloads), 1)

            customer, sales, judge = FakeCustomer(), FakeSales(), FakeJudge()
            with mock_run(customer, sales, judge):
                self.assertEqual(generation.run(args), 0)
            saved = saved_customer(output, "C001")
            self.assertEqual([s["session_id"] for s in saved["sessions"]], ["S001-1", "S001-2", "S001-3"])
            self.assertEqual([len(p["previous_visible_sessions"]) for p in customer.payloads], [1, 1, 2, 2])
            self.assertEqual(len(generation.read_jsonl(output / generation.REVIEW_LOG)), 3)

    def test_worker_count_and_session_budget_must_be_positive(self):
        import contextlib
        import io
        for option in ("--workers", "--sample-sessions"):
            with self.subTest(option=option), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                generation.parse_args([option, "0"])

    def test_json_client_repairs_format_with_schema_and_error(self):
        config = LLMConfig("customer", "openai", "test-model", "dummy", "https://api.openai.com/v1")
        with patch("llm.OpenAI") as sdk:
            sdk.return_value.chat.completions.create.side_effect = [
                SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"text":"Xin chào"}'))]),
                SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"text":"Xin chào","done":false}'))]),
            ]
            result = JsonLLM(config).complete_json("Return JSON", {}, CustomerReply)
            self.assertEqual(result.text, "Xin chào")
            self.assertEqual(sdk.return_value.chat.completions.create.call_count, 2)

    def test_api_failure_identifies_role_and_route_without_leaking_credentials_or_format_retries(self):
        import httpx
        from openai import APIStatusError

        config = LLMConfig(
            "customer", "deepseek", "test-model", "secret-api-key",
            "https://user:secret-password@provider.example/v1?token=secret-query",
        )
        error = APIStatusError(
            f"Service busy at {config.base_url}; key={config.api_key}",
            response=httpx.Response(
                503, request=httpx.Request("POST", "https://provider.example/v1/chat/completions"),
                headers={"x-request-id": "overload-request"},
            ),
            body=None,
        )
        with patch("llm.OpenAI") as sdk:
            sdk.return_value.chat.completions.create.side_effect = error
            with self.assertRaises(RuntimeError) as caught:
                JsonLLM(config).complete_json("Return JSON", {}, CustomerReply)
            message = str(caught.exception)
            for context in (
                "role=customer", "provider=deepseek", "model=test-model",
                "endpoint=https://provider.example/v1", "status=503",
                "request_id=overload-request",
            ):
                self.assertIn(context, message)
            for secret in ("secret-api-key", "secret-password", "secret-query"):
                self.assertNotIn(secret, message)
            self.assertIs(caught.exception.__cause__, error)
            sdk.return_value.chat.completions.create.assert_called_once()

    def test_hotline_retry_spells_digits_but_chat_keeps_written_numbers(self):
        config = LLMConfig("customer", "openai", "test-model", "dummy", "https://api.openai.com/v1")
        for text, spoken in [("mẫu Q7, số 0123", "mẫu quy bảy, số không một hai ba"),
                             ("giá 1250000đ", "giá một triệu hai trăm năm mươi nghìn đồng")]:
            with self.subTest(text=text), patch("llm.OpenAI") as sdk:
                sdk.return_value.chat.completions.create.side_effect = [
                    SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({"text":text,"done":False})))]),
                    SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({"text":spoken,"done":False})))]),
                ]
                result = JsonLLM(config).complete_json("Return spoken JSON", {}, HotlineReply)
                self.assertEqual(result.text, spoken)
                self.assertEqual(sdk.return_value.chat.completions.create.call_count, 2)
            self.assertEqual(CustomerReply.model_validate({"text":text,"done":False}).text, text)


if __name__ == "__main__":
    unittest.main()
