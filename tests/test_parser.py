from src.ocr_parser import parse_ocr_invoice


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


def test_parse_invoice_number():
    result = parse_ocr_invoice(SAMPLE_OCR_TEXT)

    assert result["invoice_number"] == "98858130"


def test_parse_invoice_date():
    result = parse_ocr_invoice(SAMPLE_OCR_TEXT)

    assert result["invoice_date"] == "01/28/2021"


def test_parse_seller_and_client():
    result = parse_ocr_invoice(SAMPLE_OCR_TEXT)

    assert result["seller"] == "Dominguez, Jackson and Steele"
    assert result["client"] == "Rodriguez, Hall and Tanner"


def test_parse_tax_ids():
    result = parse_ocr_invoice(SAMPLE_OCR_TEXT)

    assert result["seller_tax_id"] == "969-72-5121"
    assert result["client_tax_id"] == "941-88-5692"


def test_parse_iban():
    result = parse_ocr_invoice(SAMPLE_OCR_TEXT)

    assert result["iban"] == "GB21OJGQ49248059733020"


def test_parse_invoice_totals():
    result = parse_ocr_invoice(SAMPLE_OCR_TEXT)

    assert result["net_total"] == 401.88
    assert result["vat_total"] == 40.19
    assert result["gross_total"] == 442.07