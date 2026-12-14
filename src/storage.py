"""
Object storage for original invoice files (the "landing" zone).

Every invoice that enters the pipeline is kept, unchanged, in an
S3-compatible bucket. This gives us:
  * a permanent copy of the source document (audit trail),
  * the ability to re-run extraction later with a better OCR model,
  * one storage API that works locally (RustFS) and in the cloud (S3).

Objects are stored under a date-partitioned key:
    raw/ingest_date=YYYY-MM-DD/<sha256-prefix>_<original-name>
The content hash makes the key unique and lets us skip files that were
already uploaded.
"""

import hashlib
import mimetypes
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError
from dotenv import load_dotenv

load_dotenv()

RAW_PREFIX = "raw"


@dataclass
class StoredObject:
    bucket: str
    key: str
    sha256: str
    size_bytes: int
    already_existed: bool

    @property
    def uri(self) -> str:
        return f"s3://{self.bucket}/{self.key}"


def get_bucket_name() -> str:
    return os.getenv("S3_BUCKET", "invoices")


def get_s3_client():
    """Create an S3 client from environment variables."""

    return boto3.client(
        "s3",
        endpoint_url=os.getenv("S3_ENDPOINT_URL") or None,
        aws_access_key_id=os.getenv("S3_ACCESS_KEY"),
        aws_secret_access_key=os.getenv("S3_SECRET_KEY"),
        region_name=os.getenv("S3_REGION", "us-east-1"),
        # Path-style URLs (http://host:9000/bucket/key) are what local
        # S3 servers expect.
        config=Config(s3={"addressing_style": "path"}),
    )


def ensure_bucket(client, bucket: str) -> None:
    """Create the bucket if it does not exist yet."""

    try:
        client.head_bucket(Bucket=bucket)
    except ClientError:
        client.create_bucket(Bucket=bucket)


def file_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_raw_key(
    file_name: str,
    sha256: str,
    ingest_date: date | None = None,
) -> str:
    ingest_date = ingest_date or date.today()
    safe_name = Path(file_name).name.replace(" ", "_")
    return (
        f"{RAW_PREFIX}/ingest_date={ingest_date.isoformat()}/"
        f"{sha256[:12]}_{safe_name}"
    )


def object_exists(client, bucket: str, key: str) -> bool:
    try:
        client.head_object(Bucket=bucket, Key=key)
        return True
    except ClientError:
        return False


def upload_invoice_file(
    file_path: Path,
    original_name: str | None = None,
    client=None,
    bucket: str | None = None,
    ingest_date: date | None = None,
) -> StoredObject:
    """
    Upload one original invoice file to the raw zone.

    Uploading the same file twice on the same day is a no-op.
    """

    client = client or get_s3_client()
    bucket = bucket or get_bucket_name()
    original_name = original_name or file_path.name

    sha256 = file_sha256(file_path)
    key = build_raw_key(original_name, sha256, ingest_date)
    size = file_path.stat().st_size

    if object_exists(client, bucket, key):
        return StoredObject(bucket, key, sha256, size, True)

    content_type = (
        mimetypes.guess_type(original_name)[0] or "application/octet-stream"
    )
    client.upload_file(
        str(file_path),
        bucket,
        key,
        ExtraArgs={
            "ContentType": content_type,
            # S3 metadata must be ASCII, so non-ASCII (e.g. Arabic) file
            # names are kept in the key only.
            "Metadata": {"sha256": sha256},
        },
    )
    return StoredObject(bucket, key, sha256, size, False)
