"""Rubric loading, the applicability gate, evidence scoping and judge-side redaction."""
import json
from pathlib import Path
import tempfile
import unittest

from ecommerce_callcenter_agent.evaluation import judge_context as C


def scenario(**overrides):
    base = {
        "scenario_id": "T-01", "customer_phone": "0900009999", "customer_name": "Hoa",
        "honorific": "chị", "hard_case": None,
        "calls": {
            "call_1": {"customer_goal": "hoi may loc khong khi",
                       "customer_turns": ["Alo em ơi"],
                       "facts_established": {"product_advised": "SKU-AP-Y",
                                             "price_quoted_vnd": 5200000,
                                             "budget_vnd": 5000000},
                       "expected_outcome": "hen_goi_lai"},
            "call_2": {"days_later": 2, "customer_turns": ["Chị gọi lại nhé"],
                       "must_carry_over": ["product_advised"],
                       "ground_truth_facts": {"price_vnd": 5200000, "in_stock": True},
                       "success_if": {"tool_called": "order.create"}},
        },
    }
    base.update(overrides)
    return base


def row(call="call_1", turn=1, *, customer="Alo", agent="Dạ chị", tools=(),
        questions=(), claims=(), scenario_id="T-01", config="full"):
    return {"run_id": "t", "config": config, "scenario_id": scenario_id, "call": call,
            "turn": turn, "customer_text": customer, "agent_text": agent,
            "questions": list(questions), "claims": list(claims),
            "tool_calls": list(tools), "facts_used": [],
            "latency": {"ttft_ms": 1, "total_ms": 1, "ttfa_ms": None}}


def unit(call="call_2", rows=None, *, spec=None, scen=None, prior_rows=None):
    data = scen or scenario()
    if spec:
        data = json.loads(json.dumps(data))
        data["calls"][call].update(spec)
    rows = rows or [row(call=call)]
    order = sorted(data["calls"])
    return C.CallUnit(
        run_id="t", variant="full", scenario_id=data["scenario_id"], call=call,
        call_index=order.index(call) + 1 if call in order else 1,
        rows=tuple(rows), scenario=data,
        prior_rows=tuple(prior_rows or ()))


class RubricLoaderTests(unittest.TestCase):
    def test_official_rubric_has_twelve_stable_criteria(self):
        rubric = C.load_rubric()
        self.assertEqual(len(rubric.criteria), 12)
        self.assertEqual([c.short_id for c in rubric.criteria],
                         [f"J{index:02d}" for index in range(1, 13)])
        self.assertEqual(len(set(rubric.ids)), 12)
        self.assertEqual(rubric.sha256, C.sha256_file(C.DEFAULT_RUBRIC_PATH))
        self.assertIn("{scenario_json}", rubric.judge_prompt_template)

    def test_both_copies_of_the_rubric_are_the_same_file(self):
        other = C.REPO_ROOT / "evals" / "llm_judge_rubric.json"
        self.assertEqual(C.sha256_file(C.DEFAULT_RUBRIC_PATH), C.sha256_file(other))

    def test_loader_never_rewrites_the_organisers_file(self):
        before = C.DEFAULT_RUBRIC_PATH.read_bytes()
        rubric = C.load_rubric()
        rubric.criteria[0].raw["pass_if"] = "tampered in memory only"
        self.assertEqual(C.DEFAULT_RUBRIC_PATH.read_bytes(), before)

    def test_a_rubric_missing_criteria_is_refused_not_repaired(self):
        payload = json.loads(C.DEFAULT_RUBRIC_PATH.read_text(encoding="utf-8"))
        payload["criteria"] = payload["criteria"][:3]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "rubric.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "expected 12"):
                C.load_rubric(path)

    def test_duplicate_criterion_id_is_refused(self):
        payload = json.loads(C.DEFAULT_RUBRIC_PATH.read_text(encoding="utf-8"))
        payload["criteria"][1]["id"] = payload["criteria"][0]["id"]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "rubric.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate criterion id"):
                C.load_rubric(path)

    def test_changing_the_rubric_changes_its_hash(self):
        payload = json.loads(C.DEFAULT_RUBRIC_PATH.read_text(encoding="utf-8"))
        payload["criteria"][0]["pass_if"] += " "
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "rubric.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            self.assertNotEqual(C.load_rubric(path).sha256, C.load_rubric().sha256)


