import re
from datetime import datetime
from typing import Optional


def parse_amount(value: str | None) -> float | None:
    """Convert an OCR amount into a float."""

    if value is None:
        return None

    cleaned_value = (
        str(value)
        .replace("$", "")
        .replace("€", "")
        .replace("£", "")
        .replace(" ", "")
        .strip()
    )

    if not cleaned_value:
        return None

    # Invoice values use a comma as the decimal separator.
    if "," in cleaned_value and "." not in cleaned_value:
        cleaned_value = cleaned_value.replace(",", ".")

    # Handle values such as 1,234.56.
    elif "," in cleaned_value and "." in cleaned_value:
        cleaned_value = cleaned_value.replace(",", "")

    try:
        return round(float(cleaned_value), 2)
    except ValueError:
        return None


def extract_invoice_number(text: str) -> Optional[str]:
    match = re.search(
        r"Invoice\s*no\s*:\s*(\d+)",
        text,
        re.IGNORECASE,
    )

    return match.group(1) if match else None


def extract_invoice_date(text: str) -> Optional[str]:
    match = re.search(
        r"Date\s+of\s+issue\s*:\s*(\d{2}/\d{2}/\d{4})",
        text,
        re.IGNORECASE,
    )

    if not match:
        return None

    date_value = match.group(1)

    try:
        parsed_date = datetime.strptime(date_value, "%m/%d/%Y")
        return parsed_date.strftime("%m/%d/%Y")
    except ValueError:
        return None


def extract_companies(text: str) -> tuple[Optional[str], Optional[str]]:
    """
    Extract seller and client names from OCR text.
    Supports layouts where seller and client appear:
    - on the same line
    - on separate lines
    - in two columns
    """

    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip()
    ]

    seller = None
    client = None

    for index, line in enumerate(lines):
        lower_line = line.lower()

        # Case 1: Seller and Client labels appear on the same line
        if "seller:" in lower_line and "client:" in lower_line:
            if index + 1 < len(lines):
                company_line = lines[index + 1]

                companies = re.split(r"\s{2,}", company_line)

                if len(companies) >= 2:
                    seller = companies[0].strip()
                    client = companies[-1].strip()
                    return seller, client

        # Case 2: Seller label appears alone
        if lower_line == "seller:" or lower_line.startswith("seller:"):
            if index + 1 < len(lines):
                candidate = lines[index + 1]

                if "client:" not in candidate.lower():
                    seller = candidate.strip()

        # Case 3: Client label appears alone
        if lower_line == "client:" or lower_line.startswith("client:"):
            if index + 1 < len(lines):
                candidate = lines[index + 1]

                if "seller:" not in candidate.lower():
                    client = candidate.strip()

    # Fallback using known invoice structure
    if not seller:
        seller_match = re.search(
            r"Seller:\s*\n?\s*(.+)",
            text,
            re.IGNORECASE,
        )

        if seller_match:
            seller = seller_match.group(1).strip()

    if not client:
        client_match = re.search(
            r"Client:\s*\n?\s*(.+)",
            text,
            re.IGNORECASE,
        )

        if client_match:
            client = client_match.group(1).strip()

    return seller, client

def extract_tax_ids(
    text: str,
) -> tuple[Optional[str], Optional[str]]:
    tax_ids = re.findall(
        r"Tax\s*Id\s*:\s*([\d-]+)",
        text,
        re.IGNORECASE,
    )

    seller_tax_id = tax_ids[0] if len(tax_ids) >= 1 else None
    client_tax_id = tax_ids[1] if len(tax_ids) >= 2 else None

    return seller_tax_id, client_tax_id


def extract_iban(text: str) -> Optional[str]:
    match = re.search(
        r"IBAN\s*:\s*([A-Z0-9]+)",
        text,
        re.IGNORECASE,
    )

    return match.group(1) if match else None



import re


def extract_totals(text: str) -> dict[str, float | None]:
    """Extract net, VAT, and gross totals from OCR text."""

    totals: dict[str, float | None] = {
        "net_total": None,
        "vat_total": None,
        "gross_total": None,
    }

    amount_pattern = r"\d[\d\s]*[.,]\d{2,3}"

    # Prefer the summary row:
    # 10% 113,85 11,38 125,23
    summary_pattern = re.compile(
        rf"\d+(?:[.,]\d+)?\s*%\s+"
        rf"({amount_pattern})\s+"
        rf"({amount_pattern})\s+"
        rf"({amount_pattern})",
        re.IGNORECASE,
    )

    summary_match = summary_pattern.search(text)

    if summary_match:
        totals["net_total"] = parse_amount(summary_match.group(1))
        totals["vat_total"] = parse_amount(summary_match.group(2))
        totals["gross_total"] = parse_amount(summary_match.group(3))
        return totals

    # Fallback:
    # Total $ 113,85 $ 11,38 $ 125,23
    total_pattern = re.compile(
        rf"Total\s*"
        rf"\$?\s*({amount_pattern})\s*"
        rf"\$?\s*({amount_pattern})\s*"
        rf"\$?\s*({amount_pattern})",
        re.IGNORECASE,
    )

    total_match = total_pattern.search(text)

    if total_match:
        totals["net_total"] = parse_amount(total_match.group(1))
        totals["vat_total"] = parse_amount(total_match.group(2))
        totals["gross_total"] = parse_amount(total_match.group(3))

    return totals

def parse_ocr_invoice(text: str) -> dict:
    seller, client = extract_companies(text)
    seller_tax_id, client_tax_id = extract_tax_ids(text)
    totals = extract_totals(text)

    return {
        "invoice_number": extract_invoice_number(text),
        "invoice_date": extract_invoice_date(text),
        "seller": seller,
        "client": client,
        "seller_tax_id": seller_tax_id,
        "client_tax_id": client_tax_id,
        "iban": extract_iban(text),
        "net_total": totals["net_total"],
        "vat_total": totals["vat_total"],
        "gross_total": totals["gross_total"],
    }