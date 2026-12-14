import os
from pathlib import Path

import cv2
import numpy as np
import pypdfium2 as pdfium
import pytesseract
from dotenv import load_dotenv

from src.arabic_digits import model_available
from src.arabic_ocr import ocr_arabic_page

load_dotenv()

DEFAULT_TESSERACT_PATH = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

TESSERACT_PATH = os.getenv(
    "TESSERACT_PATH",
    DEFAULT_TESSERACT_PATH,
)

if os.getenv("TESSERACT_PATH") or Path(TESSERACT_PATH).exists():
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH
# Otherwise rely on `tesseract` being on PATH (Linux, macOS, Docker).

# Scanned pages render poorly at screen resolution, so rasterise PDF
# pages at roughly 300 DPI before handing them to Tesseract.
PDF_RENDER_SCALE = 300 / 72

OCR_CONFIG = "--oem 3 --psm 4"

# Tesseract languages. "auto" (the default) runs Tesseract's script
# detection and uses "ara+eng" for Arabic pages and "eng" otherwise.
# Any explicit value such as "eng" or "ara+eng" is passed through.
OCR_LANG = os.getenv("OCR_LANG", "auto")

# Optional folder with alternative traineddata files, for example the
# more accurate tessdata_best models.
TESSDATA_DIR = os.getenv("TESSDATA_DIR")


# Tesseract reads TESSDATA_PREFIX itself. Setting it here (rather than
# passing --tessdata-dir) avoids quoting problems with Windows paths.
if TESSDATA_DIR:
    os.environ["TESSDATA_PREFIX"] = TESSDATA_DIR


def _config() -> str:
    return OCR_CONFIG


def detect_language(image: np.ndarray) -> str:
    """Pick Tesseract languages for a page based on its script."""

    if OCR_LANG != "auto":
        return OCR_LANG

    try:
        osd = pytesseract.image_to_osd(image)
    except pytesseract.TesseractError:
        # Script detection needs a reasonable amount of text and can
        # fail on sparse pages; English is the historical default.
        return "eng"

    return "ara+eng" if "Script: Arabic" in osd else "eng"


def ocr_image(image: np.ndarray) -> str:
    """Run Tesseract on one BGR page image."""

    lang = detect_language(image)

    if "ara" in lang and model_available():
        return ocr_arabic_page(image, preprocess_image(image), lang, _config())

    return pytesseract.image_to_string(
        preprocess_image(image),
        lang=lang,
        config=_config(),
    ).strip()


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

    return ocr_image(read_image(image_path))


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
        page_text = ocr_image(page_image)

        if page_text.strip():
            page_texts.append(page_text.strip())

    return "\n".join(page_texts).strip()
