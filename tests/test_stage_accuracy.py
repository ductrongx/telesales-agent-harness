"""The stage-accuracy script's own logic (it is not run against a labelled set here)."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "stage_accuracy", ROOT / "scripts" / "dev" / "stage_accuracy.py")
module = importlib.util.module_from_spec(spec)
sys.modules["stage_accuracy"] = module
spec.loader.exec_module(module)


def row(turn_id, after, scenario="S1", phase="pre"):
    return json.dumps({"stage": "stage", "phase": phase, "turn_id": turn_id,
                       "scenario_id": scenario, "after": after})


class AccuracyTests(unittest.TestCase):
    def test_the_stage_after_the_pre_step_is_compared_with_the_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "capture.jsonl"
            trace.write_text("\n".join([
                row("call_1-t1", "S2"), row("call_1-t2", "S3"),
                row("call_1-t2", "S6", phase="post"),          # the post step is not the prompt's
                json.dumps({"stage": "skill", "turn_id": "call_1-t1"}),
            ]), encoding="utf-8")
            stages = module.load_stages(trace)
        self.assertEqual(stages, {("S1", "call_1", 1): "S2", ("S1", "call_1", 2): "S3"})
        labels = [{"scenario": "S1", "call": "call_1", "turn": 1, "stage": "S2"},
                  {"scenario": "S1", "call": "call_1", "turn": 2, "stage": "S4"},
                  {"scenario": "S1", "call": "call_1", "turn": 3, "stage": "S3"}]
        result = module.score(labels, stages)
        self.assertEqual((result["labelled"], result["matched"], result["no_trace_row"]), (3, 1, 1))
        self.assertEqual(result["accuracy"], 0.333)
        self.assertEqual(result["confusions"], [{"label": "S4", "computed": "S3", "count": 1}])

    def test_a_label_missing_a_field_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "labels.json"
            path.write_text(json.dumps([{"scenario": "S1", "call": "call_1", "turn": 1}]),
                            encoding="utf-8")
            with self.assertRaises(ValueError):
                module.load_labels(path)


if __name__ == "__main__":
    unittest.main()
