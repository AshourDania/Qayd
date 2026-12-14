"""
Query the bronze Parquet files with SQL, using DuckDB.

Usage:
    python -m scripts.query_bronze
    python -m scripts.query_bronze "SELECT layout, count(*) FROM bronze GROUP BY 1"

The Parquet files are copied from object storage into a temporary
folder (keeping their ingest_date=... folders), and DuckDB reads them
there. DuckDB is an analytics database that runs inside Python, with
no server to install.
"""

import sys
import tempfile
from pathlib import Path

import duckdb

from src.bronze import bronze_glob, download_bronze
from src.storage import get_bucket_name, get_s3_client

DEFAULT_QUERY = """
SELECT ingest_date, source_file, status, layout, invoice_number,
       invoice_date, coalesce(gross_total, total) AS amount
FROM bronze
ORDER BY source_file
"""


def main() -> None:
    query = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_QUERY

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        if download_bronze(get_s3_client(), get_bucket_name(), root) == 0:
            print("No bronze files yet. Run scripts.raw_to_bronze first.")
            return

        con = duckdb.connect()
        pattern = bronze_glob(root)
        # hive_partitioning turns the "ingest_date=..." folder into a column.
        con.execute(
            f"CREATE VIEW bronze AS SELECT * FROM "
            f"read_parquet('{pattern}', hive_partitioning = true, union_by_name = true)"
        )
        con.sql(query).show(max_rows=100, max_width=200)


if __name__ == "__main__":
    main()