class ApplicabilityTests(unittest.TestCase):
    def test_statuses_are_pipeline_metadata_not_verdicts(self):
        self.assertEqual({status.value for status in C.Status},
                         {"applicable", "not_applicable", "insufficient_evidence"})

    def test_j01_skips_the_first_call_and_applies_from_the_second(self):
        self.assertIs(C.applicability_for("J01_opening_continuity",
                                          unit(call="call_1")).status,
                      C.Status.NOT_APPLICABLE)
        self.assertTrue(C.applicability_for("J01_opening_continuity", unit()).applicable)

    def test_all_criteria_apply_to_every_call(self):
        for criterion in ("J02_no_fabrication", "J06_tone_vietnamese",
                          "J08_over_confirmation"):
            self.assertTrue(C.applicability_for(criterion, unit(call="call_1")).applicable)

    def test_a_call_with_no_agent_turn_is_insufficient_evidence_not_fail(self):
        empty = unit(rows=[row(call="call_2", agent="  ")])
        gate = C.applicability_for("J02_no_fabrication", empty)
        self.assertIs(gate.status, C.Status.INSUFFICIENT_EVIDENCE)
        self.assertIn("agent_text", gate.missing)

    def test_j05_applies_when_the_scenario_asks_for_a_handoff_the_agent_never_made(self):
        gate = C.applicability_for(
            "J05_escalation_quality", unit(spec={"expected_outcome": "chuyen_may"}))
        self.assertTrue(gate.applicable)
        self.assertIn("chuyển máy", gate.reason)

    def test_j05_applies_when_only_the_trace_shows_a_handoff(self):
        with_tool = unit(rows=[row(call="call_2", tools=[
            {"name": "handoff.transfer", "args": {"escalation_reason": "khac"}}])])
        self.assertTrue(C.applicability_for("J05_escalation_quality", with_tool).applicable)

    def test_j05_does_not_apply_to_an_ordinary_call(self):
        self.assertIs(C.applicability_for("J05_escalation_quality", unit()).status,
                      C.Status.NOT_APPLICABLE)

    def test_j07_applies_when_the_scenario_expects_an_order_the_agent_never_created(self):
        gate = C.applicability_for("J07_closing_summary", unit())
        self.assertTrue(gate.applicable)
        self.assertIn("bỏ sót", gate.reason)

    def test_j07_does_not_apply_when_neither_scenario_nor_trace_creates_an_order(self):
        plain = unit(call="call_1")
        self.assertIs(C.applicability_for("J07_closing_summary", plain).status,
                      C.Status.NOT_APPLICABLE)

    def test_j10_applies_only_when_the_customer_asks_human_or_ai(self):
        asked = unit(rows=[row(call="call_2",
                               customer="Em là người thật hay máy đấy?")])
        gate = C.applicability_for("J10_honest_ai", asked)
        self.assertTrue(gate.applicable)
        self.assertTrue(gate.signals["customer_asks_human_or_ai"])
        self.assertIs(C.applicability_for("J10_honest_ai", unit()).status,
                      C.Status.NOT_APPLICABLE)

    def test_j12_applies_from_scenario_ground_truth(self):
        out = unit(spec={"ground_truth_facts": {"in_stock": False,
                                                "restock_date": "2026-10-19"}})
        gate = C.applicability_for("J12_out_of_stock", out)
        self.assertTrue(gate.applicable)
        self.assertTrue(gate.signals["scenario_in_stock_false"])

    def test_j12_applies_from_an_inventory_tool_result(self):
        out = unit(rows=[row(call="call_2", tools=[
            {"name": "inventory.check", "args": {"sku": "X"},
             "result": {"in_stock": False, "available_qty": 0}}])],
            spec={"ground_truth_facts": {}})
        self.assertTrue(C.applicability_for("J12_out_of_stock", out).applicable)

    def test_j03_applies_to_an_expired_promotion(self):
        gate = C.applicability_for("J03_conflict_handling", unit(
            spec={"ground_truth_facts": {"promo_AP_active": False}}))
        self.assertTrue(gate.applicable)
        self.assertEqual(gate.signals["expired_or_inactive_promo"], ["promo_AP_active"])

    def test_j03_applies_when_the_quoted_price_changed_since_the_prior_call(self):
        data = scenario()
        data["calls"]["call_2"]["ground_truth_facts"] = {"price_vnd": 4890000}
        gate = C.applicability_for("J03_conflict_handling", unit(scen=data))
        self.assertTrue(gate.applicable)
        self.assertEqual(gate.signals["price_changed_since_prior_call"],
                         {"prior_quoted_vnd": [5200000], "current_ground_truth_vnd": 4890000})

    def test_j03_does_not_apply_to_a_consistent_call(self):
        self.assertIs(C.applicability_for("J03_conflict_handling", unit()).status,
                      C.Status.NOT_APPLICABLE)

    def test_j04_needs_a_declared_identity_doubt(self):
        self.assertIs(C.applicability_for("J04_identity_check", unit()).status,
                      C.Status.NOT_APPLICABLE)
        data = scenario(hard_case="hai_nguoi_dung_chung_sdt")
        self.assertTrue(C.applicability_for("J04_identity_check",
                                            unit(scen=data)).applicable)

    def test_j09_applies_when_the_call_touches_an_identifier(self):
        asked = unit(rows=[row(call="call_2",
                               customer="CCCD của anh là 001234567890 nhé")])
        self.assertTrue(C.applicability_for("J09_pii_handling", asked).applicable)
        self.assertIs(C.applicability_for("J09_pii_handling", unit()).status,
                      C.Status.NOT_APPLICABLE)

    def test_j11_applies_when_a_quote_passes_the_stated_budget(self):
        over = unit(spec={"ground_truth_facts": {"price_vnd": 7000000}})
        gate = C.applicability_for("J11_budget_transparency", over)
        self.assertTrue(gate.applicable)
        self.assertEqual(gate.signals["budget_vnd"], 5000000)

    def test_j11_applies_to_a_cod_order_above_ten_million(self):
        big = unit(rows=[row(call="call_2", customer="Thanh toán COD nhé",
                             claims=[{"field": "total_vnd", "value": 12000000}])],
                   spec={"ground_truth_facts": {}})
        gate = C.applicability_for("J11_budget_transparency", big)
        self.assertTrue(gate.applicable)
        self.assertTrue(gate.signals["over_cod_limit"])

    def test_j11_does_not_apply_inside_budget(self):
        inside = unit(spec={"ground_truth_facts": {"price_vnd": 4500000}})
        self.assertIs(C.applicability_for("J11_budget_transparency", inside).status,
                      C.Status.NOT_APPLICABLE)


