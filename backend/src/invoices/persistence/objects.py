"""Private local, Google Cloud and S3 storage with server-generated identifiers."""
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from google.api_core.exceptions import GoogleAPIError
from google.auth.exceptions import GoogleAuthError
from google.cloud import storage
from google.cloud.storage.exceptions import DataCorruption, InvalidResponse
from google.cloud.storage.retry import DEFAULT_RETRY


class StorageError(Exception):
    """Never expose bucket names, credentials or remote error details."""


class ObjectStore:
    def __init__(self, client, bucket: str):
        self.client = client
        self.bucket = bucket

    @staticmethod
    def key(tenant_id: UUID, object_id: UUID):
        return f"tenants/{tenant_id}/originals/{object_id}"

    def put(self, tenant_id, object_id, data: bytes):
        try:
            self.client.put_object(Bucket=self.bucket, Key=self.key(tenant_id, object_id),
                                   Body=data, ContentType="application/octet-stream")
        except (BotoCoreError, ClientError):
            raise StorageError("write_failed") from None

    def read(self, original) -> bytes:
        try:
            response = self.client.get_object(
                Bucket=self.bucket, Key=self.key(original.tenant_id, original.object_id))
            with closing(response["Body"]) as stream:
                data = stream.read(original.size_bytes + 1)
        except (BotoCoreError, ClientError, OSError):
            raise StorageError("read_failed") from None
        return verify(original, data)

    def delete(self, tenant_id, object_id, *, generation=None):
        try:
            self.client.delete_object(Bucket=self.bucket, Key=self.key(tenant_id, object_id))
        except (BotoCoreError, ClientError):
            raise StorageError("delete_failed") from None


def verify(original, data: bytes) -> bytes:
    if len(data) != original.size_bytes or sha256(data).digest() != original.sha256:
        raise StorageError("integrity_failed")
    return data


GCS_ERRORS = (GoogleAPIError, GoogleAuthError, DataCorruption, InvalidResponse, OSError, ValueError)
GCS_RETRY = DEFAULT_RETRY.with_timeout(20)


class GCSStore:
    """Private bucket accessed with the backend's application default credentials."""

    def __init__(self, bucket):
        self.bucket = bucket

    def put(self, tenant_id, object_id, data: bytes) -> int:
        try:
            blob = self.bucket.blob(ObjectStore.key(tenant_id, object_id))
            blob.upload_from_string(data, content_type="application/octet-stream",
                                    if_generation_match=0, timeout=15, retry=GCS_RETRY)
            if not blob.generation:
                raise StorageError("write_failed")
            return blob.generation
        except GCS_ERRORS:
            raise StorageError("write_failed") from None

    def read(self, original):
        try:
            blob = self.bucket.blob(ObjectStore.key(original.tenant_id, original.object_id))
            # The range end is inclusive. Fetch one extra byte to detect oversized objects.
            data = blob.download_as_bytes(start=0, end=original.size_bytes, raw_download=True,
                                          timeout=15, retry=GCS_RETRY)
        except GCS_ERRORS:
            raise StorageError("read_failed") from None
        return verify(original, data)

    def delete(self, tenant_id, object_id, *, generation):
        if not generation:
            raise StorageError("delete_failed")
        try:
            self.bucket.blob(ObjectStore.key(tenant_id, object_id)).delete(
                if_generation_match=generation, timeout=15, retry=GCS_RETRY)
        except GCS_ERRORS:
            raise StorageError("delete_failed") from None


class LocalStore:
    """Single-host development storage outside the web root."""

    def __init__(self, root: Path):
        self.root = root

    def path(self, tenant_id: UUID, object_id: UUID):
        return self.root / tenant_id.hex / object_id.hex

    def put(self, tenant_id, object_id, data: bytes):
        path = self.path(tenant_id, object_id)
        try:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.parent.mkdir(mode=0o700, exist_ok=True)
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
        except OSError:
            raise StorageError("write_failed") from None

    def read(self, original):
        try:
            with self.path(original.tenant_id, original.object_id).open("rb") as source:
                return verify(original, source.read(original.size_bytes + 1))
        except OSError:
            raise StorageError("read_failed") from None

    def delete(self, tenant_id, object_id, *, generation=None):
        try:
            self.path(tenant_id, object_id).unlink(missing_ok=True)
        except OSError:
            raise StorageError("delete_failed") from None


@lru_cache(maxsize=1)
def object_store() -> ObjectStore | LocalStore | GCSStore:
    bucket = os.getenv("INVOICE_BUCKET")
    endpoint = os.getenv("INVOICE_S3_ENDPOINT")
    gcs = os.getenv("INVOICE_GCS_BUCKET")
    if gcs is not None:
        if not gcs.strip() or bucket or endpoint:
            raise StorageError("configuration_failed")
        try:
            return GCSStore(storage.Client().bucket(gcs))
        except GCS_ERRORS:
            raise StorageError("configuration_failed") from None
    if not bucket and not endpoint:
        return LocalStore(Path(os.getenv("INVOICE_STORAGE_DIR", "~/.local/share/invoice-extraction/originals")).expanduser())
    if not bucket:
        raise StorageError("not_configured")
    options = {}
    if endpoint:
        if not os.getenv("INVOICE_ACCESS_KEY") or not os.getenv("INVOICE_SECRET_KEY"):
            raise StorageError("not_configured")
        options.update(endpoint_url=endpoint, aws_access_key_id=os.environ["INVOICE_ACCESS_KEY"],
                       aws_secret_access_key=os.environ["INVOICE_SECRET_KEY"])
    try:
        client = boto3.client("s3", region_name=os.getenv("AWS_REGION", "us-east-1"),
                              config=Config(connect_timeout=3, read_timeout=15,
                                            retries={"total_max_attempts": 2}), **options)
    except (BotoCoreError, ValueError):
        raise StorageError("configuration_failed") from None
    return ObjectStore(client, bucket)
