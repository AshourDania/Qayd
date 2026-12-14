from pathlib import Path

import pdfplumber
from pdfplumber.utils import extract_text

from src.arabic_text import contains_arabic

# Arabic PDFs often mix fonts on one line (Arabic glyphs plus Latin
# fallbacks for hyphens and codes), and the baselines differ by a few
# points. A looser tolerance keeps those pieces on the same line.
ARABIC_Y_TOLERANCE = 6


def extract_arabic_page_text(page: pdfplumber.page.Page) -> str:
    """
    Extract an Arabic page with ligatures kept in visual order.

    pdfplumber lays characters out left to right, so Arabic comes out
    in visual (reversed) order and is fixed later. A ligature glyph,
    though, maps to several letters stored in logical order, for
    example lam-alef. Reversing those strings here keeps the whole
    line consistently visual so the later reorder gets them right.
    """

    chars = [
        {**char, "text": char["text"][::-1]}
        if len(char["text"]) > 1
        else char
        for char in page.chars
    ]

    return extract_text(chars, y_tolerance=ARABIC_Y_TOLERANCE)


def extract_text_from_pdf(pdf_path: Path) -> str:
    """
    Extract text from the text layer of a PDF.

    Returns an empty string for scanned PDFs that carry no text
    layer; callers should fall back to OCR in that case.
    """

    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    extracted_pages: list[str] = []

    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text()

            if page_text and contains_arabic(page_text):
                page_text = extract_arabic_page_text(page)

            if page_text:
                extracted_pages.append(page_text)

    return "\n".join(extracted_pages).strip()


if __name__ == "__main__":
    from src.pdf_parser import parse_invoice

    project_root = Path(__file__).resolve().parent.parent
    invoice_path = project_root / "data" / "raw" / "invoice1.pdf"

    invoice_text = extract_text_from_pdf(invoice_path)

    print("\n--- Extracted Invoice Text ---\n")
    print(invoice_text)

    print("\n--- Parsed Invoice Data ---\n")
    print(parse_invoice(invoice_text))
