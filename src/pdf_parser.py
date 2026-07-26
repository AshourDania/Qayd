import re
from typing import Any


def clean_money(value: str) -> float:
    """Convert a money string such as '$9,118.21' into a float."""

    cleaned_value = value.replace("$", "").replace(",", "").strip()
    return float(cleaned_value)


def parse_invoice(text: str) -> dict[str, Any]:
    """Parse extracted invoice text into structured data."""

    invoice_data: dict[str, Any] = {
        "invoice_number": None,
        "date": None,
        "bill_to": None,
        "ship_to": None,
        "ship_mode": None,
        "balance_due": None,
        "subtotal": None,
        "discount": None,
        "shipping": None,
        "total": None,
        "order_id": None,
    }

    invoice_number_match = re.search(r"#\s*(\d+)", text)
    if invoice_number_match:
        invoice_data["invoice_number"] = invoice_number_match.group(1)

    date_match = re.search(r"Date:\s*(.+)", text)
    if date_match:
        invoice_data["date"] = date_match.group(1).strip()

    ship_mode_match = re.search(r"Ship Mode:\s*(.+)", text)
    if ship_mode_match:
        invoice_data["ship_mode"] = ship_mode_match.group(1).strip()

    balance_due_match = re.search(
        r"Balance Due:\s*(\$[\d,]+\.\d{2})",
        text,
    )
    if balance_due_match:
        invoice_data["balance_due"] = clean_money(
            balance_due_match.group(1)
        )

    subtotal_match = re.search(
        r"Subtotal:\s*(\$[\d,]+\.\d{2})",
        text,
    )
    if subtotal_match:
        invoice_data["subtotal"] = clean_money(
            subtotal_match.group(1)
        )

    discount_match = re.search(
        r"Discount.*?:\s*(\$[\d,]+\.\d{2})",
        text,
    )
    if discount_match:
        invoice_data["discount"] = clean_money(
            discount_match.group(1)
        )

    shipping_match = re.search(
        r"Shipping:\s*(\$[\d,]+\.\d{2})",
        text,
    )
    if shipping_match:
        invoice_data["shipping"] = clean_money(
            shipping_match.group(1)
        )

    total_match = re.search(
        r"Total:\s*(\$[\d,]+\.\d{2})",
        text,
    )
    if total_match:
        invoice_data["total"] = clean_money(
            total_match.group(1)
        )

    order_id_match = re.search(r"Order ID\s*:\s*(.+)", text)
    if order_id_match:
        invoice_data["order_id"] = order_id_match.group(1).strip()

    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip()
    ]

    for index, line in enumerate(lines):
        if line == "Bill To: Ship To:" and index + 3 < len(lines):
            combined_line = lines[index + 2]
            remaining_address = lines[index + 3]

            address_match = re.match(
                r"^(.+?)\s+([A-Z][A-Za-z\s.'-]+,\s*.+)$",
                combined_line,
            )

            if address_match:
                invoice_data["bill_to"] = (
                    address_match.group(1).strip()
                )

                first_address_part = (
                    address_match.group(2).strip()
                )

                invoice_data["ship_to"] = (
                    f"{first_address_part} {remaining_address}"
                )

            break

    return invoice_data