"""
Read the gold layer for the "Reports" page.

dbt builds the gold tables in the warehouse:
    gold.gold_monthly_vat          VAT per month and currency
    gold.gold_top_suppliers        suppliers ranked by spend
    gold.gold_extraction_quality   how many invoices the pipeline could read

Where the warehouse is:
    MOTHERDUCK_TOKEN in .env  ->  MotherDuck (md:invoice_etl), the normal case
    no token                  ->  the local DuckDB file that
                                  `python -m scripts.run_dbt build --target local`
                                  writes (transform/invoice_etl.duckdb)

The page only reads. New uploads reach gold after
`python -m scripts.bronze_to_motherduck` and `python -m scripts.run_dbt build`.
"""

import datetime as dt
import os
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from src.warehouse import get_database_name

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOCAL_WAREHOUSE = PROJECT_ROOT / "transform" / "invoice_etl.duckdb"
TOP_SUPPLIERS = 10

HOW_TO_BUILD = (
    "Run `python -m scripts.bronze_to_motherduck` and then "
    "`python -m scripts.run_dbt build` to build the gold tables."
)


class GoldNotAvailable(RuntimeError):
    """The warehouse or its gold tables cannot be read yet."""


def connect_warehouse() -> tuple[duckdb.DuckDBPyConnection, str]:
    """Open the warehouse that dbt builds into and say which one it is."""

    if os.getenv("MOTHERDUCK_TOKEN"):
        try:
            return duckdb.connect(f"md:{get_database_name()}"), "MotherDuck"
        except duckdb.Error as error:
            raise GoldNotAvailable(f"Could not connect to MotherDuck: {error}") from error

    path = Path(os.getenv("LOCAL_WAREHOUSE", LOCAL_WAREHOUSE))
    if not path.exists():
        raise GoldNotAvailable(f"No MOTHERDUCK_TOKEN in .env and no local warehouse. {HOW_TO_BUILD}")
    return duckdb.connect(str(path), read_only=True), "local DuckDB"


def to_json_value(value: Any) -> Any:
    """Dates and decimals from DuckDB, in a form JSON can carry."""

    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def query_rows(con: duckdb.DuckDBPyConnection, sql: str) -> list[dict[str, Any]]:
    relation = con.sql(sql)
    columns = relation.columns
    return [
        {column: to_json_value(value) for column, value in zip(columns, row)}
        for row in relation.fetchall()
    ]


def read_gold(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """Everything the Reports page shows, from the gold (and silver) tables."""

    try:
        report = {
            "monthly_vat": query_rows(
                con, "SELECT * FROM gold.gold_monthly_vat ORDER BY currency, month"
            ),
            "top_suppliers": query_rows(
                con,
                f"""
                SELECT * FROM gold.gold_top_suppliers
                WHERE spend_rank <= {TOP_SUPPLIERS}
                ORDER BY currency, spend_rank
                """,
            ),
            "extraction_quality": query_rows(
                con,
                "SELECT * FROM gold.gold_extraction_quality ORDER BY language, source_type",
            ),
            "silver_by_currency": query_rows(
                con,
                """
                SELECT currency,
                       count(*)               AS invoices,
                       count(DISTINCT seller) AS sellers
                FROM silver.silver_invoices
                GROUP BY currency
                ORDER BY currency
                """,
            ),
        }
    except duckdb.CatalogException as error:
        raise GoldNotAvailable(f"The gold tables are not built yet. {HOW_TO_BUILD}") from error

    # When bronze was last copied into the warehouse: the report is as fresh as that.
    try:
        loaded_at = con.sql("SELECT max(loaded_at) FROM bronze.invoices").fetchall()[0][0]
    except duckdb.Error:
        loaded_at = None
    report["loaded_at"] = to_json_value(loaded_at)
    return report


def load_reports() -> dict[str, Any]:
    con, source = connect_warehouse()
    try:
        report = read_gold(con)
    finally:
        con.close()
    report["source"] = source
    return report
