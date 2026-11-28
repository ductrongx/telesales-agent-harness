# Thiết kế Voice Realtime — kênh Hotline (M2)

| | |
|---|---|
| Trạng thái | **Bản chốt công nghệ và kiến trúc**, chưa code |
| Ngày | 2026-11-23 |
| Phạm vi | Gọi thoại realtime cho kênh **Hotline** qua softphone trình duyệt. Chat Zalo OA / Fanpage giữ nguyên |
| Tài liệu liên quan | [ARCHITECTURE.md](../../ARCHITECTURE.md) · [ASR_AND_EVAL_ARCHITECTURE.md](ASR_AND_EVAL_ARCHITECTURE.md) · [huong-dan-do-latency.md](../../../evals/huong-dan-do-latency.md) · [BENCHMARK.md](../benchmarks/BENCHMARK.md) |

---

## 0. Quyết định đã chốt

| # | Hạng mục | Chốt | Lý do |
|---|---|---|---|
| D1 | Kiểu pipeline | **Cascade streaming: STT → harness hiện có → TTS** | Giữ guard chống bịa giá, tool có kiểm soát, bộ nhớ, trace để chấm. Mô hình speech-to-speech bỏ qua harness |
| D2 | Ranh giới module | **`voice/` tách hẳn khỏi `audio/`**. `audio/` là xử lý file ghi âm offline (không nói chuyện với agent, đang do thành viên khác chỉnh). `voice/` là cuộc gọi trực tiếp, nói vào `AgentRuntime` như một kênh | Hai luồng khác mục đích; không ai sửa code của ai |
| D3 | STT | **PhoWhisper base** chạy bằng faster-whisper (CTranslate2) **trên GPU** RTX 3050, CPU int8 dự phòng | Đo trên máy này: WER 11,4% sạch / 13,7% nhiễu, giải mã 1 câu p95 261 ms GPU, 728 ms CPU. Ngang PhoWhisper small về độ chính xác, nhanh gấp ~2,6 lần; tốt hơn Whisper small 5–8 điểm WER (§7.3) |
| D4 | TTS | **ZeroTTS local**, **ElevenLabs Flash** làm dự phòng cloud | ZeroTTS có sẵn trong deps, miễn phí, chunk đầu nhanh; cloud khi chất giọng/độ trễ local không đạt |
| D5 | Khung voice + truyền tải | **Pipecat + `SmallWebRTCTransport`** chạy trong cùng tiến trình FastAPI | Một lệnh chạy cả UI/API/voice; có sẵn VAD, Smart Turn, ngắt lời; đổi sang LiveKit sau không đổi logic |
| D6 | Phạm vi hotline | **Softphone trình duyệt**, không SIP/số thật trong đợt này | Demo một máy; SIP để hướng mở rộng (§15) |
| D7 | Giảm độ trễ | **Câu đệm theo ngữ cảnh** (không lặp một câu), kích bằng `tool_planned` (L2) và đồng hồ ở lớp voice; prefetch tool đọc trước khi chốt lượt; chạy sớm harness chỉ-đọc (L3) chỉ làm khi số đo cần | Câu đầu của harness hiện 2,5–4,1 s p95, vượt ngân sách |
| D8 | Nhân viên nhận cuộc gọi | **Cả chat và voice**: gõ chữ → TTS giọng nhân viên, hoặc nói bằng micro | Chạy được trên một máy; có hai máy thì demo nói thật |
| D9 | Nâng cao trong đợt | **Khử nhiễu đầu vào** (đo trên audio BTC + nhiễu thực tế), **copilot cảnh báo cam kết sai**, **bot đệm "dạ" khi khách nói dài** | Theo lựa chọn review |
| D10 | Ngoài đợt | Voiceprint, SIP trunk, LiveKit, nhiều worker | Ghi hướng mở rộng |
| D11 | Lõi agent | **Sửa lõi có cách ly (L1–L5, §11).** Mọi thay đổi chỉ kích hoạt theo thuộc tính request của voice, mặc định giữ nguyên hành vi chat; có cổng chống hồi quy (test chụp prompt chat, unit test, eval chat/BTC) | Voice cần câu mở đầu không có lời khách, câu đệm đúng lúc, bộ nhớ đúng với điều khách nghe. Chat không được đổi dù một ký tự |

Nguyên tắc chung của dự án vẫn áp dụng: **một kiến trúc, không cờ bật/tắt giữa hai đường xử lý**; luật ngôn ngữ
(tiếng đệm, từ treo cuối câu…) là lớp chung, chứng minh bằng paraphrase test + tập giữ riêng, không khớp câu
trong bộ test.

---

## 1. Mục tiêu và phạm vi

**Mục tiêu.** Khách gọi hotline (trên trình duyệt) nói chuyện tự nhiên với cùng agent đang phục vụ chat: được
nhận diện, nghe Call Brief tiếp nối, được tư vấn với giá lấy từ tool, chen lời được, và chuyển sang nhân viên
mà không mất ngữ cảnh. Mọi chỉ số M1 (RQR, CCR, TSR, HR) đo được trên lượt voice như trên chat.

**Trong phạm vi:** pipeline voice realtime, softphone khách trên `/chat`, màn cuộc gọi trên `/workspace`,
nhân viên nhận cuộc gọi (chat/voice), copilot cảnh báo, khử nhiễu, đánh giá tự động bằng loopback.

**Ngoài phạm vi:** số hotline thật / SIP, voiceprint, đăng nhập/phân quyền (đã chốt ngoài đợt), thay đổi
`audio/` (xử lý file ghi âm offline).

---

## 2. Yêu cầu BTC và chỉ tiêu nghiệm thu

Nguồn: đề PDF mục C.1, C.2, G; [huong-dan-do-latency.md](../../../evals/huong-dan-do-latency.md);
[dataset/btc/DIEU-CHINH-DE.md](../../../dataset/btc/DIEU-CHINH-DE.md).

| Yêu cầu | Chỉ tiêu | Cách đo |
|---|---|---|
| Chế độ | Voice gần real-time | |
| **TTFA** | **p95 ≤ 2,5 s** | Khách dừng nói (VAD end-of-speech) → byte audio đầu được phát. Biên backend, ≥ 100 lượt, bỏ 3 lượt đầu |
| Call Brief | **≤ 3 s** | Nhận diện SĐT → CallBrief sẵn sàng, gồm bước kiểm tính mới (KM, tồn kho, kênh khác) |
| Đồng thời | **≥ 2 phiên** | Hai cuộc gọi cùng lúc, p95 vẫn đạt |
| Voice M2 | Sửa lỗi ASR bằng từ điển SP · audio nhiễu · streaming | ≥ 20% audio đo có nhiễu |
| Harness M2 | Barge-in · nén ngữ cảnh khi vượt cửa sổ | Nén ngữ cảnh đã có (`agent/budget.py`) |
| Điểm thưởng | Voicebot mượt có ngắt lời · cảnh báo realtime khi nhân viên cam kết sai | |
| Ràng buộc | Tiếng Việt tự nhiên (dạ/vâng/ạ, xưng hô) · **không giả làm người thật** · không dùng ghi âm thật chưa ẩn danh | |

---

## 3. Tham khảo thị trường

| Hệ thống | Kỹ thuật lấy về |
|---|---|
| **Pipecat** (Daily) | Pipeline frame có hướng; ngắt lời lan ngược pipeline; Smart Turn v3 (23 ngôn ngữ, có tiếng Việt, ~12 ms CPU) |
| **LiveKit Agents** | SFU + SIP + phòng nhiều người — hướng mở rộng hotline thật |
| **Vapi / Retell** | Endpointing thông minh, câu đệm khi gọi tool, backchannel, cắt transcript bot theo phần đã phát |
| **OpenAI Realtime / Gemini Live** | `truncate` câu trả lời theo vị trí phát khi bị ngắt. Không dùng mô hình S2S vì bỏ qua guard |
| **Sierra / Decagon** | LLM diễn đạt, logic nghiệp vụ tất định bên ngoài, guard trước khi phát — đúng hướng harness hiện có |
| Contact center (Genesys, Amazon Connect) | Ghi âm hai kênh tách người nói theo đường truyền; agent assist/copilot realtime |

Kết luận: chuẩn cho agent bán hàng cần đúng giá là **cascade streaming có guard**. Độ tự nhiên đến từ điều phối
lượt, câu đệm, ngắt lời và TTS — không đến từ việc bỏ text ở giữa.

---

## 4. Kiến trúc tổng thể

```mermaid
flowchart LR
    subgraph BROWSER["Trình duyệt (1 hoặc 2 máy)"]
        CUST["/chat — Softphone khách<br/>micro hoặc file kịch bản"]
        STAFF["/workspace/calls/:id — Nhân viên<br/>xem · gõ · nói · nhận cuộc gọi"]
    end

    subgraph SERVER["Một tiến trình FastAPI"]
        subgraph VOICE["voice/ — mỗi cuộc gọi một Pipecat pipeline"]
            TIN["WebRTC in<br/>48k → 16k"]
            NS["Khử nhiễu"]
            VAD["Silero VAD"]
            STT["PhoWhisper<br/>partial + final"]
            TURN["TurnManager<br/>Smart Turn v3 + luật"]
            BR["HarnessBridge"]
            FIL["FillerComposer<br/>câu đệm theo ngữ cảnh"]
            TN["TN tiếng Việt"]
            TTS["ZeroTTS / ElevenLabs"]
            MIX["Bộ trộn đầu ra<br/>bot · nhân viên · backchannel"]
            TOUT["WebRTC out"]
            BI["BargeIn"]
            COP["Copilot<br/>guard lời nhân viên"]
            MET["Metrics"]
        end
        subgraph CORE["Đã có — không đổi kiến trúc"]
            RT["AgentRuntime.run_stream"]
            MEM[("memory.sqlite")]
            MCP["mcp-commerce · mcp-rag · mcp-memory"]
            CDB[("chat.sqlite → SSE")]
        end
        AUD["audio/ — file ghi âm offline<br/>(không dùng trong voice)"]
    end

    CUST <-- "WebRTC audio + data channel" --> TIN
    TIN --> NS --> VAD --> STT --> TURN --> BR
    BR <--> RT
    RT <--> MEM
    RT <--> MCP
    BR --> FIL --> TN
    BR --> TN --> TTS --> MIX --> TOUT --> CUST
    VAD --> BI
    STT --> BI
    BI -. hủy .-> BR
    BI -. dừng .-> MIX
    STAFF <-- "WebRTC audio (khi nói)" --> MIX
    STAFF -- "REST: gõ / nhận cuộc gọi" --> BR
    BR --> COP
    BR --> CDB
    MET --> CDB
    CDB -- SSE --> STAFF
```