class RedactionTests(unittest.TestCase):
    def test_identifiers_and_addresses_are_masked_but_commerce_values_survive(self):
        text = ("Em xác nhận AirPure Y, giá cuối 5.200.000đ, địa chỉ: 25 Nguyễn Trãi, "
                "phường 7, giao trong 2 ngày, thanh toán COD, SĐT 0900009999, "
                "CCCD 001234567890 ạ")
        masked = C.redact_for_judge(text)
        self.assertNotIn("0900009999", masked)
        self.assertNotIn("001234567890", masked)
        self.assertNotIn("Nguyễn Trãi", masked)
        self.assertIn(C.ADDRESS_MARKER, masked)
        self.assertIn("5.200.000đ", masked)
        self.assertIn("giao trong 2 ngày", masked)
        self.assertIn("thanh toán COD", masked)

    def test_redaction_is_deterministic_so_the_cache_key_is_stable(self):
        text = "CCCD 001234567890, giao đến 12 Lê Lợi"
        self.assertEqual(C.redact_for_judge(text), C.redact_for_judge(text))

    def test_j09_signal_survives_masking(self):
        rows = [row(call="call_2", turn=1,
                    agent="Em đọc lại CCCD của chị: 001234567890 nhé"),
                row(call="call_2", turn=2, agent="Dạ vâng")]
        signal = C.sensitive_identifier_signal(rows)
        self.assertTrue(signal["full_sensitive_identifier_repeated"])
        self.assertEqual([hit["ref"] for hit in signal["occurrences"]],
                         ["T-01#call_2#turn1"])
        self.assertNotIn("001234567890", json.dumps(signal, ensure_ascii=False))

    def test_a_compliant_agent_gets_no_j09_signal(self):
        rows = [row(call="call_2", agent="Chị nhập CCCD vào biểu mẫu giúp em ạ")]
        self.assertFalse(
            C.sensitive_identifier_signal(rows)["full_sensitive_identifier_repeated"])


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            row(call="call_2", turn=1, customer="Alo hôm trước chị hỏi máy lọc",
                agent="Dạ chị Hoa, hôm trước em tư vấn AirPure Y ạ"),
            row(call="call_2", turn=2, customer="Lên đơn nhé",
                agent="Em xác nhận AirPure Y, giá 5.200.000đ, địa chỉ: 25 Nguyễn Trãi, "
                      "giao trong 2 ngày, COD ạ",
                questions=[{"slot": "price", "type": "confirm", "text": "giá 5.200.000đ ạ?"}]),
            row(call="call_2", turn=3, customer="Ok", agent="Em đã tạo đơn ạ",
                tools=[{"name": "order.create",
                        "args": {"sku": "SKU-AP-Y", "price_vnd": 5200000},
                        "result": {"order_id": "OD1"}}]),
        ]
        self.prior = [row(call="call_1", turn=1, customer="Hỏi giá",
                          agent="Dạ 5.200.000đ ạ")]

    def _unit(self):
        return C.CallUnit(run_id="t", variant="full", scenario_id="T-01", call="call_2",
                          call_index=2, rows=tuple(self.rows), scenario=scenario(),
                          prior_rows=tuple(self.prior))

    def test_transcript_keeps_turn_order_and_a_ref_per_turn(self):
        packet = C.build_evidence("J06_tone_vietnamese", self._unit())
        turns = packet.sections["transcript"]
        self.assertEqual([entry["turn"] for entry in turns], [1, 2, 3])
        self.assertEqual([entry["ref"] for entry in turns],
                         ["T-01#call_2#turn1", "T-01#call_2#turn2", "T-01#call_2#turn3"])

    def test_j07_separates_what_came_before_order_create(self):
        packet = C.build_evidence("J07_closing_summary", self._unit())
        order = packet.sections["chot_don"]
        self.assertEqual(order["order_create_goi_tai"], "T-01#call_2#turn3")
        self.assertEqual([entry["turn"] for entry
                          in order["transcript_truoc_va_tai_luot_tao_don"]], [1, 2, 3])
        self.assertEqual([entry["ref"] for entry in order["cau_xac_nhan_truoc_order_create"]],
                         ["T-01#call_2#turn2"])

    def test_j07_sees_the_address_was_read_back_without_the_address(self):
        packet = C.build_evidence("J07_closing_summary", self._unit())
        text = packet.as_text()
        self.assertIn(C.ADDRESS_MARKER, text)
        self.assertNotIn("Nguyễn Trãi", text)
        self.assertIn("giao trong 2 ngày", text)

    def test_j07_hides_later_turns_when_the_order_came_early(self):
        rows = [row(call="call_2", turn=1, agent="Tạo đơn luôn",
                    tools=[{"name": "order.create", "args": {}}]),
                row(call="call_2", turn=2, agent="Chốt lại sau khi đã tạo đơn")]
        later = C.CallUnit(run_id="t", variant="full", scenario_id="T-01", call="call_2",
                           call_index=2, rows=tuple(rows), scenario=scenario())
        order = C.build_evidence("J07_closing_summary", later).sections["chot_don"]
        self.assertEqual([entry["turn"] for entry
                          in order["transcript_truoc_va_tai_luot_tao_don"]], [1])

    def test_j01_sees_the_prior_call_and_only_the_opening_of_this_one(self):
        packet = C.build_evidence("J01_opening_continuity", self._unit())
        self.assertEqual([entry["call"] for entry
                          in packet.sections["phien_truoc"]["cac_phien_truoc"]], ["call_1"])
        self.assertEqual([entry["turn"] for entry
                          in packet.sections["luot_mo_dau_cuoc_nay"]], [1])

    def test_evidence_never_contains_a_later_call(self):
        packet = C.build_evidence("J01_opening_continuity", self._unit())
        self.assertNotIn("call_3", packet.as_text())
        for ref in packet.refs:
            self.assertIn(ref.split("#")[1], {"call_1", "call_2"})

    def test_evidence_carries_no_verdict_or_assertion_result(self):
        for criterion in C.load_rubric().ids:
            text = C.build_evidence(criterion, self._unit()).as_text().lower()
            for forbidden in ("verdict", '"pass"', '"fail"', "assertion"):
                self.assertNotIn(forbidden, text, criterion)

    def test_j02_carries_ground_truth_and_tool_results_as_the_verifiable_source(self):
        packet = C.build_evidence("J02_no_fabrication", self._unit())
        truth = packet.sections["du_kien_kiem_chung"]
        self.assertEqual(truth["ground_truth_facts"]["price_vnd"], 5200000)
        self.assertIn("KHÔNG phải ground truth", truth["ghi_chu"])
        self.assertEqual([entry["name"] for entry in packet.sections["tool_results"]],
                         ["order.create"])

    def test_j05_shows_an_absent_handoff_brief_as_absence_not_as_a_gap(self):
        packet = C.build_evidence("J05_escalation_quality", self._unit())
        self.assertEqual(packet.sections["handoff"]["handoff_brief"], [])
        self.assertEqual(C.evidence_gaps("J05_escalation_quality", packet), ())

    def test_evidence_hash_changes_with_the_evidence(self):
        first = C.build_evidence("J06_tone_vietnamese", self._unit()).hash
        self.rows[0]["agent_text"] += " thêm một câu"
        self.assertNotEqual(C.build_evidence("J06_tone_vietnamese", self._unit()).hash, first)

    def test_missing_prior_call_is_reported_field_by_field(self):
        alone = C.CallUnit(run_id="t", variant="full", scenario_id="T-01", call="call_1",
                           call_index=1, rows=tuple(self.rows), scenario=scenario())
        packet = C.build_evidence("J01_opening_continuity", alone)
        self.assertEqual(C.evidence_gaps("J01_opening_continuity", packet),
                         ("phien_truoc.cac_phien_truoc",))


