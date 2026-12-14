import base64
import csv
from pathlib import Path

import pytest

from src.zatca_qr import apply_zatca_qr, decode_tlv, read_zatca_qr

ARABIC_DIR = Path("data/arabic_invoices")


def make_tlv(fields: dict[int, str]) -> str:
    """Build a ZATCA-style QR payload: tag, length, value ... then base64."""
    raw = b""
    for tag, value in fields.items():
        encoded = value.encode("utf-8")
        raw += bytes([tag, len(encoded)]) + encoded
    return base64.b64encode(raw).decode()


def test_decode_tlv_reads_all_five_fields():
    payload = make_tlv({
        1: "شركة النخبة للتجارة",
        2: "300000000000003",
        3: "2024-07-28T10:15:00Z",
        4: "1150.00",
        5: "150.00",
    })
    assert decode_tlv(payload) == {
        "seller": "شركة النخبة للتجارة",
        "seller_tax_id": "300000000000003",
        "timestamp": "2024-07-28T10:15:00Z",
        "gross_total": "1150.00",
        "vat_total": "150.00",
    }


@pytest.mark.parametrize("payload", [
    "not base64!!",                                # not base64 at all
    base64.b64encode(b"hello world").decode(),     # base64, but not TLV
    make_tlv({2: "300000000000003"}),              # TLV without seller/total
])
def test_decode_tlv_rejects_other_content(payload):
    assert decode_tlv(payload) is None


def test_apply_zatca_qr_overrides_ocr_values():
    ocr_data = {
        "invoice_number": "94374605",
        "invoice_date": None,            # OCR missed the date
        "seller": "شركه النخبه",          # OCR misread the name
        "client": "مؤسسة الريان",
        "net_total": 99.0,
        "vat_total": None,
        "gross_total": 1.0,
    }
    qr = {
        "seller": "شركة النخبة للتجارة",
        "seller_tax_id": "300000000000003",
        "timestamp": "2024-07-28T10:15:00Z",
        "gross_total": "1150.00",
        "vat_total": "150.00",
    }
    result = apply_zatca_qr(ocr_data, qr)

    assert result["seller"] == "شركة النخبة للتجارة"
    assert result["seller_tax_id"] == "300000000000003"
    assert result["invoice_date"] == "2024-07-28"
    assert result["gross_total"] == 1150.0
    assert result["vat_total"] == 150.0
    assert result["net_total"] == 1000.0
    # not in the QR, so OCR values stay
    assert result["invoice_number"] == "94374605"
    assert result["client"] == "مؤسسة الريان"
    # the input dict is not changed
    assert ocr_data["gross_total"] == 1.0


def test_read_zatca_qr_returns_none_for_pdf(tmp_path):
    pdf = tmp_path / "invoice.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    assert read_zatca_qr(pdf) is None


@pytest.mark.skipif(not (ARABIC_DIR / "manifest.csv").exists(), reason="Arabic dataset not present")
def test_read_zatca_qr_on_a_real_scanned_invoice():
    with open(ARABIC_DIR / "manifest.csv", encoding="utf-8-sig") as f:
        first_tax = next(row for row in csv.DictReader(f) if row["layout"] == "ocr")

    qr = read_zatca_qr(ARABIC_DIR / "images" / f"{first_tax['id']}.jpg")

    assert qr is not None
    assert qr["timestamp"][:10] == first_tax["invoice_date"]
    assert float(qr["gross_total"]) == pytest.approx(float(first_tax["total"]))