### 4.1. Ranh giới với phần đã có

| Thành phần | Voice dùng như thế nào | Voice **không** làm |
|---|---|---|
| `AgentRuntime.run_stream` | Điểm vào duy nhất: `AgentRequest(channel="hotline", input_mode="speech")`, đúng đường transcript hotline hiện có; nhận sự kiện `first_token`, `sentence` (đã qua guard, đã render PII), `reply_ready`, `final` | Không gọi graph trực tiếp, không sửa code agent |
| `agent/streaming.py` | Hưởng cắt câu + guard theo câu sẵn có qua sự kiện `sentence` | Không viết guard thứ hai |
| `agent/verifier.py` | Copilot gọi `extract_claims` để lấy claim trong lời nhân viên, đối chiếu với giá/chính sách lấy qua MCP | Không sửa verifier |
| `perception/` | Văn bản STT đi qua perception như mọi lượt hotline (ITN số đọc bằng lời) | |
| `chat/` (`chat.sqlite`, SSE) | Mỗi cuộc gọi là một conversation kênh `hotline`; sự kiện voice ghi qua `store.add_event` | |
| `audio/` | **Không import.** Muốn dùng chung luật sửa tên SP thì đọc file cấu hình `configs/asr_product_patterns.json` (chỉ đọc), thống nhất định dạng với người làm audio | Không sửa, không phụ thuộc code |

### 4.2. Cấu trúc module

```
src/ecommerce_callcenter_agent/voice/
  app.py           # router FastAPI /voice/*: tạo cuộc gọi, SDP, hangup, takeover, staff say
  call.py          # VoiceCall: vòng đời + máy trạng thái 1 cuộc gọi, đồng hồ, AgentRequest gốc
  pipeline.py      # dựng Pipecat pipeline cho 1 cuộc gọi
  denoise.py       # khử nhiễu đầu vào (RNNoise / DeepFilterNet), chọn bằng số đo
  turn.py          # TurnManager: VAD + Smart Turn v3 + luật ngữ nghĩa → partial-stable / commit
  stt.py           # StreamingSTT interface + PhoWhisperSTT (faster-whisper, pool GPU/CPU)
  bridge.py        # HarnessBridge: FrameProcessor gọi run_stream, đồng hồ câu đệm, giữ lượt đang phát
  filler.py        # FillerComposer: câu đệm theo ngữ cảnh, không lặp
  backchannel.py   # bot đệm "dạ/vâng" khi khách nói dài
  barge_in.py      # phân loại ngắt lời / tiếng đệm / vang; hủy + ghi phần đã nghe
  tts_text.py      # TN tiếng Việt: tiền, SĐT, ngày, SKU, đơn vị → lời đọc
  tts.py           # StreamingTTS interface + ZeroTTS + ElevenLabs
  staff.py         # nhân viên nhận cuộc gọi: gõ → TTS giọng nhân viên, hoặc track micro
  copilot.py       # guard trên lời nhân viên → cảnh báo + gợi ý
  events.py        # schema sự kiện (data channel, SSE, trace dùng chung)
  metrics.py       # mốc thời gian mỗi lượt → latency.ttfa_ms + breakdown
  loopback.py      # đánh giá tự động: simulator → TTS khách → micro ảo → pipeline
```

Provider STT/TTS cấu hình trong `configs/voice.yaml` (file mới của voice), là implementation của interface,
không phải đường xử lý thứ hai. Ngoài `src/.../voice/`, voice chỉ thêm: một dòng `include_router` trong
`api/app.py`, nút gọi và màn cuộc gọi ở `frontend/`, `configs/voice.yaml`, `scripts/voice/`, `tests/voice/`.

---

## 5. Interface chính

```python
class StreamingSTT(Protocol):
    async def start(self, *, hints: SttHints) -> None: ...      # từ vựng ưu tiên của cuộc gọi (§7.3)
    async def push(self, pcm16_16k: bytes) -> None: ...
    def partials(self) -> AsyncIterator[Partial]: ...           # Partial(text, stable_prefix, t_audio_ms)
    async def finalize(self) -> Final: ...                      # Final(text, words, avg_logprob, no_speech_prob)

class StreamingTTS(Protocol):
    def speak(self, text: str, *, voice: str, sentence_id: str) -> AsyncIterator[AudioChunk]: ...
    async def cancel(self) -> None: ...                         # AudioChunk(pcm, offset_ms, words?)

class FillerComposer(Protocol):
    def compose(self, ctx: FillerContext) -> str | None: ...    # None = không cần đệm

@dataclass
class TurnDecision:
    kind: Literal["prefetch", "commit", "wait"]
    transcript: str
    endpoint_ms: int
```

Bổ sung ở lõi agent (D11, §11): `open_call_stream` (L5), `output_mode` (L1), sự kiện `tool_planned` (L2); về sau
`read_only` + `promote`/`discard` (L3), `record_heard` (L4).

---

## 6. Luồng cuộc gọi

### 6.1. Trình tự

```mermaid
sequenceDiagram
    autonumber
    participant K as Khách (/chat)
    participant V as voice/
    participant R as AgentRuntime
    participant N as Nhân viên (/workspace)
    K->>V: POST /voice/calls {phone} + SDP offer
    V->>R: identity + Call Brief + kiểm tính mới (t_ident)
    V-->>K: "Dạ, shop xin nghe ạ" (câu chào chung, không chứa dữ kiện)
    R-->>V: CallBrief (≤ 3 s)
    V-->>N: SSE brief.ready
    R-->>V: Câu mở đầu tiếp nối (stream theo câu, đã qua guard)
    V-->>K: "Em là trợ lý ảo của shop. Hôm 12/03 em có tư vấn chị..."
    loop mỗi lượt
        K->>V: audio
        V->>V: VAD → PhoWhisper partial → TurnManager
        opt partial ổn định
            V->>V: prefetch tool đọc qua MCP theo SP khách vừa nhắc
        end
        V->>V: commit lượt (t0 = khung có tiếng cuối)
        V->>R: run_stream(final)
        opt chưa có câu nào sau ~700 ms
            V->>V: FillerComposer → câu đệm
            V-->>K: audio câu đệm (t1, TTFA)
        end
        R-->>V: câu nội dung đã qua guard → TN → TTS
        V-->>K: audio nội dung (TTFA-nội dung)
        alt khách chen lời
            K->>V: tiếng nói khi bot đang phát
            V->>V: dừng phát, bỏ câu chưa phát; lượt agent vẫn chạy xong ở nền
            V->>V: ghi phần khách đã nghe vào log cuộc gọi
        end
    end
    opt chuyển nhân viên
        R-->>V: handoff + handoff brief
        N->>V: POST /voice/calls/{id}/takeover
        V-->>K: bot im; nhân viên gõ (TTS) hoặc nói
    end
    K->>V: hangup → R ghi episodic, precompute brief lần sau
```

### 6.2. Máy trạng thái cuộc gọi

```mermaid
stateDiagram-v2
    [*] --> connecting
    connecting --> identifying: WebRTC ok
    identifying --> greeting: CallBrief sẵn sàng / quá 3 s
    greeting --> listening
    listening --> thinking: commit lượt
    thinking --> speaking: câu đầu (đệm/nội dung)
    speaking --> listening: phát xong
    speaking --> listening: barge-in
    thinking --> listening: transcript rác → câu xin nói lại
    listening --> handoff_pending: handoff
    speaking --> handoff_pending: handoff
    handoff_pending --> staff_active: nhân viên nhận
    staff_active --> ended
    listening --> ended: hangup
    speaking --> ended: hangup
    handoff_pending --> ended: hangup / quá hạn chờ → hẹn gọi lại
    ended --> [*]
```

Câu mở đầu: bot **tự giới thiệu là trợ lý ảo** ngay từ đầu (ràng buộc D). Hỏi "em là người thật à?" → trả lời
thật, đề nghị chuyển nhân viên.

---

## 7. Xử lý từng tầng

### 7.1. Thu âm và khử nhiễu

| Việc | Cách làm |
|---|---|
| Định dạng | Opus/WebRTC → PCM16 mono 48 kHz → resample 16 kHz, frame 20 ms |
| Khử vang | `getUserMedia({echoCancellation:true, noiseSuppression:true, autoGainControl:true})`; giọng bot phát qua chính WebRTC track để AEC của trình duyệt có tín hiệu tham chiếu |
| Khử nhiễu server | **RNNoise** (CPU, 10 ms/frame ở 48 kHz, chạy trước khi hạ xuống 16 kHz) **chỉ cho đường VAD**; STT nghe bản gốc (kết quả đo bên dưới). DeepFilterNet3 không thử được: gói yêu cầu `numpy<2`, xung đột với dự án |

**Khử nhiễu phải được chứng minh bằng số, không bật vì "nghe hay hơn"** — khử nhiễu hay làm *tăng* WER của
Whisper vì xóa phụ âm cuối và dấu thanh. Bộ đo:

