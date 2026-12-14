"""Tests for the step-6 fixes: '#' signs, reversed dates, split numbers,
and finding the client name with the QR seller name."""

import cv2
import numpy as np
import pytest

from src.arabic_digits import looks_like_hash
from src.arabic_ocr import is_trusted_text
from src.arabic_parser import parse_arabic_month_date, parse_arabic_tax_invoice
from src.zatca_qr import apply_zatca_qr, split_client_from_seller_line


# ------------------------------------------------------------- '#' sign

def _glyph(draw) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    ink = np.zeros((40, 40), np.uint8)
    draw(ink)
    ys, xs = np.nonzero(ink)
    box = (int(xs.min()), int(ys.min()), int(np.ptp(xs)) + 1, int(np.ptp(ys)) + 1)
    return ink, box


def test_hash_sign_is_detected():
    def hash_sign(ink):
        cv2.line(ink, (14, 4), (12, 35), 255, 2)     # two vertical strokes
        cv2.line(ink, (26, 4), (24, 35), 255, 2)
        cv2.line(ink, (5, 14), (34, 14), 255, 2)     # two horizontal strokes
        cv2.line(ink, (5, 25), (34, 25), 255, 2)

    assert looks_like_hash(*_glyph(hash_sign))


def test_zero_is_not_a_hash_sign():
    def zero(ink):
        cv2.ellipse(ink, (20, 20), (9, 15), 0, 0, 360, 255, 2)

    assert not looks_like_hash(*_glyph(zero))


def test_tesseract_words_kept_when_sure():
    assert is_trusted_text("#", 58)               # a '#' is never sent to the digit reader
    assert is_trusted_text("23954", 89)           # a confident Western number is kept
    assert not is_trusted_text("23954", 40)       # an unsure one is re-read


# ------------------------------------------------------------- dates

@pytest.mark.parametrize("line", [
    "التاريخ: 22 فبراير 2026",                     # normal order
    "2026 فبراير 22 فاتورة إلى: الشحن إلى: التاريخ:",  # parts reversed
    "2026 فاتورة إلى: الشحن إلى: التاريخ: 22 فبراير",  # year moved to the start
])
def test_store_date_in_any_order(line):
    assert parse_arabic_month_date(line) == "2026-02-22"


# ------------------------------------------------------------- invoice number

@pytest.mark.parametrize("line, expected", [
    ("رقم الفاتورة: 62958901", "62958901"),        # read in one piece
    ("رقم الفاتورة: 58901 629", "62958901"),       # split, label first: parts swapped
    ("75169 251 رقم الفاتورة:", "75169251"),       # split, label last: order kept
    ("96629889 الفاتورة:", "96629889"),            # 'رقم' lost
    ("رقم القاتورة: 43511112", "43511112"),         # 'ف' read as 'ق'
])
def test_tax_invoice_number(line, expected):
    assert parse_arabic_tax_invoice(line)["invoice_number"] == expected


# ------------------------------------------------------------- client name

def test_client_split_from_merged_names_line():
    line = "Ss للتسويق الرقي وشركاء مكتب الراحة للمقاولات العامة وشركاه"
    client = split_client_from_seller_line(line, "شركة الأفق للتسويق الرقمي وشركاه")
    assert client == "مكتب الراحة للمقاولات العامة وشركاه"


def test_client_not_guessed_from_unrelated_line():
    assert split_client_from_seller_line("1832 شارع الأمير سلطان", "شركة الأفق للتسويق الرقمي") is None


def test_apply_qr_fills_missing_client():
    ocr = {"seller": "Ss للتسويق الرقي وشركاء مكتب الراحة للمقاولات العامة وشركاه", "client": None}
    qr = {"seller": "شركة الأفق للتسويق الرقمي وشركاه", "gross_total": "115", "vat_total": "15"}
    result = apply_zatca_qr(ocr, qr)
    assert result["seller"] == "شركة الأفق للتسويق الرقمي وشركاه"
    assert result["client"] == "مكتب الراحة للمقاولات العامة وشركاه"
