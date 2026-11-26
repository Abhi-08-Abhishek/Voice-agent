# Real-Time Voice Pipeline Design

## 1. Two Supported Engine Modes

Each `AgentVersion` declares an `engine_mode`:

1. **`cascaded` (Default for Sales Workflows):** `Audio In → Noise Suppression → VAD + Turn Detector → Streaming STT → LLM + Tools → Streaming TTS → Audio Out`
   - Best for deterministic sales stage progression, strict tool schemas, predictable per-minute cost, and language-specialized Indian models.
2. **`realtime_multimodal` (Optional High-Prosody Mode):** `Audio In → LiveKit AgentSession → OpenAI Realtime / Gemini Live → Audio Out`
   - Evaluated via benchmark for ultra-low latency and natural intonation; shares the same tool registry and session persistence hooks.

## 2. Language & Provider Matrix (Verified Stack)

| Role | English | Hindi / Hinglish (Code-Mixed) | Notes |
| :--- | :--- | :--- | :--- |
| **Primary Streaming STT** | Deepgram `nova-3` | Sarvam AI `saaras` (or Deepgram `nova-3`) | WebSocket streaming emits partial transcripts for turn detection. |
| **Batch / QA Fallback STT** | Groq `whisper-large-v3-turbo` | Groq `whisper-large-v3-turbo` | Request-based REST (not continuous streaming); used for post-call QA or non-realtime transcription. |
| **Primary Streaming TTS** | Cartesia Sonic / ElevenLabs | Sarvam AI `bulbul` / Cartesia Sonic / ElevenLabs | Low TTFA streaming audio chunks cancellable on barge-in. |
| **Optional English TTS** | Groq `canopylabs/orpheus-v1-english` | **Not Supported** | Groq deprecated `playai-tts`; Orpheus v1 supports EN & Saudi AR only (200-char input cap). |
| **Turn Detection & VAD** | `silero.VAD` + `MultilingualModel` | `silero.VAD` + `MultilingualModel` | Semantic turn prediction prevents cutting off thinking pauses. |
| **Noise Filtering** | `BVCTelephony` (SIP) / `BVC` (WebRTC) | `BVCTelephony` (SIP) / `BVC` (WebRTC) | Removes background voices on noisy mobile calls (LiveKit Cloud or licensed denoiser). |

## 3. Turn Lifecycle & Barge-In Handling

1. **Incoming Audio:** Telephony 8kHz/16kHz PCM flows through LiveKit SIP into `AgentSession`.
2. **Speech & Turn End:** Silero VAD detects voice activity; streaming STT emits incremental transcripts; `MultilingualModel` predicts end-of-turn probability so short thinking pauses (*"Ek second..."*) do not trigger premature responses.
3. **LLM + Sales State + Tools:**
   - Sales state machine tracks stage (`INTRODUCTION → DISCOVERY → QUALIFICATION → PRODUCT_DISCUSSION → OBJECTION_HANDLING → INTEREST_CONFIRMATION → APPOINTMENT → HUMAN_HANDOFF → CLOSING → COMPLETED`).
   - Fast tools (e.g., `search_knowledge_base` <150ms, `check_calendar_slot`) execute synchronously with a brief conversational filler if >350ms.
   - Slow writes (`append_google_sheet`, `send_gmail_followup`, `create_crm_note`) enqueue onto ARQ non-blocking.
4. **Streaming TTS & Interruption:** LLM tokens stream sentence-by-sentence into TTS; audio frames publish immediately to the LiveKit room. If the user speaks during playback, `AgentSession` aborts TTS generation, clears buffered audio frames, marks the truncated assistant segment in transcript state, and switches back to listening.

## 4. Measured Latency & Observability Targets

- **Targets (Cascaded Streaming Pipeline):**
  - `p50` end-of-user-turn → first audible audio byte: **< 1.0 s**
  - `p95` end-of-user-turn → first audible audio byte: **< 1.8 s**
- **Telemetry (OpenTelemetry → Langfuse):**
  - Every turn emits `stt_ms`, `rag_ms`, `llm_ttft_ms`, `tts_ttfa_ms`, `tool_ms`, `barge_in_cancel_ms`, and `turn_e2e_ms`.
  - Every session records actual provider usage units (`stt_audio_seconds`, `llm_input_tokens`, `llm_output_tokens`, `tts_characters`, `sip_billable_seconds`) into `call_usage_metrics`—never hardcoding estimated costs as actuals.
