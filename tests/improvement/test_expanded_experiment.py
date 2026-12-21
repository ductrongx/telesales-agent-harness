import unittest
from pathlib import Path

from scripts.improvement.c5_expanded_experiment import aggregate
from scripts.improvement.compare_c5_runs import FIXED_FIELDS, outcome_map
from scripts.improvement.summarize_c5_experiment import paired_cluster_interval
from ecommerce_callcenter_agent.evaluation.scenarios import plan_for
from ecommerce_callcenter_agent.evaluation.runner import evaluation_customer


class ExpandedExperimentTests(unittest.TestCase):
    def test_existing_shared_crm_scenario_keeps_main_fixture_setup(self):
        source = Path("dataset/generated/test_set/public")
        import json
        data = next(json.loads(p.read_text(encoding="utf-8")) for p in source.glob("*.json")
                    if json.loads(p.read_text(encoding="utf-8"))["scenario_id"] == "LBL-C034-J083")
        self.assertIsNone(evaluation_customer(plan_for(data)))

    def test_explicit_synthetic_development_customer_is_still_registered(self):
        import json
        path = Path("dataset/generated/dev_scenarios/c5_orders_confirm_20261116/scenarios/C5OK-007.json")
        plan = plan_for(json.loads(path.read_text(encoding="utf-8")))
        customer = evaluation_customer(plan)
        self.assertEqual(customer["customer_id"], "eval:C5OK-007")
        self.assertEqual(customer["phone"], plan.customer_phone)

    def test_failed_shard_cannot_be_published_as_a_completed_round(self):
        with self.assertRaisesRegex(ValueError, "shards failed"):
            aggregate(Path("unused"), "round0", {},
                      [{"exit_code": 1, "run": {"status": "failed"}}], 3)

    def test_mixed_runtime_sources_cannot_be_aggregated(self):
        base = {"status": "completed", "implementation_sha256": "code-a"}
        other = {**base, "implementation_sha256": "code-b"}
        results = [{"exit_code": 0, "run": item} for item in (base, other)]
        with self.assertRaisesRegex(ValueError, "implementation_sha256"):
            aggregate(Path("unused"), "round0", {}, results, 3)

    def test_round_comparison_pins_code_environment_and_parallelism(self):
        self.assertTrue({"implementation_sha256", "runtime_settings", "execution_settings"}
                        <= set(FIXED_FIELDS))

    def test_cluster_interval_keeps_multiple_calls_in_their_scenario(self):
        cases = [{"scenario_id": sid, "round0_pass": False, "round1_pass": True}
                 for sid in ("A", "A", "B")]
        result = paired_cluster_interval(cases, samples=100)
        self.assertEqual(result["clusters"], 2)
        self.assertEqual(result["scored_calls"], 3)
        self.assertEqual(result["tsr_delta_95pct_interval_points"], [100.0, 100.0])

    def test_unscored_calls_are_not_imputed_as_success(self):
        self.assertIsNone(paired_cluster_interval(
            [{"scenario_id": "A", "round0_pass": None, "round1_pass": True}], samples=100))

    def test_tsr_requires_all_scored_calls_in_a_scenario_to_pass(self):
        result = paired_cluster_interval([
            {"scenario_id": "A", "round0_pass": False, "round1_pass": True},
            {"scenario_id": "A", "round0_pass": False, "round1_pass": False}], samples=100)
        self.assertEqual(result["tsr_delta_95pct_interval_points"], [0.0, 0.0])
        self.assertEqual(result["round1_passed"], 0)
        self.assertEqual(result["scored_calls"], 2)

    def test_per_call_audit_preserves_official_prior_order_alias_context(self):
        scenarios = {"S": {"calls": {
            "call_1": {"success_if": {"tool_called": "order.create", "args_match": {"sku": "SKU"}}},
            "call_2": {"success_if": {"tool_called": "order.update", "args_match": {
                "order_id": "OLD_LITERAL", "action": "exchange_size"}}}}}}
        trace = {
            ("S", "call_1"): [{"tool_calls": [{"name": "order.create", "args": {"sku": "SKU"},
                                                "result": {"order_id": "OD600001"}}]}],
            ("S", "call_2"): [{"tool_calls": [{"name": "order.update", "args": {
                "order_id": "OD600001", "action": "exchange_size"}, "result": {"status": "updated"}}]}]}
        self.assertTrue(outcome_map(scenarios, trace)[("S", "call_2")]["passed"])


if __name__ == "__main__":
    unittest.main()
