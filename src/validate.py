from typing import Any


OCR_REQUIRED_FIELDS = [
    "invoice_number",
    "invoice_date",
    "seller",
    "client",
    "net_total",
    "vat_total",
    "gross_total",
]

OCR_NUMERIC_FIELDS = [
    "net_total",
    "vat_total",
    "gross_total",
]

SUPERSTORE_REQUIRED_FIELDS = [
    "invoice_number",
    "invoice_date",
    "total",
]

SUPERSTORE_NUMERIC_FIELDS = [
    "subtotal",
    "discount",
    "shipping",
    "total",
    "balance_due",
]

REQUIRED_FIELDS_BY_LAYOUT = {
    "ocr": OCR_REQUIRED_FIELDS,
    "superstore": SUPERSTORE_REQUIRED_FIELDS,
}

NUMERIC_FIELDS_BY_LAYOUT = {
    "ocr": OCR_NUMERIC_FIELDS,
    "superstore": SUPERSTORE_NUMERIC_FIELDS,
}


def _check_required(
    invoice_data: dict[str, Any],
    fields: list[str],
) -> list[str]:
    return [
        f"Missing required field: {field}"
        for field in fields
        if invoice_data.get(field) in (None, "")
    ]


def _check_numeric(
    invoice_data: dict[str, Any],
    fields: list[str],
) -> list[str]:
    errors: list[str] = []

    for field in fields:
        value = invoice_data.get(field)

        if value is None:
            continue

        if not isinstance(value, (int, float)):
            errors.append(
                f"Invalid numeric value for {field}: {value}"
            )
        elif value < 0:
            errors.append(f"{field} cannot be negative")

    return errors


def validate_ocr_invoice(
    invoice_data: dict[str, Any],
) -> list[str]:
    """Validate an invoice parsed from the scanned OCR layout."""

    errors = _check_required(invoice_data, OCR_REQUIRED_FIELDS)
    errors += _check_numeric(invoice_data, OCR_NUMERIC_FIELDS)

    net_total = invoice_data.get("net_total")
    vat_total = invoice_data.get("vat_total")
    gross_total = invoice_data.get("gross_total")

    totals_are_numeric = all(
        isinstance(value, (int, float))
        for value in [net_total, vat_total, gross_total]
    )

    if totals_are_numeric:
        expected_gross = round(net_total + vat_total, 2)

        if abs(expected_gross - gross_total) > 0.02:
            errors.append(
                "Gross total does not equal net total plus VAT"
            )

    return errors


def validate_superstore_invoice(
    invoice_data: dict[str, Any],
) -> list[str]:
    """
    Validate an invoice parsed from the SuperStore PDF layout.

    This layout has no VAT breakdown; the total is instead
    checked against subtotal minus discount plus shipping.
    """

    errors = _check_required(
        invoice_data,
        SUPERSTORE_REQUIRED_FIELDS,
    )
    errors += _check_numeric(
        invoice_data,
        SUPERSTORE_NUMERIC_FIELDS,
    )

    subtotal = invoice_data.get("subtotal")
    discount = invoice_data.get("discount") or 0
    shipping = invoice_data.get("shipping") or 0
    total = invoice_data.get("total")

    components_are_numeric = all(
        isinstance(value, (int, float))
        for value in [subtotal, discount, shipping, total]
    )

    if components_are_numeric:
        expected_total = round(
            subtotal - discount + shipping,
            2,
        )

        if abs(expected_total - total) > 0.02:
            errors.append(
                "Total does not equal subtotal minus discount "
                "plus shipping"
            )

    balance_due = invoice_data.get("balance_due")

    if (
        isinstance(balance_due, (int, float))
        and isinstance(total, (int, float))
        and abs(balance_due - total) > 0.02
    ):
        errors.append("Balance due does not equal total")

    return errors


def validate_invoice(
    invoice_data: dict[str, Any],
    layout: str = "ocr",
) -> list[str]:
    """Return validation errors found in an invoice."""

    if layout == "superstore":
        return validate_superstore_invoice(invoice_data)

    if layout == "ocr":
        return validate_ocr_invoice(invoice_data)

    return [f"Unknown invoice layout: {layout}"]
