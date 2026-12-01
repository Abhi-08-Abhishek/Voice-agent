from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx

from app.core.config import Settings

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _sign_aws_key(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _generate_s3_presigned_url(
    *,
    http_method: str,
    bucket: str,
    storage_key: str,
    region: str,
    access_key: str,
    secret_key: str,
    endpoint_url: str | None = None,
    expires_seconds: int = 3600,
    now_utc: datetime | None = None,
) -> str | None:
    """Build an AWS Signature V4 presigned URL for GET or DELETE S3/MinIO object calls."""
    if (
        not bucket
        or (not storage_key and http_method not in {"PUT", "HEAD"})
        or not access_key
        or not secret_key
    ):
        return None

    now = (now_utc or datetime.now(UTC)).astimezone(UTC)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    clean_key = storage_key.lstrip("/")

    if endpoint_url:
        parsed = urlparse(endpoint_url.rstrip("/"))
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Configure an absolute HTTP or HTTPS storage endpoint")
        scheme = parsed.scheme
        host = parsed.netloc
        base_path = parsed.path.rstrip("/")
        canonical_uri = f"{base_path}/{quote(bucket, safe='~')}/{quote(clean_key, safe='/~')}"
    else:
        scheme = "https"
        host = f"{bucket}.s3.{region}.amazonaws.com"
        canonical_uri = f"/{quote(clean_key, safe='/~')}"

    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"
    query_params = [
        ("X-Amz-Algorithm", "AWS4-HMAC-SHA256"),
        ("X-Amz-Credential", f"{access_key}/{credential_scope}"),
        ("X-Amz-Date", amz_date),
        ("X-Amz-Expires", str(max(60, min(expires_seconds, 604800)))),
        ("X-Amz-SignedHeaders", "host"),
    ]
    canonical_query = "&".join(
        f"{quote(k, safe='~')}={quote(v, safe='~')}" for k, v in sorted(query_params)
    )
    canonical_request = "\n".join(
        [
            http_method.upper(),
            canonical_uri,
            canonical_query,
            f"host:{host}\n",
            "host",
            "UNSIGNED-PAYLOAD",
        ]
    )
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    k_date = _sign_aws_key(f"AWS4{secret_key}".encode(), date_stamp)
    k_region = _sign_aws_key(k_date, region)
    k_service = _sign_aws_key(k_region, "s3")
    k_signing = _sign_aws_key(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    return f"{scheme}://{host}{canonical_uri}?{canonical_query}&X-Amz-Signature={signature}"


def generate_s3_presigned_get_url(
    *,
    bucket: str,
    storage_key: str,
    region: str,
    access_key: str,
    secret_key: str,
    endpoint_url: str | None = None,
    expires_seconds: int = 3600,
    now_utc: datetime | None = None,
) -> str | None:
    """Generate a time-limited AWS Signature V4 presigned GET URL for MinIO/S3 recordings."""
    return _generate_s3_presigned_url(
        http_method="GET",
        bucket=bucket,
        storage_key=storage_key,
        region=region,
        access_key=access_key,
        secret_key=secret_key,
        endpoint_url=endpoint_url,
        expires_seconds=expires_seconds,
        now_utc=now_utc,
    )


async def delete_s3_object(
    *,
    bucket: str,
    storage_key: str,
    settings: Settings,
) -> bool:
    """Delete an object and report whether storage confirmed its absence."""
    url = _generate_s3_presigned_url(
        http_method="DELETE",
        bucket=bucket,
        storage_key=storage_key,
        region=settings.s3_region,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        endpoint_url=settings.s3_endpoint_url,
        expires_seconds=120,
    )
    if not url:
        return False
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.delete(url)
            return resp.status_code in {200, 204, 404}
    except Exception:
        return False


def sanitize_filename(filename: str) -> str:
    """Strip directory traversal and unsafe path characters from uploaded filenames."""
    base = Path(filename or "document.txt").name
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    return cleaned or "document.txt"


async def purge_deleted_recordings(
    session, settings: Settings, organization_id=None, *, call_ids=None
) -> int:
    from sqlalchemy import select

    from app.db.models.call import CallRecording

    query = (
        select(CallRecording)
        .where(
            CallRecording.deleted_at.is_not(None),
            CallRecording.storage_key != "",
        )
        .limit(100)
    )
    if organization_id is not None:
        query = query.where(CallRecording.organization_id == organization_id)
    if call_ids is not None:
        query = query.where(CallRecording.call_session_id.in_(call_ids))
    recordings = list((await session.scalars(query)).all())
    semaphore = asyncio.Semaphore(5)

    async def purge(recording: CallRecording) -> bool:
        async with semaphore:
            return await delete_s3_object(
                bucket=recording.storage_bucket,
                storage_key=recording.storage_key,
                settings=settings,
            )

    results = await asyncio.gather(*(purge(recording) for recording in recordings))
    for recording, deleted in zip(recordings, results, strict=True):
        if deleted:
            recording.storage_key = ""
    await session.commit()
    return sum(results)


class LocalDocumentStorage:
    """Tenant-partitioned local disk storage matching object storage key semantics."""

    def __init__(self, settings: Settings) -> None:
        self._root = Path(settings.local_storage_dir).resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _resolve_key_path(self, storage_key: str) -> Path:
        candidate = (self._root / storage_key).resolve()
        if not candidate.is_relative_to(self._root):
            raise ValueError("Invalid storage key path traversal attempt")
        return candidate

    def save_document(
        self,
        *,
        organization_id: uuid.UUID,
        knowledge_source_id: uuid.UUID,
        document_id: uuid.UUID,
        filename: str,
        data: bytes,
    ) -> str:
        safe_name = sanitize_filename(filename)
        storage_key = f"{organization_id}/{knowledge_source_id}/{document_id}_{safe_name}"
        target = self._resolve_key_path(storage_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return storage_key

    def read_document(self, storage_key: str) -> bytes:
        target = self._resolve_key_path(storage_key)
        return target.read_bytes()

    def delete_document(self, storage_key: str) -> None:
        target = self._resolve_key_path(storage_key)
        if target.exists():
            target.unlink()


async def initialize_recording_bucket(settings: Settings) -> None:
    if not settings.s3_endpoint_url:
        raise ValueError("Create cloud S3 buckets through your infrastructure configuration")
    url = _generate_s3_presigned_url(
        http_method="PUT",
        bucket=settings.s3_bucket_recordings,
        storage_key="",
        region=settings.s3_region,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        endpoint_url=settings.s3_endpoint_url,
    )
    if not url:
        raise ValueError("Configure storage credentials before creating the bucket")
    async with httpx.AsyncClient(timeout=15) as client:
        result = await client.put(url)
    if not result.is_success and "BucketAlreadyOwnedByYou" not in result.text:
        raise ValueError(f"Storage bucket creation failed with HTTP {result.status_code}")


if __name__ == "__main__":
    from app.core.config import get_settings

    settings = get_settings()
    asyncio.run(initialize_recording_bucket(settings))
    print(f"Recording bucket ready: {settings.s3_bucket_recordings}")
