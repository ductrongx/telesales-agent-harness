# Audio benchmark ledger

Updated 2026-11-23. Lower WER/CER/RTF is better; higher entity/turn scores are better. This file separates historical measured runs, rescoring of saved predictions, and runs under current code. No BTC ground truth or reference evaluator was edited.

## Frozen paired 30, historical runs

The exact IDs are in `configs/asr_eval_splits.json` as `historical_paired_30`. SHA-256 of all 30 copied WAVs under `dataset/generated/asr/audio/` matches the corresponding old source WAVs. These samples are in **dev**, because they have already been inspected and used for rule development; they cannot serve as untouched holdout.

| Run | Raw WER/CER | Corrected WER/CER | BTC-style Entity Accuracy | Transcript turn boundary F1 | ASR RTF |
| --- | ---: | ---: | ---: | ---: | ---: |
| `runs/asr-rand30-whisper-v2-20261122` Whisper-small + rules v2 | 10.7% / 4.6% | **9.8% / 4.2%** | **81/98 = 82.7%** | 76.53% | 1.96 |
| `runs/asr-rand30-pho-v2-20261122` PhoWhisper-small + rules v2 | See artifact | **55.9% / 49.1%** | **66/98 = 67.3%** | 58.26% | 3.95 |

The turn figures are lexical boundary F1, **not** time-based DER/JER. These WAVs have no trusted per-turn time labels. All 30 dialogues completed in the historical runs.

## Strict rescore of saved Whisper predictions

`entity_metrics.score_entities` on the saved historical Whisper `ground_truth.json` and `hypotheses.json` yields: micro TP=105, FP=89, FN=26, precision=54.12%, recall=80.15%, F1=64.62%. Critical fields: TP=74, FP=26, FN=21, precision=74.00%, recall=77.89%, F1=75.90%. SKU exact slot match is 12/26; SKU value recall is 24/37 and precision 24/29. Budget exact slots 2/5; free-shipping threshold 0/2. Price exact slots 13/16, despite BTC's any-match accepting 16/16. This is a **rescore of old predictions**, not a new model run. The GT annotates a selected set of slots; a predicted field absent from GT is counted as FP by the strict scorer but may still be a true fact. Manually review the error table before calling every FP a hallucination.

## New P1 run

`runs/asr-p1-paired30-whisper-v2-20261123/` completed ASR/diarization on 30/30 and produced WER 11.0%, CER 5.2% (raw 11.8%/5.6%), lexical turn boundary F1 74.47%, ASR RTF 3.68. It used per-dialogue dates, Whisper-small CPU int8, rules v2, **actual fixed temperature=0** and 4 workers. LiteLLM could not reach its providers; 28/30 extraction results used regex fallback. Its reported BTC entity accuracy 55.1% is **not comparable** to the old 82.7% full extraction. The two non-fallback dialogues have no labelled critical entity slots. This run's `run.json` incorrectly says `status=completed` because it was written before degraded-status logic was added; `stage_status` correctly shows 28 fallback rows. The CLI exited 1 only because printing Unicode to the Windows console failed *after* artifacts were saved. Current runner prints an ASCII summary and marks degraded runs accordingly.

Two targeted local-rule recoveries are visible in this degraded run: S009-1 now includes explicit `budget_vnd=5690500` and `min_free_ship_vnd=2000000`, and S057-3 includes `min_free_ship_vnd=2000000`. Their old full-run predictions omitted those slots. This is evidence for the ITN/fallback changes on these files; it is **not** evidence of improved full extraction while the provider is unreachable. Bare `AirPure` and `RunLite` mentions still do not determine a unique SKU variant, so the extractor intentionally leaves those cases unresolved instead of guessing from GT.

The later catalog rule for a unique **numeric** variant (`RunLite 2` → SKU-SN-RUN2, with `RunLite 2 đôi` rejected) was added after this full run. It passed unit tests but has **not** been evaluated as a full audio benchmark. It does not resolve bare `RunLite` or `AirPure` mentions.

