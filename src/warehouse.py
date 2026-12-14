"""
Load the bronze layer into the cloud data warehouse (MotherDuck).

MotherDuck is DuckDB in the cloud: the same SQL, but the tables live
in your MotherDuck account, so they stay there after your computer is
off and you can query them from the MotherDuck web UI.

Layout in MotherDuck:
    database  invoice_etl          (MOTHERDUCK_DATABASE in .env)
    schema    bronze
    table     bronze.invoices      (one row per invoice file)

Later, dbt will build the silver and gold schemas next to bronze.
"""

import os

import duckdb
from dotenv import load_dotenv

load_dotenv()

DEFAULT_DATABASE = "invoice_etl"


def get_database_name() -> str:
    return os.getenv("MOTHERDUCK_DATABASE", DEFAULT_DATABASE)


def connect_motherduck() -> duckdb.DuckDBPyConnection:
    """
    Connect to MotherDuck and switch to the project database,
    creating it on first use. DuckDB reads MOTHERDUCK_TOKEN itself.
    """

    if not os.getenv("MOTHERDUCK_TOKEN"):
        raise RuntimeError("MOTHERDUCK_TOKEN is missing from .env")

    database = get_database_name()
    con = duckdb.connect("md:")
    con.execute(f"CREATE DATABASE IF NOT EXISTS {database}")
    con.execute(f"USE {database}")
    return con


def load_bronze(con: duckdb.DuckDBPyConnection, parquet_glob: str) -> int:
    """
    Replace bronze.invoices with the contents of the Parquet files.

    This is a full refresh: the table is rebuilt from every bronze file
    each time, so running it twice never duplicates rows. With a few
    thousand invoices that is fast; a much bigger table would load only
    the new ingest dates instead (an "incremental" load).
    """

    con.execute("CREATE SCHEMA IF NOT EXISTS bronze")
    con.execute(
        f"""
        CREATE OR REPLACE TABLE bronze.invoices AS
        SELECT
            *,
            current_timestamp AS loaded_at
        FROM read_parquet('{parquet_glob}', hive_partitioning = true, union_by_name = true)
        """
    )
    return con.sql("SELECT count(*) FROM bronze.invoices").fetchall()[0][0]
