"""Consumer-visible TTS ordering, voice routing, and failed-output safety."""
import tempfile
import json
import sys
import types
from unittest.mock import patch
import unittest
from pathlib import Path

from dataset.genaration.tts.load_data import Dialogue, Turn, load_data
from dataset.genaration.tts.synthesizer import Synthesizer


class TTSTests(unittest.TestCase):
    def test_voice_routing_and_unknown_gender(self):
        male, female, agent = "giahuy", "maichi", "baotrang"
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
            sample_rate = 48000
            fail = False

            def synthesize(self, text, voice):
                if self.fail:
                    raise RuntimeError("inference failed")
                value = {"first.": 0.25, "second.": -0.5}[text]
                return np.full((1, 240), value, dtype=np.float32)

        model = Model()
        voice = "maichi"
        synth = Synthesizer(model, {"customer_female": voice, "agent_female": "baotrang"}, pause_ms=10)
        dialogue = Dialogue("S1", "f", "f", (Turn(1, "C", "first"), Turn(2, "A", "second")))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "S1.wav"
            synth.synthesize(dialogue, output, report=lambda *_: None)
            audio, rate = sf.read(output)
            self.assertEqual(rate, 48000)
            np.testing.assert_allclose(audio, np.concatenate((np.full(240, 0.25), np.zeros(480), np.full(240, -0.5))), atol=1 / 32768)
            original = output.read_bytes()
            model.fail = True
            with self.assertRaisesRegex(RuntimeError, "inference failed"):
                synth.synthesize(dialogue, output, report=lambda *_: None)
            self.assertEqual(output.read_bytes(), original)
            self.assertEqual(list(Path(directory).iterdir()), [output])

    def test_turn_labels_use_exact_sample_boundaries(self):
        import numpy as np

        class FakeSoundFile:
            def __init__(self, path, mode, samplerate, channels, subtype, format):
                self.path = Path(path)
                self.samplerate = samplerate
                self.frames = 0

            def __enter__(self):
                self.path.write_bytes(b"fake WAV")
                return self

            def __exit__(self, *_):
                return False

            def tell(self):
                return self.frames

            def write(self, samples):
                self.frames += len(samples)

        class Model:
            sample_rate = 1000

            def synthesize(self, text, voice):
                return np.full((1, 100), 0.25, dtype=np.float32)

        synth = Synthesizer(Model(), {"customer_female": "voice", "agent_female": "agent"}, pause_ms=300)
        dialogue = Dialogue("S1", "f", "f", (Turn(1, "C", "hello"), Turn(2, "A", "yes")))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "S1.wav"
            labels = Path(directory) / "S1.turns.json"
            chunking = types.ModuleType("zerotts.chunking")
            chunking.chunk_text = lambda text, max_chunk_sec: [text]
            chunking.clean_segment_punctuation = lambda text: text
            chunking.normalize_punctuation = lambda text: text
            with patch.dict(sys.modules, {"soundfile": types.SimpleNamespace(SoundFile=FakeSoundFile),
                                          "zerotts": types.ModuleType("zerotts"),
                                          "zerotts.chunking": chunking}):
                synth.synthesize(dialogue, output, report=lambda *_: None, turn_labels_output=labels)
            sidecar = json.loads(labels.read_text(encoding="utf-8"))
            rows = sidecar["turns"]
            self.assertEqual([(r["start"], r["end"]) for r in rows], [(0.0, 0.1), (0.4, 0.5)])
            self.assertEqual([r["speaker"] for r in rows], ["C", "A"])
            self.assertEqual([(r["start_frame"], r["end_frame"]) for r in rows],
                             [(0, 100), (400, 500)])
            self.assertEqual([r["voice_id"] for r in rows], ["voice", "agent"])
            self.assertEqual(sidecar["pause_ms"], 300)
            self.assertEqual(sidecar["total_frames"], 500)
            self.assertEqual(len(sidecar["audio_sha256"]), 64)

    def test_voice_collision_rejected_before_synthesis(self):
        synth = Synthesizer(None, {"customer_nam_female": "same-id",
                                   "agent_nam_female": "same-id"})
        dialogue = Dialogue("S1", "f", "f", (Turn(1, "C", "hello"), Turn(2, "A", "yes")), "nam")
        with self.assertRaisesRegex(ValueError, "same TTS voice"):
            synth.validate_distinct_voices(dialogue)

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
