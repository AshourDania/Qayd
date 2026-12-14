"""The shared path from one file to one bronze row (used by the API)."""

import io
from datetime import date

from botocore.exceptions import ClientError

import src.ingest as ingest
from src.bronze import read_bronze

DAY = date(2026, 12, 14)


class FakeS3:
    """In-memory stand-in for the boto3 S3 client."""

    def __init__(self):
        self.objects = {}

    def head_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {"Metadata": {}}

    def upload_file(self, filename, bucket, key, ExtraArgs=None):
        with open(filename, "rb") as f:
            self.objects[(bucket, key)] = f.read()

    def put_object(self, Bucket, Key, Body, ContentType=None):
        self.objects[(Bucket, Key)] = Body

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}


def fake_extract(path):
    return {
        "invoice_text": "Invoice no: 1",
        "layout": "superstore",
        "invoice_data": {"invoice_number": "22902", "invoice_date": "Apr 07 2012", "total": 10.0},
        "qr_decoded": False,
    }


def test_upload_goes_to_raw_and_bronze(monkeypatch, tmp_path):
    monkeypatch.setattr(ingest, "extract_invoice", fake_extract)
    invoice = tmp_path / "invoice1.pdf"
    invoice.write_bytes(b"%PDF-1.4 one")
    s3 = FakeS3()

    result = ingest.ingest_file(invoice, "invoice1.pdf", client=s3, bucket="invoices", ingest_date=DAY)

    assert not result["duplicate"]
    assert result["record"]["status"] == "parsed"
    raw_keys = [key for (_, key) in s3.objects if key.startswith("raw/ingest_date=2026-12-14/")]
    assert len(raw_keys) == 1                                   # original kept in raw
    rows = read_bronze(s3, "invoices", DAY)
    assert [row["invoice_number"] for row in rows] == ["22902"]  # row added to bronze


def test_same_file_twice_is_a_duplicate_and_not_read_again(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(ingest, "extract_invoice", lambda path: calls.append(path) or fake_extract(path))
    invoice = tmp_path / "invoice1.pdf"
    invoice.write_bytes(b"%PDF-1.4 one")
    s3 = FakeS3()

    ingest.ingest_file(invoice, "invoice1.pdf", client=s3, bucket="invoices", ingest_date=DAY)
    second = ingest.ingest_file(invoice, "invoice1.pdf", client=s3, bucket="invoices", ingest_date=DAY)

    assert second["duplicate"]
    assert len(calls) == 1
    assert len(read_bronze(s3, "invoices", DAY)) == 1


def test_second_invoice_is_added_next_to_the_first(monkeypatch, tmp_path):
    monkeypatch.setattr(ingest, "extract_invoice", fake_extract)
    s3 = FakeS3()
    for name, content in [("a.pdf", b"%PDF a"), ("b.pdf", b"%PDF b")]:
        path = tmp_path / name
        path.write_bytes(content)
        ingest.ingest_file(path, name, client=s3, bucket="invoices", ingest_date=DAY)

    assert sorted(row["source_file"] for row in read_bronze(s3, "invoices", DAY)) == ["a.pdf", "b.pdf"]


def test_unreadable_file_is_kept_as_a_failed_row(monkeypatch, tmp_path):
    def broken(path):
        raise ValueError("Could not recognise the invoice layout.")

    monkeypatch.setattr(ingest, "extract_invoice", broken)
    path = tmp_path / "photo.jpg"
    path.write_bytes(b"not really a jpg")

    result = ingest.ingest_file(path, "photo.jpg", client=FakeS3(), bucket="invoices", ingest_date=DAY)

    assert result["record"]["status"] == "extraction_failed"
    assert "layout" in result["record"]["errors"][0]
