# M2 voice streaming: implementation plan

Status: **PLAN ONLY** (23 November 2026). No microphone UI, WebSocket endpoint, runtime TTS, streaming ASR, or barge-in controller is implemented here. Targets below are design budgets, not measured results.

## 1. BTC scope and acceptance

The BTC amendment requires local ASR and offline recording processing for M1. M2 adds two-person diarization, near-real-time voice, TTFA p95 **≤ 2.5 s**, and a demo with **at least two concurrent sessions**. TTFA starts at the VAD end-of-speech event and ends when the first audio byte is *played*, not when TTS returns it. The M1 chat TTFT/total and offline ASR timing are different metrics. See `dataset/btc/DIEU-CHINH-DE.md`, `dataset/btc/GIAI-DAP-MENTOR.md`, and `dataset/btc/eval/huong-dan-do-latency.md`.

| Item | M1 mandatory | M2 mandatory for this plan | Enhancement |
| --- | --- | --- | --- |
| File upload, local ASR, WER/CER/entity | Yes | Reuse | — |
| Two-speaker diarization with labelled timing | — | Yes | Overlap-aware DER/JER if reference permits |
| Live microphone, audio response, barge-in | — | Yes | WebRTC transport |
| TTFA p95 ≤ 2.5 s, ≥2 live sessions | — | Yes | More sessions and GPU auto-scaling |
| Agent tools and memory | Existing text harness | Reuse with guarded commits | Rich live call brief |

## 2. Current system and reusable contracts

`src/ecommerce_callcenter_agent/audio/` handles offline upload through local `faster-whisper`, diarization, ITN and extraction. `api/audio.py` accepts completed files. `agent/runtime.py` and `chat/` process text; chat SSE streams text to the browser. `dataset/genaration/tts/` generates offline ZeroTTS WAVs with speaker labels. None of these endpoints carries live microphone frames or playback state. Reuse `AudioMetadata`, lexical/ITN rules, the entity schema, `AgentRuntime` and its tool/memory services; do not reuse the offline upload timeout as a live session lifetime.

## 3. Proposed flow

```mermaid
flowchart LR
  Mic[Microphone PCM] --> WS[WebSocket audio transport]
  WS --> VAD[VAD and utterance segmenter]
  VAD --> ASR[Streaming ASR and finalizer]
  ASR --> ITN[Lexical correction and ITN]
  ITN --> Agent[Agent runtime and guarded tool stream]
  Agent --> TTS[ZeroTTS stream or sentence chunks]
  TTS --> Queue[Ordered playback queue]
  Queue --> Speaker[Browser speaker]
  VAD --> Barge[Barge-in controller]
  Barge --> Agent
  Barge --> TTS
  Barge --> Queue
  Agent --> Memory[(Session memory)]
```

Choose **WebSocket over HTTPS/WSS** initially: bidirectional ordered events fit the existing FastAPI process and browser without a separate media server. HTTP streaming is awkward for simultaneous capture, response and interruption. WebRTC gives transport AEC, jitter handling and NAT support, but adds signaling and deployment complexity; evaluate it after a WSS prototype shows echo or network issues. Use browser AEC/noise suppression plus a server echo gate. WSS does not itself perform AEC.

## 4. Wire and lifecycle contract

- Client captures mono signed PCM16 at **16 kHz**, frames of **20 ms** (640 bytes). The transport rejects mismatched format, sequence gaps beyond a small reorder window, oversized frames and unbounded capture. Resample once at ingress if the browser cannot supply 16 kHz; record source and effective rate.
- `session_id` is server-generated and bound to authenticated user/tenant. `utterance_id` increments on confirmed customer speech; `generation_id` increments whenever an agent response starts or is invalidated. Every partial/final/transcript/response/audio event includes all three IDs and a monotonic sequence number. Reconnect uses a short-lived resume token and last acknowledged sequence; never replay already committed tool actions.
- Client → server: `session.start`, `audio.frame {seq, pcm}`, `audio.end`, `playback.ack {generation_id, chunk_seq, played_at}`, `session.close`. Server → client: `session.ready`, `vad.speech_start`, `vad.speech_end`, `asr.partial {revision,text}`, `asr.final {text,confidence}`, `agent.text_delta`, `tts.audio_chunk {chunk_seq, sample_rate, format}`, `agent.done`, `generation.cancelled`, `error`.
- `asr.partial` is UI-only and replaceable by a higher revision; only `asr.final` enters AgentRuntime and memory. Each final utterance is idempotent by `(session_id, utterance_id)`. Business ITN occurs after finalization; corrections to a partial never mutate committed state.
- TTS chunks carry contiguous `chunk_seq`; playback accepts only the current `generation_id`, buffers at most 1–2 s, acknowledges actual playback, and drops gaps/late chunks. Server output queues are bounded by frames and bytes. On pressure, pause upstream generation or cancel that generation; do not silently discard a final transcript.
- Apply the same PII masking, tenant isolation and source-evidence checks as offline extraction. Logs store IDs, state and timings but no raw PCM, phone, address, API key or transcript by default. Raw audio retention requires explicit consent and a retention policy.
- On disconnect, cancel capture/ASR/TTS/generation tasks, release per-session buffers and model stream state, and close tool clients. On reconnect, resume the committed text state; start a new utterance for incomplete audio. Set an idle timeout and absolute session cap.

