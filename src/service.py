"""
Upload-oriented entry point for the invoice ETL pipeline.

The API layer hands a saved file to :func:`process_uploaded_invoice`,
which extracts text, detects the invoice layout, parses, validates,
and loads the result into PostgreSQL.
"""

import re
from pathlib import Path
from typing import Any

from src.load import load_invoice
from src.ocr_extract import (
    extract_text_from_image,
    extract_text_from_scanned_pdf,
)
from src.ocr_parser import parse_ocr_invoice
from src.pdf_extract import extract_text_from_pdf
from src.pdf_parser import parse_invoice
from src.validate import validate_invoice

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
PDF_EXTENSIONS = {".pdf"}
SUPPORTED_EXTENSIONS = IMAGE_EXTENSIONS | PDF_EXTENSIONS

# A PDF text layer with fewer characters than this is treated as
# empty, which sends the file down the OCR path instead.
MIN_TEXT_LAYER_LENGTH = 30


class UnsupportedInvoiceError(ValueError):
    """Raised when a file cannot be processed by the pipeline."""


def extract_text_from_file(file_path: Path) -> str:
    """
    Extract raw text from an uploaded invoice.

    Images go straight to OCR. PDFs use their text layer when one is
    present and fall back to rasterised OCR when they are scanned.
    """

    suffix = file_path.suffix.lower()

    if suffix in IMAGE_EXTENSIONS:
        return extract_text_from_image(file_path)

    if suffix in PDF_EXTENSIONS:
        pdf_text = extract_text_from_pdf(file_path)

        if len(pdf_text) >= MIN_TEXT_LAYER_LENGTH:
            return pdf_text

        return extract_text_from_scanned_pdf(file_path)

    raise UnsupportedInvoiceError(
        f"Unsupported file type: {suffix or file_path.name}"
    )


def detect_layout(text: str) -> str | None:
    """
    Identify which invoice layout the extracted text follows.

    Returns 'ocr', 'superstore', or None when neither matches.
    """

    if re.search(r"Invoice\s*no\s*:", text, re.IGNORECASE):
        return "ocr"

    if re.search(r"Seller\s*:", text, re.IGNORECASE) and re.search(
        r"Client\s*:", text, re.IGNORECASE
    ):
        return "ocr"

    if re.search(r"Bill\s*To\s*:", text, re.IGNORECASE):
        return "superstore"

    if re.search(r"Order\s*ID\s*:", text, re.IGNORECASE):
        return "superstore"

    return None


def normalize_superstore_invoice(
    parsed: dict[str, Any],
) -> dict[str, Any]:
    """
    Map SuperStore PDF fields onto the shared invoice columns.

    The layout has no seller or VAT breakdown, so those columns stay
    empty; ``client`` mirrors ``bill_to`` and ``gross_total`` mirrors
    ``total`` so that cross-layout queries remain useful.
    """

    return {
        "invoice_number": parsed.get("invoice_number"),
        "invoice_date": parsed.get("date"),
        "seller": None,
        "client": parsed.get("bill_to"),
        "bill_to": parsed.get("bill_to"),
        "ship_to": parsed.get("ship_to"),
        "ship_mode": parsed.get("ship_mode"),
        "order_id": parsed.get("order_id"),
        "subtotal": parsed.get("subtotal"),
        "discount": parsed.get("discount"),
        "shipping": parsed.get("shipping"),
        "total": parsed.get("total"),
        "balance_due": parsed.get("balance_due"),
        "net_total": parsed.get("subtotal"),
        "gross_total": parsed.get("total"),
    }


def parse_invoice_text(text: str) -> tuple[str, dict[str, Any]]:
    """Parse extracted text using the parser for its layout."""

    layout = detect_layout(text)

    if layout == "ocr":
        return layout, parse_ocr_invoice(text)

    if layout == "superstore":
        return layout, normalize_superstore_invoice(
            parse_invoice(text)
        )

    raise UnsupportedInvoiceError(
        "Could not recognise the invoice layout. Expected either a "
        "scanned invoice with Seller/Client sections or a SuperStore "
        "PDF with a Bill To section."
    )


def process_uploaded_invoice(
    file_path: Path,
    source_file: str,
) -> dict[str, Any]:
    """
    Run one uploaded invoice through the ETL pipeline.

    Returns a dict with:
        status       - 'loaded', 'duplicate', or 'validation_failed'
        layout       - detected invoice layout
        invoice_data - the parsed fields
        errors       - validation errors, empty when status is not
                       'validation_failed'
        raw_text     - the extracted text, for troubleshooting
    """

    invoice_text = extract_text_from_file(file_path)
    layout, invoice_data = parse_invoice_text(invoice_text)

    validation_errors = validate_invoice(invoice_data, layout)

    if validation_errors:
        return {
            "status": "validation_failed",
            "layout": layout,
            "invoice_data": invoice_data,
            "errors": validation_errors,
            "raw_text": invoice_text,
        }

    loaded = load_invoice(
        invoice_data=invoice_data,
        source_file=source_file,
        layout=layout,
        stored_filename=file_path.name,
    )

    return {
        "status": "loaded" if loaded else "duplicate",
        "layout": layout,
        "invoice_data": invoice_data,
        "errors": [],
        "raw_text": invoice_text,
    }
