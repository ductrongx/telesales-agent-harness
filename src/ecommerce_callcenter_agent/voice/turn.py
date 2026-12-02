"""When has the customer finished speaking? The rules around the acoustic models (design §7.2).

Silero VAD says whether there is speech and Smart Turn gives a probability that the turn is
complete. Both are blind to what was *said*, so two cheap lexical cues add to them:

* a transcript ending on a connective ("nhưng mà", "với lại", "để chị…") is **hold**: the
  customer is mid-thought, wait the longest;
* one ending on a sentence particle ("ạ", "nhé", "không") is **close**: the thought is complete.

``endpoint_wait_ms`` turns the three signals into how long to wait, after speech stopped,
before committing the turn. Pure functions; the pipeline feeds them.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Literal, Protocol

import numpy as np

from ecommerce_callcenter_agent.voice.barge_in import words
from ecommerce_callcenter_agent.voice.config import SttConfig, TurnConfig
from ecommerce_callcenter_agent.voice.stt import SttCancelled, SttResult, stable_prefix_words

LOGGER = logging.getLogger(__name__)

Signal = Literal["hold", "close", "neutral"]

#: Words a sentence does not end on: the customer is still building it.
_HANGING = frozenset({
    "nhưng", "mà", "và", "với", "lại", "thì", "là", "hay", "hoặc", "để", "vì", "nên", "còn",
    "rồi", "đã", "cái", "này", "kia", "nữa", "cũng", "chỉ", "tại", "do", "nếu", "khi", "lúc",
    "ờ", "ừm", "ừ", "à", "ơ", "thế", "tức", "như", "bởi", "cho", "của", "ở", "trong",
})
_HANGING_PHRASES = ("nhưng mà", "với lại", "à mà", "mà còn", "thế còn", "để xem", "để chị", "để anh", "để em")
#: Particles that close a Vietnamese sentence.
_CLOSING = frozenset({
    "ạ", "nhé", "nha", "nhá", "nhỉ", "hả", "không", "chưa", "đấy", "đó", "thôi", "vậy", "đi",
    "nè", "hen", "nghen", "hử", "chứ",
})


_VOCATIVES = frozenset({"em", "anh", "chị", "ơi", "bạn", "shop", "cô", "chú", "bác", "mình"})


def hold_signal(transcript: str) -> Signal:
    tokens = words(transcript)
    if not tokens:
        return "neutral"
    # A phrase that ends on a pronoun ("để chị") is judged on the sentence as spoken.
    if any(" ".join(tokens[-3:]).endswith(p) for p in _HANGING_PHRASES):
        return "hold"
    # "giá bao nhiêu vậy em": the particle is the last word that matters, the address after it is not.
    core = list(tokens)
    while len(core) > 1 and core[-1] in _VOCATIVES:
        core.pop()
    if core[-1] in _CLOSING:
        return "close"
    if core[-1] in _HANGING:
        return "hold"
    return "neutral"


def endpoint_wait_ms(signal: Signal, smart_turn: float | None, cfg: TurnConfig) -> int:
    """Silence to wait before committing, given the lexical signal and Smart Turn's probability.

    ``smart_turn`` is None when the model has not run yet (too little audio): treated as unsure.
    """
    fast, slow = cfg.commit_confident_ms, cfg.commit_max_ms
    if signal == "hold":
        return slow
    probability = 0.5 if smart_turn is None else smart_turn
    if signal == "close" and probability >= 0.3:
        return fast
    if probability >= cfg.smart_turn_threshold:
        return fast
    # Below the threshold: the less sure the model is, the longer the wait, up to the cap.
    unsure = 1.0 - probability / cfg.smart_turn_threshold
    return round(fast + unsure * (slow - fast))


# ---------------------------------------------------------------------------------------------
# The acoustic side: frames in, speech/partial/commit events out (design §7.1, §7.2).
# ---------------------------------------------------------------------------------------------

RATE = 16000
WINDOW = 512                      # Silero's window at 16 kHz (32 ms)
_PRE_ROLL_MS = 320                # audio kept from before speech was confirmed
_START_WINDOWS = 3                # ~100 ms of speech opens an utterance
_MIN_SPEECH_MS = 250              # shorter than this is a click or a cough, not a turn
_SPEECH_CONFIDENCE = 0.5
# Background talk (a TV, a street, a café) is speech to Silero. The caller speaks into the microphone, so
# they are much louder than anything behind them: a window counts as the caller's only if it is at least
# this fraction of their recent speech level (-9 dB). Without it a turn never ends in a noisy room.
_FOREGROUND_RATIO = 0.35
_LEVEL_DECAY = 0.98              # per 32 ms window: the reference level fades in ~1 s of no foreground speech


class VoiceActivity(Protocol):
    def confidence(self, window: np.ndarray) -> float:
        """Speech probability of one 512-sample int16 window."""

    def reset(self) -> None: ...


SmartTurnFn = Callable[[np.ndarray], Awaitable[float]]
TranscribeFn = Callable[..., Awaitable[Any]]
FinalTranscribeFn = Callable[[np.ndarray], Awaitable[SttResult]]


@dataclass(frozen=True)
class SpeechStart:
    at_ms: int


@dataclass(frozen=True)
class Partial:
    text: str
    stable_until: int        # leading words that two successive partials agree on
    generation: int
    at_ms: int


@dataclass(frozen=True)
class Commit:
    audio: np.ndarray        # float32, 16 kHz: the whole utterance, pre-roll included
    speech_end_ms: int       # stream time of the last speech window: t0 of TTFA
    endpoint_ms: int         # silence waited after it before committing
    text: str                # the latest partial, for hold/close decisions and the transcript line
    smart_turn: float | None
    final_result: asyncio.Task[SttResult | None] | None = None


@dataclass(frozen=True)
class Cue:
    """A short pause in a long utterance with Smart Turn saying "not done": a moment for a backchannel."""

    at_ms: int
    speech_ms: int
    smart_turn: float


@dataclass(frozen=True)
class Dropped:
    reason: str              # "too_short"


Event = SpeechStart | Partial | Commit | Cue | Dropped


class SileroActivity:
    """Silero VAD through Pipecat's bundled model. One per call: it carries recurrent state."""

    def __init__(self) -> None:
        from pipecat.audio.vad.silero import SileroVADAnalyzer

        self._analyzer = SileroVADAnalyzer(sample_rate=RATE)
        self._analyzer.set_sample_rate(RATE)        # the constructor argument alone leaves it unset

    def confidence(self, window: np.ndarray) -> float:
        return float(np.asarray(
            self._analyzer.voice_confidence(np.asarray(window, np.int16).tobytes())).reshape(-1)[0])

    def reset(self) -> None:
        self._analyzer._model.reset_states()


