"""Noise suppression for the *voice-activity path* (design §7.1).

Measured (scripts/voice/bench_asr.py, bench_turn.py): RNNoise makes PhoWhisper's WER worse on noisy audio
(13.6 % → 15.4 %), but without it a turn rarely ends in a room with background talk (50 % of turns never
committed). So the cleaned copy goes to the VAD only, and STT hears the original: ``TurnManager.feed(pcm,
detect=denoised)``.

RNNoise works on 10 ms frames of 48 kHz audio, which is what a browser sends over WebRTC, so it runs before
the downsample to 16 kHz. Streaming use feeds whatever arrives; completed frames come out, a partial frame
waits for the next call (``flush`` pads it). One :class:`Denoiser` per call: RNNoise keeps a recurrent state.
"""
from __future__ import annotations

import numpy as np

RATE = 48000
FRAME = 480  # 10 ms at 48 kHz


class Denoiser:
    """Streaming RNNoise on int16 mono audio at 48 kHz."""

    def __init__(self) -> None:
        from pyrnnoise import rnnoise

        self._rnnoise = rnnoise
        self._state = rnnoise.create()
        self._rest = np.zeros(0, np.int16)

    def process(self, samples: np.ndarray) -> np.ndarray:
        """Denoised samples for ``samples``. May return fewer than given: a trailing partial frame is held
        until the next call (feed multiples of 480, e.g. a 20 ms frame = 960, to keep input and output aligned)."""
        samples = np.asarray(samples, dtype=np.int16).reshape(-1)
        data = np.concatenate([self._rest, samples])
        whole = len(data) // FRAME * FRAME
        self._rest = data[whole:]
        out = [self._rnnoise.process_mono_frame(self._state, data[i:i + FRAME])[0]
               for i in range(0, whole, FRAME)]
        return np.concatenate(out) if out else np.zeros(0, np.int16)

    def flush(self) -> np.ndarray:
        """The held partial frame, padded with silence to a whole frame and denoised."""
        if not len(self._rest):
            return np.zeros(0, np.int16)
        held = len(self._rest)
        frame = np.pad(self._rest, (0, FRAME - held))
        self._rest = np.zeros(0, np.int16)
        return self._rnnoise.process_mono_frame(self._state, frame)[0][:held]

    def denoise(self, samples: np.ndarray) -> np.ndarray:
        """A whole signal in, a denoised signal of the same length out (offline use, benchmarks)."""
        out = np.concatenate([self.process(samples), self.flush()])
        return out[:len(np.asarray(samples).reshape(-1))]

    def close(self) -> None:
        if self._state is not None:
            self._rnnoise.destroy(self._state)
            self._state = None

    def __del__(self) -> None:  # pragma: no cover - interpreter shutdown order
        try:
            self.close()
        except Exception:  # noqa: BLE001
            pass


def denoise_16k(samples: np.ndarray) -> np.ndarray:
    """float32 audio at 16 kHz through the 48 kHz denoiser and back; same length and rate in and out."""
    samples = np.asarray(samples, dtype=np.float32)
    if not len(samples):
        return samples
    from scipy.signal import resample_poly

    up = resample_poly(samples, 3, 1)
    denoiser = Denoiser()
    try:
        pcm = np.clip(up * 32767, -32768, 32767).astype(np.int16)
        clean = denoiser.denoise(pcm).astype(np.float32) / 32767.0
    finally:
        denoiser.close()
    down = resample_poly(clean, 1, 3).astype(np.float32)
    if len(down) < len(samples):
        down = np.pad(down, (0, len(samples) - len(down)))
    return down[:len(samples)]
