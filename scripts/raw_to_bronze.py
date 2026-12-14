"""
Read the original invoices of one day from the raw zone, extract their
data, and save the results as a Parquet file in the bronze zone.

Usage:
    python -m scripts.raw_to_bronze                       # today's files
    python -m scripts.raw_to_bronze 2026-12-03            # a given ingest date
    python -m scripts.raw_to_bronze 2026-12-03 --full     # re-read every file
    python -m scripts.raw_to_bronze 2026-12-03 --workers 2

Two things keep it fast:

* Incremental: a file is only read again if it is new, if its content
  changed, or if its bronze row came from an older EXTRACTOR_VERSION.
  Everything else is copied from the existing bronze file.
* Parallel: OCR is slow (a few seconds a page) and uses one CPU core,
  so several files are read at the same time, one per worker process.

Reading one file is done by src/ingest.py, shared with the upload API.
"""

import argparse
import os
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

# Tesseract starts several threads per page by default. With one file per
# CPU core those threads fight over the same cores and everything slows
# down (or stalls), so each Tesseract gets one thread. Worker processes
# inherit this setting.
os.environ.setdefault("OMP_THREAD_LIMIT", "1")

from src.bronze import read_bronze, write_bronze  # noqa: E402
from src.ingest import extract_bronze_record, is_up_to_date, original_name  # noqa: E402
from src.storage import RAW_PREFIX, get_bucket_name, get_s3_client  # noqa: E402


def list_raw_keys(client, bucket: str, ingest_date: date) -> list[str]:
    prefix = f"{RAW_PREFIX}/ingest_date={ingest_date.isoformat()}/"
    keys = []
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        keys.extend(obj["Key"] for obj in page.get("Contents", []))
    return sorted(keys, key=original_name)


def default_workers() -> int:
    # Leave one core free so the computer stays usable.
    return max(1, min(4, (os.cpu_count() or 2) - 1))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extract raw invoices into bronze Parquet.")
    parser.add_argument("ingest_date", nargs="?", type=date.fromisoformat, default=date.today())
    parser.add_argument("--full", action="store_true", help="re-read every file, even unchanged ones")
    parser.add_argument("--workers", type=int, default=default_workers(), help="files read at the same time")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    client = get_s3_client()
    bucket = get_bucket_name()
    started = time.perf_counter()

    keys = list_raw_keys(client, bucket, args.ingest_date)
    if not keys:
        print(f"No raw files for ingest_date={args.ingest_date}. Run scripts.upload_to_storage first.")
        return

    existing = {} if args.full else {
        row["raw_object_key"]: row for row in read_bronze(client, bucket, args.ingest_date)
    }

    kept: dict[str, dict] = {}
    to_read: list[tuple[str, str | None]] = []
    for key in keys:
        sha256 = client.head_object(Bucket=bucket, Key=key)["Metadata"].get("sha256")
        if is_up_to_date(existing.get(key), sha256):
            kept[key] = existing[key]
        else:
            to_read.append((key, sha256))

    print(f"{len(keys)} raw files: {len(kept)} unchanged, {len(to_read)} to read "
          f"with {args.workers} worker(s)")

    new: dict[str, dict] = {}
    if to_read:
        with tempfile.TemporaryDirectory() as tmp:
            jobs = []
            for key, sha256 in to_read:
                # The hash prefix in the key keeps two files with the same name apart.
                local_path = Path(tmp) / key.rsplit("/", 1)[-1]
                client.download_file(bucket, key, str(local_path))
                jobs.append((key, sha256, str(local_path)))

            with ProcessPoolExecutor(max_workers=args.workers) as pool:
                futures = [pool.submit(extract_bronze_record, *job) for job in jobs]
                for done, future in enumerate(futures, start=1):
                    record = future.result()
                    new[record["raw_object_key"]] = record
                    print(f"[{done}/{len(jobs)}] {record['status']:<18} {record['source_file']}")

    # Same order as the raw files; files removed from raw drop out of bronze.
    records = [new.get(key) or kept[key] for key in keys]
    bronze_key = write_bronze(records, client, bucket, args.ingest_date)
    ok = sum(r["status"] == "parsed" for r in records)
    seconds = time.perf_counter() - started
    print(f"\nWrote {len(records)} rows ({ok} parsed, {len(new)} newly read) "
          f"to s3://{bucket}/{bronze_key} in {seconds:.0f} s")


if __name__ == "__main__":
    main()
