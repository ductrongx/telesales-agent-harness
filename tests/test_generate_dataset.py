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

GEN_DIR = Path(__file__).resolve().parents[1] / "dataset" / "genaration"
sys.path.insert(0, str(GEN_DIR))
import generate_dataset as generation
from llm import JsonLLM, LLMConfig
from schemas import CustomerReply, HotlineReply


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
            "done": done,
        })


class FakeJudge:
    def __init__(self, scores=None):
        self.scores = iter(scores or [])
        self.review_payloads = []
        self.annotation_calls = 0
        self.close = Mock()

    def complete_json(self, system, payload, schema):
        if system == generation.ENTITY_SYSTEM:
            self.annotation_calls += 1
            return schema.model_validate({
                "turns": [{"idx": t["idx"], "entities": {"price_vnd": 4890000} if t["idx"] == 2 else {}}
                          for t in reversed(payload["turns"])],
                "entities": {"price_vnd": 4890000},
            })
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
        self.assertNotIn(self.data.journeys[session["journey_id"]]["hidden_blocker"], serialized)

    def test_sources_remain_seed_facts_without_a_calculator(self):
        facts = self.data.source_facts(self.data.sessions["S001-2"], [], [])
        product = next(p for p in facts["products"] if p["sku"] == "SKU-AP-X")
        self.assertEqual(product, self.data.products["SKU-AP-X"])
        self.assertNotIn("final_price_vnd", product)
        self.assertTrue(all(p["start"] <= "2026-10-18" for p in facts["promotions"]))
        self.assertTrue(all(e["date"] <= "2026-10-18" for e in facts["inventory_timeline"]))
        self.assertIn("AP-SEP", {p["promo_code"] for p in facts["promotions"]})  # Expired facts allow comparison.
        self.assertNotIn("playbook-telesale.md", {p["name"] for p in facts["policies"]})

    def test_one_review_and_low_scores_are_retained(self):
        customer, sales, judge = FakeCustomer(), FakeSales(), FakeJudge([2])
        saved, gt, _, review = generation.generate_session(
            self.data, self.data.sessions["S001-2"], [], customer, sales, judge, 3)
        self.assertEqual(review.score, 2)
        self.assertEqual(len(judge.review_payloads), 1)
        self.assertEqual(judge.annotation_calls, 0)
        self.assertIsNone(gt)
        self.assertEqual(len(saved["turns"]), 4)

    def test_sales_done_does_not_skip_customer_followup(self):
        class ClosingSales(FakeSales):
            def complete_json(self, system, payload, schema):
                reply = super().complete_json(system, payload, schema)
                reply.done = True
                return reply

        customer, sales, judge = FakeCustomer(), ClosingSales(), FakeJudge()
        saved, _, visible, _ = generation.generate_session(
            self.data, self.data.sessions["S001-2"], [], customer, sales, judge, 3)
        self.assertEqual(len(saved["turns"]), 4)
        self.assertTrue(customer.payloads[1]["agent_proposed_closure"])
        self.assertEqual(visible["stop_reason"], "customer_done")
        self.assertEqual(customer.payloads[1]["remaining_pairs"], 2)

    def test_limit_is_reported_and_judge_has_no_expected_outcome(self):
        _, _, visible, _ = generation.generate_session(
            self.data, self.data.sessions["S001-2"], [], FakeCustomer(), FakeSales(), judge := FakeJudge(), 1)
        self.assertEqual(visible["stop_reason"], "max_pairs")
        self.assertEqual(judge.review_payloads[0]["stop_reason"], "max_pairs")
        self.assertNotIn("expected_outcome", json.dumps(judge.review_payloads, ensure_ascii=False))
        self.assertNotIn("expected_final_outcome", json.dumps(judge.review_payloads, ensure_ascii=False))

    def test_hotline_rules_apply_without_duration_and_labels_align_by_idx(self):
        session = {**self.data.sessions["S001-1"], "audio_duration_min": None}
        customer, sales, judge = FakeCustomer(), FakeSales(), FakeJudge()
        _, gt, _, _ = generation.generate_session(self.data, session, [], customer, sales, judge, 3)
        self.assertEqual(judge.annotation_calls, 1)
        self.assertEqual(len(judge.review_payloads), 1)
        self.assertTrue(all("hotline_speech_rules" in p for p in customer.payloads + sales.payloads))
        self.assertTrue(all("target_audio_duration_min" in p for p in customer.payloads + sales.payloads))
        self.assertEqual(gt["turns"][1]["entities"], {"price_vnd": 4890000})
        self.assertEqual(gt["turns"][0]["entities"], {})

    def test_soft_word_budget_does_not_force_end_and_sales_sees_customer_closure(self):
        session = {**self.data.sessions["S001-1"], "audio_duration_min": 0.01}
        customer, sales, judge = FakeCustomer(), FakeSales(), FakeJudge()
        _, gt, _, _ = generation.generate_session(self.data, session, [], customer, sales, judge, 3)
        self.assertEqual(len(gt["turns"]), 4)
        self.assertEqual(sales.payloads[0]["soft_word_budget"]["remaining"], 0)
        self.assertFalse(sales.payloads[0]["customer_finished"])
        self.assertTrue(sales.payloads[1]["customer_finished"])

    def test_generate_writes_only_dataset_and_review_files(self):
        customer, sales, judge = FakeCustomer(), FakeSales(), FakeJudge([5, 3, 4])
        with tempfile.TemporaryDirectory() as directory:
            args = generation.parse_args(["--customer", "C001", "--output-dir", directory, "--tag", "v1"])
            with mock_run(customer, sales, judge):
                self.assertEqual(generation.run(args), 0)
            output = Path(directory)
            gt = json.loads((output / "asr/ground_truth.json").read_text(encoding="utf-8"))
            summary = json.loads((output / generation.REVIEW_SUMMARY).read_text(encoding="utf-8"))
            reviews = generation.read_jsonl(output / generation.REVIEW_LOG)
            self.assertEqual([d["id"] for d in gt["dialogues"]], ["S001-1", "S001-3"])
            self.assertEqual(summary["failed_sessions"], ["S001-2"])
            self.assertEqual(summary["reviewed_sessions"], 3)
            self.assertEqual([r["tag"] for r in reviews], ["v1"] * 3)
            self.assertFalse(summary["all_passed"])
            self.assertEqual({p.name for p in output.iterdir()},
                             {"conversations", "asr", "judge_reviews.jsonl", "judge_summary.json"})
            generation.save_reviews(output, [], 5)
            strict = json.loads((output / generation.REVIEW_SUMMARY).read_text(encoding="utf-8"))
            self.assertEqual(strict["failed_sessions"], ["S001-2", "S001-3"])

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
            paths = [output / "conversations/C001.json", output / "asr/ground_truth.json"]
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
        saved, _, history, _ = generation.generate_session(self.data, session, [], customer, sales, judge, 3)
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
        self.assertEqual(sum(len(self.data.sessions_for_customer(cid)) for cid in selected), 1)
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
                        patch.object(generation, "tqdm") as bars:
                    progress = bars.return_value.__enter__.return_value
                    progress.n = 0

                    def advance(count):
                        path = Path(directory) / generation.REVIEW_LOG
                        self.assertEqual(len(generation.read_jsonl(path)) if path.exists() else 0, progress.n + count)
                        progress.n += count

                    progress.update.side_effect = advance
                    self.assertEqual(generation.run(args), int(failing_customer is not None))
                expected_customers = {"C001", "C002"} - {failing_customer}
                output = Path(directory)
                self.assertEqual({f.stem for f in (output / "conversations").glob("*.json")}, expected_customers)
                expected_sessions = {s["session_id"] for cid in expected_customers
                                     for s in self.data.sessions_for_customer(cid)}
                reviews = generation.read_jsonl(output / generation.REVIEW_LOG)
                self.assertEqual({r["session_id"] for r in reviews}, expected_sessions)
                self.assertEqual(len(reviews), len(expected_sessions))
                gt = json.loads((output / "asr/ground_truth.json").read_text(encoding="utf-8"))
                expected_hotline = {sid for sid in expected_sessions if self.data.sessions[sid]["channel"] == "hotline"}
                self.assertEqual({d["id"] for d in gt["dialogues"]}, expected_hotline)
                self.assertEqual(len(gt["dialogues"]), len(expected_hotline))
                self.assertEqual(set(writes), {main_thread})
                self.assertEqual(progress.n, len(expected_sessions))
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
            with mock_run(customer, sales, judge), patch.object(generation, "tqdm") as bars:
                progress = bars.return_value.__enter__.return_value
                progress.n = 0
                progress.update.side_effect = lambda count: setattr(progress, "n", progress.n + count)
                thread = threading.Thread(target=lambda: results.append(generation.run(args)))
                thread.start()
                try:
                    self.assertTrue(entered_close.wait(10))
                    self.assertEqual(progress.n, 0)
                    self.assertFalse((Path(directory) / "conversations/C001.json").exists())
                finally:
                    release_close.set()
                    thread.join(10)
                self.assertFalse(thread.is_alive())
                self.assertEqual(results, [0])
                self.assertEqual(progress.n, 3)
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
            saved = json.loads((output / "conversations/C001.json").read_text(encoding="utf-8"))
            self.assertEqual([s["session_id"] for s in saved["sessions"]], ["S001-1"])
            self.assertEqual(len(generation.read_jsonl(output / generation.REVIEW_LOG)), 1)
            transcript = generation.load_ground_truth(output)["dialogues"][0]
            customer = FakeCustomer()
            with mock_run(customer, FakeSales(), FakeJudge()):
                self.assertEqual(generation.run(args), 0)
            self.assertEqual([len(p["previous_visible_sessions"]) for p in customer.payloads], [1, 1, 2, 2])
            self.assertEqual(generation.load_ground_truth(output)["dialogues"][0], transcript)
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
            self.assertEqual(len(json.loads((output / "conversations/C001.json").read_text(encoding="utf-8"))["sessions"]), 3)
        customer.close.assert_called_once()
        sales.close.assert_called_once()
        judge.close.assert_called_once()

    def test_full_eight_worker_run_saves_every_session_before_progress_finishes(self):
        with tempfile.TemporaryDirectory() as directory:
            args = generation.parse_args(["--full", "--workers", "8", "--output-dir", directory])

            def client(config):
                return {"customer": FakeCustomer, "sales": FakeSales, "judge": FakeJudge}[config.role]()

            with patch.object(generation, "get_llm_config", side_effect=lambda role: SimpleNamespace(role=role.lower())), \
                    patch.object(generation, "JsonLLM", side_effect=client), patch.object(generation, "tqdm") as bars:
                progress = bars.return_value.__enter__.return_value
                progress.n = 0

                def advance(count):
                    self.assertEqual(len(generation.read_jsonl(Path(directory) / generation.REVIEW_LOG)), progress.n + count)
                    progress.n += count

                progress.update.side_effect = advance
                self.assertEqual(generation.run(args), 0)
                self.assertEqual(progress.n, len(self.data.sessions))
            output = Path(directory)
            session_ids = {s["session_id"] for f in (output / "conversations").glob("*.json")
                           for s in json.loads(f.read_text(encoding="utf-8"))["sessions"]}
            self.assertEqual(session_ids, set(self.data.sessions))
            self.assertEqual(len(list((output / "conversations").glob("*.json"))), len(self.data.customer_ids()))
            self.assertEqual({d["id"] for d in generation.load_ground_truth(output)["dialogues"]},
                             {sid for sid, s in self.data.sessions.items() if s["channel"] == "hotline"})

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
                    patch.object(generation, "tqdm") as bars:
                progress = bars.return_value.__enter__.return_value
                progress.n = 0
                progress.update.side_effect = lambda count: setattr(progress, "n", progress.n + count)
                self.assertEqual(generation.run(args), 130)
                self.assertEqual(progress.n, 1)
            output = Path(directory)
            saved = json.loads((output / "conversations/C001.json").read_text(encoding="utf-8"))
            self.assertEqual([s["session_id"] for s in saved["sessions"]], ["S001-1"])
            first_transcript = generation.load_ground_truth(output)["dialogues"][0]
            self.assertEqual(len(customer.payloads), 2)
            self.assertEqual(len(judge.review_payloads), 1)

            customer, sales, judge = FakeCustomer(), FakeSales(), FakeJudge()
            with mock_run(customer, sales, judge):
                self.assertEqual(generation.run(args), 0)
            saved = json.loads((output / "conversations/C001.json").read_text(encoding="utf-8"))
            self.assertEqual([s["session_id"] for s in saved["sessions"]], ["S001-1", "S001-2", "S001-3"])
            self.assertEqual([len(p["previous_visible_sessions"]) for p in customer.payloads], [1, 1, 2, 2])
            self.assertEqual(generation.load_ground_truth(output)["dialogues"][0], first_transcript)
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
            messages = sdk.return_value.chat.completions.create.call_args.kwargs["messages"]
            self.assertIn("output_schema", messages[1]["content"])
            self.assertIn("done", messages[-1]["content"])
            self.assertEqual(sdk.return_value.chat.completions.create.call_count, 2)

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
                self.assertIn("preserve each original value", sdk.return_value.chat.completions.create.call_args.kwargs["messages"][-1]["content"])
            self.assertEqual(CustomerReply.model_validate({"text":text,"done":False}).text, text)


if __name__ == "__main__":
    unittest.main()