| Tập | Nội dung |
|---|---|
| BTC | Audio BTC phát (có 4/12 hội thoại nhiễu) + bản ẩn ngày chấm |
| Nhiễu thực tế | Nhóm tự thu ≥ 20 câu ở đường phố, quán, xe máy, sóng yếu (người thu tự nguyện, không phải khách thật) |
| Nhiễu tổng hợp | Audio của nhóm trộn nhiễu đường phố (rumble + tiếng người) SNR 10 dB và kênh điện thoại 8 kHz (§7.3) |

So 3 cấu hình trên cùng tập: *không khử* / *RNNoise* / *DeepFilterNet*, đo WER/CER, Entity Accuracy (SĐT, tiền)
và tỷ lệ VAD báo sai. Chọn cấu hình tốt nhất làm **cấu hình duy nhất** của pipeline. Có thể kết luận "VAD dùng
bản đã khử, STT dùng bản gốc" — vẫn là một pipeline.

**Kết quả đo (bước 06)** — chỉ có nhiễu tổng hợp (rumble + hiss SNR 10 dB, tiếng người nền SNR 15 dB, kênh điện
thoại 8 kHz); máy không có audio BTC; chưa có bản thu thực tế. Số liệu trong `outputs/voice-denoise-*.json`,
`outputs/voice-turn-*.json` (`scripts/voice/bench_asr.py --denoise`, `scripts/voice/bench_turn.py --denoise`).

| WER % của PhoWhisper base (GPU fp16, 12 hội thoại/điều kiện) | sạch | nhiễu | điện thoại |
|---|---|---|---|
| Không khử | 11,5 | 13,6 | 13,3 |
| RNNoise cho STT | 12,3 | **15,4** | 12,7 |

| Lượt có ngập ngừng đặt sẵn (48 lượt, `commit_confident_ms=500`) | lượt không bao giờ chốt (nhiễu) | cắt giữa ngập ngừng (nhiễu) | cắt giữa ngập ngừng (sạch) |
|---|---|---|---|
| Không khử | **50,0 %** | 14,6 % | 27,1 % |
| RNNoise cho VAD + STT | 6,2 % | 33,3 % | — |
| RNNoise **chỉ cho VAD** | 6,2 % | 37,5 % | 39,6 % |

- RNNoise **làm WER xấu đi** khi có nhiễu (13,6 → 15,4), đúng như dự đoán: nó xóa phụ âm cuối và dấu thanh.
- Nhưng không khử nhiễu thì Silero coi tiếng người nền là tiếng nói, nên **một nửa số lượt không bao giờ kết thúc**
  (kể cả sau khi thêm cổng "to hơn tiếng nền", §7.2). RNNoise ở đường VAD đưa con số này về 6,2 %.
- **Chọn:** RNNoise cho VAD, STT nghe audio gốc (`TurnManager.feed(pcm, detect=…)`). Cái giá: cắt giữa ngập ngừng
  tăng (sạch 27 → 40 %, mẫu 48 nên sai số ±7 điểm), chấp nhận để lượt không bị treo trong nhiễu.
- **Chưa đo:** Entity Accuracy riêng cho SĐT/số tiền (bước 11), audio BTC, nhiễu thực tế do nhóm tự thu. Khi có,
  chạy lại hai script trên với `--audio-dir`; nếu số khác, đổi quyết định này.

### 7.2. Phát hiện hết lượt (turn-taking)

Hai lỗi đối nghịch: **cắt lời** khách đang ngập ngừng, và **chậm** vì chờ im lặng cố định. Ba lớp:

1. **Silero VAD** — có tiếng hay không; `min_silence` ~200 ms để mở lớp 2 sớm. Kèm **cổng tiếng nền**: một cửa sổ
   chỉ tính là "khách đang nói" khi VAD báo có tiếng *và* to ít nhất 35 % mức nói gần đây của khách (−9 dB; khách nói
   sát micro nên to hơn hẳn tiếng nền, mức tham chiếu mờ dần sau ~1 s không có tiếng).
2. **Smart Turn v3** — trên 8 s audio cuối, xác suất "đã nói xong":
   cao → commit sau `commit_confident_ms` im lặng; thấp → chờ tới trần `commit_max_ms`.
3. **Luật ngữ nghĩa trên partial** — từ treo cuối ("nhưng mà", "với lại", "để chị…") kéo dài chờ; câu trọn ý có
   tiểu từ cuối câu ("ạ", "nhé", "không em?") rút ngắn chờ.

Đầu ra `TurnDecision`: `prefetch` (partial ổn định có SP/mã đơn → gọi trước tool đọc, §7.6), `commit` (chốt
lượt), `wait`. Tham số hiệu chỉnh bằng số đo: tỷ lệ cắt lời nhầm và endpoint p50/p95 trên tập có ngập ngừng tự
nhiên. Smart Turn chưa được đo trên giọng ba miền và audio 8 kHz → đo ở giai đoạn 0; lớp 1 + 3 là sàn nếu kém.

**Kết quả đo (bước 06)** — `scripts/voice/bench_turn.py`: lượt khách do ZeroTTS đọc (3 miền: Bắc/Trung/Nam, mỗi miền
1 giọng), chèn khoảng lặng 300–900 ms vào sóng âm ở 3 loại chỗ (sau dấu phẩy, giữa cụm từ, hết câu); Silero,
Smart Turn v3 và PhoWhisper base là mô hình thật; thời gian tính theo số mẫu nên chạy nhanh hơn thời gian thực.
Lưới 30 cấu hình × 72 lượt (`outputs/voice-turn-grid.json`), "cắt" = chốt lượt ngay trong khoảng ngập ngừng:

| `commit_confident_ms` | cắt nhầm (`max=1000`, `thr=0,95`) | endpoint p50 / p95 |
|---|---|---|
| 200 | 56 % | 256 / 1024 ms |
| 350 | 44 % | 352 / 1024 ms |
| **500** | **35 %** | **512 / 1024 ms** |
| 700 | 19 % | 736 / 1024 ms |
| 900 | 4 % | 928 / 1024 ms |

- Không có điểm gãy: tỷ lệ cắt nhầm giảm đều theo thời gian chờ, và **mỗi 100 ms chờ thêm là 100 ms vào TTFA**. Nên
  chọn theo ngân sách 2,5 s chứ không theo tỷ lệ cắt: endpoint + giải mã final (~160 ms) + câu đệm (700 ms) + TTS
  (~550 ms) phải nằm trong 2,5 s ⇒ **`commit_max_ms = 1000`, `commit_confident_ms = 500`**.
- **`smart_turn_threshold = 0,95`**: xác suất Smart Turn trên giọng TTS bão hòa ở 0,92–0,98 (kể cả giữa cụm từ),
  còn chỗ kết thúc thật hầu hết ≥ 0,95 (endpoint p50 ≈ `commit_confident_ms`). Ngưỡng 0,95 giảm cắt nhầm 2–21 điểm
  so với 0,5 (nhiều nhất khi chờ ngắn: 77 → 56 % ở 200 ms; 40 → 35 % ở 500 ms).
- **Hạn chế của phép đo:** giọng TTS không có ngữ điệu ngập ngừng thật (kéo dài âm, giọng đều, "ờ…"), nên Smart Turn
  coi gần như mọi chỗ ngừng là xong. Tỷ lệ cắt nhầm ở đây là cận trên và chưa phản ánh người thật; phải đo lại với
  giọng người ở bước 10–11. Nếu vẫn cao, biện pháp là **gộp lượt** (khách nói tiếp trong ~1 s khi bot chưa phát âm
  thanh → hủy lượt vừa chốt và nối vào lượt mới), không phải chờ lâu hơn.
- Phép đo bỏ sót ngay cả khi chờ tối đa nếu VAD không bao giờ thấy im lặng; xem cổng tiếng nền và RNNoise ở §7.1.

### 7.3. STT — PhoWhisper

**Mô hình:** `vinai/PhoWhisper-*` chuyển sang CTranslate2 (`ct2-transformers-converter … --quantization float16`),
chạy bằng `faster-whisper` đã có trong deps. Lưu ở `models/asr/` (không commit; có script tải/chuyển).

**Chế độ chạy realtime** (Whisper không stream gốc):

- **Partial:** mỗi ~400–500 ms khi đang có tiếng, giải mã lại đoạn nói hiện tại (tối đa ~10 s) với `beam_size=1`.
  Phần đầu trùng giữa hai lần giải mã liên tiếp = `stable_prefix` (kỹ thuật *local agreement*). Partial dùng cho
  phụ đề, câu đệm, phân loại ngắt lời và prefetch.
- **Final:** khi commit lượt, giải mã toàn đoạn nói một lần, `condition_on_previous_text=False`, tắt timestamp.
- **Hàng đợi ưu tiên** trên một model dùng chung: final > partial; khi tải cao (≥ 2 cuộc gọi) partial thưa hơn,
  final không bao giờ phải chờ partial.

**Tăng độ chính xác:**

- **Gợi ý từ vựng theo cuộc gọi** (`SttHints` → `hotwords`/`initial_prompt`): tên SP trong Call Brief, tên khách,
  SKU nổi bật của ngành đang tư vấn, thuật ngữ (size, ship, COD, sale). Đã biết khách là ai trước khi họ nói.
- **Sửa tên SP sau STT:** đọc `configs/asr_product_patterns.json` (dùng chung cấu hình, không import `audio/`).
- **Số tiền, SĐT, mã đơn:** ITN do perception của agent làm, như mọi lượt hotline (`input_mode="speech"`). Độ tin cậy thấp hoặc thiếu chữ số → **không
  đoán**, agent đọc lại theo cụm để khách xác nhận.
