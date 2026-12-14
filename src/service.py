"""
Extraction for the invoice ETL pipeline: from one file to its fields.

:func:`extract_invoice` reads a PDF or image, detects the invoice
layout, parses the fields and, on Saudi tax invoices, reads the ZATCA
QR code. Storing the result is done by src/ingest.py.
"""

import re
from pathlib import Path
from typing import Any

from src.arabic_parser import (
    detect_arabic_layout,
    parse_arabic_store_invoice,
    parse_arabic_tax_invoice,
)
from src.arabic_text import contains_arabic, normalize_arabic_text
from src.ocr_extract import (
    extract_text_from_image,
    extract_text_from_scanned_pdf,
)
from src.ocr_parser import parse_ocr_invoice
from src.pdf_extract import extract_text_from_pdf
from src.pdf_parser import parse_invoice
from src.zatca_qr import apply_zatca_qr, read_zatca_qr

# Bump this whenever a change to the OCR or parsing code can change what
# is extracted from a file. raw_to_bronze re-reads every file whose
# bronze row was written by a different version.
EXTRACTOR_VERSION = "2026.12.13"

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


def parse_arabic_invoice_text(
    text: str,
) -> tuple[str, dict[str, Any]] | None:
    """
    Parse Arabic invoice text, or return None if no Arabic layout fits.

    Arabic invoices map onto the same two layouts and columns as the
    English ones, so the rest of the pipeline is unchanged.
    """

    normalized = normalize_arabic_text(text)
    layout = detect_arabic_layout(normalized)

    if layout == "ocr":
        return layout, parse_arabic_tax_invoice(normalized)

    if layout == "superstore":
        parsed = parse_arabic_store_invoice(normalized)
        return layout, normalize_superstore_invoice(
            {**parsed, "date": parsed["invoice_date"]}
        )

    return None


def parse_invoice_text(text: str) -> tuple[str, dict[str, Any]]:
    """Parse extracted text using the parser for its layout."""

    if contains_arabic(text):
        arabic_result = parse_arabic_invoice_text(text)

        if arabic_result is not None:
            return arabic_result

    layout = detect_layout(text)

    if layout == "ocr":
        return layout, parse_ocr_invoice(text)

    if layout == "superstore":
        return layout, normalize_superstore_invoice(
            parse_invoice(text)
        )

    raise UnsupportedInvoiceError(
        "Could not recognise the invoice layout. Expected a scanned "
        "invoice with Seller/Client sections, a SuperStore PDF with a "
        "Bill To section, or an Arabic tax or store invoice."
    )


def extract_invoice(file_path: Path) -> dict[str, Any]:
    """
    Read one invoice file: text, layout and fields.

    For scanned Saudi tax invoices the ZATCA QR code is read as well,
    and its exact values replace what OCR read for the same fields.
    Returns invoice_text, layout, invoice_data and qr_decoded.
    """

    invoice_text = extract_text_from_file(file_path)
    layout, invoice_data = parse_invoice_text(invoice_text)

    qr_decoded = False
    if layout == "ocr":
        qr = read_zatca_qr(file_path)
        if qr:
            invoice_data = apply_zatca_qr(invoice_data, qr)
            qr_decoded = True

    return {
        "invoice_text": invoice_text,
        "layout": layout,
        "invoice_data": invoice_data,
        "qr_decoded": qr_decoded,
    }
