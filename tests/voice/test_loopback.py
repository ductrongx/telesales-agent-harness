"""The loopback harness and its report, with fake STT/TTS and a scripted agent (the plumbing, not the numbers)."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from tests.voice.quiet import quiet_config
from ecommerce_callcenter_agent.voice.loopback import CallScript, add_noise, run_suite
from ecommerce_callcenter_agent.voice.pipeline import AudioEngine
from ecommerce_callcenter_agent.voice.report import build, load_rows, markdown, percentile
from ecommerce_callcenter_agent.voice.service import VoiceService
from tests.voice.test_pipeline import FakeStt, FakeTts, FakeVad, RealtimeTestCase, Runtime


class ReportTests(unittest.TestCase):
    def rows(self, ttfas, **extra):
        return [{"scenario": "s", "call": "c1", "call_id": "call-1", "turn": i + 1, "region": "bac",
                 "condition": "clean", "server_ttfa_ms": v, "client_ttfa_ms": v + 40,
                 "server_ttfa_content_ms": v + 500, "brief_ms": 900, "concurrent": 2,
                 "voice": {"turn_commit_ms": 400, "stt_final_ms": 600, "first_sentence_kind": "filler"}, **extra}
                for i, v in enumerate(ttfas)]

    def test_nearest_rank_percentiles(self):
        self.assertEqual(percentile(list(range(1, 101)), 95), 95)
        self.assertEqual(percentile([5], 95), 5)
        self.assertIsNone(percentile([], 50))

    def test_warm_up_turns_are_left_out_and_the_target_is_judged_on_p95(self):
        report = build(self.rows([9000, 9000, 9000] + [1000] * 17 + [2400]), skip=3)
        self.assertEqual(report["turns_used"], 18)
        self.assertEqual(report["overall"]["ttfa_server"]["p95"], 2400)
        self.assertTrue(report["verdict"]["ttfa_ok"])
        self.assertTrue(build(self.rows([1000] * 3 + [2600] * 5), skip=3)["verdict"]["ttfa_ok"] is False)

    def test_few_turns_are_flagged_and_failed_turns_are_not_counted_as_fast(self):
        rows = self.rows([1000] * 6) + [{**self.rows([0])[0], "turn": 9, "error": "no_reply", "server_ttfa_ms": None}]
        report = build(rows, skip=3)
        self.assertEqual((report["turns_used"], report["failed"]), (3, 1))
        text = markdown(report)
        self.assertIn("< 100", text)
        self.assertIn("Call Brief", text)

    def test_noise_changes_the_clip_and_is_seeded(self):
        clip = (8000 * np.sin(2 * np.pi * 220 * np.arange(48000) / 48000)).astype(np.int16)
        first = add_noise(clip, np.random.default_rng(3), None)
        again = add_noise(clip, np.random.default_rng(3), None)
        self.assertTrue(np.array_equal(first, again))
        self.assertFalse(np.array_equal(first, clip))
        self.assertEqual(first.dtype, np.int16)

    def test_asr_wer_and_cer_are_scored_symmetrically_in_report(self):
        rows = self.rows(
            [1100, 1200],
            customer_text="SĐT 0901234567 giá 5tr",
            spoken_text="số điện thoại không chín không một, hai ba bốn, năm sáu bảy giá năm triệu",
            asr_raw_text="số điện thoại không chín không một hai ba bốn năm sáu bảy giá năm triệu",
        )
        report = build(rows, skip=0)
        self.assertEqual(report["asr"]["wer"], 0.0)
        self.assertEqual(report["asr"]["cer"], 0.0)
        self.assertIn("WER", markdown(report))
        self.assertIn("CER", markdown(report))


class LoopbackRunTests(RealtimeTestCase):
    async def test_two_calls_at_once_produce_rows_a_report_can_read(self):
        with tempfile.TemporaryDirectory() as temp:
            store = ChatStore(Path(temp) / "chat.sqlite3")
            store.migrate()
            engine = AudioEngine(stt=FakeStt(), tts=FakeTts(), smart_turn=None, vad_factory=FakeVad)
            voice = VoiceService(ChatService(store, Runtime()), quiet_config(), engine=engine)
            scripts = [CallScript("S1", "call-1", "2026-10-20", "0901234567", ["một", "hai", "ba"], "bac"),
                       CallScript("S2", "call-1", "2026-10-20", "0907654321", ["bốn", "năm", "sáu"], "nam")]
            try:
                rows = await run_suite(voice, engine.tts, scripts, Path(temp) / "out", concurrency=2,
                                       noise_ratio=0.5, seed=1)
            finally:
                await voice.aclose()
                store.close()
            self.assertEqual(len(rows), 6)
            self.assertFalse([r for r in rows if r.error], [r.error for r in rows])
            for row in rows:
                self.assertIsNotNone(row.server_ttfa_ms)
                self.assertIsNotNone(row.client_ttfa_ms)
                self.assertLess(row.server_ttfa_ms, 2500)
                self.assertEqual(row.concurrent, 2)
                self.assertIsNotNone(row.brief_ms)
                self.assertTrue(row.spoken_text)
                self.assertEqual(row.asr_raw_text, "cho chị hỏi giá")
                self.assertNotIn("asr_norm_text", json.loads(row.json()))
                self.assertIsNotNone(row.wer)
                self.assertIsNotNone(row.cer)
            self.assertEqual({r.condition for r in rows} <= {"clean", "noisy"}, True)
            saved = load_rows(Path(temp) / "out")
            self.assertEqual(len(saved), 6)
            self.assertEqual(json.loads((Path(temp) / "out" / "turns.jsonl").read_text("utf-8").splitlines()[0])["scenario"] in ("S1", "S2"), True)
            report = build(saved, skip=0)
            self.assertEqual(report["turns_used"], 6)
            self.assertIn("TTFA", markdown(report))

            import importlib.util
            spec = importlib.util.spec_from_file_location(
                "run_voice_eval", Path(__file__).resolve().parents[2] / "scripts" / "eval" / "run_voice_eval.py"
            )
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            rc = mod.main(["--report-only", "--out", str(Path(temp) / "out"), "--skip", "0"])
            self.assertEqual(rc, 0)
            self.assertTrue((Path(temp) / "out" / "report.json").is_file())
            self.assertTrue((Path(temp) / "out" / "report.md").is_file())


if __name__ == "__main__":
    unittest.main()
