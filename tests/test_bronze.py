import io

import pyarrow.parquet as pq

from src.bronze import BRONZE_SCHEMA, build_bronze_record, records_to_table, write_bronze


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, ContentType=None):
        self.objects[(Bucket, Key)] = Body


def test_record_matches_schema_and_coerces_values():
    record = build_bronze_record(
        raw_object_key="raw/ingest_date=2026-12-03/abc_invoice1.jpg",
        file_sha256="abc",
        source_file="invoice1.jpg",
        status="parsed",
        layout="ocr",
        invoice_data={"invoice_number": 123, "gross_total": "45.5", "net_total": "n/a"},
    )
    assert set(record) == set(BRONZE_SCHEMA.names)
    assert record["invoice_number"] == "123"
    assert record["gross_total"] == 45.5
    assert record["net_total"] is None


def test_failed_rows_are_kept():
    table = records_to_table([
        build_bronze_record(raw_object_key="k", file_sha256=None, source_file="bad.jpg",
                            status="extraction_failed", errors=["unreadable"]),
    ])
    assert table.num_rows == 1
    assert table.column("errors").to_pylist() == [["unreadable"]]


def test_write_bronze_creates_readable_parquet():
    from datetime import date
    s3 = FakeS3()
    record = build_bronze_record(raw_object_key="k", file_sha256="h", source_file="a.pdf",
                                 status="parsed", layout="superstore",
                                 invoice_data={"total": 10})
    key = write_bronze([record], s3, "invoices", date(2026, 12, 3))

    assert key == "bronze/invoices/ingest_date=2026-12-03/invoices.parquet"
    table = pq.read_table(io.BytesIO(s3.objects[("invoices", key)]))
    assert table.schema.equals(BRONZE_SCHEMA)
    assert table.column("total").to_pylist() == [10.0]
