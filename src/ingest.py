"""
From one invoice file to one bronze row.

Both ways into the pipeline use this module:
  * scripts/raw_to_bronze.py  - the batch job, many files at once
  * src/api.py                - one file uploaded through the web page

So an invoice is read, validated and stored the same way whichever
door it came in through.
"""

from __future__ import annotations

import threading
from datetime import date
from pathlib import Path
from typing import Any

from src.bronze import build_bronze_record, read_bronze, write_bronze
from src.service import EXTRACTOR_VERSION, extract_invoice
from src.storage import get_bucket_name, get_s3_client, upload_invoice_file
from src.validate import validate_invoice


def original_name(key: str) -> str:
    # raw/ingest_date=.../<12-char hash>_<name>  ->  <name>
    return key.rsplit("/", 1)[-1].split("_", 1)[-1]


def is_up_to_date(row: dict | None, sha256: str | None) -> bool:
    """Can this existing bronze row be kept instead of reading the file again?"""

    return (
        row is not None
        and row.get("extractor_version") == EXTRACTOR_VERSION
        and row.get("file_sha256") == sha256
    )


def extract_bronze_record(key: str, sha256: str | None, local_path: str | Path) -> dict[str, Any]:
    """
    Read one local copy of a raw file and build its bronze row.
    Failures become rows too (status extraction_failed), so one bad
    file never stops a run.
    """

    name = original_name(key)
    try:
        extracted = extract_invoice(Path(local_path))
    except Exception as error:
        return build_bronze_record(
            raw_object_key=key, file_sha256=sha256, source_file=name,
            status="extraction_failed", errors=[str(error)],
            extractor_version=EXTRACTOR_VERSION,
        )

    layout = extracted["layout"]
    data = extracted["invoice_data"]
    errors = validate_invoice(data, layout)
    return build_bronze_record(
        raw_object_key=key, file_sha256=sha256, source_file=name,
        status="validation_failed" if errors else "parsed",
        layout=layout, invoice_data=data, errors=errors,
        raw_text=extracted["invoice_text"],
        qr_decoded=extracted["qr_decoded"],
        extractor_version=EXTRACTOR_VERSION,
    )


# Each day has one bronze file. Two uploads at the same moment would both
# read it, add their row and write it back, and one row would be lost.
# The lock makes them take turns (enough for one API process).
_bronze_lock = threading.Lock()


def ingest_file(
    file_path: Path,
    original: str,
    client=None,
    bucket: str | None = None,
    ingest_date: date | None = None,
) -> dict[str, Any]:
    """
    Put one invoice through the pipeline:
      1. store the original in the raw zone (RustFS / S3),
      2. extract and validate it,
      3. add its row to that day's bronze Parquet file.

    Returns {"record": <bronze row>, "duplicate": bool}. A duplicate is
    the same file uploaded again on the same day: it is not read again.
    """

    client = client or get_s3_client()
    bucket = bucket or get_bucket_name()
    ingest_date = ingest_date or date.today()

    stored = upload_invoice_file(
        file_path, original_name=original, client=client,
        bucket=bucket, ingest_date=ingest_date,
    )

    with _bronze_lock:
        rows = {row["raw_object_key"]: row for row in read_bronze(client, bucket, ingest_date)}
        existing = rows.get(stored.key)
        if is_up_to_date(existing, stored.sha256):
            return {"record": existing, "duplicate": True}

        record = extract_bronze_record(stored.key, stored.sha256, file_path)
        rows[stored.key] = record
        write_bronze(list(rows.values()), client, bucket, ingest_date)

    return {"record": record, "duplicate": False}
