# API Design (`/api/v1`)

All endpoints return consistent JSON errors (`{"error": {"code": "...", "message": "...", "details": ...}}`), enforce JWT bearer authentication (except `/health`, `/auth/login`, `/auth/register`, `/auth/refresh`, and signature-verified webhooks), and scope data strictly to `current_user.organization_id`.

## Phase 1 Endpoints (Implemented Now)

### Health & Auth
- `GET /api/v1/health` — Service & DB readiness check.
- `POST /api/v1/auth/register` — Creates Organization + initial `owner` user; returns access/refresh JWTs.
- `POST /api/v1/auth/login` — Authenticates email/password; returns access/refresh JWTs.
- `POST /api/v1/auth/refresh` — Issues fresh access token from valid refresh token.
- `GET /api/v1/auth/me` — Returns current user & organization profile.

### Provider Configurations & Twilio SIP Trunks
- `GET /api/v1/providers` — List org provider configurations (credentials masked).
- `POST /api/v1/providers` — Create encrypted provider configuration (STT/TTS/LLM/Realtime/MCP/CRM).
- `PATCH /api/v1/providers/{id}` — Update config or rotate encrypted credentials.
- `DELETE /api/v1/providers/{id}` — Deactivate/delete provider config.
- `GET /api/v1/telephony/trunks` — List Twilio/SIP trunks (auth masked).
- `POST /api/v1/telephony/trunks` — Register Twilio Elastic SIP / BYOC trunk.
- `PATCH /api/v1/telephony/trunks/{id}` — Update trunk CPS/concurrency/caller ID config.
- `DELETE /api/v1/telephony/trunks/{id}` — Delete trunk.

### Voice Agents & Versioning
- `GET /api/v1/agents` — Paginated list of org agents (`status`, `search`).
- `POST /api/v1/agents` — Create agent + initial `agent_version` (v1).
- `GET /api/v1/agents/{id}` — Get agent with active version config.
- `PATCH /api/v1/agents/{id}` — Update metadata or publish a new immutable `agent_version`.
- `DELETE /api/v1/agents/{id}` — Soft-delete agent.
- `GET /api/v1/agents/{id}/versions` — List immutable configuration versions.
- `POST /api/v1/agents/{id}/publish/{version_id}` — Promote a specific version as active.

## Phase 2–5 Planned Endpoints

### WebRTC Sandbox & Live Calls
- `POST /api/v1/sandbox/session` — Issue LiveKit room + WebRTC participant token for testing an agent.
- `WS /api/v1/ws/calls/live` — Real-time stream of active calls, live transcript segments, and stage transitions.
- `GET /api/v1/calls` & `GET /api/v1/calls/{id}` — Paginated calls & full call detail.
- `GET /api/v1/calls/{id}/transcript` & `GET /api/v1/calls/{id}/recording` — Transcript + signed recording URL.
- `POST /api/v1/calls/{id}/transfer` — Trigger Cold/Warm SIP transfer or operator room join.
- `POST /api/v1/calls/{id}/terminate` — Gracefully end active session.

### Knowledge Base & Tool Registry / MCP
- `POST /api/v1/knowledge-bases` / `GET /api/v1/knowledge-bases`
- `POST /api/v1/knowledge-bases/{id}/documents` (multipart upload → ARQ indexing)
- `POST /api/v1/knowledge-bases/{id}/query` (hybrid search preview)
- `GET /api/v1/integrations/mcp/{provider_id}/tools` — Discover tools from MCP server.
- `PUT /api/v1/agents/{id}/tools` — Assign scoped tools & approval policies per agent.

### Leads, Consent, Campaigns & Analytics
- `POST /api/v1/leads`, `POST /api/v1/leads/import`, `GET /api/v1/leads`, `PATCH /api/v1/leads/{id}`
- `POST /api/v1/leads/{id}/opt-out` & `POST /api/v1/leads/{id}/erase` (DPDP erasure)
- `POST/GET /api/v1/campaigns`, `POST /api/v1/campaigns/{id}/{start|pause|resume|cancel}`
- `GET /api/v1/analytics/{overview|campaigns|agents|providers}`
- `POST /api/v1/webhooks/twilio` & `POST /api/v1/webhooks/livekit`