- **Transcript rác:** `no_speech_prob` cao / `avg_logprob` thấp / rỗng → không gọi LLM; phát câu xin nói lại
  (biến thể theo ngữ cảnh, §7.5); lần thứ 3 → đề nghị gọi lại hoặc chuyển người.

**Số đo trên máy này** (chi tiết và cách tái lập ở Phụ lục A):

| Model (GPU RTX 3050, float16, beam 1) | WER sạch | WER nhiễu đường phố | WER điện thoại 8 kHz | Giải mã 1 câu p50 / p95 |
|---|---:|---:|---:|---:|
| Whisper small (gốc, đang dùng ở `audio/`) | 17,0% | 22,2% | 16,5% | 294 / 753 ms |
| **PhoWhisper base** | 11,4% | **13,7%** | 13,4% | **159 / 261 ms** |
| PhoWhisper small | **11,0%** | 14,1% | **12,2%** | 348 / 684 ms |

| CPU int8 (dự phòng), câu sạch | p50 / p95 |
|---|---:|
| Whisper small | 1.742 / 2.021 ms |
| **PhoWhisper base** | **625 / 728 ms** |
| PhoWhisper small | 2.988 / 4.201 ms |

**Chốt: PhoWhisper base** cho cả partial và final. Chính xác ngang PhoWhisper small (chênh ≤ 1,2 điểm WER, nhiễu
còn tốt hơn), nhanh gấp ~2,6 lần ở p95, và là bản duy nhất chạy CPU vẫn dưới 1 s. Với ngân sách STT final p95
≤ 400 ms, base trên GPU (261 ms) còn dư cho 2 cuộc gọi đồng thời; small (684 ms) thì không. So với Whisper small
đang dùng, base giảm WER 5–8 điểm.

Giới hạn của lần đo: audio do ZeroTTS sinh (không phải giọng thật), nhiễu là nhiễu tổng hợp, 12 file, chưa đo
Entity Accuracy riêng cho SĐT/tiền, chưa đo khi 2 cuộc gọi chạy cùng lúc. Giai đoạn 0 đo bổ sung trên audio BTC và
bản thu nhiễu thật trước khi khóa.

### 7.4. HarnessBridge và văn phong thoại

`HarnessBridge` nhận `TurnDecision`, gọi `run_stream`, chuyển sự kiện `sentence` sang TN → TTS theo thứ tự, và
giữ `turn_id` để barge-in hủy đúng lượt.

**Văn phong:** agent nhận `output_mode="speech"` (L1): ghi chú văn phong thoại thêm vào lượt (câu đầu ngắn, tối đa 2
lựa chọn, không liệt kê), chat không đổi. Lớp voice lo phần còn lại và
**không đổi nội dung**:

- TN bỏ ký hiệu chỉ hợp để đọc (gạch đầu dòng, markdown, ngoặc) và đổi thành ngắt nghỉ;
- câu đã qua guard được đọc theo thứ tự, không cắt bớt, không tóm tắt lại (cắt có thể làm mất điều kiện của một
  chính sách);
- đo độ dài câu trả lời trên loopback (số câu, số từ mỗi lượt). Nếu quá dài để nghe, đó là bằng chứng cho đề xuất
  sửa prompt ở một bước riêng có review (§11), không phải việc của đợt voice.

### 7.5. Câu đệm theo ngữ cảnh (`FillerComposer`)

**Khi nào (đồng hồ ở lớp voice, không cần sự kiện mới từ agent):** sau commit lượt ~700 ms mà `run_stream` chưa
phát câu `sentence` nào; thêm câu đệm thứ hai (khác câu đầu) nếu tới ~2,5 s vẫn chưa có câu. Có câu nội dung sớm
thì không đệm. Ngưỡng 700 ms hiệu chỉnh bằng số đo: đủ ngắn để giữ TTFA, đủ dài để lượt không cần tool không bị
chèn câu đệm thừa.

**Không phải một câu lặp lại.** Câu đệm được ghép từ ngữ cảnh của lượt, theo ba nguồn, ưu tiên từ trên xuống:

