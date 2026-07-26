from pathlib import Path

import pytest

from src.service import (
    UnsupportedInvoiceError,
    detect_layout,
    extract_text_from_file,
    normalize_superstore_invoice,
    parse_invoice_text,
    process_uploaded_invoice,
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

PARSED_OCR_INVOICE = {
    "invoice_number": "98858130",
    "invoice_date": "01/28/2021",
    "seller": "Dominguez, Jackson and Steele",
    "client": "Rodriguez, Hall and Tanner",
    "seller_tax_id": "969-72-5121",
    "client_tax_id": "941-88-5692",
    "iban": "GB21OJGQ49248059733020",
    "net_total": 401.88,
    "vat_total": 40.19,
    "gross_total": 442.07,
}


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


def _stub_pipeline(monkeypatch, ocr_text, loaded=True):
    monkeypatch.setattr(
        "src.service.extract_text_from_file",
        lambda file_path: ocr_text,
    )
    monkeypatch.setattr(
        "src.service.parse_ocr_invoice",
        lambda text: dict(PARSED_OCR_INVOICE),
    )
    monkeypatch.setattr(
        "src.service.load_invoice",
        lambda **kwargs: loaded,
    )


def test_process_uploaded_invoice_returns_loaded(monkeypatch, tmp_path):
    invoice_path = tmp_path / "invoice.png"
    invoice_path.write_bytes(b"fake-image-bytes")

    _stub_pipeline(monkeypatch, SAMPLE_OCR_TEXT)

    result = process_uploaded_invoice(invoice_path, "invoice.png")

    assert result["status"] == "loaded"
    assert result["layout"] == "ocr"
    assert result["errors"] == []
    assert result["invoice_data"]["invoice_number"] == "98858130"


def test_process_uploaded_invoice_returns_duplicate(monkeypatch, tmp_path):
    invoice_path = tmp_path / "invoice.png"
    invoice_path.write_bytes(b"fake-image-bytes")

    _stub_pipeline(monkeypatch, SAMPLE_OCR_TEXT, loaded=False)

    result = process_uploaded_invoice(invoice_path, "invoice.png")

    assert result["status"] == "duplicate"


def test_process_uploaded_invoice_reports_validation_errors(
    monkeypatch,
    tmp_path,
):
    invoice_path = tmp_path / "invoice.png"
    invoice_path.write_bytes(b"fake-image-bytes")

    incomplete_invoice = dict(PARSED_OCR_INVOICE, seller=None)

    monkeypatch.setattr(
        "src.service.extract_text_from_file",
        lambda file_path: SAMPLE_OCR_TEXT,
    )
    monkeypatch.setattr(
        "src.service.parse_ocr_invoice",
        lambda text: incomplete_invoice,
    )

    def fail_if_called(**kwargs):
        raise AssertionError("load_invoice must not run on invalid data")

    monkeypatch.setattr("src.service.load_invoice", fail_if_called)

    result = process_uploaded_invoice(invoice_path, "invoice.png")

    assert result["status"] == "validation_failed"
    assert "Missing required field: seller" in result["errors"]
    assert result["raw_text"] == SAMPLE_OCR_TEXT


def test_process_uploaded_invoice_passes_layout_to_loader(
    monkeypatch,
    tmp_path,
):
    invoice_path = tmp_path / "invoice1.pdf"
    invoice_path.write_bytes(b"fake-pdf-bytes")

    recorded: dict = {}

    monkeypatch.setattr(
        "src.service.extract_text_from_file",
        lambda file_path: SAMPLE_SUPERSTORE_TEXT,
    )

    def record(**kwargs):
        recorded.update(kwargs)
        return True

    monkeypatch.setattr("src.service.load_invoice", record)

    result = process_uploaded_invoice(invoice_path, "invoice1.pdf")

    assert result["status"] == "loaded"
    assert recorded["layout"] == "superstore"
    assert recorded["source_file"] == "invoice1.pdf"
