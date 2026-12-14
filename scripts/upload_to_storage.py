"""
Upload invoice files from a local folder to object storage.

Usage:
    python -m scripts.upload_to_storage                # data/raw
    python -m scripts.upload_to_storage data/arabic_invoices
"""

import sys
from pathlib import Path


from src.storage import (
    ensure_bucket,
    get_bucket_name,
    get_s3_client,
    upload_invoice_file,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUPPORTED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}


def main() -> None:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT_ROOT / "data" / "raw"
    files = sorted(
        p for p in folder.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    if not files:
        print(f"No invoice files found in {folder}")
        return

    client = get_s3_client()
    bucket = get_bucket_name()
    ensure_bucket(client, bucket)

    uploaded = skipped = 0
    for path in files:
        stored = upload_invoice_file(path, client=client, bucket=bucket)
        if stored.already_existed:
            skipped += 1
        else:
            uploaded += 1
            print(f"uploaded  {stored.uri}")

    print(f"\nDone: {uploaded} uploaded, {skipped} already in storage, bucket '{bucket}'.")


if __name__ == "__main__":
    main()
