"""Shared lexical ASR correction; business ITN belongs only to audio preparation."""
from ecommerce_callcenter_agent.audio.corrections import ProductNameCorrector, correct_asr_terms


POSTPROCESSING_POLICY = (
    "Step 1: canonical-name to pronunciation-regex patterns, matched against original text "
    "with whole-word boundaries; leftmost-longest nonoverlapping corrections only, no cascading. "
    "No catalog lookup or fuzzy matching. Entity extraction uses this corrected text; WER/CER "
    "uses the corrected transcript with symmetric representation-only normalization. "
    "Step 2: monetary/phone/calendar ITN only for system perception, never WER/CER."
)


def postprocess_transcript(text: str, *, corrector: ProductNameCorrector | None = None) -> str:
    """Return pattern-corrected text before system ITN or scoring verbalization."""
    return correct_asr_terms(text, corrector=corrector)
