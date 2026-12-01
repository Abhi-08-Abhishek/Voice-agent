# Architecture

The API, background worker, and voice worker share one Python codebase and PostgreSQL schema. They run as separate processes so voice audio processing does not block HTTP requests or scheduled jobs.

## Containers

```mermaid
flowchart LR
    browser["Dashboard and visitor browser"] --> frontend["Next.js :3000"]
    browser --> api["FastAPI :8000"]
    frontend --> api
    browser <-->|"WebRTC audio"| livekit["LiveKit"]
    carrier["SIP carrier and customer phone"] <-->|"SIP and RTP"| sip["LiveKit SIP"]
    sip <--> livekit
    livekit <-->|"Audio and dispatch"| voice["Voice worker"]
    api --> postgres["PostgreSQL 16 with pgvector"]
    voice --> postgres
    background["ARQ background worker"] --> postgres
    api <--> redis["Redis"]
    voice <--> redis
    background <--> redis
    api --> livekit
    background --> livekit
    voice --> providers["Configured AI and external tool providers"]
    api --> providers
    background --> providers
    livekit --> egress["LiveKit Egress"]
    egress --> storage["S3 or local MinIO recordings"]
    api --> storage
    api --> documents["Shared document volume"]
    background --> documents
```

The default Compose services are PostgreSQL and Redis. Profile `app` adds application processes; `local-media` adds LiveKit, SIP, and Egress; `local-storage` adds MinIO and bucket initialization. Cloud media and storage can replace the local profiles. Internal service URLs and browser-accessible URLs are configured separately.

## Outbound call

```mermaid
sequenceDiagram
    participant Dashboard
    participant API
    participant Database
    participant Redis
    participant LiveKit
    participant VoiceWorker
    participant Carrier
    Dashboard->>API: Request call with selected agent and trunk
    API->>Database: Validate tenant, consent, suppression, calling window
    API->>Database: Lock capacity and reserve call with agent version
    API->>Redis: Atomically enforce trunk calls per second
    API->>Database: Commit reservation before dialing
    API->>LiveKit: Create room, dispatch metadata, SIP participant
    LiveKit->>Carrier: Dial destination
    LiveKit->>VoiceWorker: Dispatch selected immutable agent version
    VoiceWorker->>Database: Load saved providers, workflow, knowledge permissions
    VoiceWorker->>LiveKit: Stream agent audio
    LiveKit-->>Dashboard: Call lifecycle and audio events
    VoiceWorker->>Database: Persist ordered transcripts and actual outcomes
    VoiceWorker->>Redis: Queue post-call jobs after final transcript writes
```

Campaigns use the same dialing service. Each campaign lead is claimed under a database lock before an attempt is committed. Trunk capacity is shared across campaigns. If carrier dispatch times out, the call remains reserved with an unknown outcome; a retry requires reconciliation. The reaper confirms the old room has ended before releasing the attempt.

Inbound webhook handling and the voice worker share one session resolver. It requires an unambiguous trunk and its configured active agent. Concurrent events create one call, using the unique room constraint.

## External tool approval

```mermaid
sequenceDiagram
    participant Caller
    participant Agent
    participant ToolRegistry
    participant Database
    participant Operator
    participant Provider
    Caller->>Agent: Request a business action
    Agent->>ToolRegistry: Tool name and exact arguments
    ToolRegistry->>Database: Check active provider, permission, argument schema
    ToolRegistry->>Database: Reserve idempotency key and pending action
    ToolRegistry-->>Agent: Approval pending, action has not executed
    Operator->>ToolRegistry: Approve stored action from Approvals page
    ToolRegistry->>Database: Recheck policy, expiry, and atomically claim approval
    ToolRegistry->>Provider: Execute once with timeout
    Provider-->>ToolRegistry: Actual result
    ToolRegistry->>Database: Persist success, failure, or unknown outcome
    ToolRegistry-->>Agent: Recorded outcome
```

Chat and voice use `ChatToolRegistry` for external actions. The voice bridge only adapts its schemas to LiveKit. Disabled tools are blocked. `confirm_verbal` requires an actual caller confirmation; `require_human` uses the operator queue. Repeated identical writes reuse the recorded result. Timed-out writes stay unknown and are not blindly repeated.

## Visitor sessions and memory

Public embed routes bypass Clerk middleware so visitor pages do not trigger dashboard login handshakes. A widget visitor receives a short-lived signed token scoped to its tenant, agent, and visitor ID. Call ownership is checked on resume and end requests. Rate limits and voice capacity apply before provider calls. Allowed embedding domains are enforced through the iframe page's CSP.

Visitor-supplied email and phone values are unverified contact claims. They do not attach an existing customer record or load its memory. A chat-to-voice switch carries bounded history from the same visitor, wrapped as untrusted conversation data.

Customer memory requires an active lead. Post-call consolidation and QA run through ARQ after session completion, with database guards against duplicate work and erased calls. Erasure clears derived memory, tool payloads, appointments, and related audit payloads. Recording deletion remains queued until storage confirms removal.
