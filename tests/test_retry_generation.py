"""Selective regeneration preserves every unselected session and its stored metadata."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_generate_dataset import FakeCustomer, FakeSales, FakeJudge, mock_run
import generate_dataset as generation


class RetryGenerationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = generation.SeedData.load()

    def seed(self, output, scores, customers=("C001", "C002"), missing=(), unreviewed=()):
        rows, reviews = [], []
        for cid in customers:
            crm = self.data.customers[cid]
            identity = {key: crm.get(key) for key in generation.ScenarioConversation.model_fields
                        if key not in {"journey_id", "sessions"}}
            identity["orders"] = crm.get("orders") or []
            identity["name"] = "Stored " + crm["name"]
            journeys = {}
            for session in self.data.sessions_for_customer(cid):
                sid = session["session_id"]
                if sid in missing:
                    continue
                journey = self.data.journey_for(session)
                customer = generation.speaker_profile(self.data, session, "customer")
                item = {key: session[key] for key in ("session_id", "journey_id", "channel", "call_date")}
                item.update(session_index=int(session["session_index"]),
                            scenario_type=journey["scenario_type"], persona_id=journey["persona_id"],
                            customer_gender=customer["gender"], customer_region=customer["region"],
                            agent_gender="f", agent_region="nam", stop_reason="customer_done",
                            turns=[{"idx": 1, "speaker": "C", "text": "Lời khách cũ " + sid},
                                   {"idx": 2, "speaker": "A", "text": "Lời shop cũ " + sid}])
                journeys.setdefault(session["journey_id"], []).append(item)
                if sid not in unreviewed:
                    reviews.append({"session_id": sid, "score": scores.get(sid, 5), "tag": "original"})
            rows.extend({**identity, "journey_id": jid, "sessions": sessions}
                        for jid, sessions in journeys.items())
        generation.write_conversations(output, rows)
        generation.save_reviews(output, reviews, 4)
        return self.snapshot(output)

    @staticmethod
    def snapshot(output):
        return {(row.customer_id, row.journey_id): row.model_dump()
                for row in generation.read_conversations(output)}

    @staticmethod
    def sessions(rows):
        return {session["session_id"]: session for row in rows.values() for session in row["sessions"]}

    @staticmethod
    def args(output, *extra):
        return generation.parse_args(["--retry-failed", "--output-dir", str(output), *extra])

    def test_retry_replaces_only_latest_failures_and_preserves_identity_and_review_history(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            before = self.seed(output, {"S001-2": 3, "S002-1": 2})
            original_log = generation.read_jsonl(output / generation.REVIEW_LOG)
            judge = FakeJudge()
            with mock_run(FakeCustomer(), FakeSales(), judge):
                self.assertEqual(generation.run(self.args(output, "--tag", "improved")), 0)
            after = self.snapshot(output)
            old_sessions, new_sessions = self.sessions(before), self.sessions(after)
            changed = {sid for sid in old_sessions if old_sessions[sid] != new_sessions[sid]}
            self.assertEqual(changed, {"S001-2", "S002-1"})
            for key in before:
                self.assertEqual({k: v for k, v in before[key].items() if k != "sessions"},
                                 {k: v for k, v in after[key].items() if k != "sessions"})
            log = generation.read_jsonl(output / generation.REVIEW_LOG)
            self.assertEqual(log[:-2], original_log)
            self.assertEqual({r["session_id"] for r in log[-2:]}, changed)
            self.assertEqual({r["mode"] for r in log[-2:]}, {"retry_failed"})
            self.assertEqual({r["tag"] for r in log[-2:]}, {"improved"})
            summary = json.loads((output / generation.REVIEW_SUMMARY).read_text(encoding="utf-8"))
            self.assertTrue(summary["all_passed"])

    def test_retry_chronology_uses_retained_history_and_new_earlier_replacements_across_journeys(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            before = self.seed(output, {"S032-2": 3, "S068-3": 3}, customers=("C032",))
            customer = FakeCustomer()
            with mock_run(customer, FakeSales(), FakeJudge()):
                self.assertEqual(generation.run(self.args(output)), 0)
            after = self.sessions(self.snapshot(output))
            calls = [p for p in customer.payloads if p["turn_number"] == 1]
            ordered = self.data.sessions_for_customer("C032")
            self.assertEqual(len(calls), 2)
            old = self.sessions(before)
            for payload, sid in zip(calls, ("S032-2", "S068-3")):
                prefix = [s["session_id"] for s in ordered[:next(
                    i for i, s in enumerate(ordered) if s["session_id"] == sid)]]
                history = payload["previous_visible_sessions"]
                self.assertEqual([s["session_id"] for s in history], prefix)
                for item in history:
                    self.assertEqual(item["turns"], after[item["session_id"]]["turns"])
            self.assertNotEqual(after["S032-2"]["turns"], old["S032-2"]["turns"])
            self.assertEqual(after["S032-3"], old["S032-3"])

    def test_latest_review_and_current_threshold_not_stale_summary_select_retries(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.seed(output, {"S001-1": 2, "S001-2": 4})
            generation.save_reviews(output, [{"session_id": "S001-1", "score": 5}], 4)
            (output / generation.REVIEW_SUMMARY).write_text('{"failed_sessions":["S001-1"]}', encoding="utf-8")
            judge = FakeJudge()
            with mock_run(FakeCustomer(), FakeSales(), judge):
                generation.run(self.args(output, "--min-score", "5"))
            log = generation.read_jsonl(output / generation.REVIEW_LOG)
            self.assertEqual([r["session_id"] for r in log if r.get("mode") == "retry_failed"], ["S001-2"])

    def test_customer_and_repeated_session_filters_do_not_touch_other_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            before = self.seed(output, {"S001-1": 3, "S001-2": 3, "S002-1": 3})
            with mock_run(FakeCustomer(), FakeSales(), FakeJudge()):
                generation.run(self.args(output, "--customer", "C001", "--session-id", "S001-2",
                                         "--session-id", "S002-1"))
            old, new = self.sessions(before), self.sessions(self.snapshot(output))
            self.assertEqual({sid for sid in old if old[sid] != new[sid]}, {"S001-2"})

    def test_no_matches_missing_and_unreviewed_sessions_make_no_calls_or_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.seed(output, {}, missing=("S001-3",), unreviewed=("S002-2",))
            files = {p: p.read_bytes() for p in output.rglob("*") if p.is_file()}
            with patch.object(generation, "get_llm_config", side_effect=AssertionError("No API config expected")), \
                    patch.object(generation, "JsonLLM", side_effect=AssertionError("No client expected")):
                self.assertEqual(generation.run(self.args(output)), 0)
            self.assertEqual({p: p.read_bytes() for p in output.rglob("*") if p.is_file()}, files)

    def test_dry_run_lists_exact_replacements_and_leaves_files_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.seed(output, {"S001-2": 3})
            files = {p: p.read_bytes() for p in output.rglob("*") if p.is_file()}
            capture = io.StringIO()
            with contextlib.redirect_stdout(capture), \
                    patch.object(generation, "JsonLLM", side_effect=AssertionError("Dry run called API")):
                self.assertEqual(generation.run(self.args(output, "--dry-run")), 0)
            self.assertIn("C001: S001-2", capture.getvalue())
            self.assertNotIn("C002:", capture.getvalue())
            self.assertEqual({p: p.read_bytes() for p in output.rglob("*") if p.is_file()}, files)

    def test_failed_replacement_preserves_original_session_and_reviews(self):
        class FailingCustomer(FakeCustomer):
            def complete_json(self, system, payload, schema):
                raise RuntimeError("Provider unavailable")

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            before = self.seed(output, {"S001-2": 3})
            old_log = (output / generation.REVIEW_LOG).read_bytes()
            with mock_run(FailingCustomer(), FakeSales(), FakeJudge()):
                self.assertEqual(generation.run(self.args(output)), 1)
            self.assertEqual(self.snapshot(output), before)
            self.assertEqual((output / generation.REVIEW_LOG).read_bytes(), old_log)

    def test_unknown_session_is_rejected_before_clients(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(generation, "JsonLLM", side_effect=AssertionError("Unknown ID called API")):
                with self.assertRaisesRegex(ValueError, "Unknown sessions"):
                    generation.run(self.args(Path(directory), "--session-id", "S-UNKNOWN"))
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_unsafe_mode_combinations_are_rejected(self):
        for options in (["--retry-failed", "--overwrite"], ["--retry-failed", "--review-existing"],
                        ["--session-id", "S001-2"]):
            with self.subTest(options=options), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                generation.parse_args(options)


if __name__ == "__main__":
    unittest.main()
