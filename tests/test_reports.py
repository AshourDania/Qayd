"""Tests for src/reports.py: reading the gold layer for the Reports page."""

import datetime as dt

import duckdb
import pytest

from src import reports


def build_warehouse(path):
    """A tiny warehouse with the same tables dbt builds."""

    con = duckdb.connect(str(path))
    con.execute("CREATE SCHEMA gold; CREATE SCHEMA silver; CREATE SCHEMA bronze")
    con.execute("""
        CREATE TABLE gold.gold_monthly_vat AS SELECT
            DATE '2024-03-01' AS month, 'SAR' AS currency, 2 AS invoices,
            100.0::DECIMAL(18,2) AS net_amount, 15.0::DECIMAL(18,2) AS vat_amount,
            115.0::DECIMAL(18,2) AS gross_amount, 0.15 AS effective_vat_rate
    """)
    con.execute("""
        CREATE TABLE gold.gold_top_suppliers AS
        SELECT * FROM (VALUES
            (1, 'شركة أ', '300000000000003', 'SAR', 1, 115.0, 15.0, DATE '2024-03-01', DATE '2024-03-01'),
            (11, 'Too far down', NULL, 'SAR', 1, 1.0, 0.1, DATE '2024-03-01', DATE '2024-03-01')
        ) t(spend_rank, supplier, supplier_tax_id, currency, invoices,
            total_spend, total_vat, first_invoice, last_invoice)
    """)
    con.execute("""
        CREATE TABLE gold.gold_extraction_quality AS SELECT
            'ar' AS language, 'image' AS source_type, 10 AS files, 4 AS parsed,
            5 AS validation_failed, 1 AS extraction_failed, 40.0 AS success_rate_pct
    """)
    con.execute("CREATE TABLE silver.silver_invoices AS SELECT 'SAR' AS currency, 'شركة أ' AS seller")
    con.execute("CREATE TABLE bronze.invoices AS SELECT TIMESTAMP '2026-12-14 10:00:00' AS loaded_at")
    con.close()


def test_load_reports_from_local_warehouse(tmp_path, monkeypatch):
    path = tmp_path / "warehouse.duckdb"
    build_warehouse(path)
    monkeypatch.delenv("MOTHERDUCK_TOKEN", raising=False)
    monkeypatch.setenv("LOCAL_WAREHOUSE", str(path))

    report = reports.load_reports()

    assert report["source"] == "local DuckDB"
    assert report["monthly_vat"][0]["month"] == "2024-03-01"
    assert report["monthly_vat"][0]["vat_amount"] == 15.0  # Decimal -> float
    assert [row["spend_rank"] for row in report["top_suppliers"]] == [1]  # top 10 only
    assert report["extraction_quality"][0]["success_rate_pct"] == 40.0
    assert report["silver_by_currency"] == [{"currency": "SAR", "invoices": 1, "sellers": 1}]
    assert report["loaded_at"].startswith("2026-12-14T10:00")


def test_missing_gold_tables_say_how_to_build_them(tmp_path, monkeypatch):
    path = tmp_path / "empty.duckdb"
    duckdb.connect(str(path)).close()
    monkeypatch.delenv("MOTHERDUCK_TOKEN", raising=False)
    monkeypatch.setenv("LOCAL_WAREHOUSE", str(path))

    with pytest.raises(reports.GoldNotAvailable, match="run_dbt build"):
        reports.load_reports()


def test_no_token_and_no_local_file(tmp_path, monkeypatch):
    monkeypatch.delenv("MOTHERDUCK_TOKEN", raising=False)
    monkeypatch.setenv("LOCAL_WAREHOUSE", str(tmp_path / "missing.duckdb"))

    with pytest.raises(reports.GoldNotAvailable, match="MOTHERDUCK_TOKEN"):
        reports.load_reports()


def test_to_json_value():
    assert reports.to_json_value(dt.date(2024, 1, 31)) == "2024-01-31"
    assert reports.to_json_value(5) == 5
