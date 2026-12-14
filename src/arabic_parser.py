"""
Parsers for Arabic (Saudi style) invoices.

Two layouts are supported, matching the English ones:

* ``ocr``        - tax invoice (فاتورة ضريبية): seller, client, VAT numbers,
                   IBAN and a VAT summary.
* ``superstore`` - store invoice: bill to, ship to, ship mode, subtotal,
                   discount, shipping and total.

Input is text that already went through
:func:`src.arabic_text.normalize_arabic_text`: logical order, Western
digits. OCR output still mixes up the order of chunks on a line (the
number of a field can appear before or after its label), so the
helpers search the whole line around a label rather than assuming a
``label: value`` order.

Where an invoice carries redundancy, the parser uses it to choose
between candidates: the IBAN check digits, the Saudi VAT number shape
(15 digits, starts and ends with 3), and the arithmetic between net,
VAT and gross totals.
"""

import re
from datetime import date
from itertools import permutations
from typing import Any, Optional

AMOUNT = r"\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+\.\d{2}"
AMOUNT_RE = re.compile(AMOUNT)
VAT_NUMBER_RE = re.compile(r"(?<!\d)3\d{13}3(?!\d)")

ARABIC_MONTHS = {
    "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4,
    "إبريل": 4, "مايو": 5, "يونيو": 6, "يوليو": 7, "أغسطس": 8,
    "اغسطس": 8, "سبتمبر": 9, "أكتوبر": 10, "اكتوبر": 10,
    "نوفمبر": 11, "ديسمبر": 12,
}

# Saudi company names open with their legal form.
COMPANY_PREFIXES = ("شركة", "مؤسسة", "مجموعة", "مصنع", "مكتب", "متجر")

# Major Saudi cities, longest first so two-word names win.
SAUDI_CITIES = sorted(
    [
        "الرياض", "جدة", "مكة المكرمة", "المدينة المنورة", "الدمام",
        "الخبر", "الظهران", "الأحساء", "الهفوف", "الجبيل", "القطيف",
        "الطائف", "تبوك", "بريدة", "عنيزة", "حائل", "أبها",
        "خميس مشيط", "جازان", "نجران", "الباحة", "سكاكا", "عرعر",
        "ينبع", "القنفذة", "الخرج", "حفر الباطن", "رابغ", "بيشة",
        "الدوادمي", "المجمعة", "الزلفي", "القريات", "شرورى",
    ],
    key=len,
    reverse=True,
)


# ------------------------------------------------------------------ helpers

def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def parse_amount(value: Optional[str]) -> Optional[float]:
    if not value:
        return None

    try:
        return round(float(value.replace(",", "")), 2)
    except ValueError:
        return None


def _amounts(line: str) -> list[float]:
    return [
        value
        for value in (parse_amount(m) for m in AMOUNT_RE.findall(line))
        if value is not None
    ]


def _line_with(lines: list[str], pattern: str) -> Optional[str]:
    regex = re.compile(pattern)

    for line in lines:
        if regex.search(line):
            return line

    return None


def _amount_after_label(lines: list[str], label: str) -> Optional[float]:
    """First amount on the line holding ``label`` (either side of it)."""

    regex = re.compile(label)

    # OCR can garble a nearby phrase into something the label matches,
    # so try every matching line and keep the first with an amount.
    for line in lines:
        if regex.search(line):
            amounts = _amounts(regex.sub(" ", line, count=1))
            if amounts:
                return amounts[0]

    return None


def _close(a: float, b: float, tolerance: float = 0.02) -> bool:
    return abs(a - b) <= tolerance


# ------------------------------------------------------------------ dates

def _iso(day: int, month: int, year: int) -> Optional[str]:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def parse_numeric_date(line: str) -> Optional[str]:
    """dd/mm/yyyy (as printed on Saudi invoices) to ISO."""

    # One of the slashes is sometimes lost in OCR: '2807/2024'.
    match = re.search(
        r"(?<!\d)(\d{1,2})\s*/?\s*(\d{1,2})\s*/\s*(\d{4})|(?<!\d)(\d{1,2})\s*/\s*(\d{2})\s*/?\s*(\d{4})",
        line,
    )

    if match:
        groups = [g for g in match.groups() if g is not None]
        day, month, year = (int(group) for group in groups)
        return _iso(day, month, year)

    match = re.search(r"(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(\d{4})", line)

    if match:
        day, month, year = (int(group) for group in match.groups())
        return _iso(day, month, year)

    # Right-to-left extraction can drop the slashes and reverse the
    # parts: '13/03/2026' comes out as '2026 03 13'.
    match = re.search(r"(\d{4})\s+(\d{1,2})\s+(\d{1,2})(?!\d)", line)

    if match:
        year, month, day = (int(group) for group in match.groups())
        return _iso(day, month, year)

    match = re.search(r"(?<!\d)(\d{1,2})\s+(\d{1,2})\s+(\d{4})", line)

    if match:
        day, month, year = (int(group) for group in match.groups())
        return _iso(day, month, year)

    return None


