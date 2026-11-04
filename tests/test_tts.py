"""Consumer-visible TTS ordering, voice routing, and failed-output safety."""
import tempfile
import unittest
from pathlib import Path

from dataset.genaration.tts.load_data import Dialogue, Turn, load_data
from dataset.genaration.tts.synthesizer import Synthesizer, Voice


class TTSTests(unittest.TestCase):
    def test_reference_routing_and_unknown_gender(self):
        male = Voice(Path("male.wav"), "male reference")
        female = Voice(Path("female.wav"), "female reference")
        agent = Voice(Path("agent.wav"), "agent reference")
        synth = Synthesizer(None, {"male": male, "female": female, "agent_female": agent})
        dialogue = Dialogue("S1", "m", "f", ())
        self.assertEqual(synth.voice_for(dialogue, "C"), male)
        self.assertEqual(synth.voice_for(dialogue, "A"), agent)
        with self.assertRaisesRegex(ValueError, "unknown gender"):
            synth.voice_for(Dialogue("S2", "u", "f", ()), "C")

    def test_order_pause_and_failed_overwrite(self):
        import numpy as np
        import soundfile as sf

        class Model:
            target_sample_rate = 24000
            fail = False

            def infer(self, *, gen_text, **kwargs):
                if self.fail:
                    raise RuntimeError("inference failed")
                value = {"first": 0.25, "second": -0.5}[gen_text]
                return np.full(240, value, dtype=np.float32), 24000, None

        model = Model()
        voice = Voice(Path("reference.wav"), "reference")
        synth = Synthesizer(model, {"female": voice}, pause_ms=10)
        dialogue = Dialogue("S1", "f", "f", (Turn(1, "C", "first"), Turn(2, "A", "second")))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "S1.wav"
            synth.synthesize(dialogue, output, report=lambda *_: None)
            audio, rate = sf.read(output)
            self.assertEqual(rate, 24000)
            np.testing.assert_allclose(audio, np.concatenate((np.full(240, 0.25), np.zeros(240), np.full(240, -0.5))), atol=1 / 32768)
            original = output.read_bytes()
            model.fail = True
            with self.assertRaisesRegex(RuntimeError, "inference failed"):
                synth.synthesize(dialogue, output, report=lambda *_: None)
            self.assertEqual(output.read_bytes(), original)
            self.assertEqual(list(Path(directory).iterdir()), [output])

    def test_selection_and_path_traversal(self):
        import json
        row = {"id": "S1", "customer_gender": "m", "agent_gender": "f", "turns": [{"idx": 1, "speaker": "C", "text": "Xin chào"}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ground_truth.json"
            path.write_text(json.dumps({"dialogues": [row]}), encoding="utf-8")
            self.assertEqual(load_data(path, ["S1"])[0].turns[0].text, "Xin chào")
            with self.assertRaisesRegex(ValueError, "Unknown dialogue"):
                load_data(path, ["missing"])
            row["id"] = "../outside"
            path.write_text(json.dumps({"dialogues": [row]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Unsafe"):
                load_data(path)