The historical `--asr-temperature 0` flag was recorded but the old recognizer did not forward it to `faster-whisper`; the new recognizer does. `runs/asr-p1-paired30-defaultdecode-20261123/` repeated the same 30 WAVs with the actual legacy decoder default and finished 30/30: **WER 11.0%, CER 5.2%**, raw 11.8%/5.6%, ASR RTF 2.72. It matched the new fixed-temperature run's WER/CER, so fixed temperature is **not** the observed score gap. The saved raw transcript differs materially from the historical run on 18/30 IDs after benchmark normalization. Model artifact/revision and faster-whisper version were not recorded in the historical run, so the cause of that run-to-run difference is not fully identified. Do not claim the new rules improved overall WER.

| Latency (30 WAVs, 4 workers) | ASR-only default decoder | Full pipeline with 28 LLM fallbacks |
| --- | ---: | ---: |
| Audio duration total | 1,542.8 s | 1,542.8 s |
| Cumulative ASR time | 4,200.5 s | 5,680.0 s |
| ASR p50 / p95 per file | 103.4 / 399.1 s | 126.6 / 557.9 s |
| Diarization p50 / p95 | Not measured | 29.0 / 97.9 s |
| Preparation/extraction p50 / p95 | Not measured | 21.3 / 105.3 s (mostly fallback/retries) |
| Wall-clock | **1,369.7 s** | **2,520.2 s** |
| ASR RTF | 2.72 | 3.68 |
| Audio seconds / wall second | 1.126 | 0.612 |

These are two separate runs with different load and provider behavior. Cumulative stage times sum across concurrent workers and are **not** wall-clock latency. The full run is not a normal provider-latency benchmark because most extraction attempts failed and retried.

The diagnostic `runs/asr-p1-segment-audit-20261123.json` inspected WAV energy and saved word/segment timestamps for S015-1, S015-2, S062-3, S070-1, S020-3 and S027-2. S027-2 has energy above the heuristic threshold at ~0.04 s but the first ASR word starts at 3.6 s; it is a credible initial-speech omission. The other five start at 0.0 s in ASR. No adjacent near-identical ASR segments were found in these six Whisper outputs. This heuristic is **not** the faster-whisper VAD mask and cannot prove the cause; listening and a no-VAD ablation are required before changing defaults. No transcript was truncated using GT duration.

The controlled S027-2 no-VAD ablation `runs/asr-ablation-s027-no-vad-20261123/` retained exactly the same first word at 3.6 s and the same WER 28.6% / CER 17.0% as the VAD-on fixed-temperature run. **Disabling VAD did not fix the missing beginning** in this file. With `--chunk-length 10` (`runs/asr-ablation-s027-chunk10-20261123/`), the first word still starts at 3.56 s and WER/CER deteriorate to 54.9%/47.1%. The code therefore keeps VAD and default chunking. This is one development case; no decoder default is changed from it.

The all-30 timing audit `runs/asr-p1-tail-audit-all-20261123.json` flags exactly S004-1 and S057-3: each has a 15-word “subscribe” sentence squeezed into a final 0.08–0.12 s segment at the WAV end. This is a strong hallucination indicator based on timing, independent of GT. `scripts/audio/rescore_timing_tail.py` removes only those flagged final segments from **saved** ASR output and rescored the same dev set: WER **10.5%**, CER **4.7%** (`runs/asr-p1-timing-tail-rescore-20261123/`). All 28 unflagged transcripts are identical to their source run. This is a **post-hoc dev ablation**, not a fresh ASR or validation result; no production suppression is enabled. Validate on the frozen validation split before promoting the filter.

The synthetic critical text set at `runs/audio-critical-text-20261123/` deliberately substitutes stock negation, yes/no, price magnitude, size, SKU, promotion, phone and revised budget/product facts. Its WER/CER are 30.2%/23.9%; strict critical TP=2, FP=7, FN=10. These numbers show the scorer detects semantic damage in crafted text pairs. They are **not ASR model quality** and are not mixed into the 30-audio benchmark.

