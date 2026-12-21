"""Synthesize ordered turns with ZeroTTS voice packs, then publish one WAV."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from .load_data import Dialogue

if TYPE_CHECKING:
    from zerotts.voices import Voice

class Synthesizer:
    _GENERIC_KEYS = {"male", "female", "customer_male", "customer_female", "agent_female"}
    _REGIONAL_KEYS = {
        f"customer_{region}_{gender}"
        for region in ("bac", "trung", "nam")
        for gender in ("male", "female")
    } | {"agent_nam_female"}

    def __init__(self, model, voices: dict[str, str | Voice], *,
                 pause_ms: int = 300, unknown_gender: str | None = None):
        invalid = set(voices) - self._GENERIC_KEYS - self._REGIONAL_KEYS
        if invalid:
            raise ValueError(f"invalid voice mapping key(s): {', '.join(sorted(invalid))}")
        if unknown_gender not in (None, "m", "f"):
            raise ValueError("unknown_gender must be m, f, or None")
        self.model = model
        self.voices = voices
        self.pause_ms = pause_ms
        self.unknown_gender = unknown_gender
        self.regional_mode = any(key.startswith("customer_bac_") or
                                 key.startswith("customer_trung_") or
                                 key.startswith("customer_nam_") for key in voices)
        if self.regional_mode and "agent_nam_female" not in voices:
            raise ValueError("Regional mode requires an agent_nam_female voice")

    def voice_for(self, dialogue: Dialogue, speaker: str) -> str | Voice:
        if speaker not in ("C", "A"):
            raise ValueError(f"{dialogue.id}: unknown speaker {speaker!r}")
        if speaker == "A":
            if "agent_nam_female" in self.voices:
                key = "agent_nam_female"
            else:
                key = "agent_female" if "agent_female" in self.voices else "female"
            if key not in self.voices:
                raise ValueError(f"{dialogue.id}: missing voice {key}")
            return self.voices[key]

        gender = dialogue.customer_gender
        if gender == "u":
            if self.unknown_gender is None:
                raise ValueError(f"{dialogue.id}: customer has unknown gender; configure generation.unknown_gender as m or f")
            gender = self.unknown_gender
        name = "male" if gender == "m" else "female"
        if self.regional_mode:
            if dialogue.customer_region is None:
                raise ValueError(f"{dialogue.id}: customer region is required in regional mode")
            key = f"customer_{dialogue.customer_region}_{name}"
        else:
            key = f"customer_{name}" if f"customer_{name}" in self.voices else name
        if key not in self.voices:
            raise ValueError(f"{dialogue.id}: missing voice {key}")
        return self.voices[key]

    def synthesize(self, dialogue: Dialogue, output: Path,
                   report: Callable[[str], None] = print) -> None:
        import numpy as np
        import soundfile as sf
        from zerotts.chunking import chunk_text, clean_segment_punctuation, normalize_punctuation

        # Validate every voice before spending inference time.
        voices = [self.voice_for(dialogue, turn.speaker) for turn in dialogue.turns]
        output.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(prefix=f".{dialogue.id}-", suffix=".wav", dir=output.parent)
        os.close(handle)
        try:
            with sf.SoundFile(temporary, mode="w", samplerate=self.model.sample_rate,
                              channels=1, subtype="PCM_16", format="WAV") as writer:
                for position, (turn, voice) in enumerate(zip(dialogue.turns, voices)):
                    report(f"{dialogue.id}: turn {turn.idx}/{len(dialogue.turns)} [{turn.speaker}]")
                    segments = [
                        clean_segment_punctuation(segment)
                        for segment in chunk_text(normalize_punctuation(turn.text), max_chunk_sec=15)
                    ]
                    if not segments or any(not segment for segment in segments):
                        raise ValueError(f"{dialogue.id} turn {turn.idx}: no speakable text")
                    for segment in segments:
                        audio = np.asarray(self.model.synthesize(segment, voice=voice), dtype=np.float32)
                        if audio.ndim != 2 or audio.shape[0] != 1 or not audio.size or not np.isfinite(audio).all():
                            raise ValueError(f"{dialogue.id} turn {turn.idx}: invalid mono audio")
                        if not np.any(audio):
                            raise ValueError(f"{dialogue.id} turn {turn.idx}: model produced silence")
                        writer.write(audio[0])
                    if position < len(dialogue.turns) - 1 and self.pause_ms:
                        writer.write(np.zeros(round(writer.samplerate * self.pause_ms / 1000), dtype=np.float32))
            os.replace(temporary, output)
        finally:
            Path(temporary).unlink(missing_ok=True)
