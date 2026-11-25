import importlib.util
import unittest
from pathlib import Path
spec = importlib.util.spec_from_file_location('asr_v2_baseline', Path('scripts/asr_v2_baseline.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
class BaselineTests(unittest.TestCase):
    def test_missing_hypothesis_counts_all_words(self):
        s = m.score('một hai ba', '')
        self.assertEqual((s['word_errors'], s['words']), (3, 3))
    def test_representation_normalization_is_symmetric(self):
        self.assertEqual(m.normalize_asr_text('GIÁ 2 triệu!'), m.normalize_asr_text('giá hai triệu'))
    def test_raw_scoring_retains_lexical_errors(self):
        self.assertEqual(m.score(m.basic('một hai'), m.basic('một ba'))['word_errors'], 1)
if __name__ == '__main__':
    unittest.main()
