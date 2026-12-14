"""
Copy the bronze layer from object storage into MotherDuck.

Usage:
    python -m scripts.bronze_to_motherduck

Needs the storage container running (docker compose up -d) and
MOTHERDUCK_TOKEN in .env.
"""

import tempfile
from pathlib import Path

from src.bronze import bronze_glob, download_bronze
from src.storage import get_bucket_name, get_s3_client
from src.warehouse import connect_motherduck, get_database_name, load_bronze


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        files = download_bronze(get_s3_client(), get_bucket_name(), root)
        if files == 0:
            print("No bronze files yet. Run scripts.raw_to_bronze first.")
            return
        print(f"Downloaded {files} bronze file(s) from storage.")

        con = connect_motherduck()
        rows = load_bronze(con, bronze_glob(root))

    database = get_database_name()
    print(f"Loaded {rows} rows into {database}.bronze.invoices in MotherDuck.\n")
    con.sql(
        "SELECT ingest_date, status, count(*) AS invoices "
        "FROM bronze.invoices GROUP BY ALL ORDER BY ALL"
    ).show()


if __name__ == "__main__":
    main()
