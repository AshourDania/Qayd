from datetime import date
from pathlib import Path

from botocore.exceptions import ClientError

from src.storage import build_raw_key, upload_invoice_file


class FakeS3:
    """Minimal in-memory stand-in for the boto3 S3 client."""

    def __init__(self):
        self.objects = {}

    def head_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")

    def upload_file(self, filename, bucket, key, ExtraArgs=None):
        self.objects[(bucket, key)] = Path(filename).read_bytes()


def test_raw_key_is_date_partitioned():
    key = build_raw_key("my invoice.pdf", "a" * 64, date(2026, 12, 2))
    assert key == "raw/ingest_date=2026-12-02/aaaaaaaaaaaa_my_invoice.pdf"


def test_upload_is_idempotent(tmp_path):
    invoice = tmp_path / "فاتورة_1.pdf"
    invoice.write_bytes(b"%PDF-1.4 test")
    s3 = FakeS3()

    first = upload_invoice_file(invoice, client=s3, bucket="invoices")
    second = upload_invoice_file(invoice, client=s3, bucket="invoices")

    assert not first.already_existed
    assert second.already_existed
    assert first.key == second.key
    assert len(s3.objects) == 1