`runs/asr-p1-manifest-smoke-20261123/` verified the latest runner on one S070-1 WAV: manifest resolved Whisper-small snapshot `536b0662742c02347bc0e980a01041f333bce120` and its model SHA-256; sampled peak process-tree RSS was 764,846,080 bytes (~729 MiB), ASR time 11.706 s and runner wall-clock 15.099 s. This is a **single-file smoke measurement**, not a 30-file resource result; it also shows that current manifest hashing and memory sampling work. Earlier 30-file runs started before model-cache resolution and RAM sampling were added, so those fields are unavailable in their artifacts.

The consolidated relevant unit suite passed **118 tests (1 skipped)** on 2026-11-23. The selected TTS collision and mocked timestamp tests passed; full TTS synthesis was not run because `zerotts` and `soundfile` are absent from the available `.venv` environments.

## Frozen entity-rule replay, 2026-11-23

`runs/asr-p1-entity-replay-frozen-rules-v4-20261123/` revalidated the saved entities and evidence from the same 30-transcript run; it did not rerun ASR or edit GT. Under the current unchanged BTC evaluator, Entity Accuracy moved from **40.8% to 42.9%**. Strict micro precision moved **70.71% → 80.23%**, recall **53.44% → 52.67%**, F1 **60.87% → 63.59%**, and false-positive rate **29.29% → 19.77%**. Critical-field precision is 89.71%, recall 64.21%, F1 74.85%. All 148 emitted provenance records have evidence present in their saved source turn.

The required false positives were removed: S004-1/S058-2 no longer classify thresholds/totals as payment fees; S005-1 no longer emits the ASR-corrupted amount as product price; S055-3/S021-2/S077-1 no longer turn expiry/questions/conditions into stock facts; S017-1/S028-1/S055-3 no longer emit callback time; S057-3 retains only selected COD; S005-1 drops unsupported SKU-XM-FLT. S006-1 still lacks enough ASR/catalog evidence for every referenced SKU, and S009-1 still misses some product-price links. Precision was intentionally favored over recall.

Provider coverage remains degraded: **2 LLM-success dialogues and 28 saved fallback dialogues**. The saved failure classes are `InternalServerError` and `TimeoutError`; the current shell has no DeepSeek/OpenAI/Gemini key, so a fresh `llm-rules` benchmark was not run. The independent regex-only replay is at `runs/asr-p1-entity-replay-regex-v2-20261123/`; its lower recall, especially zero semantic SKU recall, confirms that it must not be presented as an LLM-extractor result.

The focused and surrounding audio regression selection passed **82/82 tests** outside the Windows filesystem sandbox. The first sandboxed attempt failed only because `tempfile` could not write its temporary directories.

## Required reports for future runs

For every comparison, preserve the immutable run directory and inspect:

1. `run.json`: exact IDs, SHA, audio/GT/rules hashes, decoder settings, call dates, worker count, model revision, stage failure and coverage.
2. `baseline/report.json`: raw ASR WER/CER. `report.json`: corrected WER/CER, BTC-style entity score, strict entity metrics, per-field error table, latency p50/p95, RTF, throughput, turn score.
3. `raw/segments.json`: raw segment/word timestamps. `raw/hypotheses.json`, `postprocessed/hypotheses.json`, `normalized/hypotheses.json`: separate ASR, lexical and business-normalized text.
4. `turn_report.json` only when diarization succeeded. Timestamp boundary F1 requires exact TTS sidecar labels; DER/JER require full speaker-time annotation and are not claimed.

Never tune regex or decoder values on validation/holdout and then report those same files as independent validation. BTC public only has 4 local reference rows and no corresponding WAVs in this checkout, so the BTC audio benchmark is blocked until those files exist.
