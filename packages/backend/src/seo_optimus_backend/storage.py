"""Private immutable project objects. No arbitrary bucket/key or ambient AWS auth."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import Field, field_validator

from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission, Wire
from seo_optimus_backend.local import LocalServices

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

BUCKET = "seo-optimus-local"
MAX_BYTES = 10 * 1024 * 1024


class Kind(StrEnum):
    RAW = "raw"
    EXPORT = "export"
    BACKUP = "backup"


class ObjectRef(Wire):
    schema_version: int = Field(default=1, ge=1, le=1, strict=True)
    project_id: UUID
    object_id: UUID
    kind: Kind
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(ge=0, le=MAX_BYTES, strict=True)
    expires_at: datetime

    @field_validator("expires_at")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("Timezone required")
        return value.astimezone(UTC)


class StorageError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def local_s3(settings: LocalServices | None = None) -> S3Client:
    settings = settings or LocalServices()
    access, secret = settings.storage_credentials()
    return boto3.session.Session().client(
        "s3",
        endpoint_url=f"http://127.0.0.1:{settings.config.storage_port}",
        region_name="garage",
        aws_access_key_id=access,
        aws_secret_access_key=secret,
        config=Config(
            signature_version="s3v4",
            connect_timeout=2,
            read_timeout=2,
            retries={"total_max_attempts": 1},
            proxies={},
            s3={"addressing_style": "path"},
        ),
    )


class ScopedStorage:
    def __init__(self, repo: Repository, project_id: UUID, client: S3Client) -> None:
        self.repo, self.project_id, self.client = repo, project_id, client

    def key(self, ref: ObjectRef, permission: Permission = Permission.READ) -> str:
        project = self.repo.project(self.project_id, permission)
        if ref.project_id != project.id:
            raise AccessError()
        prefix = f"workspaces/{project.workspace_id}/projects/{project.id}"
        return f"{prefix}/{ref.kind}/{ref.object_id}"

    def prepare(
        self, object_id: UUID, kind: Kind, body: bytes, *, retention_days: int = 30
    ) -> ObjectRef:
        self.repo.project(self.project_id, Permission.EDIT)
        if len(body) > MAX_BYTES or not 1 <= retention_days <= 90:
            raise StorageError("STORAGE_LIMIT")
        return ObjectRef(
            project_id=self.project_id,
            object_id=object_id,
            kind=kind,
            sha256=hashlib.sha256(body).hexdigest(),
            size=len(body),
            expires_at=datetime.now(UTC) + timedelta(days=retention_days),
        )

    @staticmethod
    def metadata(ref: ObjectRef) -> dict[str, str]:
        return {
            "sha256": ref.sha256,
            "size": str(ref.size),
            "expires": ref.expires_at.isoformat(),
            "schema": "1",
        }

    @staticmethod
    def active(ref: ObjectRef) -> None:
        if ref.expires_at <= datetime.now(UTC):
            raise StorageError("STORAGE_EXPIRED")

    def put(self, ref: ObjectRef, body: bytes) -> None:
        """Persist ref in caller's durable state before calling. Never auto-resubmit
        after unknown outcome: use readback(ref) to reconcile the SAME identity.
        Conditional PUT also prevents overwrites on explicit idempotent replays.
        """
        key = self.key(ref, Permission.EDIT)
        self.active(ref)
        if len(body) != ref.size or hashlib.sha256(body).hexdigest() != ref.sha256:
            raise StorageError("STORAGE_CHECKSUM_MISMATCH")
        try:
            self.client.put_object(
                Bucket=BUCKET,
                Key=key,
                Body=body,
                ContentType="application/octet-stream",
                Metadata=self.metadata(ref),
                IfNoneMatch="*",
            )
        except ClientError as error:
            if error.response["Error"]["Code"] not in ("PreconditionFailed", "412"):
                raise StorageError("STORAGE_OUTCOME_UNKNOWN") from None
            # Known existing object: reconcile without another write.
        except BotoCoreError:
            raise StorageError("STORAGE_OUTCOME_UNKNOWN") from None
        self.readback(ref)

    def readback(self, ref: ObjectRef) -> bytes:
        key = self.key(ref)
        self.active(ref)
        try:
            result = self.client.get_object(Bucket=BUCKET, Key=key)
            stream = result["Body"]
            try:
                if (
                    result.get("Metadata") != self.metadata(ref)
                    or result.get("ContentLength") != ref.size
                ):
                    raise StorageError("STORAGE_CHECKSUM_MISMATCH")
                data = stream.read(MAX_BYTES + 1)
            finally:
                stream.close()
            if len(data) != ref.size or hashlib.sha256(data).hexdigest() != ref.sha256:
                raise StorageError("STORAGE_CHECKSUM_MISMATCH")
            return data
        except (ClientError, BotoCoreError):
            raise StorageError("STORAGE_UNAVAILABLE") from None

    def signed_read(self, ref: ObjectRef, *, ttl: int = 300) -> str:
        key = self.key(ref)
        self.active(ref)
        if not 1 <= ttl <= 300:
            raise StorageError("STORAGE_LINK_INVALID")
        # Verify the stored immutable metadata before issuing a capability URL.
        self.readback(ref)
        remaining = int((ref.expires_at - datetime.now(UTC)).total_seconds())
        if remaining <= 0:
            raise StorageError("STORAGE_EXPIRED")
        return self.client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": BUCKET,
                "Key": key,
                "ResponseContentType": "application/octet-stream",
                "ResponseContentDisposition": "attachment",
            },
            ExpiresIn=min(ttl, remaining),
            HttpMethod="GET",
        )
