"""Offline upload orchestration; no sales graph, tools, session or memory writes."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
import re
from typing import BinaryIO

from ecommerce_callcenter_agent.audio.contracts import (
    ASRHypothesis, ASRMetadata, AudioMetadata, AudioProcessingResult, AudioResponse,
    AudioSegment, AudioTiming, AudioTranscription, AudioTurn,
)
from ecommerce_callcenter_agent.audio.corrections import DEFAULT_CORRECTIONS_PATH, ProductNameCorrector
from ecommerce_callcenter_agent.audio.diarization import (
    DiarizationConfig, DiarizationError, LocalDiarizer, align_words,
)
from ecommerce_callcenter_agent.audio.entities import aggregate_entities, project_entities
from ecommerce_callcenter_agent.audio.recognition import LocalRecognizer, RecognitionError
from ecommerce_callcenter_agent.audio.postprocess import postprocess_transcript
from ecommerce_callcenter_agent.audio.rules_v2 import format_normalized_money_v2
from ecommerce_callcenter_agent.audio.recording import RecordingTurn, prepare_recording
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.perception.audio_text import (
    _phone_digits, _phone_token, protect_audio_text,
)
_DIGIT_WORDS = "không|zero|oh|o|một|hai|ba|bốn|bon|năm|nam|sáu|sau|bảy|bay|tám|tam|chín|chin|[0-9]+"

_SPOKEN_NUMBER_RUN = re.compile(
    rf"(?<!\w)(?:(?:\+84|0084)[\s.-]*)?(?:{_DIGIT_WORDS})(?:[\s,.-]+(?:{_DIGIT_WORDS}))*(?!\w)", re.I
)
#: Compound-number / money magnitude markers that never occur in a phone number
#: read digit-by-digit. A run containing one of these is a spoken amount, not a
#: phone fragment, and must not be masked before the ITN layer.
_NUMBER_MARKER = re.compile(
    r"(?:trăm|mươi|mốt|lăm|linh|lẻ|nghìn|ngàn|triệu|tỷ|đồng|vnd|k)\b", re.I
)


def _protect_turn_number_runs(text: str, vault: PIIVault) -> str:
    """Hide long number-word fragments so phone numbers cannot leak across turns."""
    def protect(match: re.Match) -> str:
        raw = match.group().strip()
        # Normalize a complete phone before applying the fragment-only guard.
        # Grouping punctuation and +84 do not turn a valid phone into PRIVATE.
        if _phone_digits(raw) is not None:
            return _phone_token(raw, vault)
        # Preserve fully specified monetary groups, including a trailing
        # Vietnamese negation attached by Whisper; dotted spoken digits are
        # still fragments and must pass through the guard below.
        if re.fullmatch(r"[1-9]\d{0,2}(?:[.,]\d{3})+(?:\s+không)?", raw, re.I):
            return raw
        words = re.findall(r"\w+", raw)
        left = text[max(0, match.start() - 16):match.start()].lower()
        right = text[match.end():match.end() + 16].lower()
        # Whisper word tokens may format a spoken amount as grouped digits.
        if (re.fullmatch(r"[1-9]\d{0,2}(?:[.,]\d{3}){2,}", raw)
                and re.search(r"(?:giá(?: là)?|ngân sách|phí|tổng(?: COD)?)\s*$", left, re.I)):
            return raw
        if (3 <= len(words) < 9 and not _NUMBER_MARKER.search(raw)
                and not re.search(r"(?:ngày|tháng|năm)\s*$", left)
                and not re.match(r"\s*(?:đồng|nghìn|ngàn|triệu|tỷ|vnd)\b", right)):
            return vault.token(raw, "PRIVATE")
        return raw
    return _SPOKEN_NUMBER_RUN.sub(protect, text)


async def _wait_worker(function, *args):
    """Wait for native work to finish on cancellation before releasing its buffers."""
    worker = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        try:
            await worker
        except Exception:
            pass
        raise


def _join_word_texts(words: list[str]) -> str:
    """Preserve Whisper's token spacing, including attached numeric punctuation."""
    # Whisper words carry their original leading spaces; inserting separators
    # breaks numbers such as [" 6", ",890", ".000"]. Other adapters supply
    # standalone words instead, so retain space-joining for that representation.
    text = "".join(words) if any(word[:1].isspace() for word in words) else " ".join(words)
    return " ".join(text.split())