def parse_arabic_month_date(line: str) -> Optional[str]:
    """'07 أكتوبر 2026' to ISO."""

    months = "|".join(ARABIC_MONTHS)
    match = re.search(rf"(\d{{1,2}})\s+({months})\s+(\d{{4}})", line)

    if match:
        return _iso(
            int(match.group(1)),
            ARABIC_MONTHS[match.group(2)],
            int(match.group(3)),
        )

    # Right-to-left OCR can reverse the parts ('2026 فبراير 22') or move
    # the year to the other end of the line ('2024 ... التاريخ: 24 يونيو').
    match = re.search(rf"(\d{{4}})\s+({months})\s+(\d{{1,2}})(?!\d)", line)
    if match:
        return _iso(
            int(match.group(3)),
            ARABIC_MONTHS[match.group(2)],
            int(match.group(1)),
        )

    day_month = re.search(rf"(?<!\d)(\d{{1,2}})\s+({months})", line)
    years = re.findall(r"(?<!\d)(20\d{2})(?!\d)", line)
    if day_month and len(years) == 1:
        return _iso(
            int(day_month.group(1)),
            ARABIC_MONTHS[day_month.group(2)],
            int(years[0]),
        )

    return None


# ------------------------------------------------------------------ IBAN

def is_valid_iban(iban: str) -> bool:
    """ISO 13616 mod-97 check."""

    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]+", iban):
        return False

    rearranged = iban[4:] + iban[:4]
    numeric = "".join(str(int(char, 36)) for char in rearranged)

    return int(numeric) % 97 == 1


def extract_saudi_iban(lines: list[str]) -> Optional[str]:
    """
    Find a Saudi IBAN (SA + 22 digits).

    OCR on right-to-left lines sometimes splits the IBAN into chunks
    and swaps their order, or misreads the 'SA' prefix. When the plain
    match fails, the chunks on the IBAN line are reassembled in every
    order and the one that passes the check digits is kept.
    """

    joined = "\n".join(lines)
    for match in re.finditer(r"SA\s?\d{2}(?:\s?\d){20}", joined):
        candidate = re.sub(r"\s", "", match.group(0))
        if is_valid_iban(candidate):
            return candidate

    line = _line_with(lines, r"(الآيبان|الايبان|الأيبان|آيبان|ايبان|IBAN)")

    if line is None:
        return None

    chunks = re.findall(r"\d+", line)

    if not chunks or len(chunks) > 4:
        return None

    for order in permutations(chunks):
        digits = "".join(order)

        if len(digits) == 22:
            candidate = "SA" + digits
        elif len(digits) == 24 and digits.startswith(("54", "84", "5", "8")):
            # 'SA' read as '5A'/'8A' etc. leaves stray digits in front
            candidate = "SA" + digits[2:]
        else:
            continue

        if is_valid_iban(candidate):
            return candidate

    return None


# ------------------------------------------------------------------ tax invoice

def split_companies(line: str) -> tuple[Optional[str], Optional[str]]:
    """
    Split a line holding both company names (seller first).

    Two-column OCR and PDF text put the seller and client names on one
    line. Saudi company names start with their legal form (شركة,
    مؤسسة, ...), so the second occurrence of such a word starts the
    client name.
    """

    cleaned = re.sub(r"(البائع|العميل)\s*:?", " ", line)
    words = cleaned.split()

    starts = [
        index
        for index, word in enumerate(words)
        if word.startswith(COMPANY_PREFIXES)
    ]

    if len(starts) >= 2:
        cut = starts[1]
        return " ".join(words[:cut]) or None, " ".join(words[cut:]) or None

    text = " ".join(words)
    return (text or None), None


def extract_parties(lines: list[str]) -> tuple[Optional[str], Optional[str]]:
    for index, line in enumerate(lines):
        if "البائع" in line:
            # Labels and names can share the line, or names follow it.
            same_line = re.sub(r"(البائع|العميل)\s*:?", " ", line).strip()

            if same_line and any(
                word.startswith(COMPANY_PREFIXES) for word in same_line.split()
            ):
                return split_companies(same_line)

            if index + 1 < len(lines):
                return split_companies(lines[index + 1])

    return None, None


