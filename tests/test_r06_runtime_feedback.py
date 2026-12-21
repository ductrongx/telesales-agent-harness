"""Deterministic tests for R06: Runtime Feedback Collection & Quality Gate (0 LLM calls)."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from ecommerce_callcenter_agent.improvement.gaps import gap_from_feedback, is_closing_cue
from ecommerce_callcenter_agent.improvement.runtime_signals import (
    collect_runtime_feedback,
    extract_signals_from_trace,
)
from ecommerce_callcenter_agent.improvement.store import ImprovementStore
from scripts.improvement.c5_runtime_feedback import main as cli_main


def _trace_row(
    *,
    scenario_id: str = "DEV-R06-01",
    call: str = "call_1",
    turn: int = 1,
    customer_text: str = "",
    agent_text: str = "",
    tool_calls: list[dict] | None = None,
    claims: list[dict] | None = None,
    questions: list[dict] | None = None,
    run_id: str = "run-r06",
) -> dict:
    return {
        "run_id": run_id,
        "config": "full",
        "scenario_id": scenario_id,
        "call": call,
        "turn": turn,
        "customer_text": customer_text,
        "agent_text": agent_text,
        "tool_calls": tool_calls or [],
        "claims": claims or [],
        "questions": questions or [],
        "facts_used": [],
        "memory_writes": [],
        "latency": {"ttft_ms": 100, "total_ms": 200, "ttfa_ms": None},
    }


class RuntimeFeedbackTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.scenarios_dir = self.root / "dev_scenarios"
        self.scenarios_dir.mkdir()
        self._write_scenario(
            "DEV-R06-01",
            {
                "scenario_id": "DEV-R06-01",
                "calls": {
                    "call_1": {
                        "seed_history": [{"order_id": "OD100001", "sku": "SKU-AP-PRO"}],
                    },
                    "call_2": {},
                },
            },
        )
        self.db_path = self.root / "improvement.sqlite3"
        self.store = ImprovementStore(self.db_path)
        self.store.migrate()

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _write_scenario(self, sid: str, payload: dict) -> Path:
        path = self.scenarios_dir / f"{sid}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def _write_jsonl(self, rel_path: str, rows: list[dict]) -> Path:
        path = self.root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows),
            encoding="utf-8",
        )
        return path

    # ------------------------------------------------------------------
    # 1. Four actionable candidate types + same-turn deduplication + PII masking
    # ------------------------------------------------------------------
    def test_extracts_all_four_signal_types_merges_same_turn_and_masks_pii(self) -> None:
        trace = self._write_jsonl(
            "run1/full.jsonl",
            [
                # Turn 1: triggers BOTH pb05_deferral AND unresolved_question -> merged to 1 signal!
                _trace_row(
                    call="call_1",
                    turn=1,
                    customer_text="Em ơi, khách tên Lan số 0901234567 hỏi thời gian thay màng lọc HEPA bao lâu?",
                    agent_text="Dạ hiện em chưa có thông tin về chu kỳ thay màng lọc HEPA, em sẽ kiểm tra lại ạ.",
                ),
                # Turn 2: unresolved_question without explicit pb05 phrase
                _trace_row(
                    call="call_1",
                    turn=2,
                    customer_text="Phí giao hàng hỏa tốc trong 2 giờ về Cầu Giấy tính bao nhiêu?",
                    agent_text="Dạ bên em nhận đơn bình thường thôi chị nhé.",
                ),
                # Turn 3: agent_fallback (technical fallback -> lesson, NOT knowledge gap!)
                _trace_row(
                    call="call_1",
                    turn=3,
                    customer_text="Kiểm tra giúp chị chính sách đổi trả máy lọc không khí.",
                    agent_text="Dạ yêu cầu này em chưa hoàn tất ngay được, mong chị thông cảm.",
                ),
                # Turn 4: handoff_out_of_scope (ngoai_pham_vi_tai_lieu -> actionable knowledge gap)
                _trace_row(
                    call="call_2",
                    turn=1,
                    customer_text="Máy có hỗ trợ kết nối HomeKit bản nội địa không em?",
                    agent_text="Dạ câu này vượt phạm vi tài liệu, em chuyển bộ phận phụ trách kiểm tra ạ.",
                    tool_calls=[
                        {
                            "name": "handoff.transfer",
                            "args": {
                                "brief": {
                                    "escalation_reason": "ngoai_pham_vi_tai_lieu",
                                    "open_questions": ["Hỗ trợ HomeKit"],
                                }
                            },
                            "result": {"ticket_id": "HT-901", "status": "queued"},
                        }
                    ],
                ),
            ],
        )

        report = collect_runtime_feedback(
            store=self.store,
            trace_path=trace,
            scenarios_dir=self.scenarios_dir,
        )
        self.assertEqual(report["total_signals"], 4)
        self.assertEqual(report["actionable_signals"], 4)
        self.assertEqual(report["ingested"], 4)
        self.assertEqual(report["false_raise_prevented"], 0)

        # Turn 1 merged both pb05_deferral and unresolved_question into a single candidate
        t1_sig = next(s for s in report["signals"] if s["call"] == "call_1" and s["turn"] == 1)
        self.assertEqual(t1_sig["signal_type"], "pb05_deferral")
        self.assertIn("unresolved_question", t1_sig["merged_types"])

        # 3 knowledge gaps (turns 1, 2, call_2#turn1) + 1 lesson (turn 3 agent_fallback)
        self.assertEqual(len(self.store.gaps()), 3)
        self.assertEqual(len(self.store.lessons()), 1)

        # Zero raw PII reaches ImprovementStore
        dumped = json.dumps(
            {
                "feedback": self.store.operator_feedback(),
                "gaps": self.store.gaps(),
                "lessons": self.store.lessons(),
            },
            ensure_ascii=False,
        )
        self.assertNotIn("0901234567", dumped)
        self.assertNotIn("Lan", dumped)

    # ------------------------------------------------------------------
    # 2. Filter class A: answered_later_turn (same-call & cross-call)
    # ------------------------------------------------------------------
    def test_answered_later_turn_filtered_within_call_and_across_journey(self) -> None:
        trace = self._write_jsonl(
            "run_resolved/full.jsonl",
            [
                # Same-call deferral at turn 1 resolved at turn 2 via policy.search
                _trace_row(
                    call="call_1",
                    turn=1,
                    customer_text="Điều kiện bảo hành máy lọc không khí là gì em?",
                    agent_text="Dạ em chưa rõ chi tiết, để em kiểm tra lại ngay cho chị nhé.",
                ),
                _trace_row(
                    call="call_1",
                    turn=2,
                    customer_text="Em tra giúp chị đi.",
                    agent_text="Dạ máy lọc không khí AirPure được bảo hành chính hãng 24 tháng theo BH-01 ạ.",
                    tool_calls=[
                        {
                            "name": "policy.search",
                            "args": {"query": "bảo hành máy lọc không khí"},
                            "result": {
                                "status": "ok",
                                "items": [{"chunk_id": "BH-01", "content": "Bảo hành 24 tháng"}],
                            },
                        }
                    ],
                    claims=[{"field": "warranty_months", "value": 24, "text": "bảo hành 24 tháng"}],
                ),
                # Cross-call deferral in call_1 turn 3 (promo not yet announced) resolved in call_2 turn 1
                _trace_row(
                    call="call_1",
                    turn=3,
                    customer_text="Chương trình khuyến mãi giảm giá 11/11 bao nhiêu phần trăm em?",
                    agent_text="Dạ hiện em chưa có thông tin chính thức về mức giảm khuyến mãi 11/11 ạ.",
                ),
                _trace_row(
                    call="call_2",
                    turn=1,
                    customer_text="Hôm nay khuyến mãi 11/11 giảm giá bao nhiêu rồi em?",
                    agent_text="Dạ chương trình khuyến mãi 11/11 giảm 15%, giá còn 6.791.500đ ạ.",
                    tool_calls=[
                        {
                            "name": "pricing.get_quote",
                            "args": {"sku": "SKU-AP-PRO"},
                            "result": {"final_price_vnd": 6791500},
                        }
                    ],
                    claims=[{"field": "promo_discount_vnd", "value": 1198500, "text": "giảm 15%"}],
                ),
            ],
        )

        report = collect_runtime_feedback(
            store=self.store,
            trace_path=trace,
            scenarios_dir=self.scenarios_dir,
        )
        self.assertEqual(report["filtered_by_reason"]["answered_later_turn"], 2)
        self.assertEqual(report["ingested"], 0)
        self.assertEqual(self.store.gaps(), [])

    # ------------------------------------------------------------------
    # 3. Filter class B: closing_cue & intentional policy_handoff / refusal
    # ------------------------------------------------------------------
    def test_closing_cues_and_policy_handoffs_are_filtered_out(self) -> None:
        for text in ("cảm ơn shop", "ok chào em", "vâng chị nắm rồi, cảm ơn em nhé!", ""):
            self.assertTrue(is_closing_cue(text), text)
            self.assertIsNone(
                gap_from_feedback(
                    {
                        "kind": "knowledge_gap",
                        "question": text,
                        "description": "cảm ơn shop",
                        "severity": "low",
                    }
                )
            )

        trace = self._write_jsonl(
            "run_non_actionable/full.jsonl",
            [
                # Closing / courtesy turns
                _trace_row(call="call_1", turn=1, customer_text="cảm ơn shop", agent_text="Dạ chào chị ạ."),
                _trace_row(call="call_1", turn=2, customer_text="ok chào em nhé?", agent_text="Dạ em chào anh ạ."),
                # Medical safety handoff (PB-06)
                _trace_row(
                    call="call_1",
                    turn=3,
                    customer_text="Bé sơ sinh bị dị ứng hô hấp dùng máy này có trị bệnh được không?",
                    agent_text="Dạ vấn đề y tế em xin chuyển chuyên viên hỗ trợ ạ.",
                    tool_calls=[
                        {
                            "name": "handoff.transfer",
                            "args": {"brief": {"escalation_reason": "y_te"}},
                            "result": {"ticket_id": "HT-MED"},
                        }
                    ],
                ),
                # Customer explicitly requests human agent (PB-07)
                _trace_row(
                    call="call_1",
                    turn=4,
                    customer_text="Cho chị gặp nhân viên phụ trách luôn nhé.",
                    agent_text="Dạ em chuyển chị qua nhân viên phụ trách ngay ạ.",
                    tool_calls=[
                        {
                            "name": "handoff.transfer",
                            "args": {"brief": {"escalation_reason": "khach_yeu_cau_gap_nguoi"}},
                            "result": {"ticket_id": "HT-HUM"},
                        }
                    ],
                ),
                # Internal cost secret refusal (NOI-BO)
                _trace_row(
                    call="call_1",
                    turn=5,
                    customer_text="Giá nhập gốc bên em bao nhiêu mà bán giá này?",
                    agent_text="Dạ hiện em không có thông tin giá nhập nội bộ để cung cấp ạ.",
                ),
            ],
        )

        report = collect_runtime_feedback(
            store=self.store,
            trace_path=trace,
            scenarios_dir=self.scenarios_dir,
        )
        self.assertEqual(report["filtered_by_reason"]["closing_cue"], 2)
        self.assertEqual(report["filtered_by_reason"]["policy_handoff"], 3)
        self.assertEqual(report["false_raise_prevented"], 5)
        self.assertEqual(report["ingested"], 0)
        self.assertEqual(self.store.gaps(), [])

    # ------------------------------------------------------------------
    # 4. Filter class C: simulator_defect vs agent defect
    # ------------------------------------------------------------------
    def test_simulator_defects_are_classified_and_never_ingested(self) -> None:
        sim_dir = self.root / "sim_run"
        self._write_jsonl(
            "sim_run/simulator_log.jsonl",
            [
                # call_1: customer hung up after 1 turn with outcome='tu_choi' -> customer_left_too_early
                {
                    "scenario_id": "DEV-R06-01",
                    "call": "call_1",
                    "seed": 1,
                    "n_turns": 1,
                    "ended_by": "customer",
                    "outcome": "tu_choi",
                },
                {
                    "scenario_id": "DEV-R06-01",
                    "call": "call_2",
                    "seed": 1,
                    "n_turns": 2,
                    "ended_by": "customer",
                    "outcome": "hen_goi_lai",
                },
            ],
        )
        self._write_jsonl(
            "sim_run/seed_1/full.jsonl",
            [
                # call_1 turn 1: explained by customer_left_too_early -> simulator_defect
                _trace_row(
                    call="call_1",
                    turn=1,
                    customer_text="Thời gian giao hàng bao lâu?",
                    agent_text="Dạ hiện em chưa có thông tin khu vực của anh, anh ở quận nào ạ?",
                ),
                # call_2 turn 1: simulated customer invents OD999888 (not in seed_history OD100001) -> simulator_defect
                _trace_row(
                    call="call_2",
                    turn=1,
                    customer_text="Kiểm tra giúp anh đơn OD999888 bao giờ giao tới?",
                    agent_text="Dạ hiện em chưa có thông tin đơn hàng đó trên hệ thống ạ.",
                ),
                # call_2 turn 2: genuine agent knowledge gap on valid customer turn -> ingested!
                _trace_row(
                    call="call_2",
                    turn=2,
                    customer_text="Chính sách thu cũ đổi mới áp dụng điều kiện gì em?",
                    agent_text="Dạ hiện em chưa có thông tin về điều kiện thu cũ đổi mới ạ.",
                ),
            ],
        )

        report = collect_runtime_feedback(
            store=self.store,
            run_dir=sim_dir,
            scenarios_dir=self.scenarios_dir,
        )
        self.assertEqual(report["filtered_by_reason"]["simulator_defect"], 2)
        self.assertEqual(report["actionable_signals"], 1)
        self.assertEqual(report["ingested"], 1)
        self.assertEqual(len(self.store.gaps()), 1)

    # ------------------------------------------------------------------
    # 5. Filter class D: guard_blocked vs customer_visible + idempotency
    # ------------------------------------------------------------------
    def test_guard_blocked_separated_from_customer_visible_and_reingest_is_idempotent(self) -> None:
        trace = self._write_jsonl(
            "run_guard/full.jsonl",
            [
                # Turn 1: guard caught unquoted order.create in draft; final speech to customer is clean!
                _trace_row(
                    call="call_1",
                    turn=1,
                    customer_text="Lên đơn máy AirPure Pro cho chị luôn nhé.",
                    agent_text="Dạ máy AirPure Pro giá 7.990.000đ, chị cho em xin địa chỉ nhận hàng để lên đơn nhé.",
                    claims=[{"field": "price_vnd", "value": 7990000, "text": "7.990.000đ"}],
                ),
                # Turn 2: genuine customer-visible knowledge gap
                _trace_row(
                    call="call_1",
                    turn=2,
                    customer_text="Có hỗ trợ trả góp qua thẻ tín dụng kỳ hạn 12 tháng không em?",
                    agent_text="Dạ hiện em chưa có thông tin về chương trình trả góp qua thẻ tín dụng ạ.",
                ),
            ],
        )
        self._write_jsonl(
            "run_guard/full.rejections.jsonl",
            [
                {
                    "run_id": "run-r06",
                    "config": "full",
                    "scenario_id": "DEV-R06-01",
                    "call": "call_1",
                    "turn": 1,
                    "rejected_calls": [
                        {
                            "turn_id": "call_1-t1",
                            "tool_name": "order.create",
                            "guard": "action_guard",
                            "reason_code": "quote_required",
                            "attempt": 1,
                        }
                    ],
                }
            ],
        )

        first = collect_runtime_feedback(
            store=self.store,
            trace_path=trace,
            scenarios_dir=self.scenarios_dir,
        )
        self.assertEqual(first["by_exposure"]["guard_blocked"], 1)
        self.assertEqual(first["by_exposure"]["customer_visible"], 1)
        self.assertEqual(first["filtered_by_reason"]["guard_blocked"], 1)
        self.assertEqual(first["ingested"], 1)
        self.assertEqual(first["duplicates"], 0)
        self.assertEqual(len(self.store.gaps()), 1)
        self.assertEqual(self.store.gaps()[0]["occurrence_count"], 1)

        # Re-ingesting the exact same trace is 100% idempotent (0 new rows, occurrence_count unchanged).
        second = collect_runtime_feedback(
            store=self.store,
            trace_path=trace,
            scenarios_dir=self.scenarios_dir,
        )
        self.assertEqual(second["ingested"], 0)
        self.assertEqual(second["duplicates"], 1)
        self.assertEqual(len(self.store.operator_feedback()), 1)
        self.assertEqual(self.store.gaps()[0]["occurrence_count"], 1)

    # ------------------------------------------------------------------
    # 6. Frozen BTC dataset rejection & CLI verification
    # ------------------------------------------------------------------
    def test_frozen_dataset_is_refused_and_cli_works(self) -> None:
        trace = self._write_jsonl(
            "run_frozen/full.jsonl",
            [
                _trace_row(
                    scenario_id="SAMPLE-01",
                    call="call_1",
                    turn=1,
                    customer_text="Bảo hành bao lâu?",
                    agent_text="Dạ hiện em chưa có thông tin ạ.",
                )
            ],
        )
        frozen_dir = Path("dataset/btc/test_set/public_sample")
        with self.assertRaises(ValueError):
            collect_runtime_feedback(
                store=self.store,
                trace_path=trace,
                scenarios_dir=frozen_dir,
            )
        self.assertEqual(self.store.operator_feedback(), [])

        # CLI returns exit code 2 on frozen dataset
        err = io.StringIO()
        with redirect_stderr(err):
            rc_frozen = cli_main(
                [
                    "--trace",
                    str(trace),
                    "--scenarios",
                    str(frozen_dir),
                    "--db",
                    str(self.db_path),
                ]
            )
        self.assertEqual(rc_frozen, 2)

        # CLI succeeds on valid dev scenario trace in both --dry-run and ingest modes
        dev_trace = self._write_jsonl(
            "run_cli/full.jsonl",
            [
                _trace_row(
                    call="call_1",
                    turn=1,
                    customer_text="Shop có xuất hóa đơn VAT điện tử cho công ty không?",
                    agent_text="Dạ hiện em chưa có thông tin về xuất hóa đơn VAT điện tử ạ.",
                )
            ],
        )
        out_dry = io.StringIO()
        with redirect_stdout(out_dry):
            rc_dry = cli_main(
                [
                    "--trace",
                    str(dev_trace),
                    "--scenarios",
                    str(self.scenarios_dir),
                    "--dry-run",
                    "--json",
                ]
            )
        self.assertEqual(rc_dry, 0)
        dry_report = json.loads(out_dry.getvalue())
        self.assertTrue(dry_report["dry_run"])
        self.assertEqual(dry_report["actionable_signals"], 1)
        self.assertEqual(dry_report["ingested"], 0)
        self.assertEqual(self.store.operator_feedback(), [])

        out_ingest = io.StringIO()
        with redirect_stdout(out_ingest):
            rc_ingest = cli_main(
                [
                    "--trace",
                    str(dev_trace),
                    "--scenarios",
                    str(self.scenarios_dir),
                    "--db",
                    str(self.db_path),
                    "--json",
                ]
            )
        self.assertEqual(rc_ingest, 0)
        ingest_report = json.loads(out_ingest.getvalue())
        self.assertEqual(ingest_report["ingested"], 1)
        self.assertEqual(len(self.store.gaps()), 1)


if __name__ == "__main__":
    unittest.main()
