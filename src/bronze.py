"""
Bronze layer: extracted invoices stored as Parquet files.

In a "medallion" data lake the data moves through layers:
  raw     - the original PDF / image files          (src/storage.py)
  bronze  - what the pipeline extracted, as-is      (this module)
  silver  - cleaned, typed, de-duplicated tables    (dbt, later)
  gold    - business reports (monthly VAT, ...)     (dbt, later)

Bronze keeps every invoice, including the ones that failed validation,
together with the raw OCR text and a link back to the original file.
Nothing is thrown away, so any later layer can be rebuilt from here.

Files are written to:
    bronze/invoices/ingest_date=YYYY-MM-DD/invoices.parquet

There is one file per ingest date. Re-running a day replaces its file,
so running the job twice never creates duplicate rows (idempotent).

Each row also records which version of the extraction code produced it
(``extractor_version``). A re-run only re-reads files that are new, that
changed, or that were read by an older version of the code.
"""

import io
from pathlib import Path
from datetime import date, datetime, timezone
from typing import Any

import pyarrow as pa
from botocore.exceptions import ClientError
import pyarrow.parquet as pq

BRONZE_PREFIX = "bronze/invoices"

# Parquet files carry their own schema, so every reader (DuckDB,
# MotherDuck, BigQuery, pandas, Spark) sees the same column types.
BRONZE_SCHEMA = pa.schema(
    [
        # Where the row came from
        ("raw_object_key", pa.string()),
        ("file_sha256", pa.string()),
        ("source_file", pa.string()),
        ("extracted_at", pa.timestamp("us", tz="UTC")),
        ("extractor_version", pa.string()),  # which code version read it
        # What happened to it
        ("status", pa.string()),          # parsed | validation_failed | extraction_failed
        ("errors", pa.list_(pa.string())),
        ("layout", pa.string()),          # ocr | superstore
        ("qr_decoded", pa.bool_()),       # values taken from the ZATCA QR code
        # Extracted fields, exactly as the parsers returned them.
        # Dates stay as text here; turning them into real dates is a
        # cleaning step for the silver layer.
        ("invoice_number", pa.string()),
        ("invoice_date", pa.string()),
        ("seller", pa.string()),
        ("client", pa.string()),
        ("seller_tax_id", pa.string()),
        ("client_tax_id", pa.string()),
        ("iban", pa.string()),
        ("net_total", pa.float64()),
        ("vat_total", pa.float64()),
        ("gross_total", pa.float64()),
        ("bill_to", pa.string()),
        ("ship_to", pa.string()),
        ("ship_mode", pa.string()),
        ("order_id", pa.string()),
        ("subtotal", pa.float64()),
        ("discount", pa.float64()),
        ("shipping", pa.float64()),
        ("total", pa.float64()),
        ("balance_due", pa.float64()),
        # Kept for debugging OCR problems later.
        ("raw_text", pa.string()),
    ]
)


def _coerce(value: Any, field_type: pa.DataType) -> Any:
    """Make a parser value fit its column type (or None if it cannot)."""

    if value is None or value == "":
        return None
    if pa.types.is_floating(field_type):
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    if pa.types.is_string(field_type):
        return str(value)
    return value


def build_bronze_record(
    *,
    raw_object_key: str,
    file_sha256: str | None,
    source_file: str,
    status: str,
    layout: str | None = None,
    invoice_data: dict[str, Any] | None = None,
    errors: list[str] | None = None,
    raw_text: str | None = None,
    extracted_at: datetime | None = None,
    qr_decoded: bool = False,
    extractor_version: str | None = None,
) -> dict[str, Any]:
    """Turn one pipeline result into a row that matches BRONZE_SCHEMA."""

    invoice_data = invoice_data or {}
    record: dict[str, Any] = {
        "raw_object_key": raw_object_key,
        "file_sha256": file_sha256,
        "source_file": source_file,
        "extracted_at": extracted_at or datetime.now(timezone.utc),
        "extractor_version": extractor_version,
        "status": status,
        "errors": [str(e) for e in (errors or [])],
        "layout": layout,
        "qr_decoded": qr_decoded,
        "raw_text": raw_text,
    }
    for field in BRONZE_SCHEMA:
        if field.name not in record:
            record[field.name] = _coerce(invoice_data.get(field.name), field.type)
    return record


def records_to_table(records: list[dict[str, Any]]) -> pa.Table:
    return pa.Table.from_pylist(records, schema=BRONZE_SCHEMA)


def build_bronze_key(ingest_date: date) -> str:
    return f"{BRONZE_PREFIX}/ingest_date={ingest_date.isoformat()}/invoices.parquet"


def write_bronze(
    records: list[dict[str, Any]],
    client,
    bucket: str,
    ingest_date: date,
) -> str:
    """Write the records as one compressed Parquet file; return its key."""

    table = records_to_table(records)
    buffer = io.BytesIO()
    pq.write_table(table, buffer, compression="zstd")

    key = build_bronze_key(ingest_date)
    client.put_object(
        Bucket=bucket,
        Key=key,
        Body=buffer.getvalue(),
        ContentType="application/vnd.apache.parquet",
    )
    return key


def read_bronze(client, bucket: str, ingest_date: date) -> list[dict[str, Any]]:
    """
    The rows already in bronze for one ingest date, or [] if that day
    has no bronze file yet. Older files without the newer columns are
    filled with None, so they still fit BRONZE_SCHEMA.
    """

    try:
        body = client.get_object(Bucket=bucket, Key=build_bronze_key(ingest_date))["Body"].read()
    except ClientError as error:
        if error.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return []
        raise

    rows = pq.read_table(io.BytesIO(body)).to_pylist()
    return [{name: row.get(name) for name in BRONZE_SCHEMA.names} for row in rows]


def read_all_bronze(client, bucket: str) -> list[dict[str, Any]]:
    """Every bronze row of every ingest date (small data: fine for the API)."""

    rows: list[dict[str, Any]] = []
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=BRONZE_PREFIX + "/"):
        for obj in page.get("Contents", []):
            # bronze/invoices/ingest_date=YYYY-MM-DD/invoices.parquet
            day = date.fromisoformat(obj["Key"].split("ingest_date=")[1][:10])
            rows.extend(read_bronze(client, bucket, day))
    return rows


def download_bronze(client, bucket: str, target: Path) -> int:
    """
    Copy every bronze Parquet file to a local folder, keeping the
    ingest_date=... folders. Returns how many files were copied.
    """

    count = 0
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=BRONZE_PREFIX + "/"):
        for obj in page.get("Contents", []):
            local = target / obj["Key"]
            local.parent.mkdir(parents=True, exist_ok=True)
            client.download_file(bucket, obj["Key"], str(local))
            count += 1
    return count


def bronze_glob(root: Path) -> str:
    """The read_parquet() pattern for bronze files downloaded under root."""

    return (root / BRONZE_PREFIX / "*" / "*.parquet").as_posix()
