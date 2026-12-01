# Voice pipeline

`voice_worker.main` handles each LiveKit room dispatch. It loads the reserved call and its saved agent version, resolves the selected provider credentials, creates the shared knowledge retriever and external tool bridge, and starts an `AgentSession`.

## Audio modes

In cascaded mode, Silero VAD detects speech, the selected STT adapter transcribes it, the selected LLM produces a response, and the selected TTS adapter streams audio. Turn handling uses VAD. The removed semantic turn detector plugin is not part of the runtime.

Realtime mode uses the explicitly selected OpenAI or Google realtime model. Its provider configuration must also supply `chat_model` for text chat and post-call processing. Provider construction validates supported options rather than quietly ignoring unknown settings. Google Cloud TTS uses service-account credentials; an AI Studio API key is not a replacement.

Model, voice, language, and supported provider options come from the saved configuration. Missing or mismatched provider IDs fail with a configuration error. No alternate provider or default voice is substituted after failure.

## Conversation behavior

The shared `agent_core.workflow` validates enabled stages and required earlier steps. Qualification answers must match configured fields and types. The completion score measures required fields answered; it does not invent lead quality points.

Knowledge queries use the same `KnowledgeService` as chat, including saved source links, confidence thresholds, vector retrieval, and optional graph retrieval. FAQ cache entries are scoped to an agent version and invalidated when source content changes. Cache misses proceed to normal retrieval.

Chat-to-voice history is scoped to the same widget visitor, bounded, and wrapped as untrusted data. Claimed visitor contact information does not unlock customer memory.

External MCP and Composio actions go through the shared permission registry. Approval, argument validation, timeout, and idempotency rules apply in both chat and voice. The agent receives the recorded result and must not promise pending or unknown actions have completed.

Booking confirms a persisted internal appointment ID. Calendar availability is checked only through configured external tools; an internal appointment does not establish an external booking. Handoff distinguishes request, transfer acceptance, and failure. A configured voicemail message may be spoken; it does not imply an email was sent.

## Persistence and shutdown

Transcript writes lock the call to assign distinct sequence numbers. Opt-out, booking, and transfer persistence is awaited before reporting success. Late writes to erased or expired calls are rejected.

Shutdown waits for pending transcript work, finalizes actual outcomes and usage, then queues memory consolidation and QA through ARQ. Heavy extraction no longer runs after every chat turn. Anonymous sessions cannot consolidate verified customer memory.

Usage counters and latency come from runtime events. Provider cost remains unavailable until actual billing data exists; no hardcoded pricing rate fills it in. Recording storage and egress run separately from conversation persistence.

Local checks cover state transitions, provider argument forwarding, tool policy, persistence, and failure behavior. Real speech quality, turn latency under load, and carrier transfers need an end-to-end run with configured providers and a designated recipient.
