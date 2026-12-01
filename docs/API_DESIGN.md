# API contracts

The running application's OpenAPI document at `/openapi.json` and Swagger UI at `/docs` describe the exact request and response schemas. The default route prefix is `/api/v1` and can be set with `API_V1_PREFIX`.

Dashboard endpoints require a valid Clerk bearer token and an active tenant user. Mutations enforce their role requirements. First login provisions a fresh organization from the verified Clerk primary email; it cannot claim an existing unlinked account or orphan organization.

## Main route groups

| Group | Responsibility |
| --- | --- |
| `/auth/me`, `/auth/organization` | Current account and workspace settings |
| `/agents` | Agent versions, knowledge links, widget settings, tool permissions |
| `/providers` | Encrypted provider configurations and real connection tests |
| `/telephony` | Trunks, outbound calls, transfers, SIP synchronization |
| `/calls`, `/ws` | Call history, transcripts, live controls and events |
| `/campaigns` | Campaign lifecycle, enrollment and dispatch |
| `/leads`, `/memory`, `/calls/appointments` | Contact data, consent, suppression, memory and appointments |
| `/knowledge` | Documents, indexing and retrieval |
| `/tool-executions/pending` | Pending operator approval queue |
| `/tool-executions/{id}/decision` | Approve and execute stored arguments, or reject |
| `/public/widget/{key}` | Public widget configuration and visitor-scoped sessions |
| `/webhooks` | Signature-verified carrier and LiveKit lifecycle events |

Widget session, chat, voice, and end requests enforce visitor token ownership and configured quotas. A widget key alone does not authorize access to another visitor's conversation. Widget frame permissions use CSP on the embedding page.

Provider tests return `ok`, `verification`, a nullable `latency_ms`, and a message. Unsupported verification is unverified. Failed authentication is not reported as a successful configuration test.

Tool execution status can be pending, approved, running, success, failed, blocked, rejected, expired, redacted, or unknown. Unknown is not safe to retry automatically. Approval applies to the stored action and exact arguments; policy and provider state are rechecked before execution.

Cost and recording encryption fields can be NULL when unverified. Erasure responses include pending recording deletions. Consumers must display these states accurately.

Errors use `{"error":{"code":"...","message":"...","details":...}}`. Public sessions, webhooks, and health endpoints have their own authentication contracts. Legacy password login and refresh endpoints are not part of the application.
