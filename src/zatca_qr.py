"""
Read the ZATCA e-invoice QR code on Saudi tax invoices.

Since the e-invoicing rules (FATOORA), every Saudi tax invoice carries a
QR code. Its content is a small TLV ("tag, length, value") record,
base64 encoded, with five fields:

    1  seller name
    2  seller VAT number
    3  invoice timestamp (ISO 8601)
    4  invoice total including VAT
    5  VAT total

A QR code is built for machines: it has error correction, so it still
decodes when part of it is noisy. That makes these five fields far more
reliable than reading the same values with OCR.
"""

from __future__ import annotations

import base64
import binascii
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterator

import cv2
import numpy as np

QR_FIELDS = {
    1: "seller",
    2: "seller_tax_id",
    3: "timestamp",
    4: "gross_total",
    5: "vat_total",
}

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}


def decode_tlv(payload: str) -> dict[str, str] | None:
    """Turn a base64 TLV payload into a dict, or None if it is not one."""

    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return None

    fields: dict[str, str] = {}
    i = 0
    while i + 2 <= len(raw):
        tag, length = raw[i], raw[i + 1]
        value = raw[i + 2 : i + 2 + length]
        if len(value) != length:
            return None
        if tag in QR_FIELDS:
            fields[QR_FIELDS[tag]] = value.decode("utf-8", errors="replace")
        i += 2 + length

    return fields if {"seller", "gross_total"} <= fields.keys() else None


def _image_variants(image: np.ndarray) -> Iterator[np.ndarray]:
    """
    Versions of the page to try, cheapest first. Scanned pages are often
    too small, noisy or grey for the QR detector on the first try.
    """

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    yield gray
    for scale in (1.5, 2.0):
        bigger = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        yield bigger
        blurred = cv2.GaussianBlur(bigger, (3, 3), 0)
        yield cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    yield cv2.medianBlur(gray, 3)


def read_zatca_qr(file_path: Path) -> dict[str, str] | None:
    """Return the QR fields of an invoice image, or None if there is none."""

    if file_path.suffix.lower() not in IMAGE_EXTENSIONS:
        return None

    image = cv2.imread(str(file_path))
    if image is None:
        return None

    detector = cv2.QRCodeDetector()
    for variant in _image_variants(image):
        try:
            payload, _, _ = detector.detectAndDecode(variant)
        except cv2.error:
            continue
        if payload:
            fields = decode_tlv(payload)
            if fields:
                return fields
    return None


def _to_float(value: str | None) -> float | None:
    try:
        return round(float(value), 2) if value is not None else None
    except ValueError:
        return None


def split_client_from_seller_line(ocr_line: str, qr_seller: str) -> str | None:
    """
    Find the client name in an OCR line that holds both names.

    On the page the seller and client names sit side by side, so OCR
    often returns them as one line: "<seller name> <client name>". When
    OCR garbles the seller's legal form (شركة, مؤسسة ...) the parser
    cannot tell where one name ends. The QR gives us the exact seller
    name, so we try every cut point and keep the one where the first
    part looks most like the QR seller. What is left is the client.
    """

    words = ocr_line.split()
    if len(words) < 2:
        return None

    def similarity(cut: int) -> float:
        return SequenceMatcher(None, " ".join(words[:cut]), qr_seller).ratio()

    best_cut = max(range(1, len(words)), key=similarity)
    if similarity(best_cut) < 0.5:          # the line is not "seller + client"
        return None
    client = " ".join(words[best_cut:])
    # a company name has at least two words (legal form + name)
    return client if len(client.split()) >= 2 else None


def apply_zatca_qr(invoice_data: dict, qr: dict[str, str]) -> dict:
    """
    Overwrite the OCR values with the QR values, which are exact.
    The invoice number and client are not in the QR, so they stay as OCR
    read them, except that the exact seller name can help find the
    client name when OCR merged the two.
    """

    data = dict(invoice_data)
    if not data.get("client") and data.get("seller") and qr.get("seller"):
        data["client"] = split_client_from_seller_line(data["seller"], qr["seller"])

    gross = _to_float(qr.get("gross_total"))
    vat = _to_float(qr.get("vat_total"))

    data["seller"] = qr.get("seller") or data.get("seller")
    data["seller_tax_id"] = qr.get("seller_tax_id") or data.get("seller_tax_id")
    if qr.get("timestamp"):
        data["invoice_date"] = qr["timestamp"][:10]          # 2024-07-28
    if gross is not None:
        data["gross_total"] = gross
    if vat is not None:
        data["vat_total"] = vat
    if gross is not None and vat is not None:
        data["net_total"] = round(gross - vat, 2)
    return data
