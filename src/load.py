from datetime import date, datetime
from typing import Any

from sqlalchemy import text

from src.database import engine

# Date formats seen across the supported invoice layouts.
DATE_FORMATS = [
    "%m/%d/%Y",   # OCR layout: 01/28/2021
    "%b %d %Y",   # SuperStore PDFs: Apr 07 2012
    "%B %d %Y",   # SuperStore PDFs: April 07 2012
    "%Y-%m-%d",
]

INVOICE_COLUMNS = [
    "layout",
    "invoice_number",
    "invoice_date",
    "seller",
    "client",
    "seller_tax_id",
    "client_tax_id",
    "iban",
    "net_total",
    "vat_total",
    "gross_total",
    "bill_to",
    "ship_to",
    "ship_mode",
    "order_id",
    "subtotal",
    "discount",
    "shipping",
    "total",
    "balance_due",
    "source_file",
    "stored_filename",
]

_COLUMN_LIST = ",\n            ".join(INVOICE_COLUMNS)
_VALUE_LIST = ",\n            ".join(
    f":{column}" for column in INVOICE_COLUMNS
)

INSERT_INVOICE_QUERY = text(
    f"""
    INSERT INTO invoices (
        {_COLUMN_LIST}
    )
    VALUES (
        {_VALUE_LIST}
    )
    ON CONFLICT (invoice_number) DO NOTHING;
    """
)


def normalize_date(date_value: Any) -> date | None:
    """Convert an invoice date string into a Python date object."""

    if date_value in (None, ""):
        return None

    if isinstance(date_value, datetime):
        return date_value.date()

    if isinstance(date_value, date):
        return date_value

    cleaned_value = " ".join(str(date_value).replace(",", " ").split())

    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned_value, date_format).date()
        except ValueError:
            continue

    raise ValueError(f"Unrecognised invoice date: {date_value}")


def load_invoice(
    invoice_data: dict[str, Any],
    source_file: str,
    layout: str = "ocr",
    stored_filename: str | None = None,
) -> bool:
    """
    Insert a parsed invoice into PostgreSQL.

    Columns that do not apply to the given layout are stored as NULL.
    ``stored_filename`` is the on-disk name of the saved upload, used to
    serve the original file back to the browser later.

    Returns:
        True if the invoice was inserted.
        False if the invoice already exists.
    """

    invoice_record: dict[str, Any] = {
        column: None for column in INVOICE_COLUMNS
    }

    invoice_record.update(
        {
            key: value
            for key, value in invoice_data.items()
            if key in invoice_record
        }
    )

    invoice_record["layout"] = layout
    invoice_record["source_file"] = source_file
    invoice_record["stored_filename"] = stored_filename
    invoice_record["invoice_date"] = normalize_date(
        invoice_data.get("invoice_date")
    )

    with engine.begin() as connection:
        result = connection.execute(
            INSERT_INVOICE_QUERY,
            invoice_record,
        )

    return result.rowcount == 1


def fetch_invoices(limit: int = 50) -> list[dict[str, Any]]:
    """Return the most recently uploaded invoices."""

    select_query = text(
        """
        SELECT *
        FROM invoices
        ORDER BY uploaded_at DESC, id DESC
        LIMIT :limit;
        """
    )

    with engine.connect() as connection:
        rows = connection.execute(
            select_query,
            {"limit": limit},
        ).mappings()

        return [dict(row) for row in rows]


def fetch_invoice_by_number(invoice_number: str) -> dict[str, Any] | None:
    """Return a single invoice by its invoice number."""

    select_query = text(
        """
        SELECT *
        FROM invoices
        WHERE invoice_number = :invoice_number;
        """
    )

    with engine.connect() as connection:
        row = connection.execute(
            select_query,
            {"invoice_number": invoice_number},
        ).mappings().first()

        return dict(row) if row else None
