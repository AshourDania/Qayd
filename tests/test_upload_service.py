from pathlib import Path

import pytest

from src.service import (
    UnsupportedInvoiceError,
    detect_layout,
    extract_text_from_file,
    normalize_superstore_invoice,
    parse_invoice_text,
)


SAMPLE_OCR_TEXT = """
Invoice no: 98858130
Date of issue: 01/28/2021

Seller:                         Client:
Dominguez, Jackson and Steele   Rodriguez, Hall and Tanner
Tax Id: 969-72-5121             Tax Id: 941-88-5692
IBAN: GB21OJGQ49248059733020

SUMMARY
VAT [%] Net worth VAT Gross worth
10% 401,88 40,19 442,07
Total $ 401,88 $ 40,19 $ 442,07
"""

SAMPLE_SUPERSTORE_TEXT = """SuperStore INVOICE
# 22902
Date: Apr 07 2012
Bill To: Ship To:
Ship Mode: Standard Class
Vivek Sundaresam Perth, Western
Australia, Australia
Balance Due: $9,118.21
Item Quantity Rate Amount
Hoover Microwave, Red 6 $1,666.66 $9,999.94
Subtotal: $9,999.94
Discount (10%): $999.99
Shipping: $118.26
Total: $9,118.21
Order ID : IN-2012-VS218207-41006
"""

def test_detect_layout_recognises_ocr_invoices():
    assert detect_layout(SAMPLE_OCR_TEXT) == "ocr"


def test_detect_layout_recognises_superstore_pdfs():
    assert detect_layout(SAMPLE_SUPERSTORE_TEXT) == "superstore"


def test_detect_layout_returns_none_for_unknown_text():
    assert detect_layout("Just some unrelated text.") is None


def test_parse_invoice_text_rejects_unknown_layout():
    with pytest.raises(UnsupportedInvoiceError):
        parse_invoice_text("Just some unrelated text.")


def test_parse_invoice_text_maps_superstore_fields():
    layout, invoice = parse_invoice_text(SAMPLE_SUPERSTORE_TEXT)

    assert layout == "superstore"
    assert invoice["invoice_number"] == "22902"
    assert invoice["invoice_date"] == "Apr 07 2012"
    assert invoice["subtotal"] == 9999.94
    assert invoice["total"] == 9118.21
    assert invoice["order_id"] == "IN-2012-VS218207-41006"


def test_normalize_superstore_mirrors_shared_columns():
    normalized = normalize_superstore_invoice(
        {
            "invoice_number": "22902",
            "date": "Apr 07 2012",
            "bill_to": "Vivek Sundaresam",
            "subtotal": 9999.94,
            "total": 9118.21,
        }
    )

    assert normalized["client"] == "Vivek Sundaresam"
    assert normalized["net_total"] == 9999.94
    assert normalized["gross_total"] == 9118.21
    assert normalized["seller"] is None


def test_extract_text_from_file_rejects_unsupported_extension(tmp_path):
    unsupported = tmp_path / "invoice.docx"
    unsupported.write_bytes(b"not an invoice")

    with pytest.raises(UnsupportedInvoiceError):
        extract_text_from_file(unsupported)
