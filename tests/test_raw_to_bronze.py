import io
from datetime import date

import pyarrow as pa
import pyarrow.parquet as pq
from botocore.exceptions import ClientError

from src.ingest import is_up_to_date
from src.bronze import BRONZE_SCHEMA, build_bronze_key, build_bronze_record, read_bronze, write_bronze
from src.service import EXTRACTOR_VERSION


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, ContentType=None):
        self.objects[(Bucket, Key)] = Body

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}


DAY = date(2026, 12, 3)


def _row(**changes):
    row = {"file_sha256": "abc", "extractor_version": EXTRACTOR_VERSION}
    return {**row, **changes}


def test_unchanged_file_is_skipped():
    assert is_up_to_date(_row(), "abc")


def test_new_changed_or_old_version_files_are_read_again():
    assert not is_up_to_date(None, "abc")                              # new file
    assert not is_up_to_date(_row(), "def")                            # content changed
    assert not is_up_to_date(_row(extractor_version="2026.12.01"), "abc")  # older code
    assert not is_up_to_date(_row(extractor_version=None), "abc")      # written before versions existed


def test_read_bronze_of_a_day_without_file_is_empty():
    assert read_bronze(FakeS3(), "invoices", DAY) == []


def test_read_bronze_round_trip():
    s3 = FakeS3()
    record = build_bronze_record(
        raw_object_key="raw/ingest_date=2026-12-03/abc_inv.pdf", file_sha256="abc",
        source_file="inv.pdf", status="parsed", extractor_version=EXTRACTOR_VERSION,
    )
    write_bronze([record], s3, "invoices", DAY)

    rows = read_bronze(s3, "invoices", DAY)
    assert len(rows) == 1
    assert rows[0]["raw_object_key"] == record["raw_object_key"]
    assert rows[0]["extractor_version"] == EXTRACTOR_VERSION


def test_read_bronze_accepts_files_from_older_schema():
    # A file written before extractor_version and qr_decoded existed.
    old = pa.table({"raw_object_key": ["raw/x/abc_inv.pdf"], "file_sha256": ["abc"], "status": ["parsed"]})
    buffer = io.BytesIO()
    pq.write_table(old, buffer)
    s3 = FakeS3()
    s3.objects[("invoices", build_bronze_key(DAY))] = buffer.getvalue()

    rows = read_bronze(s3, "invoices", DAY)
    assert set(rows[0]) == set(BRONZE_SCHEMA.names)
    assert rows[0]["extractor_version"] is None          # so it will be read again