class SmartTurnV3:
    """Smart Turn v3 (multilingual, Vietnamese included): P(the speaker has finished) from the last 8 s."""

    def __init__(self, *, cpu_count: int = 1) -> None:
        from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3

        self._model = LocalSmartTurnAnalyzerV3(sample_rate=RATE, cpu_count=cpu_count)

    async def __call__(self, audio: np.ndarray) -> float:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(None, self._model._predict_endpoint, audio)
        return float(result["probability"])


@dataclass
class _Silence:
    """What is known about the current pause. Reset whenever speech resumes."""

    smart_turn: float | None = None
    smart_started: bool = False
    text_for_samples: int = -1          # length of the audio the latest partial covers
    cued: bool = False                  # a backchannel cue was already offered in this pause
    final_result: asyncio.Task[SttResult | None] | None = None


class TurnManager:
    """One call's incoming audio → ``SpeechStart`` / ``Partial`` / ``Commit`` events.

    Time is counted in samples, never read from a clock: the same code runs live (frames arrive
    in real time) and faster than real time (benchmarks, tests) with identical decisions. Model
    calls (partial STT, Smart Turn) run as background tasks so frames are never held up; their
    results join the next ``feed`` (or ``drain`` for offline runs).

    A pause of ``vad_min_silence_ms`` opens the end-of-turn check: Smart Turn is asked once and a
    fresh transcript is read for its last words; ``endpoint_wait_ms`` turns the pair into
    how long to wait. Silence beyond ``commit_max_ms`` commits whatever the models are doing.
    """

    def __init__(self, turn: TurnConfig, stt: SttConfig, vad: VoiceActivity, smart_turn: SmartTurnFn | None,
                 transcribe: TranscribeFn | None, *, call_id: str = "call", settle: bool = False,
                 final_transcribe: FinalTranscribeFn | None = None) -> None:
        self.turn, self.stt = turn, stt
        self.vad, self.smart_turn, self.transcribe = vad, smart_turn, transcribe
        self.final_transcribe = final_transcribe
        self.call_id = call_id
        #: Offline runs: wait for the model calls after every window, so they answer "instantly" in
        #: stream time. Live, they run alongside the audio and answer when they are done.
        self.settle = settle
        self._level = 0.0                           # recent RMS of the caller's speech (int16 units)
        self._total = 0                             # samples in the current utterance
        self._voiced = 0                            # of those, up to the last speech window
        self._carry = np.zeros(0, np.int16)         # samples not yet a whole VAD window
        self._carry_detect = np.zeros(0, np.int16)  # the same, as the VAD sees them
        self._pre = np.zeros(0, np.int16)           # rolling pre-roll while idle
        self._audio: list[np.ndarray] = []          # the current utterance (int16 windows)
        self._samples = 0                           # stream position, in samples
        self._speaking = False
        self._speech_run = 0                        # consecutive speech windows while idle
        self._speech_samples = 0                    # speech windows in this utterance, in samples
        self._last_voice = 0                        # stream position after the last speech window
        self._silence = _Silence()
        self._text = ""
        self._previous_text = ""
        self._generation = 0
        self._partial_at = 0                        # utterance length at the last partial request
        self._partial_task: asyncio.Task | None = None
        self._tasks: set[asyncio.Future] = set()
        self._ready: list[Event] = []

    # -- public ----------------------------------------------------------------------------

    @property
    def speaking(self) -> bool:
        return self._speaking

    @property
    def now_ms(self) -> int:
        return round(self._samples * 1000 / RATE)

    async def feed(self, pcm: np.ndarray, detect: np.ndarray | None = None) -> list[Event]:
        """16 kHz int16 samples of any length (a 20 ms frame is 320). Returns events that are due.

        ``pcm`` is what the models transcribe. ``detect``, if given, is the same samples after noise
        suppression (same length): the VAD and the loudness gate look at it, so background noise does not
        keep a turn open, while STT still hears the untouched audio (design §7.1).
        """
        pcm = np.asarray(pcm, np.int16).reshape(-1)
        if detect is None:
            detect = pcm
        else:
            detect = np.asarray(detect, np.int16).reshape(-1)
            if len(detect) != len(pcm):
                raise ValueError(f"detect has {len(detect)} samples, pcm {len(pcm)}")
        data = np.concatenate([self._carry, pcm])
        seen = np.concatenate([self._carry_detect, detect])
        whole = len(data) // WINDOW * WINDOW
        self._carry, self._carry_detect = data[whole:], seen[whole:]
        await asyncio.sleep(0)                       # let finished model calls report first
        for start in range(0, whole, WINDOW):
            self._window(data[start:start + WINDOW], seen[start:start + WINDOW])
            if self.settle and self._tasks:
                await asyncio.gather(*list(self._tasks), return_exceptions=True)
        out, self._ready = self._ready, []
        return out

    async def drain(self) -> list[Event]:
        """Wait for the background model calls and return what they produced (offline runs, tests)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)
        out, self._ready = self._ready, []
        return out

    def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        self._tasks.clear()

    # -- per window ------------------------------------------------------------------------

    def _window(self, window: np.ndarray, detect: np.ndarray) -> None:
        self._samples += WINDOW
        voiced = self._is_foreground_speech(detect)
        if not self._speaking:
            self._idle(window, voiced)
            return
        self._audio.append(window)
        self._total += WINDOW
        if voiced:
            if self._silence.final_result is not None:
                self._silence.final_result.cancel()
            self._speech_samples += WINDOW
            self._voiced = self._total
            self._last_voice = self._samples
            self._silence = _Silence()
            self._maybe_partial()
            return
        self._pause()

    def _is_foreground_speech(self, window: np.ndarray) -> bool:
        """VAD says speech *and* it is as loud as the caller has been (not talk in the background)."""
        if self.vad.confidence(window) < _SPEECH_CONFIDENCE:
            self._level *= _LEVEL_DECAY
            return False
        rms = float(np.sqrt(np.mean(window.astype(np.float32) ** 2)))
        if self._level and rms < _FOREGROUND_RATIO * self._level:
            self._level *= _LEVEL_DECAY
            return False
        self._level = max(rms, self._level * _LEVEL_DECAY)
        return True

    def _idle(self, window: np.ndarray, voiced: bool) -> None:
        keep = round(_PRE_ROLL_MS * RATE / 1000)
        self._pre = np.concatenate([self._pre, window])[-keep:]
        self._speech_run = self._speech_run + 1 if voiced else 0
        if self._speech_run < _START_WINDOWS:
            return
        self._speaking = True
        self._audio = [self._pre]
        self._total = self._voiced = len(self._pre)
        self._pre = np.zeros(0, np.int16)
        self._speech_samples = self._speech_run * WINDOW
        self._last_voice = self._samples
        self._silence = _Silence()
        self._text = self._previous_text = ""
        self._partial_at = 0
        self._ready.append(SpeechStart(at_ms=self.now_ms))

    def _pause(self) -> None:
        silent_ms = (self._samples - self._last_voice) * 1000 / RATE
        if silent_ms < self.turn.vad_min_silence_ms:
            self._maybe_partial()
            return
        if self._speech_samples * 1000 / RATE < _MIN_SPEECH_MS:
            self._ready.append(Dropped("too_short"))
            self._end_utterance()
            return
        pause = self._silence
        if self.final_transcribe is None:
            self._maybe_partial(force=True)
        elif pause.final_result is None:
            self._generation += 1
            if self._partial_task is not None:
                self._partial_task.cancel()
            pause.final_result = self._spawn(self._ask_final(self._utterance_audio()[:self._voiced], pause))
        if self.smart_turn is not None and not self._silence.smart_started:
            self._silence.smart_started = True
            self._spawn(self._ask_smart_turn(self._utterance_audio(), pause))
        speech_ms = self._speech_samples * 1000 / RATE
        if (not self._silence.cued and self._silence.smart_turn is not None
                and silent_ms <= self.turn.cue_max_pause_ms and speech_ms >= self.turn.cue_min_speech_ms
                and self._silence.smart_turn < self.turn.cue_max_smart_turn):
            self._silence.cued = True
            self._ready.append(Cue(at_ms=self.now_ms, speech_ms=round(speech_ms), smart_turn=self._silence.smart_turn))
        text_fresh = ((self.transcribe is None and self.final_transcribe is None)
                      or self._silence.text_for_samples == self._voiced)
        smart_ready = self.smart_turn is None or self._silence.smart_turn is not None
        if silent_ms >= self.turn.commit_max_ms:
            self._commit(silent_ms)
        elif text_fresh and smart_ready:
            wait = endpoint_wait_ms(hold_signal(self._text), self._silence.smart_turn, self.turn)
            if silent_ms >= wait:
                self._commit(silent_ms)

    # -- partial transcripts ---------------------------------------------------------------

    def _utterance_audio(self) -> np.ndarray:
        return np.concatenate(self._audio).astype(np.float32) / 32768.0

    def _maybe_partial(self, *, force: bool = False) -> None:
        """Ask for a transcript of the speech so far. Trailing silence adds nothing to decode, so
        only audio up to the last speech window counts, and a pause never re-asks."""
        if self.transcribe is None:
            return
        length = self._voiced
        if length == self._partial_at:
            return
        interval = self.stt.partial_interval_ms * RATE / 1000
        if not force and length - self._partial_at < interval:
            return
        self._partial_at = length
        self._generation += 1
        tail = round(self.stt.max_utterance_s * RATE)
        self._partial_task = self._spawn(
            self._ask_partial(self._utterance_audio()[:length][-tail:], self._generation, length))

    async def _ask_partial(self, audio: np.ndarray, generation: int, length: int) -> None:
        try:
            result = await self.transcribe(audio, call_id=self.call_id, final=False, generation=generation)
        except SttCancelled:
            return
        if not self._speaking or generation != self._generation:
            return                                   # a newer partial, or the turn is over
        self._accept_transcript(getattr(result, "text", str(result)).strip(), generation, length)

    def _accept_transcript(self, text: str, generation: int, length: int) -> None:
        self._previous_text, self._text = self._text, text
        if length == self._voiced:
            self._silence.text_for_samples = length
        self._ready.append(Partial(text=text, stable_until=stable_prefix_words(self._previous_text, text),
                                   generation=generation, at_ms=self.now_ms))

    async def _ask_final(self, audio: np.ndarray, pause: _Silence) -> SttResult | None:
        try:
            result = await self.final_transcribe(audio)
        except Exception:
            LOGGER.warning("Early final STT failed for %s; retrying after commit", self.call_id, exc_info=True)
            return None
        if self._silence is pause:
            self._accept_transcript(result.text.strip(), self._generation, len(audio))
        return result

    async def _ask_smart_turn(self, audio: np.ndarray, pause: _Silence) -> None:
        probability = await self.smart_turn(audio)
        if self._silence is pause:
            pause.smart_turn = probability

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # -- commit ----------------------------------------------------------------------------

    def _commit(self, silent_ms: float) -> None:
        final_result = self._silence.final_result
        audio = self._utterance_audio()
        if final_result is not None:
            audio = audio[:self._voiced]
        self._ready.append(Commit(
            audio=audio, speech_end_ms=round(self._last_voice * 1000 / RATE),
            endpoint_ms=round(silent_ms), text=self._text, smart_turn=self._silence.smart_turn,
            final_result=final_result))
        self._end_utterance()

    def _end_utterance(self) -> None:
        self._speaking = False
        self._speech_run = 0
        self._audio = []
        self._silence = _Silence()
        self._generation += 1                        # in-flight partials are now stale
        self.vad.reset()
