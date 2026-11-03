"""Synthesize ordered turns with explicit reference voices, then publish one WAV."""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .load_data import Dialogue


@dataclass(frozen=True)
class Voice:
    audio: Path
    text: str


class Synthesizer:
    def __init__(self, model, voices: dict[str, Voice], *, speed: float = 1.0,
                 nfe_step: int = 32, pause_ms: int = 300, unknown_gender: str | None = None):
        self.model = model
        self.voices = voices
        self.speed = speed
        self.nfe_step = nfe_step
        self.pause_ms = pause_ms
        self.unknown_gender = unknown_gender

    def voice_for(self, dialogue: Dialogue, speaker: str) -> Voice:
        role = "customer" if speaker == "C" else "agent"
        gender = dialogue.customer_gender if speaker == "C" else dialogue.agent_gender
        if gender == "u":
            if self.unknown_gender is None:
                raise ValueError(f"{dialogue.id}: {role} has unknown gender; configure generation.unknown_gender as m or f")
            gender = self.unknown_gender
        name = "male" if gender == "m" else "female"
        key = f"{role}_{name}" if f"{role}_{name}" in self.voices else name
        if key not in self.voices:
            raise ValueError(f"{dialogue.id}: missing reference voice {key}")
        return self.voices[key]

    def synthesize(self, dialogue: Dialogue, output: Path,
                   report: Callable[[str], None] = print) -> None:
        import numpy as np
        import soundfile as sf

        # Validate every voice before spending inference time.
        voices = [self.voice_for(dialogue, turn.speaker) for turn in dialogue.turns]
        output.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(prefix=f".{dialogue.id}-", suffix=".wav", dir=output.parent)
        os.close(handle)
        try:
            with sf.SoundFile(temporary, mode="w", samplerate=self.model.target_sample_rate,
                              channels=1, subtype="PCM_16", format="WAV") as writer:
                for position, (turn, voice) in enumerate(zip(dialogue.turns, voices)):
                    report(f"{dialogue.id}: turn {turn.idx}/{len(dialogue.turns)} [{turn.speaker}]")
                    wav, sample_rate, _ = self.model.infer(
                        ref_file=str(voice.audio), ref_text=voice.text, gen_text=turn.text,
                        speed=self.speed, nfe_step=self.nfe_step, seed=None,
                        show_info=lambda *_: None,
                    )
                    audio = np.asarray(wav, dtype=np.float32)
                    if sample_rate != writer.samplerate or audio.ndim != 1 or not audio.size or not np.isfinite(audio).all():
                        raise ValueError(f"{dialogue.id} turn {turn.idx}: invalid audio or inconsistent sample rate")
                    if not np.any(audio):
                        raise ValueError(f"{dialogue.id} turn {turn.idx}: model produced silence")
                    writer.write(audio)
                    if position < len(dialogue.turns) - 1 and self.pause_ms:
                        writer.write(np.zeros(round(sample_rate * self.pause_ms / 1000), dtype=np.float32))
            os.replace(temporary, output)
        finally:
            Path(temporary).unlink(missing_ok=True)