def extract_vat_numbers(lines: list[str]) -> tuple[Optional[str], Optional[str]]:
    """Seller and client VAT numbers, in reading order."""

    found: list[str] = []

    for line in lines:
        if "الضريبي" in line or "ضريبي" in line:
            found += VAT_NUMBER_RE.findall(line.replace(" ", ""))

    if not found:
        found = VAT_NUMBER_RE.findall("\n".join(lines))

    seller = found[0] if found else None
    client = found[1] if len(found) > 1 else None
    return seller, client


def extract_vat_totals(lines: list[str]) -> dict[str, Optional[float]]:
    """
    Net, VAT and gross totals from the summary section.

    Every amount after the 'الملخص' heading is a candidate. The triple
    that satisfies net + VAT = gross (preferring VAT = 15% of net) is
    the answer, which makes the result independent of the column
    order OCR happens to produce.
    """

    start = next(
        (i for i, line in enumerate(lines) if "الملخص" in line or "ملخص" in line),
        None,
    )
    region = lines[start:] if start is not None else lines[-6:]

    candidates = sorted(
        {value for line in region for value in _amounts(line)},
        reverse=True,
    )

    best: Optional[tuple[float, float, float]] = None

    for gross in candidates:
        for net in candidates:
            if net >= gross:
                continue
            vat = round(gross - net, 2)
            if not any(_close(vat, value) for value in candidates):
                continue
            if _close(vat, round(net * 0.15, 2), 0.05):
                return {"net_total": net, "vat_total": vat, "gross_total": gross}
            if best is None:
                best = (net, vat, gross)

    if best:
        net, vat, gross = best
        return {"net_total": net, "vat_total": vat, "gross_total": gross}

    # Nothing adds up: fall back to the 'الإجمالي' row in column order.
    total_line = _line_with(region, r"الإجمالي") or ""
    values = _amounts(total_line)
    if len(values) >= 3:
        gross, net = max(values), min(values)
        vat = next(v for v in values if v not in (gross, net)) if len(set(values)) == 3 else None
        return {"net_total": net, "vat_total": vat, "gross_total": gross}

    return {"net_total": None, "vat_total": None, "gross_total": None}


def parse_arabic_tax_invoice(text: str) -> dict[str, Any]:
    """Parse an Arabic tax invoice into the 'ocr' layout fields."""

    lines = _lines(text)

    # 'رقم' is sometimes lost and 'ف' read as 'ق': match the label loosely.
    number_line = _line_with(lines, r"رقم\s*ال[فق]اتورة|ال[فق]اتورة\s*:") or ""
    number_match = re.search(r"\d{6,}", number_line)
    invoice_number = number_match.group(0) if number_match else None

    if invoice_number is None:
        # Right-to-left OCR can split a long number in two. When the
        # label comes first the parts are also swapped: '62958901' comes
        # out as 'رقم الفاتورة: 58901 629'.
        groups = re.findall(r"(?<![\d.,])\d{2,}(?![\d.,])", number_line)
        if len(groups) >= 2 and len("".join(groups)) >= 6:
            label_first = not number_line.lstrip()[:1].isdigit()
            invoice_number = "".join(reversed(groups) if label_first else groups)

    date_line = _line_with(lines, r"تاريخ\s*الإصدار|تاريخ\s*الاصدار|تاريخ\s*الفاتورة") or ""

    seller, client = extract_parties(lines)
    seller_tax_id, client_tax_id = extract_vat_numbers(lines)

    return {
        "invoice_number": invoice_number,
        "invoice_date": parse_numeric_date(date_line),
        "seller": seller,
        "client": client,
        "seller_tax_id": seller_tax_id,
        "client_tax_id": client_tax_id,
        "iban": extract_saudi_iban(lines),
        **extract_vat_totals(lines),
    }


# ------------------------------------------------------------------ store invoice

def split_name_and_ship_to(block: str) -> tuple[Optional[str], Optional[str]]:
    """
    Split '<customer name> <city>، <region>، المملكة العربية السعودية'.

    The city is matched against a list of Saudi cities so two-word
    names (المدينة المنورة, خميس مشيط) are kept whole.
    """

    match = re.search(
        r"((?:\S+\s+){0,2}?\S+?)\s*[،,.»]?\s+((?:منطقة|المنطقة)[^،,.»]*?)\s*[،,.»]?\s+"
        r"(\S*لكة العربية(?:\s+السعودية)?)",
        block,
    )

    if not match:
        return (block.strip() or None), None

    before = block[: match.start()] + " " + match.group(1)
    before = " ".join(before.split())

    city = next(
        (c for c in SAUDI_CITIES if before.endswith(c)),
        before.split()[-1] if before.split() else "",
    )
    name = before[: len(before) - len(city)].strip()

    country = re.sub(r"^\S*لكة", "المملكة", match.group(3))
    rest = block[match.end():]
    if "السعودية" not in country and "السعودية" in rest:
        country += " السعودية"
        rest = rest.replace("السعودية", " ", 1)

    # Words that wrapped onto the next line belong to the name.
    extra = " ".join(rest.split())
    if extra:
        name = f"{name} {extra}".strip()

    ship_to = f"{city}، {match.group(2).strip()}، {country}"
    return (name or None), ship_to