## 5. ASR research and decision gate

The current `faster-whisper` API processes finite audio and supports VAD/decoder controls; repeatedly transcribing overlapping chunks is a **simulated** stream with revisable partials, not a persistent online decoder. Start with VAD utterances plus a short rolling preview window, a 200–300 ms overlap and deduplication at finalization; keep the existing Whisper-small checkpoint as quality baseline. Do not choose chunk length, VAD silence or decoder settings from the holdout. Compare on dev then validation for WER/CER, entity F1, missing first words, repetition, finalization latency and CPU/RAM at 1 and 2 sessions. Test an actual online engine only if the latency budget fails. [faster-whisper source](https://github.com/SYSTRAN/faster-whisper/blob/master/faster_whisper/transcribe.py); [sherpa-onnx streaming example](https://github.com/k2-fsa/sherpa-onnx/blob/master/python-api-examples/streaming_server.py).

Sherpa-ONNX has a stateful `OnlineRecognizer`, but a **Vietnamese-capable checkpoint must be identified and benchmarked** before selection. Existing offline diarization models are separate from live ASR. CPU int8 minimizes deployment cost, but 2 concurrent Whisper-small streams may exceed TTFA; measure real hardware and keep GPU as an option. An offline WER winner is not necessarily a live latency winner.

## 6. TTS research and fallback

The upstream ZeroTTS Python README currently documents `synthesize_stream(...)` yielding audio chunks, so **native streaming appears available upstream**. The repository's offline wrapper calls only `synthesize`; `zerotts` is absent from the current `.venv`, and the installed version/API has not been verified here. Pin a version, run a first-chunk latency and voice-consistency spike, then integrate native streaming if its semantics permit cancellation. [ZeroTTS upstream README](https://github.com/zeroweight-ai/ZeroTTS/blob/main/README.md).

If native streaming is unavailable or unstable in the pinned package, synthesize complete clauses/sentences in a worker and enqueue them in order. Clause chunking has a larger first-audio delay but simpler recovery. For either path, keep a single voice per session, crossfade only if measured necessary, preserve punctuation boundaries, cap playback queue, and fall back to text if TTS fails. Offline dataset voices currently collide for some customer/agent pairs; distinct voice packs are a prerequisite for a credible two-speaker demo.

## 7. Barge-in state machine and tool safety

`LISTENING → FINALIZING → THINKING → SPEAKING → INTERRUPTING → LISTENING`; `CLOSED` is terminal. While speaking, VAD runs on microphone input; require several consecutive speech frames and an echo similarity check against recently played audio to avoid self-triggering. On confirmed `speech_start`, timestamp detection, stop playback immediately, clear queued chunks, cancel TTS, cancel AgentRuntime generation, increment `generation_id`, and reject all late text/audio with the old ID. A lock/compare-and-swap around generation state prevents a late completion from reopening playback.

Memory stores only customer final utterances and agent content actually acknowledged as played (or explicit policy for partially played speech). Tool calls are classified before use: reads may be cancelled/retried; non-idempotent actions (`order.create`, update, callback) require an idempotency key and must either finish with a recorded result or be explicitly compensated. Barge-in never assumes an in-flight transaction was undone. A late tool result may update audited state but cannot emit old-generation speech. Test interruptions during LLM tokens, first TTS chunk, queued audio and a tool commit.

## 8. TTFA design budget

| Stage from VAD end of speech | Target p95 contribution (design) |
| --- | ---: |
| ASR finalization | 0.45 s |
| Agent first safe clause including context/tool decision | 1.10 s |
| TTS first audio | 0.55 s |
| Transport/playback buffer | 0.25 s |
| Margin | 0.15 s |
| **Total** | **2.50 s** |

VAD endpointing delay occurs **before** the BTC TTFA clock start, but must still be measured as user-perceived response delay. These are targets only; no voice TTFA has been measured. Log `speech_start`, VAD `speech_end`, ASR final, first safe token, first audio generated, first audio sent, `playback.ack`, and cancellation. Report p50/p95 with at least 100 measured turns after 3 warm-ups, plus failure rate and each stage's p95. Measure two concurrent sessions, not only an idle single session.

## 9. Resource isolation

Keep one shared immutable model instance per process where safe; use separate ASR decoder/stream state, VAD state, agent session, playback queue and generation fence per `session_id`. Bound admission to two sessions for the first milestone, with one waiting slot and explicit `busy` events. Do not let one session monopolize CPU or TTS; use fair worker queues and per-stage deadlines. Measure cold/warm model load, peak RAM, CPU utilization, throughput, p95 TTFA and cross-session leakage under overlapping speech. Benchmark CPU int8 first, then a single GPU instance if CPU cannot meet the target. Estimate model memory from actual process RSS, not checkpoint file size.

## 10. Implementation roadmap

Each milestone is a separate change set with tests and measured acceptance. Proposed paths may be adjusted to fit the existing contracts; no placeholder endpoint is added in P1.

| Milestone | Planned files and dependencies | Tasks, contract, tests, acceptance and risks |
| --- | --- | --- |
| **M2-1 Transport + VAD** | `api/voice.py`, `audio/live/transport.py`, `audio/live/vad.py`, browser mic component; FastAPI WebSocket + VAD package | Define versioned events and auth/session IDs; PCM framing, resample, bounded ingress, VAD speech events, disconnect cleanup. Tests: malformed frames, sequence gaps, echo/noise, reconnect, 2 sessions. Accept: stable speech boundaries and no leaked tasks. Risk: browser sample rate/AEC variation. Deliverable: live capture with VAD timeline. |
| **M2-2 Streaming ASR** | `audio/live/asr.py`, `audio/live/endpointing.py`, ASR config and eval scripts; pinned faster-whisper, optional online engine | Partial revision and final contract, overlap deduplication, decoder state, language/code-switch checks. Tests: initial clipping, silence, repeats, corrections, cancellation. Accept: validation WER/entity no worse than agreed limit and p95 finalization within budget. Risk: CPU RTF and false partials. Deliverable: timestamped final transcript. |
| **M2-3 Agent integration** | `audio/live/agent_bridge.py`, existing `agent/runtime.py`, chat stream adapter | Feed only finals, stream guarded safe clauses, session memory, idempotent tool actions, generation fence. Tests: duplicate final, tool race, PII, cross-session state. Accept: one final utterance yields at most one committed agent turn. Risk: tool latency. Deliverable: text voice-session harness. |
| **M2-4 Streaming TTS** | `audio/live/tts.py`, playback client; pinned ZeroTTS | Verify native stream API, voice selection, first-chunk timing, ordered sequence and sentence fallback. Tests: out-of-order chunks, voice consistency, TTS failure, cancel. Accept: audible first chunk and no old-generation playback. Risk: native cancellation behavior, voice-pack collision. Deliverable: voice response path. |
| **M2-5 Barge-in** | `audio/live/barge_in.py`, browser playback queue | Implement state machine, VAD trigger, echo gate, clear buffer, cancel, tool commit policy. Tests: repeated interruption, late token/audio, pending order.create. Accept: no late audio or duplicate tool effect. Risk: echo false positives. Deliverable: interruptible live dialogue. |
| **M2-6 Concurrency + benchmark** | `scripts/audio/benchmark_live.py`, fixtures, metrics | Load test 2 overlapping sessions, warm/cold runs, p50/p95 TTFA, stage latency, RSS/CPU, queue limits. Accept: ≥2 sessions and BTC TTFA p95 ≤2.5 s with documented hardware and failures. Risk: CPU contention. Deliverable: reproducible report. |
| **M2-7 Demo + report** | demo UI/docs, `docs/VOICE_M2_BENCHMARK.md` | Demo phone-like bilingual call, two participants, interruption, reconnect and tool action; freeze manifest/config. Tests: end-to-end acceptance and privacy review. Accept: independent replayable demo and metrics. Risk: network/device variability. Deliverable: video/demo script and final report. |

### Execution details and exit gates

**M2-1.** Add a versioned Pydantic event schema and a WebSocket endpoint under `api/voice.py`; keep offline `api/audio.py` intact. Depend on authenticated sessions and an agreed browser origin policy. The first client event must contain protocol version and requested PCM format; the server responds with a new `session_id`, accepted format and queue limits. `audio.frame.seq` must be monotonic and `audio.end` must flush pending VAD state. Unit tests use synthetic PCM frames; integration tests open two sockets, send malformed/oversized frames and disconnect mid-utterance. Exit only when bounded queues and cleanup are observable in metrics. AEC quality varies by device, so record browser capture settings with benchmark traces. Deliverable: capture/VAD timeline with no agent calls.

**M2-2.** Implement a per-session ASR adapter consuming VAD segments, returning `partial(revision,text)` and `final(text, word_times, language)`. Depend on M2-1 timestamps and the P1 frozen eval splits. Re-transcribe a bounded rolling window for partials; final text is immutable after emission. Resolve overlapping words by audio time and token agreement, never by GT. Run dev, validation and held-out text benchmarks separately. Exit only if no systematic first-word loss, latency fits the stage budget on two simultaneous sessions, and the model is revision-pinned. Deliverable: ASR adapter plus manifest and audio quality report.

**M2-3.** Introduce an agent bridge that accepts only `(session_id, utterance_id, final_text, call_date)` and yields `(generation_id, safe_text_chunk, tool_event)`; bind each session to its own memory scope. Depend on M2-2 finals and existing agent runtime's cancellation semantics. A repeated utterance ID returns the prior committed result, not a second tool call. The bridge gates text until safety and tool state allow it to be spoken. Tests inject duplicate finals, slow tools, cancellation at each await, and two tenants with identical utterance IDs. Exit when no duplicate business transaction or cross-session memory read occurs. Deliverable: text-only live harness.

**M2-4.** Pin ZeroTTS source and weights, test `synthesize_stream` in an isolated spike, and define a `TTSChunk(generation_id, chunk_seq, pcm, sample_rate, final)` interface. Depend on M2-3 safe clauses and a distinct voice pack. Limit first clause length and never start TTS from speculative LLM tokens. Native chunks and sentence fallback must share the same interface. Tests measure first chunk, order, voice identity, malformed output, cancellation and replay rejection. Exit when the first audio chunk can be acknowledged as played within its allocated budget on two sessions. Deliverable: streaming/chunked speech path and timing logs.

**M2-5.** Add a generation state object with atomic compare-and-swap transitions. Depend on M2-1 VAD, M2-3 cancellation and M2-4 playback acknowledgments. `speech_start` during SPEAKING creates a new generation fence before cancellation awaits; all pending emitters check the fence immediately before enqueue. The client clears audio already queued locally and sends an ACK with the last sample actually played. Tests interleave VAD events, old TTS chunks, LLM tokens and tool completions deterministically. Exit when repeated interruption yields zero old-generation audio after the clear ACK and no lost committed customer turn. Deliverable: interruptible conversation trace.

**M2-6.** Add a load harness that synthesizes two independent client streams with fixed audio timing and captures server/client clocks. Depend on all prior milestones. Report admission, queue wait, VAD endpoint delay, ASR finalization, agent first safe clause, TTS first chunk, network transfer, playback ACK, TTFA and failure coverage. Use a monotonic clock and record hardware, process RSS, model revisions, provider alias and input hashes. Exit only if the BTC TTFA p95 target holds for at least 100 measured turns with two overlapping sessions and no hidden failures. Deliverable: immutable benchmark run directory.

**M2-7.** Build the browser demo around the tested protocol. Depend on M2-6 passing or clearly disclose failed thresholds. Show current speech state, partial versus final transcript, audible playback and an interruption indicator without exposing private raw audio. Run the acceptance matrix below in a fresh session and archive exact commands, config and trace redaction policy. Exit when another developer can reproduce the demo and its measured limits. Deliverable: demo script, recordings with consent, and final M2 report.

## 11. Hardware, cost and acceptance matrix

CPU avoids GPU hosting but may require short utterances, quantization and careful model sharing. GPU improves inference latency at equipment cost; both still need model warm-up and provider latency measurement. Keep local ASR; LLM provider cost is per generated/consumed token and must be logged per conversation without recording secrets. The critical bottlenecks to measure are ASR finalization, agent/tool first safe clause, TTS first chunk, and playback acknowledgment.

Acceptance tests: (1) full spoken task completion; (2) interruption during playback and again immediately after; (3) reconnect during finalization; (4) speaker echo with no customer speech; (5) simultaneous calls with different customers and no audio, entity, tool or memory leakage; (6) queue overload/recovery; (7) cancellation during non-idempotent tool; (8) 100+ measured turns with TTFA p95 ≤2.5 s and explicit failure coverage. If any case fails, report the failing stage and hardware instead of claiming M2 complete.
