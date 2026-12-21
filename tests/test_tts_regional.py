"""Regional customer routing and fixed agent voice policy."""
import json
import tempfile
import unittest
from pathlib import Path

from dataset.generation.tts.load_data import Dialogue, Turn, load_data
from dataset.generation.tts.synthesizer import Synthesizer


class RegionalTTSTests(unittest.TestCase):
    def test_all_customer_gender_region_combinations_route_exactly(self):
        voices = {f"customer_{region}_{gender}": f"{region}-{gender}"
                  for region in ("bac", "trung", "nam") for gender in ("male", "female")}
        voices["agent_nam_female"] = "fixed-agent"
        synth = Synthesizer(None, voices)
        self.assertTrue(synth.regional_mode)
        for region in ("bac", "trung", "nam"):
            for gender, name in (("m", "male"), ("f", "female")):
                dialogue = Dialogue("S", gender, "m", (), region)
                self.assertEqual(synth.voice_for(dialogue, "C"), f"{region}-{name}")
                self.assertEqual(synth.voice_for(dialogue, "A"), "fixed-agent")

    def test_regional_mode_never_falls_back_and_requires_region_and_mapping(self):
        synth = Synthesizer(None, {"customer_bac_male": "north", "male": "generic",
                                  "agent_nam_female": "agent"})
        with self.assertRaises(ValueError):
            synth.voice_for(Dialogue("S", "m", "f", (), "nam"), "C")
        with self.assertRaises(ValueError):
            synth.voice_for(Dialogue("S", "m", "f", ()), "C")

    def test_unknown_gender_override_uses_selected_regional_gender(self):
        synth = Synthesizer(None, {"customer_trung_female": "central-woman",
                                  "agent_nam_female": "agent"}, unknown_gender="f")
        self.assertEqual(synth.voice_for(Dialogue("S", "u", "m", (), "trung"), "C"), "central-woman")

    def test_agent_is_always_female_south_not_legacy_metadata(self):
        synth = Synthesizer(None, {"agent_nam_female": "fixed-agent", "customer_bac_male": "customer"})
        dialogue = Dialogue("S", "m", "m", (), "bac")
        self.assertEqual(synth.voice_for(dialogue, "A"), "fixed-agent")

    def test_generic_presets_remain_intentional_generic_mode(self):
        synth = Synthesizer(None, {"male": "generic-man", "agent_female": "agent"})
        self.assertFalse(synth.regional_mode)
        self.assertEqual(synth.voice_for(Dialogue("S", "m", "f", ()), "C"), "generic-man")

    def test_regional_mode_cannot_use_generic_agent_voice(self):
        with self.assertRaises(ValueError):
            Synthesizer(None, {"customer_bac_male": "customer", "agent_female": "generic-agent"})

    def test_mapping_typo_and_obsolete_male_agent_are_rejected(self):
        for key in ("customer_north_male", "agent_male"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                Synthesizer(None, {key: "voice"})

    def test_ground_truth_loader_preserves_customer_region(self):
        row = {"id": "S1", "customer_region": "trung", "customer_gender": "f",
               "agent_gender": "m", "turns": [{"idx": 1, "speaker": "C", "text": "Xin chào"}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ground_truth.json"
            path.write_text(json.dumps({"dialogues": [row]}), encoding="utf-8")
            dialogue = load_data(path)[0]
        self.assertEqual(dialogue.customer_region, "trung")
        synth = Synthesizer(None, {"customer_trung_female": "central-woman", "agent_nam_female": "agent"})
        self.assertEqual(synth.voice_for(dialogue, "C"), "central-woman")

    def test_loader_rejects_invalid_customer_region(self):
        row = {"id": "S1", "customer_region": "east", "customer_gender": "f",
               "agent_gender": "f", "turns": [{"idx": 1, "speaker": "C", "text": "Xin chào"}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ground_truth.json"
            path.write_text(json.dumps({"dialogues": [row]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_data(path)


if __name__ == "__main__":
    unittest.main()
