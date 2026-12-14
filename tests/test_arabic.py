"""Tests for Arabic text normalisation, parsing and layout routing."""

import json
from pathlib import Path

import pytest

from src.arabic_parser import (
    detect_arabic_layout,
    extract_saudi_iban,
    is_valid_iban,
    parse_arabic_month_date,
    parse_arabic_store_invoice,
    parse_arabic_tax_invoice,
    parse_numeric_date,
    split_companies,
)
from src.arabic_text import (
    fix_number_separators,
    looks_visual_order,
    normalize_arabic_text,
    normalize_digits,
)
from src.service import parse_invoice_text

DATASET = Path(__file__).resolve().parent.parent / "data" / "arabic_invoices"

TAX_TEXT = """فاتورة ضريبية
رقم الفاتورة: ٩٤٣٧٤٦٠٥
تاريخ الإصدار: ٢٨/٠٧/٢٠٢٤
التاريخ الهجري: ٢٢/٠١/١٤٤٦ هـ
البائع: العميل:
مكتب الريادة للمستلزمات الطبية القابضة شركة الأفق للمقاولات العامة
الرقم الضريبي: ٣٩٤٠٢٦٥٤٢٣٥١١٦٣ الرقم الضريبي: ٣١٥٥٩٤٠٧٨١٦١٨٤٣
الآيبان: SA1950475255341928327648
الملخص
١٥٪ ١١٬٢٥١٫٨٩ ١٬٦٨٧٫٧٨ ١٢٬٩٣٩٫٦٧
SAR ١٢٬٩٣٩٫٦٧ SAR ١٬٦٨٧٫٧٨ SAR الإجمالي ١١٬٢٥١٫٨٩
"""

STORE_TEXT = """متجر الواحة فاتورة
88104 #
فاتورة إلى: الشحن إلى: التاريخ: 07 أكتوبر 2026
شهد راكان المالكي أبها، منطقة عسير، المملكة العربية السعودية طريقة الشحن: شحن عادي
الرصيد المستحق: 764.22 ريال
المجموع الفرعي: 815.88 ريال
الخصم (10%): 81.59 ريال
الشحن: 29.93 ريال
الإجمالي: 764.22 ريال
SA-2026-813328-25014 :رقم الطلب
"""


# ------------------------------------------------------------------ text

def test_normalize_digits():
    assert normalize_digits("١٢٬٩٣٩٫٦٧ ٪١٥") == "12,939.67 %15"


def test_visual_order_detected_and_fixed():
    visual = "ةرﻮﺗﺎﻓ ﻢﻗر"  # 'رقم فاتورة' as pdfplumber returns it
    assert looks_visual_order(visual)
    assert normalize_arabic_text(visual) == "رقم فاتورة"


def test_logical_text_left_alone():
    assert not looks_visual_order("الإجمالي شامل الضريبة")


def test_lam_alef_ligature_restored():
    # U+FEFC is the lam-alef ligature; in visual order it must come back as 'لا'.
    assert "ملاحظات" in normalize_arabic_text("تاﻈﺣﻼﻣ")


@pytest.mark.parametrize(
    "raw, fixed",
    [("9.734.94", "9,734.94"), ("815,88", "815.88"), ("1,234", "1,234")],
)
def test_fix_number_separators(raw, fixed):
    assert fix_number_separators(raw) == fixed


# ------------------------------------------------------------------ helpers

def test_dates():
    assert parse_numeric_date("تاريخ الإصدار: 28/07/2024") == "2024-07-28"
    assert parse_numeric_date("تاريخ الإصدار: 2024 07 28") == "2024-07-28"
    assert parse_numeric_date("2807/2024") == "2024-07-28"
    assert parse_arabic_month_date("التاريخ: 07 أكتوبر 2026") == "2026-10-07"


def test_iban_check_digits():
    assert is_valid_iban("SA1950475255341928327648")
    assert not is_valid_iban("SA1950475255341928327649")


def test_iban_rebuilt_from_swapped_ocr_chunks():
    lines = ["الآيبان: 928327648 581950475255341"]
    assert extract_saudi_iban(lines) == "SA1950475255341928327648"


def test_split_companies():
    seller, client = split_companies(
        "مكتب الريادة للمستلزمات الطبية القابضة شركة الأفق للمقاولات العامة"
    )
    assert seller == "مكتب الريادة للمستلزمات الطبية القابضة"
    assert client == "شركة الأفق للمقاولات العامة"


# ------------------------------------------------------------------ parsers

def test_parse_tax_invoice():
    result = parse_arabic_tax_invoice(normalize_arabic_text(TAX_TEXT))

    assert result == {
        "invoice_number": "94374605",
        "invoice_date": "2024-07-28",
        "seller": "مكتب الريادة للمستلزمات الطبية القابضة",
        "client": "شركة الأفق للمقاولات العامة",
        "seller_tax_id": "394026542351163",
        "client_tax_id": "315594078161843",
        "iban": "SA1950475255341928327648",
        "net_total": 11251.89,
        "vat_total": 1687.78,
        "gross_total": 12939.67,
    }


def test_parse_store_invoice():
    result = parse_arabic_store_invoice(normalize_arabic_text(STORE_TEXT))

    assert result["invoice_number"] == "88104"
    assert result["invoice_date"] == "2026-10-07"
    assert result["bill_to"] == "شهد راكان المالكي"
    assert result["ship_to"] == "أبها، منطقة عسير، المملكة العربية السعودية"
    assert result["ship_mode"] == "شحن عادي"
    assert result["order_id"] == "SA-2026-813328-25014"
    assert result["subtotal"] == 815.88
    assert result["discount"] == 81.59
    assert result["shipping"] == 29.93
    assert result["total"] == 764.22


def test_wrapped_name_and_two_word_city():
    text = (
        "فاتورة إلى: الشحن إلى: التاريخ: 01 أبريل 2026\n"
        "عبدالرحمن نورة المدينة المنورة، منطقة المدينة المنورة، المملكة العربية "
        "طريقة الشحن: شحن عادي\n"
        "العتيبي السعودية\n"
        "الرصيد المستحق: 10,616.59"
    )
    result = parse_arabic_store_invoice(text)

    assert result["bill_to"] == "عبدالرحمن نورة العتيبي"
    assert result["ship_to"] == (
        "المدينة المنورة، منطقة المدينة المنورة، المملكة العربية السعودية"
    )


def test_layout_detection():
    assert detect_arabic_layout(normalize_arabic_text(TAX_TEXT)) == "ocr"
    assert detect_arabic_layout(normalize_arabic_text(STORE_TEXT)) == "superstore"


def test_service_routes_arabic_text():
    layout, data = parse_invoice_text(STORE_TEXT)

    assert layout == "superstore"
    assert data["gross_total"] == 764.22
    assert data["client"] == "شهد راكان المالكي"


# ------------------------------------------------------------------ dataset

@pytest.mark.skipif(not DATASET.exists(), reason="Arabic dataset not present")
@pytest.mark.parametrize("invoice_id", ["inv_ar_0001", "inv_ar_0002", "inv_ar_0004"])
def test_dataset_pdf_matches_label(invoice_id):
    from src.service import extract_text_from_file

    label = json.loads((DATASET / "labels" / f"{invoice_id}.json").read_text("utf-8"))
    layout, data = parse_invoice_text(
        extract_text_from_file(DATASET / "pdf" / f"{invoice_id}.pdf")
    )

    assert layout == label["layout"]
    assert data["invoice_number"] == label["invoice_number"]
    assert data["gross_total"] == label["gross_total"]
