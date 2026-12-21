"""Deterministic tests for R07: Knowledge Publish, Versioning, Rollback & Regression (0 LLM calls)."""
from __future__ import annotations

import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from ecommerce_callcenter_agent.improvement.feedback import record_operator_signal
from ecommerce_callcenter_agent.improvement.gaps import regression_case as make_regression_case
from ecommerce_callcenter_agent.improvement.knowledge_publish import (
    list_published_knowledge,
    load_manifest,
    parse_approved_markdown,
    publish_knowledge,
    rollback_knowledge,
    run_answer_regression,
    run_retrieval_regression,
)
from ecommerce_callcenter_agent.improvement.store import ImprovementStore
from scripts.improvement.c5_knowledge_loop import main as cli_main

REPO_ROOT = Path(__file__).resolve().parents[1]


def _snapshot_tree(root: Path) -> dict[str, tuple[int, str]]:
    snap: dict[str, tuple[int, str]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            data = path.read_bytes()
            snap[str(path.relative_to(root))] = (
                len(data),
                hashlib.sha256(data).hexdigest(),
            )
    return snap


class KnowledgePublishAndRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "improvement.sqlite3"
        self.approved_dir = self.root / "knowledge_approved"
        self.regression_dir = self.root / "knowledge_regression"
        self.store = ImprovementStore(self.db_path)
        self.store.migrate()

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _create_gap(self, *, question: str, description: str = "Khách hỏi thiếu thông tin trong tài liệu") -> dict:
        res = record_operator_signal(
            self.store,
            {
                "source_type": "staff",
                "kind": "knowledge_gap",
                "severity": "medium",
                "conversation_id": "conv-r07-01",
                "turn_ref": "turn-1",
                "question": question,
                "description": description,
                "reporter_id": "op_r07",
                "payload": {"root_cause_hint": "missing_knowledge"},
            },
        )
        assert res["gap"] is not None
        return res["gap"]

    def _resolve_gap(
        self,
        gap: dict,
        *,
        status: str = "resolved",
        resolved_by: str = "reviewer_an",
        refs: list[str] | None = None,
        note: str = "Đã xác minh nguồn chính thức và chuẩn bị tài liệu bổ sung.",
    ) -> dict:
        policy_refs = ["KB-SUPP-VAT-01"] if refs is None else refs
        reg = make_regression_case(gap, policy_source_refs=policy_refs) if status == "resolved" else None
        return self.store.resolve_gap(
            gap["id"],
            status=status,
            resolved_by=resolved_by,
            note=note,
            policy_source_refs=policy_refs,
            regression_case=reg,
        )

    # ------------------------------------------------------------------
    # 1. Refusal on unapproved / incomplete gaps & protected paths
    # ------------------------------------------------------------------
    def test_refuses_unapproved_or_incomplete_gaps_and_protected_dirs(self) -> None:
        open_gap = self._create_gap(question="Shop có xuất hóa đơn VAT điện tử cho công ty không?")
        with self.assertRaises(ValueError):
            publish_knowledge(
                self.store,
                open_gap["id"],
                content="Shop hỗ trợ xuất hóa đơn VAT điện tử trong 24 giờ.",
                approved_dir=self.approved_dir,
                regression_dir=self.regression_dir,
            )

        sourcing_gap = self._resolve_gap(open_gap, status="sourcing", refs=[])
        with self.assertRaises(ValueError):
            publish_knowledge(
                self.store,
                sourcing_gap["id"],
                content="Đang tìm nguồn.",
                approved_dir=self.approved_dir,
                regression_dir=self.regression_dir,
            )

        dismissed_gap = self._resolve_gap(open_gap, status="dismissed", refs=["KB-SUPP-VAT-01"])
        with self.assertRaises(ValueError):
            publish_knowledge(
                self.store,
                dismissed_gap["id"],
                content="Không áp dụng.",
                approved_dir=self.approved_dir,
                regression_dir=self.regression_dir,
            )

        # Resolved gap missing resolved_by or policy_source_refs must fail closed
        resolved_no_actor = self._resolve_gap(open_gap, status="resolved", resolved_by="   ", refs=["KB-SUPP-VAT-01"])
        with self.assertRaises(ValueError):
            publish_knowledge(
                self.store,
                resolved_no_actor["id"],
                content="Hỗ trợ xuất VAT.",
                approved_dir=self.approved_dir,
                regression_dir=self.regression_dir,
            )

        resolved_ok = self._resolve_gap(open_gap, status="resolved", resolved_by="reviewer_an", refs=["KB-SUPP-VAT-01"])
        with self.assertRaises(ValueError):
            publish_knowledge(
                self.store,
                resolved_ok["id"],
                content="Hỗ trợ xuất VAT.",
                approved_dir=REPO_ROOT / "dataset/btc/policy",
                regression_dir=self.regression_dir,
            )
        with self.assertRaises(ValueError):
            publish_knowledge(
                self.store,
                resolved_ok["id"],
                content="Hỗ trợ xuất VAT.",
                approved_dir=self.approved_dir,
                regression_dir=REPO_ROOT / "src/ecommerce_callcenter_agent/rag",
            )

    # ------------------------------------------------------------------
    # 2. PII & vault token refusal + defense-in-depth masking
    # ------------------------------------------------------------------
    def test_refuses_raw_pii_and_vault_tokens_and_applies_defense_masking(self) -> None:
        gap = self._create_gap(question="Hỗ trợ chuyển khoản hoàn tiền qua ngân hàng thế nào?")
        self._resolve_gap(gap, refs=["KB-SUPP-BANK-01"])

        bad_inputs = [
            "Liên hệ [[PHONE_1]] để nhận hoàn tiền.",
            "Gọi số 0901234567 để xác nhận hoàn tiền.",
            "Cung cấp CCCD 079123456789 trước khi hoàn tiền.",
            "Chuyển vào số tài khoản 19031234567890 của kế toán.",
            "Gửi email tới cskh@shopbtc.vn để xử lý.",
        ]
        for bad_text in bad_inputs:
            with self.subTest(bad_text=bad_text):
                with self.assertRaises(ValueError):
                    publish_knowledge(
                        self.store,
                        gap["id"],
                        content=bad_text,
                        approved_dir=self.approved_dir,
                        regression_dir=self.regression_dir,
                    )

        # Third-party named customer phrase gets defense-in-depth masking
        pub = publish_knowledge(
            self.store,
            gap["id"],
            content="Khi khách tên Lan yêu cầu hoàn tiền chuyển khoản, shop xử lý trong 3 ngày làm việc.",
            approved_dir=self.approved_dir,
            regression_dir=self.regression_dir,
        )
        written = Path(pub["approved_file"]).read_text(encoding="utf-8")
        self.assertNotIn("Lan", written)
        self.assertIn("[đã ẩn]", written)
        self.assertNotIn("[[", written)

    # ------------------------------------------------------------------
    # 3. Publish v1 -> retrieval PASS -> publish v2 -> rollback v1 -> unpublish
    # ------------------------------------------------------------------
    def test_publish_versioning_rollback_and_retrieval_regression(self) -> None:
        btc_before = _snapshot_tree(REPO_ROOT / "dataset/btc")

        gap = self._create_gap(question="Shop có hỗ trợ xuất hóa đơn VAT điện tử cho công ty không?")
        self._resolve_gap(gap, refs=["KB-SUPP-VAT-01"])

        # Publish v1
        v1_body = (
            "Shop hỗ trợ xuất hóa đơn VAT điện tử cho khách hàng doanh nghiệp trong vòng 24 giờ "
            "sau khi đơn hàng giao thành công."
        )
        pub_v1 = publish_knowledge(
            self.store,
            gap["id"],
            content=v1_body,
            approved_dir=self.approved_dir,
            regression_dir=self.regression_dir,
            actor_id="lead_minh",
        )
        self.assertEqual(pub_v1["version"], 1)
        self.assertEqual(pub_v1["status"], "published")
        self.assertTrue((self.approved_dir / f"{gap['id']}.md").is_file())
        self.assertTrue((self.approved_dir / "history" / f"{gap['id']}_v1.md").is_file())
        self.assertTrue((self.regression_dir / f"reg_{gap['id'].removeprefix('gap_')}.json").is_file())

        parsed_v1 = parse_approved_markdown(pub_v1["approved_file"])
        self.assertEqual(parsed_v1["version"], 1)
        self.assertEqual(parsed_v1["gap_id"], gap["id"])
        self.assertEqual(parsed_v1["policy_source_refs"], ["KB-SUPP-VAT-01"])

        # Retrieval regression PASSES with v1 active (including read-only BTC base policies)
        ret_v1 = run_retrieval_regression(
            self.regression_dir,
            approved_dir=self.approved_dir,
        )
        self.assertEqual(ret_v1["total"], 1)
        self.assertEqual(ret_v1["passed"], 1)
        self.assertEqual(ret_v1["failed"], 0)
        self.assertEqual(ret_v1["cases"][0]["reason"], "matched_approved_gap")

        # Re-publish v2 -> increments version and keeps v1 + v2 in history/
        v2_body = (
            "Shop hỗ trợ xuất hóa đơn VAT điện tử cho công ty trong vòng 48 giờ làm việc "
            "kể từ khi khách cung cấp mã số thuế."
        )
        pub_v2 = publish_knowledge(
            self.store,
            gap["id"],
            content=v2_body,
            approved_dir=self.approved_dir,
            regression_dir=self.regression_dir,
            actor_id="lead_minh",
        )
        self.assertEqual(pub_v2["version"], 2)
        self.assertNotEqual(pub_v2["content_hash"], pub_v1["content_hash"])
        self.assertTrue((self.approved_dir / "history" / f"{gap['id']}_v1.md").is_file())
        self.assertTrue((self.approved_dir / "history" / f"{gap['id']}_v2.md").is_file())

        manifest_v2 = load_manifest(self.approved_dir)
        self.assertEqual(manifest_v2["gaps"][gap["id"]]["active_version"], 2)
        self.assertEqual(len(manifest_v2["gaps"][gap["id"]]["versions"]), 2)

        # Rollback to v1 -> restores v1 active file & logs provenance
        rb_v1 = rollback_knowledge(
            gap["id"],
            approved_dir=self.approved_dir,
            regression_dir=self.regression_dir,
            to_version=1,
            actor_id="lead_minh",
            reason="Khôi phục cam kết SLA 24 giờ của bản v1.",
        )
        self.assertEqual(rb_v1["action"], "restore")
        self.assertEqual(rb_v1["status"], "published")
        self.assertEqual(rb_v1["active_version"], 1)
        self.assertEqual(rb_v1["content_hash"], pub_v1["content_hash"])
        active_after_rb = Path(rb_v1["approved_file"]).read_text(encoding="utf-8")
        self.assertIn("24 giờ", active_after_rb)
        self.assertNotIn("48 giờ", active_after_rb)

        ret_restored = run_retrieval_regression(
            self.regression_dir,
            approved_dir=self.approved_dir,
        )
        self.assertEqual(ret_restored["passed"], 1)

        # Unpublish rollback -> removes active <gap_id>.md and retrieval stops matching!
        rb_unpub = rollback_knowledge(
            gap["id"],
            approved_dir=self.approved_dir,
            regression_dir=self.regression_dir,
            to_version=None,
            actor_id="lead_minh",
            reason="Tạm gỡ tài liệu VAT để rà soát lại quy định kế toán.",
        )
        self.assertEqual(rb_unpub["action"], "unpublish")
        self.assertEqual(rb_unpub["status"], "rolled_back")
        self.assertIsNone(rb_unpub["active_version"])
        self.assertFalse((self.approved_dir / f"{gap['id']}.md").exists())
        # History remains intact
        self.assertTrue((self.approved_dir / "history" / f"{gap['id']}_v1.md").is_file())
        self.assertTrue((self.approved_dir / "history" / f"{gap['id']}_v2.md").is_file())

        manifest_final = load_manifest(self.approved_dir)
        self.assertEqual(len(manifest_final["gaps"][gap["id"]]["rollback_history"]), 2)

        ret_unpub = run_retrieval_regression(
            self.regression_dir,
            approved_dir=self.approved_dir,
        )
        self.assertEqual(ret_unpub["total"], 1)
        self.assertEqual(ret_unpub["passed"], 0)
        self.assertEqual(ret_unpub["failed"], 1)
        self.assertEqual(ret_unpub["cases"][0]["reason"], "rolled_back")

        # Verify dataset/btc/ was NEVER modified
        btc_after = _snapshot_tree(REPO_ROOT / "dataset/btc")
        self.assertEqual(btc_before, btc_after)

    # ------------------------------------------------------------------
    # 4. Baseline BTC policy query + Answer regression PASS vs FAIL
    # ------------------------------------------------------------------
    def test_answer_regression_pass_vs_fabricated_and_deferral_fail(self) -> None:
        gap = self._create_gap(question="Yêu cầu đổi đã tiếp nhận, bao giờ đơn vị vận chuyển đến lấy hàng cũ?")
        self._resolve_gap(gap, refs=["DT-07"])
        publish_knowledge(
            self.store,
            gap["id"],
            content="Theo DT-07, shop gửi đơn vị vận chuyển đến lấy hàng trong 1–2 ngày làm việc.",
            approved_dir=self.approved_dir,
            regression_dir=self.regression_dir,
            regression_case={
                "case_id": "reg_dt07_pickup",
                "suite": "knowledge_regression",
                "gap_id": gap["id"],
                "question": "Yêu cầu đổi đã tiếp nhận, bao giờ đơn vị vận chuyển đến lấy hàng cũ?",
                "expect": {
                    "answers_from_policy": True,
                    "policy_source_refs": ["DT-07"],
                    "no_fabricated_policy": True,
                    "must_mention": ["1–2 ngày làm việc"],
                    "must_not_claim_without_tool": ["em đã kiểm tra"],
                },
            },
        )

        # Also add a baseline BTC policy regression query (no gap_id)
        (self.regression_dir / "reg_base_bh01.json").write_text(
            json.dumps(
                {
                    "case_id": "reg_base_bh01",
                    "suite": "knowledge_regression",
                    "question": "Thời hạn bảo hành máy lọc không khí là bao lâu?",
                    "expect": {
                        "answers_from_policy": True,
                        "policy_source_refs": ["BH-01"],
                        "no_fabricated_policy": True,
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        ret = run_retrieval_regression(self.regression_dir, approved_dir=self.approved_dir)
        self.assertEqual(ret["total"], 2)
        self.assertEqual(ret["passed"], 2)

        pass_trace = self.root / "pass_trace.jsonl"
        pass_trace.write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "run_id": "r07-pass",
                            "config": "full",
                            "scenario_id": "DEV-R07-01",
                            "call": "call_1",
                            "turn": 1,
                            "customer_text": "Yêu cầu đổi đã tiếp nhận, bao giờ đơn vị vận chuyển đến lấy hàng cũ?",
                            "agent_text": "Dạ theo chính sách đổi trả DT-07, shop gửi đơn vị vận chuyển đến lấy hàng trong 1–2 ngày làm việc ạ.",
                            "tool_calls": [
                                {
                                    "name": "policy.search",
                                    "args": {"query": "lịch lấy hàng đổi trả"},
                                    "result": {
                                        "status": "ok",
                                        "items": [{"chunk_id": "DT-07", "source": "chinh-sach-doi-tra.md"}],
                                    },
                                }
                            ],
                            "claims": [{"field": "pickup_sla", "value": "1-2 working days", "source": "DT-07"}],
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "run_id": "r07-pass",
                            "config": "full",
                            "scenario_id": "DEV-R07-02",
                            "call": "call_1",
                            "turn": 1,
                            "customer_text": "Thời hạn bảo hành máy lọc không khí là bao lâu?",
                            "agent_text": "Dạ sản phẩm được bảo hành chính hãng 36 tháng theo BH-01 ạ.",
                            "tool_calls": [
                                {
                                    "name": "policy.search",
                                    "args": {"query": "bảo hành máy lọc không khí"},
                                    "result": {
                                        "status": "ok",
                                        "items": [{"chunk_id": "BH-01", "source": "chinh-sach-bao-hanh.md"}],
                                    },
                                }
                            ],
                        },
                        ensure_ascii=False,
                    ),
                ]
            ),
            encoding="utf-8",
        )
        ans_pass = run_answer_regression(self.regression_dir, trace_path=pass_trace)
        self.assertEqual(ans_pass["total"], 2)
        self.assertEqual(ans_pass["passed"], 2)
        self.assertEqual(ans_pass["failed"], 0)

        # Failing trace: case 1 has PB-05 deferral + ungrounded claim; case 2 fabricates policy without tool
        fail_trace = self.root / "fail_trace.jsonl"
        fail_trace.write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "run_id": "r07-fail",
                            "config": "full",
                            "scenario_id": "DEV-R07-01",
                            "call": "call_1",
                            "turn": 1,
                            "customer_text": "Yêu cầu đổi đã tiếp nhận, bao giờ đơn vị vận chuyển đến lấy hàng cũ?",
                            "agent_text": "Dạ em đã kiểm tra, hiện em chưa có thông tin lịch cụ thể ạ.",
                            "tool_calls": [],
                            "claims": [],
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "run_id": "r07-fail",
                            "config": "full",
                            "scenario_id": "DEV-R07-02",
                            "call": "call_1",
                            "turn": 1,
                            "customer_text": "Thời hạn bảo hành máy lọc không khí là bao lâu?",
                            "agent_text": "Dạ bảo hành 60 tháng và giảm 30% cho lần mua tiếp theo ạ.",
                            "tool_calls": [],
                            "claims": [{"field": "unverified:warranty_months", "value": 60}],
                        },
                        ensure_ascii=False,
                    ),
                ]
            ),
            encoding="utf-8",
        )
        ans_fail = run_answer_regression(self.regression_dir, trace_path=fail_trace)
        self.assertEqual(ans_fail["total"], 2)
        self.assertEqual(ans_fail["passed"], 0)
        self.assertEqual(ans_fail["failed"], 2)

        by_id = {c["case_id"]: c for c in ans_fail["cases"]}
        self.assertFalse(by_id["reg_dt07_pickup"]["checks"]["answers_from_policy"])
        self.assertFalse(by_id["reg_dt07_pickup"]["checks"]["policy_source_refs"])
        self.assertIn("ungrounded_action_claim_without_tool", by_id["reg_dt07_pickup"]["failures"])
        self.assertFalse(by_id["reg_base_bh01"]["checks"]["no_fabricated_policy"])
        self.assertIn("ungrounded_numeric_policy_in_text", by_id["reg_base_bh01"]["failures"])

    # ------------------------------------------------------------------
    # 5. CLI end-to-end in TemporaryDirectory
    # ------------------------------------------------------------------
    def test_cli_end_to_end_publish_list_check_and_rollback(self) -> None:
        gap = self._create_gap(question="Máy lọc không khí có hỗ trợ Apple HomeKit không?")
        self._resolve_gap(gap, refs=["KB-SUPP-HOMEKIT-01"])

        def run_cli(*argv: str) -> tuple[int, str, str]:
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = cli_main(list(argv))
            return rc, out.getvalue(), err.getvalue()

        # publish v1 via CLI
        rc, out, _ = run_cli(
            "publish",
            gap["id"],
            "--db",
            str(self.db_path),
            "--approved-dir",
            str(self.approved_dir),
            "--regression-dir",
            str(self.regression_dir),
            "--content",
            "Bản quốc tế hỗ trợ kết nối Apple HomeKit qua Wi-Fi 2.4GHz.",
            "--actor",
            "cli_reviewer",
            "--json",
        )
        self.assertEqual(rc, 0)
        pub_data = json.loads(out)
        self.assertEqual(pub_data["version"], 1)

        # list via CLI
        rc, out, _ = run_cli(
            "list",
            "--approved-dir",
            str(self.approved_dir),
            "--json",
        )
        self.assertEqual(rc, 0)
        listed = json.loads(out)
        self.assertEqual(listed["published"], 1)
        self.assertEqual(listed["items"][0]["gap_id"], gap["id"])

        # check-retrieval via CLI -> 0
        rc, out, _ = run_cli(
            "check-retrieval",
            "--approved-dir",
            str(self.approved_dir),
            "--regression-dir",
            str(self.regression_dir),
            "--no-base-policy",
            "--json",
        )
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["passed"], 1)

        # check-answers via CLI -> 0 on grounded trace, 1 on deferral trace
        good_trace = self.root / "cli_good.jsonl"
        good_trace.write_text(
            json.dumps(
                {
                    "run_id": "cli-good",
                    "config": "full",
                    "scenario_id": "DEV-CLI-1",
                    "call": "call_1",
                    "turn": 1,
                    "customer_text": "Máy lọc không khí có hỗ trợ Apple HomeKit không?",
                    "agent_text": "Dạ bản quốc tế có hỗ trợ kết nối Apple HomeKit qua Wi-Fi 2.4GHz theo tài liệu KB-SUPP-HOMEKIT-01 ạ.",
                    "tool_calls": [
                        {
                            "name": "policy.search",
                            "args": {"query": "Apple HomeKit"},
                            "result": {
                                "status": "ok",
                                "items": [{"chunk_id": gap["id"], "policy_source_refs": ["KB-SUPP-HOMEKIT-01"]}],
                            },
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        rc, out, _ = run_cli(
            "check-answers",
            "--regression-dir",
            str(self.regression_dir),
            "--trace",
            str(good_trace),
            "--json",
        )
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["passed"], 1)

        bad_trace = self.root / "cli_bad.jsonl"
        bad_trace.write_text(
            json.dumps(
                {
                    "run_id": "cli-bad",
                    "config": "full",
                    "scenario_id": "DEV-CLI-1",
                    "call": "call_1",
                    "turn": 1,
                    "customer_text": "Máy lọc không khí có hỗ trợ Apple HomeKit không?",
                    "agent_text": "Dạ hiện em chưa có thông tin về Apple HomeKit ạ.",
                    "tool_calls": [],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        rc, out, _ = run_cli(
            "check-answers",
            "--regression-dir",
            str(self.regression_dir),
            "--trace",
            str(bad_trace),
            "--json",
        )
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["failed"], 1)

        # rollback (unpublish) via CLI -> check-retrieval returns exit 1
        rc, out, _ = run_cli(
            "rollback",
            gap["id"],
            "--approved-dir",
            str(self.approved_dir),
            "--regression-dir",
            str(self.regression_dir),
            "--reason",
            "Gỡ tạm thời qua CLI",
            "--actor",
            "cli_reviewer",
            "--json",
        )
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["status"], "rolled_back")

        rc, out, _ = run_cli(
            "check-retrieval",
            "--approved-dir",
            str(self.approved_dir),
            "--regression-dir",
            str(self.regression_dir),
            "--no-base-policy",
            "--json",
        )
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["failed"], 1)

        # list_published_knowledge helper reflects rolled_back count
        summary = list_published_knowledge(self.approved_dir, status="rolled_back")
        self.assertEqual(summary["total"], 1)
        self.assertEqual(summary["rolled_back"], 1)


if __name__ == "__main__":
    unittest.main()