class AudioPipeline:
    def __init__(self, recognizer: LocalRecognizer, *, client, model: str = "fast",
                 corrections_path: Path = DEFAULT_CORRECTIONS_PATH,
                 diarization_config: DiarizationConfig | None = None,
                 diarizer: LocalDiarizer | None = None, extraction_batch_size: int = 12,
                 rules_profile: str = "legacy", enable_diarization: bool = True):
        if rules_profile not in {"legacy", "v2"}:
            raise ValueError("Unknown ASR rules profile")
        self.recognizer = recognizer
        self.rules_profile = rules_profile
        self.diarizer = (diarizer or LocalDiarizer(diarization_config)) if enable_diarization else None
        self.client = client
        self.model = model
        self.extraction_batch_size = extraction_batch_size
        self.corrector = ProductNameCorrector.from_json(corrections_path)

    async def transcribe(self, file: BinaryIO, metadata: AudioMetadata) -> AudioTranscription:
        """Run local ASR once; preserve origin word timing before lexical correction."""
        started = time.perf_counter()
        recognition = await _wait_worker(self.recognizer.transcribe, file)
        text = postprocess_transcript(recognition.text, corrector=self.corrector,
                                      profile=self.rules_profile)
        return AudioTranscription(recognition, text, time.perf_counter() - started)

    async def process(self, file: BinaryIO, metadata: AudioMetadata) -> AudioProcessingResult:
        """Return privacy-filtered response and trusted-local batch hypothesis."""
        return await self.perceive(await self.transcribe(file, metadata), metadata)

    async def perceive(self, transcript: AudioTranscription,
                       metadata: AudioMetadata) -> AudioProcessingResult:
        """Diarize origin timestamps, align words, then extract all turns in batches."""
        if self.diarizer is None:
            raise RuntimeError("Diarization is disabled for this ASR-only pipeline")
        recognition = transcript.recognition
        diarization_started = time.perf_counter()
        try:
            if recognition.audio is None:
                raise DiarizationError("Decoded audio buffer is unavailable for diarization")
            intervals = await _wait_worker(
                self.diarizer.diarize, recognition.audio, recognition.audio_sample_rate)
        except DiarizationError as exc:
            raise RecognitionError("diarization_unavailable" if "missing" in str(exc).lower() or "install" in str(exc).lower()
                                   else "diarization_failed", str(exc)) from None
        except Exception:
            raise RecognitionError("diarization_failed", "Local speaker diarization failed") from None
        diarization_seconds = time.perf_counter() - diarization_started

        alignment_started = time.perf_counter()
        if not recognition.words:
            raise RecognitionError("alignment_failed", "Word timestamps are unavailable for speaker alignment")
        aligned = align_words(recognition.words, intervals, recording_id=metadata.recording_id)
        if not aligned:
            raise RecognitionError("alignment_failed", "No timestamped words were available for speaker alignment")
        # One extraction turn per stable contiguous diarization turn. Speaker identity
        # remains separate from business role; no A/C or channel role is inferred.
        groups: list[dict] = []
        for word in aligned:
            if not groups or groups[-1]["turn_id"] != word.turn_id:
                groups.append({"turn_id": word.turn_id, "start": word.start, "end": word.end,
                               "speaker_id": word.speaker_id, "role": word.role, "words": []})
            group = groups[-1]
            group["end"] = max(group["end"], word.end)
            group["words"].append(word.text)
        alignment_seconds = time.perf_counter() - alignment_started
        vault = PIIVault()
        raw_turn_texts = {
            group["turn_id"]: postprocess_transcript(_join_word_texts(group["words"]),
                                                     corrector=self.corrector, profile=self.rules_profile)
            for group in groups
        }
        recording_turns = [RecordingTurn(
            turn_id=group["turn_id"],
            text=_protect_turn_number_runs(raw_turn_texts[group["turn_id"]], vault),
            speaker_id=group["speaker_id"], role=group["role"],
        ) for group in groups]

        prepared_at = time.perf_counter()
        try:
            prepared = await prepare_recording(
                recording_turns, metadata.recording_id, metadata.call_date,
                client=self.client, model=self.model, vault=vault,
                batch_size=self.extraction_batch_size,
            )
        except Exception:
            # Provider failures are mapped at the API boundary; don't expose model
            # exception text, which can contain prompt/source content.
            raise
        preparation_seconds = time.perf_counter() - prepared_at

        turns: list[AudioTurn] = []
        trusted_turns: list[dict] = []
        projected_turn_entities: list[dict[str, object]] = []
        for group, recording_turn in zip(groups, recording_turns):
            result = prepared.turns[recording_turn.turn_id]
            turns.append(AudioTurn(
                turn_id=recording_turn.turn_id, start=group["start"], end=group["end"],
                speaker_id=recording_turn.speaker_id, role=recording_turn.role,
                text=protect_audio_text(result.source_text, vault),
                normalized_text=(format_normalized_money_v2(result.canonical_text)
                                 if self.rules_profile == "v2" else result.canonical_text),
                perception=result.perception,
            ))
            per_turn_entities = project_entities(result.perception.entities, vault)
            projected_turn_entities.append(per_turn_entities)
            trusted_turns.append({
                "turn_id": recording_turn.turn_id, "start": group["start"], "end": group["end"],
                "speaker_id": recording_turn.speaker_id, "role": recording_turn.role,
                "text": raw_turn_texts[recording_turn.turn_id], "entities": per_turn_entities,
            })
        entities = aggregate_entities(projected_turn_entities)

        segments = [AudioSegment(start=group["start"], end=group["end"],
                                 speaker_id=group["speaker_id"], role=group["role"])
                    for group in groups]
        response = AudioResponse(
            recording_id=metadata.recording_id,
            text=protect_audio_text(recognition.text, vault),
            normalized_text=(format_normalized_money_v2(prepared.canonical_text)
                             if self.rules_profile == "v2" else prepared.canonical_text),
            perception=prepared.perception,
            segments=segments,
            turns=turns,
            asr=ASRMetadata(model=recognition.model, language=recognition.language,
                            duration_seconds=recognition.duration_seconds,
                            sample_rate=recognition.sample_rate),
            timing=AudioTiming(
                decode_seconds=recognition.decode_seconds, asr_seconds=recognition.asr_seconds,
                diarization_seconds=diarization_seconds, alignment_seconds=alignment_seconds,
                preparation_extraction_seconds=preparation_seconds,
                total_seconds=transcript.elapsed_seconds + diarization_seconds + alignment_seconds + preparation_seconds,
            ),
        )
        return AudioProcessingResult(response=response,
                                     hypothesis=ASRHypothesis(text=transcript.text, entities=entities,
                                                             turns=trusted_turns))
