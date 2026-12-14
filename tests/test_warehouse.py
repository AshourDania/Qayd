from datetime import date

import duckdb
import pyarrow.parquet as pq

from src.bronze import bronze_glob, build_bronze_key, build_bronze_record, records_to_table
from src.warehouse import load_bronze


def write_day(root, day, statuses):
    records = [
        build_bronze_record(raw_object_key=f"k{i}", file_sha256=None,
                            source_file=f"f{i}.pdf", status=s)
        for i, s in enumerate(statuses)
    ]
    path = root / build_bronze_key(day)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(records_to_table(records), path)


def test_load_bronze_is_a_full_refresh(tmp_path):
    write_day(tmp_path, date(2026, 12, 3), ["parsed", "validation_failed"])
    write_day(tmp_path, date(2026, 12, 7), ["parsed"])
    con = duckdb.connect()  # local stand-in for MotherDuck

    assert load_bronze(con, bronze_glob(tmp_path)) == 3
    assert load_bronze(con, bronze_glob(tmp_path)) == 3  # no duplicates

    days = con.sql(
        "SELECT ingest_date, count(*) FROM bronze.invoices GROUP BY 1 ORDER BY 1"
    ).fetchall()
    assert days == [(date(2026, 12, 3), 2), (date(2026, 12, 7), 1)]
    assert "loaded_at" in con.sql("SELECT * FROM bronze.invoices").columns
