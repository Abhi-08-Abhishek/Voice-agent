# Deployment and operations

## Configuration

Set persistent `ENCRYPTION_KEY`, `JWT_SECRET_KEY`, and `SUPPRESSION_HASH_KEY`. Losing the encryption key makes stored provider credentials unreadable. Changing the suppression key breaks matching of erased contacts' suppression digests. Store backups of these secrets separately from database backups.

Clerk authenticates dashboard users. Signed application JWTs identify widget visitors; they are not dashboard login tokens. AI providers must be saved, active, tenant-owned configurations. Provider tests report verified, failed, or unverified based on actual probes.

Set the workspace timezone and calling window in Settings. A missing or invalid window blocks outbound calls. Campaign overrides must contain valid explicit hours. Date tools reject ambiguous, invalid, past, or incomplete appointment requests.

## Existing database update

Back up the database and restore the backup into an isolated database before applying structural changes. This project intentionally has no migration framework. Schema initialization creates fresh tables; it does not upgrade existing ones.

Apply these statements to installations predating these repairs, with application writers stopped:

```sql
BEGIN;
ALTER TABLE call_usage_metrics ALTER COLUMN measured_cost_usd DROP NOT NULL;
ALTER TABLE call_recordings ALTER COLUMN is_encrypted DROP NOT NULL;
ALTER TABLE organizations ADD COLUMN IF NOT EXISTS compliance_settings_json JSONB NOT NULL DEFAULT '{}'::jsonb;
COMMIT;
```

Configure calling hours through Settings after the update. Existing records are preserved. Unknown provider costs and unverified recording encryption are represented by NULL; old estimates are historical data, not verified billing.

For a fresh installation, run `python -m app.db.initialize` once. API and worker startup do not modify tables. PostgreSQL must have pgvector available and the initialization role must be allowed to create the extension.

## Docker profiles

| Profile | Services | Purpose |
| --- | --- | --- |
| Default | PostgreSQL, Redis | Database and queue for host-run development |
| `app` | Initialize, API, ARQ, voice, frontend | Application containers |
| `local-media` | LiveKit, SIP, Egress | Optional local media stack |
| `local-storage` | MinIO, initialize-storage | Optional recording storage and bucket |

All application containers use `DOCKER_DATABASE_URL`; its host is `postgres`, port `5432`. Host-run processes use `DATABASE_URL` with port `5433`. Keep `POSTGRES_*` consistent with the database credentials. All Python containers share `document_storage`.

For cloud LiveKit, `LIVEKIT_URL` and `DOCKER_LIVEKIT_URL` point to the configured cloud endpoint. For local media:

```dotenv
LIVEKIT_URL=ws://localhost:7880
LIVEKIT_INTERNAL_URL=ws://localhost:7880
DOCKER_LIVEKIT_URL=ws://livekit:7880
```

For local MinIO:

```dotenv
S3_ENDPOINT_URL=http://localhost:9000
S3_PUBLIC_ENDPOINT_URL=http://localhost:9000
DOCKER_S3_ENDPOINT_URL=http://minio:9000
```

Match `S3_ACCESS_KEY` / `S3_SECRET_KEY` with `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD`. The storage profile creates `S3_BUCKET_RECORDINGS`. For AWS S3, create the bucket with infrastructure tooling and leave endpoint overrides empty.

`NEXT_PUBLIC_API_BASE_URL` is embedded in the browser bundle. Rebuild the frontend when it or the Clerk publishable key changes. `API_INTERNAL_URL` lets Next.js fetch widget policies inside Docker. Browser users need public reachable media and API URLs; container hostnames are not browser URLs.

Build and start:

```powershell
docker compose --profile app up -d --build
docker compose --profile app ps
```

Add the media and storage profiles only when using those local services. Local Compose exposes the dashboard at 3000, API at 8000, PostgreSQL at 5433, Redis at 6379, and MinIO at 9000/9001 on loopback. LiveKit and SIP publish their configured media ports. A real SIP deployment needs routable media addresses, firewall rules, carrier configuration, and HTTPS/WSS endpoints suitable for its environment.

The optional local MinIO image is built from the pinned official release source, with its license included. It is a development storage service. See the [release source](https://github.com/minio/minio/releases/tag/RELEASE.2025-10-15T17-29-55Z), [LiveKit SIP deployment](https://docs.livekit.io/transport/self-hosting/sip-server/), and [Egress deployment](https://docs.livekit.io/transport/self-hosting/egress/) for infrastructure details.

## Health and recovery

- `GET /api/v1/health/live`: API process liveness.
- `GET /api/v1/health/ready`: database, Redis, and recent ARQ heartbeat; returns 503 when unavailable.
- `GET /api/v1/metrics`: bounded HTTP route labels and application gauges.
- ARQ refreshes its heartbeat every 15 seconds. Start it before accepting traffic.
- Campaign dispatch, pending memory/QA recovery, and deleted recording purges run every minute.
- Recording start recovery runs every 15 seconds and checks existing egress before retrying.
- Stale call cleanup runs every 15 minutes. It confirms room closure before releasing retries.
- Retention runs daily at 02:30 UTC, using each workspace's saved retention period.

Inspect `dispatch_outcome_unknown` calls before retrying. External action timeouts are also unknown; check the provider before taking another action. A SIP transfer being accepted does not prove a human answered. An internal appointment record does not prove an external calendar reservation; use the explicitly authorized calendar integration for that.

Recording playback is available only after file metadata arrives. A failed recording start remains pending for recovery while the call is active. Egress webhooks must be configured so completed file metadata is received. Configure bucket encryption through the storage platform; the application does not claim encryption it has not verified.

## Privacy and backups

Lead erasure requires its active calls to end first. It redacts contact-bearing call evidence, all memory tiers, appointment contacts, and related audit payloads. It preserves a keyed suppression digest so opt-outs still match. Recordings are hidden immediately; failed object deletion stays pending and is retried. The erasure response distinguishes confirmed deletions from pending ones.

Retention clears expired call content and derived memory. It does not erase database backups or data already sent to external providers. Apply your retention rules to those systems separately. Back up PostgreSQL, document storage, recording buckets, and persistent keys. Use an isolated restore to verify recovery.

## Dependency maintenance

The frontend pins Next.js's PostCSS dependency to the patched 8.5.34 release while retaining the current Next.js major. Recheck this override when upgrading Next.js; the [PostCSS advisory](https://github.com/advisories/GHSA-fxqj-rqcc-2cmp) explains the affected source-map behavior. Compatible audit fixes also update Windows process spawning and lint dependencies. Run `npm audit` after dependency changes.

## Release verification

Run the checks in [README](../README.md#checks). Validate fresh schema creation and an isolated restore before updating an existing installation. Exercise authentication, approvals, provider selection, widget ownership and quotas, campaign contention, erasure, and post-call processing.

Live carrier calls, OAuth consent, AI audio quality, and external calendar behavior require configured service accounts and an authorized recipient. Local regression checks mock those remote services; they do not establish carrier or provider readiness.
