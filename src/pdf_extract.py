from pathlib import Path

import pdfplumber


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
