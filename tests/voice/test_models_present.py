"""When the audio endpoints are on: only if both models were installed by scripts/voice/setup_models.py."""
import dataclasses
import tempfile
import unittest
from pathlib import Path

from ecommerce_callcenter_agent.voice.config import load_voice_config
from ecommerce_callcenter_agent.voice.service import audio_models_present
from ecommerce_callcenter_agent.voice.stt import MODEL_FILES
from ecommerce_callcenter_agent.voice.tts import zerotts_installed


def put_stt(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in MODEL_FILES:
        (folder / name).write_bytes(b"x")


def put_tts(folder: Path) -> None:
    onnx = folder / "models--zeroweight-ai--ZeroTTS" / "snapshots" / "abc123" / "onnx"
    onnx.mkdir(parents=True)
    (onnx / "text_encoder.onnx").write_bytes(b"x")


class ModelsPresentTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        base = load_voice_config()
        self.config = dataclasses.replace(
            base, stt=dataclasses.replace(base.stt, model_dir=self.root / "asr"),
            tts=dataclasses.replace(base.tts, model_dir=self.root / "tts",
                                    checkpoint_dir=self.root / "int8"))

    def test_nothing_installed(self):
        self.assertFalse(zerotts_installed(self.root / "tts"))
        self.assertFalse(audio_models_present(self.config))

    def test_an_empty_model_folder_is_not_an_install(self):
        (self.root / "tts").mkdir()
        (self.root / "asr").mkdir()
        self.assertFalse(audio_models_present(self.config))

    def test_the_speech_model_alone_is_not_enough(self):
        put_tts(self.root / "tts")
        self.assertTrue(zerotts_installed(self.root / "tts"))
        self.assertFalse(audio_models_present(self.config))

    def test_the_recognizer_alone_is_not_enough(self):
        put_stt(self.root / "asr")
        self.assertFalse(audio_models_present(self.config))

    def test_a_recognizer_missing_one_file_is_not_enough(self):
        put_stt(self.root / "asr")
        put_tts(self.root / "tts")
        (self.root / "asr" / MODEL_FILES[0]).unlink()
        self.assertFalse(audio_models_present(self.config))

    def test_both_installed(self):
        put_stt(self.root / "asr")
        put_tts(self.root / "tts")
        self.assertTrue(audio_models_present(self.config))
        self.assertEqual(self.config.tts.model_source, self.config.tts.repo_id)

    def test_a_complete_local_checkpoint_can_run_without_the_hub_cache(self):
        put_stt(self.root / "asr")
        checkpoint = self.root / "int8"
        (checkpoint / "onnx").mkdir(parents=True)
        for name in ("config.json", "tokenizer.json", "null_voice_emb.npy", "onnx/text_encoder.onnx",
                     "onnx/prefix_step.onnx", "onnx/local_frame_decode.onnx"):
            (checkpoint / name).write_bytes(b"x")

        self.assertEqual(self.config.tts.model_source, checkpoint)
        self.assertTrue(audio_models_present(self.config))

        (checkpoint / "onnx/local_frame_decode.onnx").unlink()
        self.assertEqual(self.config.tts.model_source, self.config.tts.repo_id)
        self.assertFalse(audio_models_present(self.config))

    def test_the_token_table_is_the_repository_file_name(self):
        """hynt/Zipformer-30M-RNNT-6000h ships its token list as config.json; looking for tokens.txt broke a clean install."""
        self.assertIn("config.json", MODEL_FILES)
        self.assertNotIn("tokens.txt", MODEL_FILES)


if __name__ == "__main__":
    unittest.main()