1. **Lời dẫn của chính LLM** đã tới dưới dạng `sentence` thì không cần câu đệm (trường hợp tốt nhất).
2. **Ghép theo khung + slot** từ thứ lớp voice tự có: transcript lượt này, Call Brief của cuộc gọi, kết quả prefetch:
   - *loại việc* đoán từ lời khách bằng luật nhẹ: hỏi giá/KM, còn hàng, đơn/vận đơn, đổi/trả, hẹn gọi lại, chính sách;
   - *đối tượng*: tên SP khách vừa nhắc khớp catalog (đọc tên, không đọc mã SKU), màu/size, mã đơn trong Call Brief;
   - *xưng hô* từ Call Brief;
   - *giọng điệu* theo tình huống: khách đang phàn nàn → nhận lỗi trước ("Dạ em xin lỗi chị, em kiểm tra ngay
     đơn…"); khách gọi lần 3 hết kiên nhẫn → ngắn, đi thẳng việc.
   Ví dụ: tồn kho + "máy lọc X" + màu trắng + chị → "Dạ chị đợi em chút, em xem màu trắng của mẫu X còn hàng không nhé."
3. **Tiếng đệm tối giản** ("Dạ…", "Vâng ạ, chị chờ em chút") khi không có slot.

**Chống lặp:** mỗi khung có nhiều biến thể; nhớ các câu đệm đã dùng trong cuộc gọi, không dùng lại biến thể đã
nói, không dùng cùng khung hai lượt liền. **An toàn:** câu đệm chỉ nhắc lại điều khách đã hỏi, **không chứa
claim** (không giá, không còn/hết hàng, không hứa) và vẫn đi qua guard theo câu. Kho khung là lớp chung theo loại
tool, kiểm bằng test diễn đạt lại và tập giữ riêng.

**Báo cáo trung thực:** trace ghi `first_sentence_kind = filler|content`; báo cáo song song **TTFA** và
**TTFA-nội dung** để không bị coi là lách chỉ số.

### 7.6. Prefetch trước khi chốt lượt (thay cho chạy sớm)

Chạy sớm cả harness trên bản nhận giọng tạm cần chế độ chỉ-đọc trong Action Guard của agent. Đó là L3 (§11),
**làm sau** khi loopback cho thấy cần. Trong lúc đó lớp voice làm phần an toàn tương đương:

- Partial ổn định có tên SP / mã đơn khớp catalog hoặc Call Brief → voice gọi trước **tool đọc qua MCP** (catalog,
  giá, tồn kho, trạng thái đơn) để làm nóng cache và lấy slot cho câu đệm. Không gọi tool ghi.
- Kết quả chỉ dùng cho câu đệm và màn nhân viên, **không** đưa vào agent. Giá agent nói vẫn do agent tự lấy từ
  tool trong lượt của nó.
- Đánh đổi: TTFA-nội dung chậm hơn phương án chạy sớm khoảng 0,3–0,7 s; TTFA vẫn giữ nhờ câu đệm.

### 7.7. TN tiếng Việt và TTS

**TN (`voice/tts_text.py`)** — tất định, có unit test, chạy **sau** guard:

| Câu đã qua guard | Lời đọc |
|---|---|
| `4.890.000đ` | bốn triệu tám trăm chín mươi nghìn đồng |
| `249k` / `249.000đ` | hai trăm bốn mươi chín nghìn đồng |
| `0982 123 456` | không chín tám hai, một hai ba, bốn năm sáu (ngắt nghỉ theo cụm) |
| `12/03`, `9:00` | ngày mười hai tháng ba, chín giờ |
| `SKU-AP-X` | tên sản phẩm từ catalog |
| `25m²`, `size L`, `COD` | hai mươi lăm mét vuông, "size L", "thanh toán khi nhận hàng" |

Guard kiểm con số dạng số, TN chỉ đổi cách đọc → con số khách nghe luôn khớp trace để chấm HR.

**TTS:** ZeroTTS local, giọng nữ miền Nam/Bắc cố định cho bot, một giọng khác cho "nhân viên" (khi nhân viên gõ
chữ). Stream theo câu; câu sau được tổng hợp trong lúc câu trước đang phát. ElevenLabs Flash là dự phòng khi
ZeroTTS lỗi/quá chậm (chuyển provider khi lỗi, không phải cờ cấu hình). Tiêu chí: **TTFB TTS p95 < 250 ms**,
người bản xứ chấm ≥ 30 câu chứa giá/SĐT/tên SP (phát âm số, dấu thanh, nhịp).

**Số đo ZeroTTS trên máy này** (CPU, giọng bot, 20 câu đọc; chi tiết Phụ lục B): chunk audio đầu **p50 176 ms, p95 344 ms**
(2 luồng) nên TTFB đạt; nhưng tốc độ tổng hợp **RTF p50 1,14, p95 2,0 — chậm hơn thời gian thực**. Câu dài sẽ bị đứt
quãng nếu phát ngay khi có chunk đầu. Hệ quả cho thiết kế: (1) giữ đệm phát vài trăm ms trước khi bắt đầu phát câu
(trừ vào ngân sách TTFA) hoặc cắt câu ngắn theo dấu phẩy; (2) thử chạy ZeroTTS trên GPU (onnxruntime-gpu) trước
khi chốt; (3) ElevenLabs Flash dự phòng nhiều khả năng cần dùng thật chứ không chỉ để dự phòng.
GPU 4 GB dùng chung STT + TTS: đo VRAM khi chạy cả hai ở 2 cuộc gọi; không đủ thì TTS chạy CPU.

### 7.8. Ngắt lời (barge-in)

```mermaid
flowchart TD
    A["VAD: có tiếng khi bot đang phát"] --> B{"≥ 300 ms tiếng nói?"}
    B -- không --> X["Bỏ qua"]
    B -- có --> C["Hạ âm lượng bot + lấy partial"]
    C --> D{"Phân loại"}
    D -- "Vang: partial trùng câu bot đang đọc" --> X2["Bỏ qua, khôi phục âm lượng"]
    D -- "Tiếng đệm: dạ/vâng/ừ/ờ ≤ 2 từ" --> E["Nói tiếp, ghi backchannel của khách"]
    D -- "Có nội dung / 'khoan đã' / câu hỏi" --> F["NGẮT"]
    F --> G["Dừng TTS + gửi 'flush' cho client (< 200 ms)"]
    G --> H["Bỏ các câu chưa phát; lượt agent chạy xong ở nền"]
    H --> I["Ghi heard / unheard vào log cuộc gọi"]
    I --> J["Lượt mới với lời khách"]
```

- **Đồng hồ phát:** chunk TTS có offset; client gửi lại vị trí phát qua data channel. Phần đã nghe = câu đã phát
  xong + phần câu đang phát cắt theo từ (word timestamp nếu TTS có, không thì theo tỷ lệ thời lượng).
- **Không hủy lượt của agent.** Hủy `run_stream` giữa chừng có thể bỏ dở việc ghi bộ nhớ sau một tool ghi, nên
  voice chỉ dừng *phát*: lượt agent chạy xong ở nền, bộ nhớ ghi đầy đủ như chat. Lời khách vừa chen thành lượt kế
  tiếp; runtime đã khóa theo `session_id` nên lượt sau chờ lượt trước xong.
- **Đánh đổi đã biết:** lịch sử của agent chứa cả câu trả lời đầy đủ, kể cả phần khách chưa nghe. Voice ghi
  `heard` / `unheard` vào log cuộc gọi và màn nhân viên; số "claim khách chưa nghe nhưng đã vào quote history" được
  đo trên loopback. Sửa tận gốc cần một API ở lõi (§11).

### 7.9. Bot đệm "dạ" khi khách nói dài

- Khi khách nói liên tục > ~6 s và có **khoảng ngừng ngắn giữa ý** (150–400 ms, Smart Turn thấp = chưa xong),
  phát tiếng đệm rất ngắn, âm lượng thấp hơn ("dạ", "vâng", "dạ vâng ạ"), tối đa một lần mỗi ~5 s, không lặp
  cùng từ liên tiếp.
- Tiếng đệm phát trên **kênh trộn riêng**, không phải một lượt trả lời: không vào lịch sử hội thoại, không đi qua
  LLM, không làm khách bị tính là "bị ngắt".
- Rủi ro: tiếng đệm lọt vào micro → bị nhận là lời khách. Barge-in đã có bước kiểm vang (trùng với âm bot vừa
  phát) nên bỏ qua được. Đo bằng loopback: tỷ lệ cắt lời nhầm và WER **không được tăng** khi bật tiếng đệm; nếu
  tăng thì sửa thông số, không giữ hai cấu hình.

### 7.10. Phân biệt người nói

| Tình huống | Cách làm |
|---|---|
| Bot ↔ khách | Tách theo đường truyền: audio vào là khách, audio ra là bot. Không cần diarization |
| Nhân viên nói bằng micro | Track WebRTC riêng của nhân viên → transcript gắn vai `staff` sẵn |
| File ghi âm mono | Thuộc `audio/` (offline), không thuộc voice |

### 7.11. Lỗi và fallback

| Sự cố | Hệ thống nói / làm gì |
|---|---|
| STT rác / im lặng lâu | Câu xin nói lại (biến thể); 3 lần → đề nghị gọi lại / chuyển người |
| Tool timeout | Fallback có sẵn của harness; câu đệm thứ hai trong lúc chờ |
| LLM chậm/lỗi | Hạn chót lượt; câu an toàn + `schedule.callback` nếu khách đồng ý |
| TTS lỗi | Chuyển ElevenLabs cho câu đó; ghi sự kiện |
| WebRTC rớt | Giữ phiên 30 s chờ nối lại; quá hạn → kết thúc, ghi episodic |
| GPU không có / hết VRAM | STT chạy CPU int8 (độ trễ cao hơn, ghi vào metrics) |

---

## 8. Nhân viên: nhận cuộc gọi và copilot

### 8.1. Nhận cuộc gọi (chat và voice)

1. `handoff_rules` quyết chuyển → bot nói câu chuyển máy (qua guard: không hứa điều chưa làm) → trạng thái
   `handoff_pending`, nhạc chờ nhẹ.
2. Workspace hiện handoff brief + Call Brief + transcript đầy đủ; nhân viên bấm **Nhận cuộc gọi**
   (`assigned_staff_id` như chat — hai người không nhận trùng).
3. Hai cách nói chuyện, chọn ngay trên màn hình và đổi qua lại được:
   - **Gõ chữ** → TTS giọng nhân viên → khách nghe. Chạy được trên một máy.
   - **Nói bằng micro** → track WebRTC của nhân viên trộn vào đầu ra cho khách; lời khách cũng phát sang nhân viên.
4. Bot im hoàn toàn khi nhân viên giữ cuộc gọi (owner = staff, cơ chế owner/version sẵn có). Nhân viên có thể
   **trả lại cho bot**.

### 8.2. Copilot cảnh báo cam kết sai

- Lời nhân viên (gõ, hoặc STT của track micro) đi qua `verifier.extract_claims` (hàm công khai của agent, dùng
  nguyên) để lấy claim giá/KM; voice đối chiếu với giá, KM còn hiệu lực lấy qua MCP (`pricing.get_quote`) và
  chính sách qua `mcp-rag`. Chỉ kiểm, không chặn lời nói thật.
- Sai → sự kiện `guard.alert{speaker:"staff"}` hiện ngay trên workspace kèm giá/chính sách đúng từ tool.
- Với chữ gõ: kiểm **trước khi** TTS đọc; nhân viên chọn "Vẫn gửi" hoặc "Sửa".
- Gợi ý: hiện dữ kiện đúng từ tool (giá hiện hành, tồn kho, chính sách liên quan) cạnh cảnh báo. Sinh bản nháp câu
  trả lời bằng harness khi nhân viên đang giữ cuộc gọi cần chạy agent mà không ghi bộ nhớ, tức sửa lõi, nên để sau (§11).

---

## 9. Ngân sách độ trễ và cách đo

### 9.1. Phân bổ

| Chặng | Mục tiêu p50 | Mục tiêu p95 | Ghi chú |
|---|---:|---:|---|
| Chờ commit lượt | 250 ms | 500 ms | Smart Turn + VAD |
| STT final | 160 ms | 400 ms | PhoWhisper base GPU đo 159 / 261 ms một cuộc gọi; dư cho 2 cuộc |
| Câu đầu (đệm hoặc nội dung) | 600 ms | 1.200 ms | Câu đệm kích sau ~700 ms nếu agent chưa có câu |
| TN + TTS chunk đầu | 120 ms | 250 ms | ZeroTTS |
| Transport + đẩy ra | 50 ms | 100 ms | Đo ở biên server |
| **TTFA** | **~1,3 s** | **≤ 2,5 s** | |

### 9.2. Đưa câu đầu về đích — theo thứ tự ưu tiên

1. Câu đệm theo ngữ cảnh do đồng hồ ở lớp voice kích (§7.5).
2. Prefetch tool đọc qua MCP từ partial (§7.6).
3. Model LLM chọn theo **p95** trên đúng bộ lượt voice, qua cấu hình model sẵn có (không sửa code agent).
4. Quá trần mà chưa có câu nội dung → câu đệm thứ hai; tool quá hạn thì agent tự fallback như chat.

Nếu đo xong mà **TTFA-nội dung** quá chậm để hội thoại tự nhiên, số đo đó là bằng chứng cho đề xuất sửa lõi ở §11.

### 9.3. Trace

Voice ghi trace riêng `outputs/voice/<call_id>.jsonl` (không sửa `evaluation/`), cùng tên trường với trace BTC
để `scripts/voice/latency_report.py` tổng hợp:

```json
"latency": {
  "ttfa_ms": 1420,
  "ttfa_content_ms": 1980,
  "voice": {
    "speech_end_ms": 0,
    "turn_commit_ms": 260,
    "stt_final_ms": 410,
    "harness_first_sentence_ms": 1150,
    "first_sentence_kind": "filler",
    "tts_first_chunk_ms": 1330,
    "first_audio_sent_ms": 1420,
    "prefetch": "hit",
    "barge_in": false,
    "denoise": "rnnoise"
  }
}
```

- **t0 = khung có tiếng cuối cùng** theo VAD (mốc chặt nhất); báo thêm theo mốc sự kiện VAD để minh bạch.
- **t1 = byte audio đầu rời server** (biên backend, đúng luật BTC).
- ≥ 100 lượt, bỏ 3 lượt đầu, chạy cả **2 cuộc gọi đồng thời**; báo p50/p95 từng chặng (waterfall).

### 9.4. Bộ test voice và cách đo TTFA

BTC quy định **cách đo** TTFA (≥ 100 lượt, biên backend, bỏ 3 lượt khởi động, p95) nhưng **không phát bộ test
voice**. Nhóm tự dựng bộ đo từ dữ liệu sẵn có, bằng **loopback**: một khách ảo gọi vào đúng pipeline voice như
một cuộc gọi thật.

**Nguyên liệu:**

| Nguồn | Dùng làm |
|---|---|
| `dataset/generated/test_set/public` (50 kịch bản, ~367 lượt khách) và `private_v2` (40 kịch bản, ~350 lượt) | Lời khách theo kịch bản, cùng bộ với eval chat → so được kênh voice với chat |
| ZeroTTS + giọng clone 3 miền (`models/zerotts/voice_packs`, `custom_voices`) | Giọng khách; luôn khác giọng bot, chia đều Bắc/Trung/Nam |
| Bộ trộn nhiễu trong `scripts/voice/bench_asr.py` (đường phố SNR 10 dB, điện thoại 8 kHz) | ≥ 20% số lượt có nhiễu, cố định seed |
| Customer simulator sẵn có | Chế độ hội thoại động |

**Quy trình một lượt:**

```mermaid
sequenceDiagram
    participant L as loopback.py (khách ảo)
    participant V as Pipeline voice
    participant A as Agent
    L->>L: chọn lượt khách kế tiếp → ZeroTTS → (trộn nhiễu)
    L->>V: đẩy audio theo frame 20 ms, ĐÚNG tốc độ thực
    Note over L: hết clip → ghi t0 (chính xác tuyệt đối)
    L->>V: tiếp tục đẩy im lặng (như micro thật)
    V->>V: VAD → chốt lượt → PhoWhisper final
    V->>A: run_stream
    A-->>V: câu đã qua guard
    V-->>L: byte audio đầu → t1 (đo ở server)
    Note over V: TTFA = t1 − t0
    V-->>L: phát hết câu trả lời
    L->>L: chờ bot nói xong + khoảng nghỉ ngẫu nhiên 0,3–1 s → lượt kế
```

- **t0 lấy từ chính khách ảo**: thời điểm sample cuối của clip lời khách được đẩy vào. Không phụ thuộc VAD, nên là
  mốc chặt và đúng nhất. Trace ghi thêm mốc theo sự kiện VAD để khớp định nghĩa chữ của BTC; báo cáo nêu cả hai.
- **Đẩy theo thời gian thực**, không tua nhanh, để chốt lượt (im lặng, Smart Turn), khử nhiễu, partial của
  PhoWhisper chạy như cuộc gọi thật.
- **Không chen lời** trong chế độ đo TTFA: khách ảo chỉ nói sau khi bot dứt câu. Ngắt lời đo ở bộ riêng (dưới).
- **Hai cuộc gọi song song** suốt lượt đo: vừa nhanh gấp đôi (~25–30 phút cho ~360 lượt), vừa chứng minh chỉ tiêu
  ≥ 2 phiên đồng thời với chính con số p95 đó.
- Bộ nhớ mỗi lượt chạy dùng SQLite riêng như `run_eval.py`, để lượt đo sau không thấy dữ liệu lượt đo trước.

**Hai chế độ:**

| Chế độ | Lời khách | Cho ra |
|---|---|---|
| **Theo kịch bản** (chính) | Câu cố định trong kịch bản, theo thứ tự | TTFA p50/p95, Call Brief latency, và RQR/CCR/TSR/HR kênh voice **trên cùng bộ test với chat** → bảng voice vs chat vs baseline. Lặp lại được |
| **Simulator** | Simulator nghe transcript câu bot (lấy từ trace) và sinh câu tiếp; kiên nhẫn giảm dần | Hội thoại tự nhiên hơn, đúng yêu cầu simulator M2; số TTFA báo cáo kèm |

**Các bộ đo phụ** (cùng `loopback.py`, đầu vào khác):

| Bộ | Cách làm | Chỉ số |
|---|---|---|
| Ngắt lời | Khách ảo chen câu ngẫu nhiên khi bot đang nói, trộn ba loại: câu có nội dung, tiếng đệm "dạ/vâng", im lặng | Thời gian dừng phát, barge-in đúng/sai, tiếng đệm bị coi là ngắt |
| Ngập ngừng | Chèn khoảng ngừng 300–900 ms giữa câu ("để chị xem… ờ… màu trắng") | Tỷ lệ cắt lời nhầm, endpoint p50/p95 |
| Bot đệm "dạ" | Lượt khách dài > 8 s, bật/tắt tiếng đệm để so | Cắt lời nhầm và WER không được tăng |

**Đối chiếu với giọng thật:** loopback dùng giọng TTS và nhiễu tổng hợp, nên báo cáo kèm **20–30 lượt gọi bằng
giọng người** (thành viên nhóm, tự nguyện) qua softphone `/chat`, đo cùng trace. Nếu p95 của nhóm lượt người thật
lệch xa loopback, báo cáo nêu rõ và giải thích.

**Chạy và báo cáo:**

```powershell
.\.venv\Scripts\python.exe -m ecommerce_callcenter_agent.voice.loopback --suite public --mode scripted --concurrency 2 --noise-ratio 0.25 --out runs/voice/public
```

```powershell
.\.venv\Scripts\python.exe scripts/voice/latency_report.py runs/voice/public
```

Báo cáo gồm: n lượt (sau khi bỏ 3), TTFA và TTFA-nội dung p50/p95, waterfall từng chặng, Call Brief p95, tách theo
sạch/nhiễu và theo miền; máy, GPU, model STT/LLM/TTS, ngày chạy — đúng mục "Quy tắc đo" của
[huong-dan-do-latency.md](../../../evals/huong-dan-do-latency.md).

---

## 10. Giao tiếp với frontend

### 10.1. Kênh

| Luồng | Kênh |
|---|---|
| Audio khách ↔ server | WebRTC (Opus) |
| Audio nhân viên ↔ server (khi nói) | WebRTC thứ hai cho cùng cuộc gọi |
| Sự kiện cho softphone khách | WebRTC data channel (JSON) |
| Sự kiện cho workspace | SSE của voice `GET /voice/calls/{id}/events` |
| Điều khiển | REST `/voice/*` |

Màn cuộc gọi dùng **SSE riêng của voice** `GET /voice/calls/{id}/events`, đẩy thẳng từ bộ nhớ tiến trình nên phụ
đề không giật. Voice vẫn ghi tin nhắn và sự kiện chính vào `chat.sqlite` qua hàm công khai của store để cuộc gọi
hiện trong hàng chờ, lịch sử, bàn giao như chat. SSE của chat (`/conversations/{id}/events`) giữ nguyên.

### 10.2. API

| Method | Path | Việc |
|---|---|---|
| `POST` | `/voice/calls` | `{phone?, call_date}` → `{call_id, conversation_id}`; tạo conversation kênh `hotline` |
| `POST` | `/voice/calls/{id}/offer` | SDP offer của khách → answer |
| `POST` | `/voice/calls/{id}/hangup` | Kết thúc, ghi episodic |
| `GET`  | `/voice/calls` | Cuộc gọi đang diễn ra |
| `POST` | `/voice/calls/{id}/takeover` | `{staff_id}` nhân viên nhận cuộc gọi |
| `POST` | `/voice/calls/{id}/staff/offer` | SDP của nhân viên khi nói bằng micro |
| `POST` | `/voice/calls/{id}/staff/say` | `{staff_id, text, force?}` nhân viên gõ → copilot kiểm → TTS |
| `POST` | `/voice/calls/{id}/release` | Trả cuộc gọi lại cho bot |

### 10.3. Sự kiện (một schema cho data channel, SSE và trace)

```jsonc
{"type":"call.state",         "state":"connecting|identifying|greeting|listening|thinking|speaking|handoff_pending|staff_active|ended"}
{"type":"brief.ready",        "latency_ms":820, "brief":{/* CallBrief đã che PII */}}
{"type":"transcript.partial", "turn_id":"t7","speaker":"customer","text":"cho chị hỏi cái máy lọc","stable_until":18}
{"type":"transcript.final",   "turn_id":"t7","speaker":"customer|staff","text":"...","confidence":0.91}
{"type":"turn.commit",        "turn_id":"t7","endpoint_ms":240,"prefetch":"hit|miss|none"}
{"type":"agent.sentence",     "turn_id":"t7","seq":0,"speaker":"bot|staff","kind":"filler|content","text":"..."}
{"type":"agent.audio",        "turn_id":"t7","seq":0,"state":"started|finished"}
{"type":"backchannel",        "by":"bot|customer","text":"dạ"}
{"type":"tool.call",          "turn_id":"t7","name":"pricing.get_quote","status":"started|ok|error","ms":310}
{"type":"barge_in",           "turn_id":"t7","heard":"Dạ mẫu X hiện giá","unheard":"4.890.000đ ạ.","class":"interrupt|backchannel|echo"}
{"type":"guard.alert",        "turn_id":"t7","speaker":"staff","rule":"unsupported_price","expected":"4.890.000đ"}
{"type":"copilot.suggestion", "turn_id":"t7","text":"..."}
{"type":"latency.turn",       "turn_id":"t7","ttfa_ms":1420,"ttfa_content_ms":1980,"breakdown":{}}
{"type":"handoff",            "handoff_id":"...","reason":"..."}
```

Client → server (data channel): `{"type":"playback","seq":0,"position_ms":1830}`, `{"type":"flush_ack"}`.
Server → client: `{"type":"flush"}` (xả buffer phát khi bị ngắt).

### 10.4. Màn hình

**`/chat` — Softphone khách** (nút **Gọi hotline** cạnh khung chat):
ô SĐT (thay caller ID), **nguồn âm: Micro / File kịch bản**, nút gọi/cúp, sóng âm hai chiều, phụ đề, trạng thái.

**`/workspace/calls/:id` — Cuộc gọi**:

| Khu vực | Nội dung |
|---|---|
| Trái | Call Brief (kèm ms đã nạp), hồ sơ, timeline bộ nhớ (đã có) |
| Giữa | Transcript: xám = partial, đen = final; câu bot tô đang phát/đã phát; vạch đỏ chỗ bị ngắt + phần đã nghe; nhãn câu đệm |
| Phải | Tool call theo thời gian, **cảnh báo copilot**, gợi ý câu trả lời |
| Dưới | Waterfall độ trễ từng lượt + p50/p95 cuộc gọi; **Nhận cuộc gọi** · **Gõ / Nói** · **Trả lại bot** |

### 10.5. Demo một máy và hai máy

WebRTC ở đây là **trình duyệt ↔ server**, không phải tab ↔ tab.

| | Một máy | Hai máy |
|---|---|---|
| Khách | Cửa sổ `/chat`, nguồn âm **File kịch bản** hoặc micro | Máy A, micro thật |
| Nhân viên | Cửa sổ `/workspace` cạnh bên; khi nhận cuộc gọi dùng **gõ chữ**, hoặc nói nếu khách đang chạy file kịch bản | Máy B, nói bằng micro thật |
| Lưu ý | Micro dùng được trên `http://localhost` không cần HTTPS; **đeo tai nghe**; đặt hai cửa sổ cạnh nhau, không chuyển tab | Máy B truy cập qua IP LAN → **cần HTTPS** để trình duyệt cho dùng micro (chứng chỉ tự ký hoặc `mkcert`); cùng mạng LAN thì không cần TURN |
| ≥ 2 phiên | Mở thêm một tab `/chat` chạy file kịch bản, hoặc loopback song song | Như một máy |

Kịch bản demo (C.6 của đề) bằng giọng: Cuộc 1 tư vấn + báo giá + "để hỏi chồng"; Cuộc 2 gọi lại → Brief < 3 s →
mở đầu tiếp nối → khách chen lời → chốt đơn; Cuộc 3 hỏi vận đơn/đổi size → khách đòi gặp người → nhân viên nhận
cuộc gọi, báo sai giá → copilot cảnh báo.

---

## 11. Lõi agent: sửa có cách ly

Quyết định ngày 2026-11-23: sửa lõi agent được, với điều kiện **chat không đổi**. Mỗi thay đổi dưới đây chỉ chạy khi
request của voice yêu cầu, mặc định đi đúng đường cũ.

| # | Thay đổi | Kích hoạt bởi | Chỗ sửa |
|---|---|---|---|
| L5 | **Lượt mở đầu cuộc gọi không có lời khách**: `runtime.open_call_stream(...)` chạy identity → retrieval → brief → câu mở đầu (tiếp nối nếu khách quay lại; chào + tự giới thiệu trợ lý ảo nếu mới). Cạnh `continue_session`, không dùng chung cờ `final_continuation` (cờ đó bỏ cả identity lẫn retrieval) | Chỉ voice gọi | `agent/runtime.py`, `agent/contracts.py`, `agent/context.py`, `agent/request.py` (ghi chú `OPENING_NOTE`) |
| L1 | `AgentRequest.output_mode` (`text` mặc định / `speech`): ghi chú văn phong thoại thêm vào `turn_contract` | `output_mode="speech"` | `agent/contracts.py`, `agent/runtime.py`, `agent/request.py` |
| L2 | Sự kiện `tool_planned` qua stream writer, trước khi chạy tool | Luôn phát; chỉ voice đọc | `agent/nodes/tool.py` |
| L3 | `run_stream(read_only=True)` + `promote` / `discard`: chạy trước chỉ-đọc, không ghi bộ nhớ cho tới khi lượt được xác nhận | `read_only=True` | `agent/runtime.py`, `agent/nodes/tool.py` |
| L4 | Hủy an toàn sau tool ghi + `record_heard()`: bộ nhớ chỉ giữ phần khách đã nghe | Chỉ voice gọi | `agent/runtime.py`, `memory/` |

**Cổng chống hồi quy cho chat** (làm trước mọi sửa lõi, chạy sau mỗi thay đổi):

1. `tests/test_chat_prompt_snapshot.py`: chạy 3 kịch bản chat (hotline dạng transcript, Fanpage, Zalo) hai cuộc gọi qua
   runtime thật với client ghi lại mọi request gửi LLM, so với `tests/golden/chat_prompt_snapshot.json` được ghi **trước**
   khi sửa lõi. Lệch một ký tự là fail. Prompt hệ thống tĩnh được thay bằng chỗ giữ chỗ để sửa lời văn của nó không
   làm vỡ golden.
2. Toàn bộ unit test (`python -m unittest discover -s tests -t .`).
3. Eval chat/BTC trên bộ mẫu cố định, cùng model: RQR/CCR/TSR/HR và số lần gọi tool trong mức nhiễu so với mốc.

Mỗi thay đổi L1–L5 là một bước riêng, có test riêng; L3, L4 chỉ làm sau khi loopback cho thấy cần (§9.4).

**Phần voice vẫn tự làm, không cần lõi:** TN, câu đệm theo đồng hồ khi chưa có `tool_planned`, prefetch tool đọc qua MCP,
barge-in dừng phát, copilot (`verifier.extract_claims`), SSE riêng của voice.

## 12. Tài nguyên, đồng thời, chi phí

- Mỗi cuộc gọi = một Pipecat pipeline (asyncio task); `AgentRuntime` đã khóa theo `session_id`.
- Dùng chung: Silero VAD, Smart Turn (ONNX CPU), **một PhoWhisper trên GPU** với hàng đợi ưu tiên final > partial,
  ZeroTTS (GPU hoặc CPU tùy VRAM), RNNoise/DeepFilterNet theo cuộc gọi.
- Máy demo: RTX 3050 Laptop 4 GB, i7 Alder Lake 16 luồng, 15,6 GB RAM. CUDA của CTranslate2 cần cuBLAS 12 +
  cuDNN 9: cài `nvidia-cublas-cu12`, `nvidia-cudnn-cu12` vào venv (script cài đặt kiểm và báo thiếu).
- Chi phí / phút gọi: STT ≈ 0 (local), TTS ≈ 0 (ZeroTTS; ElevenLabs chỉ khi dự phòng), LLM theo token đo thực tế
  (giá gpt-4o-mini ở BENCHMARK.md §2.3). Báo cáo trong bảng chi phí mỗi cuộc gọi.
- Mở rộng: tách `voice/` thành worker sau LiveKit khi có SIP; harness, MCP giữ nguyên.

---

## 13. Kiểm thử và đánh giá

| Lớp | Nội dung |
|---|---|
| Unit | TN (tiền, SĐT, ngày, SKU), FillerComposer (không claim, không lặp, đúng slot), phân loại barge-in, TurnManager (luật ngữ nghĩa), local agreement của partial, copilot |
| Paraphrase + held-out | Mọi luật ngôn ngữ (tiếng đệm, từ treo, khung câu đệm) — theo quy ước dự án |
| Tích hợp | Pipeline với STT/TTS giả lập: dừng phát đúng câu, log heard/unheard, câu đệm không chèn khi đã có câu nội dung, prefetch không gọi tool ghi |
| Không hồi quy lõi | Toàn bộ unit test hiện có + một lượt eval chat/BTC: kết quả phải giữ nguyên vì voice không sửa lõi |
| **Loopback** | Khách ảo gọi vào pipeline thời gian thực: lời khách theo kịch bản hoặc simulator → ZeroTTS → trộn nhiễu (≥ 20%) → micro ảo; 2 cuộc đồng thời; bộ phụ cho ngắt lời, ngập ngừng, tiếng đệm (§9.4) |
| Chỉ số | TTFA / TTFA-nội dung p50/p95, Call Brief, WER/CER + Entity Acc theo điều kiện nhiễu, tỷ lệ cắt lời nhầm, barge-in đúng/sai, tỷ lệ prefetch trúng, tỷ lệ câu đệm thừa, số claim chưa nghe đã vào quote history, RQR/CCR/TSR/HR kênh voice so với chat và baseline, chi phí/phút |

---

## 14. Rủi ro

| Rủi ro | Giảm thiểu |
|---|---|
| Câu nội dung của agent quá chậm để nghe tự nhiên | Câu đệm + prefetch + model nhỏ; báo cáo TTFA-nội dung; nếu vẫn kém, đề xuất L3 (§11) |
| GPU 4 GB không đủ cho STT + TTS × 2 cuộc gọi | TTS sang CPU; PhoWhisper int8_float16 |
| Smart Turn kém với giọng miền | Đo trước; VAD + luật làm sàn |
| Khử nhiễu làm tăng WER | Chọn bằng số đo trên BTC + nhiễu thực tế |
| Tiếng đệm của bot gây cắt lời nhầm | Kiểm vang trong barge-in; loopback đo trước/sau |
| STT sai số tiền/SĐT | Gợi ý từ vựng theo cuộc gọi; không đoán chữ số; đọc lại xác nhận |
| Prefetch gọi nhầm tool ghi | Prefetch chỉ có danh sách tool đọc cố định + test |
| Lịch sử agent chứa phần khách chưa nghe | Log heard/unheard, đo trên loopback; L4 nếu số đo cho thấy ảnh hưởng |
| Voice lấn thời gian M1 (cảnh báo của đề) | Lộ trình có cổng: giai đoạn sau chỉ bắt đầu khi số đo giai đoạn trước đạt |

---

## 15. Lộ trình và nghiệm thu

| Giai đoạn | Nội dung | Xong khi |
|---|---|---|
| **0. Đo** | ~~STT PhoWhisper vs Whisper~~ (đã đo, Phụ lục A); TTFB ZeroTTS + chấm phát âm; Smart Turn trên 3 miền; khử nhiễu trên BTC + nhiễu thực tế | Chốt model STT, cấu hình khử nhiễu, tham số chờ lượt bằng số |
| **1. Pipeline lõi** | `voice/` Pipecat + SmallWebRTC; VAD + Smart Turn; PhoWhisper partial/final; TN + ZeroTTS; HarnessBridge; softphone `/chat`; màn cuộc gọi `/workspace`; SSE đẩy | Gọi từ trình duyệt, 2 cuộc đồng thời, Call Brief ≤ 3 s, demo Cuộc 1–2 bằng giọng |
| **2. Độ trễ và tự nhiên** | Câu đệm theo ngữ cảnh; prefetch; barge-in (dừng phát, log heard/unheard); bot đệm "dạ"; loopback ≥ 100 lượt | **TTFA p95 ≤ 2,5 s** trên loopback có nhiễu; chỉ số M1 kênh voice báo cáo cạnh chat |
| **3. Nhân viên** | Nhận cuộc gọi gõ/nói, trả lại bot, copilot cảnh báo + dữ kiện đúng từ tool | Demo Cuộc 3 có chuyển máy và cảnh báo |
| Sau đợt | L1–L4 nếu số đo cần; LiveKit + SIP trunk, voiceprint, worker nhiều máy | |

---

## Phụ lục A — Đo STT trên máy này

**Ngày đo:** 2026-11-23. **Máy:** Windows 11, i7 Alder Lake 16 luồng, 15,6 GB RAM, RTX 3050 Laptop 4 GB.
faster-whisper 1.2.1, CTranslate2 4.8.5. PhoWhisper chuyển từ `vinai/PhoWhisper-{base,small}` sang CTranslate2
float16; CPU chạy int8.

**Cách đo (mô phỏng chế độ realtime):**

- 12 file trong `dataset/generated/audio_zerotts/cloned`, chọn ngẫu nhiên có seed, 4 file mỗi miền (Bắc/Trung/Nam).
- Cắt mỗi file thành câu bằng Silero VAD (im lặng 250 ms, tối đa 10 s/câu; trung vị 5–7 s). Mỗi câu giải mã
  **độc lập** (`condition_on_previous_text=False`, không timestamp, `beam_size=1`), đúng như final của một lượt
  thoại. Thời gian giải mã đo trên từng câu; WER/CER tính trên toàn hội thoại ghép lại.
- Tham chiếu: `dataset/generated/asr/ground_truth.json`, ghép mọi lượt; cả hai phía qua `normalize_asr_text` rồi
  chuẩn hóa kiểu BTC (chữ thường, bỏ dấu câu).
- Điều kiện: **sạch**; **nhiễu đường phố** (tiếng ầm giao thông + tiếng xì SNR 10 dB, tiếng người nền SNR 15 dB);
  **điện thoại** (8 kHz, lọc 300–3.400 Hz, nén µ-law, nhiễu SNR 20 dB). Bộ audio hiện có không có file nhiễu
  nào, nên nhiễu là tổng hợp.
- CPU: 6 file × 6 câu đầu, chỉ đo thời gian.

**Tái lập:**

```powershell
.\.venv\Scripts\ct2-transformers-converter.exe --model vinai/PhoWhisper-base --output_dir models/asr/phowhisper-base-ct2 --copy_files tokenizer.json preprocessor_config.json --quantization float16
```

```powershell
.\.venv\Scripts\python.exe scripts/voice/bench_asr.py --models small,models/asr/phowhisper-base-ct2,models/asr/phowhisper-small-ct2 --device cuda --compute float16 --conditions clean,noisy,phone --n 12 --out outputs/voice-asr-bench-gpu.json
```

```powershell
.\.venv\Scripts\python.exe scripts/voice/bench_asr.py --models small,models/asr/phowhisper-base-ct2,models/asr/phowhisper-small-ct2 --device cpu --compute int8 --conditions clean --n 6 --max-utts 6 --out outputs/voice-asr-bench-cpu.json
```

Chạy GPU cần cuBLAS 12 + cuDNN 9 trên PATH. Lần đo này trỏ tạm vào DLL CUDA của một bản torch trong cache uv;
cài đặt chính thức dùng `nvidia-cublas-cu12` + `nvidia-cudnn-cu12`.

**Ghi chú:** WER Whisper small ở đây (17%) cao hơn số 9,1% của `audio/` vì `audio/` có thêm sửa tên SP và chuẩn hóa
riêng, và giải mã cả file có ngữ cảnh; ở đây mọi model giải mã từng câu không ngữ cảnh, không sửa hậu kỳ, nên chỉ
so sánh **giữa các model** với nhau. PhoWhisper small trên CPU chậm bất thường (p95 4,2 s); chưa điều tra vì không
chọn bản này.

---

## Phụ lục B — Đo ZeroTTS trên máy này

**Ngày đo:** 2026-11-24, CPU i5-12500H (4 nhân P + 8 nhân E, 16 luồng), onnxruntime 1.31.1 chỉ có
`CPUExecutionProvider`. Script `scripts/voice/bench_tts.py`, 20 câu đã ở dạng lời đọc, `synthesize_stream` mặc định
(chunk đầu 1 khung = 80 ms audio, tăng dần tới 16 khung), giọng bot `A1qIjbHfvxQW59Ob0CvG`.

| Số luồng ONNX | TTFB p50 / p95 | Tổng 1 câu p50 | RTF p50 / p95 |
|---:|---:|---:|---:|
| **2** | **176 / 344 ms** | 4,7 s | **1,14 / 2,01** |
| 4 | 406 / 778 ms | 5,0 s | 1,76 / 2,75 |
| 6 | 1.017 / 1.221 ms | 14,1 s | 4,57 / 4,78 |

Nhận xét: nhiều luồng hơn thì **chậm hơn** (CPU lai P/E, luồng rơi vào nhân E); chọn 2 luồng. Lần chạy đầu ở 4 luồng
cho TTFB p50 162 ms / RTF 1,25 khi máy rảnh, nên số đo dao động theo tải nền (một session khác đang chạy eval cùng
máy); số cuối cùng phải đo lại khi máy rảnh, kèm lúc 2 cuộc gọi chạy cùng lúc. RTF > 1 nghĩa là chưa đủ nhanh cho
phát liên tục; xem hệ quả ở §7.7.

---

## Nguồn tham khảo

- Pipecat Smart Turn: [github.com/pipecat-ai/smart-turn](https://github.com/pipecat-ai/smart-turn) ·
  [Smart Turn v3](https://www.daily.co/blog/announcing-smart-turn-v3-with-cpu-inference-in-just-12ms/) ·
  [Pipecat docs](https://docs.pipecat.ai/server/utilities/turn-detection/smart-turn-overview)
- PhoWhisper: [huggingface.co/vinai/PhoWhisper-small](https://huggingface.co/vinai/PhoWhisper-small)
- TTS: [ZeroTTS](https://huggingface.co/Pragmaticl/ZeroTTS) · [ElevenLabs Vietnamese](https://elevenlabs.io/text-to-speech/vietnamese)
- STT cloud đã cân nhắc và không chọn: [Soniox Vietnamese](https://soniox.com/speech-to-text/vietnamese) ·
  [Deepgram Vietnamese](https://deepgram.com/product/speech-to-text/vietnamese)

---

## Phụ lục D. Kết quả triển khai bước 07–11 (ghi lại khi làm)

**Âm thanh hai chiều (bước 07).** Dùng `SmallWebRTCConnection` của Pipecat (aiortc) cho SDP, track và kênh dữ liệu;
`voice/pipeline.py` tự làm phần quyết định (48 → 16 kHz, RNNoise chỉ cho đường VAD, `TurnManager`, STT cuối, barge-in
bằng `barge_in.classify`). Sự kiện đi qua SSE của cuộc gọi, **không** qua data channel (một đường cho softphone và màn
nhân viên); data channel chỉ là kênh giữ kết nối của SmallWebRTC. Không có tin `playback`/`flush`: vị trí đã phát tính
từ khung server gửi ra, cộng `audio.playout_delay_ms` lúc chốt hết lượt. Bot chỉ chào sau khi âm thanh nối (hoặc sau
`calls.audio_wait_ms` nếu người gọi chỉ gõ chữ). Import aiortc/PyAV/Pipecat mất vài giây nên chạy ngoài event loop.
Test: `tests/voice/test_pipeline.py` (client aiortc thật; STT/TTS/VAD giả), kèm test chat không chậm đi khi có 2 cuộc gọi.
Chạy test asyncio phải tắt debug mode (`RealtimeTestCase`), nếu không 50 khung/giây mỗi chiều chậm hơn thời gian thực.

**Nhân viên và copilot (bước 08).** `takeover` dùng `accept_handoff` sẵn có (người thứ hai → 409 `already_assigned`);
bot im vì owner = staff. `staff/say`: copilot kiểm **trước** khi đọc, có cảnh báo thì giữ lại (`sent:false`) và nhân
viên chọn "Vẫn gửi" (`force`) hoặc sửa. `staff/offer`: micro nhân viên nối vào cuộc gọi, hai chiều; lời nói được STT
và đi qua copilot sau khi đã nói. Copilot dùng `extract_claims`/`unsupported_claims` nguyên vẹn với giá từ
`pricing.get_quote` qua client MCP riêng; không xác minh được thì không cảnh báo. **`release` chưa làm** (cần trạng thái
`released` ở chat store và kiểu `handoff_status` của agent; chờ duyệt) — endpoint vẫn trả 501.

**Bot đệm "dạ" (bước 09).** Bỏ prefetch của voice vì agent đã có `agent/prefetch.py`. "Dạ"/"Vâng" trên kênh trộn
riêng, tối đa 1 lần / 5 s, không vào lịch sử hay transcript. Chưa có số so bật/tắt (cần loopback giọng thật).

**Loopback và TTFA (bước 10–11).** `voice/loopback.py` + `voice/report.py` + `scripts/voice/latency_report.py`. Số đo đầu
tiên với STT/TTS/VAD thật và agent giả (chỉ phần voice, 10 lượt, 2 cuộc song song, nhiễu): TTFA p50 1,46 s / p95 1,77 s,
sau khi chặn chunk ZeroTTS ở 4 khung và thêm cache câu đệm; số đo hiện hành với LLM thật xem tại [BENCHMARK_VOICE.md](../benchmarks/BENCHMARK_VOICE.md).
Sửa kèm: ZeroTTS đọc `meta.json` của giọng bằng cp1252 trên Windows nên không nạp được giọng có tên tiếng Việt
(`_utf8_text_files()` trong `voice/tts.py`).
