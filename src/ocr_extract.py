import os
from pathlib import Path

import cv2
import numpy as np
import pypdfium2 as pdfium
import pytesseract
from dotenv import load_dotenv

load_dotenv()

DEFAULT_TESSERACT_PATH = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

TESSERACT_PATH = os.getenv(
    "TESSERACT_PATH",
    DEFAULT_TESSERACT_PATH,
)

pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH

# Scanned pages render poorly at screen resolution, so rasterise PDF
# pages at roughly 300 DPI before handing them to Tesseract.
PDF_RENDER_SCALE = 300 / 72

OCR_CONFIG = "--oem 3 --psm 4"


def preprocess_image(image: np.ndarray) -> np.ndarray:
    """Binarise an invoice image for more accurate OCR."""

    grayscale_image = cv2.cvtColor(
        image,
        cv2.COLOR_BGR2GRAY,
    )

    processed_image = cv2.threshold(
        grayscale_image,
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )[1]

    return processed_image


def read_image(image_path: Path) -> np.ndarray:
    """Load an invoice image from disk."""

    image = cv2.imread(str(image_path))

    if image is None:
        raise FileNotFoundError(
            f"Image not found or unreadable: {image_path}"
        )

    return image


def extract_text_from_image(image_path: Path) -> str:
    """Extract text from an invoice image using Tesseract OCR."""

    processed_image = preprocess_image(read_image(image_path))

    extracted_text = pytesseract.image_to_string(
        processed_image,
        config=OCR_CONFIG,
    )

    return extracted_text.strip()


def render_pdf_pages(pdf_path: Path) -> list[np.ndarray]:
    """Rasterise every page of a PDF into a BGR image."""

    pages: list[np.ndarray] = []

    pdf = pdfium.PdfDocument(str(pdf_path))

    try:
        for page in pdf:
            bitmap = page.render(scale=PDF_RENDER_SCALE)
            rgb_image = bitmap.to_numpy()

            pages.append(
                cv2.cvtColor(rgb_image, cv2.COLOR_RGB2BGR)
            )

    finally:
        pdf.close()

    return pages


def extract_text_from_scanned_pdf(pdf_path: Path) -> str:
    """
    Extract text from a PDF that has no text layer.

    Each page is rasterised and passed through the same OCR
    pipeline used for invoice images.
    """

    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    page_texts: list[str] = []

    for page_image in render_pdf_pages(pdf_path):
        page_text = pytesseract.image_to_string(
            preprocess_image(page_image),
            config=OCR_CONFIG,
        )

        if page_text.strip():
            page_texts.append(page_text.strip())

    return "\n".join(page_texts).strip()