def extract_store_parties(lines: list[str]) -> dict[str, Optional[str]]:
    header = next(
        (i for i, line in enumerate(lines) if re.search(r"فاتورة\s*إلى|الشحن\s*إلى", line)),
        None,
    )

    if header is None:
        return {"bill_to": None, "ship_to": None, "ship_mode": None}

    block_lines: list[str] = []
    for line in lines[header + 1:]:
        if re.search(r"الرصيد|الصنف", line):
            break
        block_lines.append(line)

    block = " ".join(block_lines)

    ship_mode = None
    mode_match = re.search(r"طريقة\s*الشحن\s*:?\s*(.+?)(?=$|\s+(?:التاريخ|الرصيد))", block)
    if mode_match:
        ship_mode_words = mode_match.group(1).split()
        # The ship mode is short; anything after it belongs to wrapped lines.
        ship_mode = " ".join(ship_mode_words[:4])
        known = ["توصيل في نفس اليوم", "شحن عادي", "الدرجة الأولى", "الدرجة الثانية"]
        for mode in known:
            if mode_match.group(1).startswith(mode):
                ship_mode = mode
                break
        leftover = mode_match.group(1)[len(ship_mode):]
        block = block[: mode_match.start()] + " " + leftover + " " + block[mode_match.end():]

    block = re.sub(r"التاريخ\s*:?\s*\d{1,2}\s+\S+\s+\d{4}", " ", block)

    bill_to, ship_to = split_name_and_ship_to(block)
    return {"bill_to": bill_to, "ship_to": ship_to, "ship_mode": ship_mode}


def parse_arabic_store_invoice(text: str) -> dict[str, Any]:
    """Parse an Arabic store invoice into the 'superstore' layout fields."""

    lines = _lines(text)
    joined = "\n".join(lines)

    number_match = re.search(r"#\s*(\d{4,})|(\d{4,})\s*#", joined)
    invoice_number = (
        (number_match.group(1) or number_match.group(2)) if number_match else None
    )

    if invoice_number is None:
        # '#' is often lost in OCR: take a lone 4-6 digit number from the
        # header lines above the parties block.
        for line in lines[:4]:
            lone = re.fullmatch(r"\D*?(\d{4,6})\D*", line)
            if lone and "التاريخ" not in line:
                invoice_number = lone.group(1)
                break

    date_line = _line_with(lines, r"التاريخ") or joined
    invoice_date = parse_arabic_month_date(date_line) or parse_arabic_month_date(joined)

    order_match = re.search(r"[A-Z]{2}-\d{4}-\d+-\d+", joined)
    order_id = order_match.group(0) if order_match else None

    if order_id is None:
        # OCR confuses S with 5/$ and A with 8/4 in the 'SA' prefix.
        ocr_match = re.search(r"[S5$][A84]-?(\d{4})-(\d+)-(\d+)", joined)
        if ocr_match:
            order_id = "SA-" + "-".join(ocr_match.groups())

    subtotal = _amount_after_label(lines, r"المجموع\s*الفرعي")
    discount = _amount_after_label(lines, r"الخصم(?:\s*\(\s*\d+\s*%?\s*\))?")
    shipping = _amount_after_label(lines, r"(?<!طريقة )(?<!\w)الشحن(?!\s*إلى)")
    total = _amount_after_label(lines, r"(?<!\w)الإجمالي")
    balance_due = _amount_after_label(lines, r"الرصيد\s*المستحق")

    if total is None and balance_due is not None:
        total = balance_due

    if balance_due is None and total is not None:
        balance_due = total

    return {
        "invoice_number": invoice_number,
        "invoice_date": invoice_date,
        **extract_store_parties(lines),
        "order_id": order_id,
        "subtotal": subtotal,
        "discount": discount,
        "shipping": shipping,
        "total": total,
        "balance_due": balance_due,
    }


# ------------------------------------------------------------------ detection

def detect_arabic_layout(text: str) -> Optional[str]:
    """'ocr' for tax invoices, 'superstore' for store invoices."""

    if re.search(r"فاتورة\s*ضريبية|رقم\s*الفاتورة|الرقم\s*الضريبي", text):
        return "ocr"

    if "البائع" in text and "العميل" in text:
        return "ocr"

    if re.search(r"فاتورة\s*إلى|رقم\s*الطلب|الرصيد\s*المستحق|المجموع\s*الفرعي", text):
        return "superstore"

    return None
