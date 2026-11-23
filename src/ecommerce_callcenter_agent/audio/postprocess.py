"""Shared lexical ASR correction; business ITN belongs only to audio preparation."""
from ecommerce_callcenter_agent.audio.corrections import ProductNameCorrector, correct_asr_terms
from ecommerce_callcenter_agent.audio.rules_v2 import repair_lexical_v2


POSTPROCESSING_POLICY = (
    "Step 1: canonical-name to pronunciation-regex patterns, matched against original text "
    "with whole-word boundaries; leftmost-longest nonoverlapping corrections only, no cascading. "
    "No catalog lookup or fuzzy matching. Step 2: monetary/phone/calendar ITN only for system "
    "perception, never WER/CER."
)


def postprocess_transcript(text: str, *, corrector: ProductNameCorrector | None = None,
                           profile: str = "legacy") -> str:
    """Return pattern-corrected text before system ITN or scoring verbalization."""
    if profile == "legacy":
        return correct_asr_terms(text, corrector=corrector)
    if profile == "v2":
        return correct_asr_terms(repair_lexical_v2(text), corrector=corrector)
    raise ValueError("Unknown ASR rules profile")