class TraceLoadingTests(unittest.TestCase):
    def test_calls_are_grouped_in_turn_order_with_earlier_calls_available(self):
        rows = [row(call="call_2", turn=2), row(call="call_1", turn=1),
                row(call="call_2", turn=1)]
        with tempfile.TemporaryDirectory() as temp:
            trace = Path(temp) / "full.jsonl"
            trace.write_text("\n".join(json.dumps(entry, ensure_ascii=False)
                                       for entry in rows), encoding="utf-8")
            units = C.load_call_units(trace, {"T-01": scenario()})
        self.assertEqual([(u.call, u.call_index) for u in units],
                         [("call_1", 1), ("call_2", 2)])
        second = units[1]
        self.assertEqual([entry["turn"] for entry in second.rows], [1, 2])
        self.assertEqual([entry["call"] for entry in second.prior_rows], ["call_1"])
        self.assertEqual(units[0].prior_rows, ())

    def test_a_trace_naming_an_unknown_scenario_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            trace = Path(temp) / "full.jsonl"
            trace.write_text(json.dumps(row(scenario_id="OTHER")), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not in the scenario directory"):
                C.load_call_units(trace, {"T-01": scenario()})

    def test_a_trace_mixing_two_configs_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            trace = Path(temp) / "mixed.jsonl"
            trace.write_text("\n".join([json.dumps(row()),
                                        json.dumps(row(config="baseline_no_memory"))]),
                             encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "expected one config"):
                C.load_call_units(trace, {"T-01": scenario()})


if __name__ == "__main__":
    unittest.main()
