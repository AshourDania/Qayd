"""
Text normalisation for Arabic invoices.

Arabic text reaches the parsers in two awkward shapes:

* From a PDF text layer, pdfplumber returns glyphs in *visual* order
  (right-to-left text appears reversed) and as Unicode presentation
  forms (contextual glyph variants such as U+FE8E instead of U+0627).
* From OCR, the letters are fine but numbers may use Arabic-Indic
  digits (٠١٢٣٤٥٦٧٨٩) with Arabic decimal (٫) and thousands (٬)
  separators, and the output carries invisible bidi control marks.

:func:`normalize_arabic_text` turns both into plain logical-order
Unicode with Western digits, so the regex parsers can stay simple.
"""

import re
import unicodedata

from bidi.algorithm import get_display

ARABIC_LETTER = re.compile(r"[؀-ۿݐ-ݿ]")

# Contextual glyph forms that only show up when text was pulled from a
# PDF in visual order.
PRESENTATION_FORM = re.compile(r"[ﭐ-﷿ﹰ-﻿]")

BIDI_CONTROLS = re.compile(r"[‎‏‪-‮⁦-⁩؜]")

TATWEEL = "ـ"

DIGIT_TABLE = str.maketrans(
    {
        **{chr(0x0660 + i): str(i) for i in range(10)},  # Arabic-Indic
        **{chr(0x06F0 + i): str(i) for i in range(10)},  # Eastern (Persian)
        "٫": ".",  # Arabic decimal separator
        "٬": ",",  # Arabic thousands separator
        "٪": "%",  # Arabic percent sign
    }
)


def contains_arabic(text: str) -> bool:
    """True when the text has any Arabic letters."""

    return bool(ARABIC_LETTER.search(text)) or bool(
        PRESENTATION_FORM.search(text)
    )


def normalize_digits(text: str) -> str:
    """Convert Arabic-Indic digits and separators to Western ones."""

    return text.translate(DIGIT_TABLE)


def _decompose_visual(char: str) -> str:
    """
    Expand one presentation-form glyph to base letters.

    Ligatures such as lam-alef decompose to two letters. In visual
    order they must be reversed too, or the later bidi pass would put
    them back the wrong way round.
    """

    decomposed = unicodedata.normalize("NFKC", char)

    if len(decomposed) > 1 and PRESENTATION_FORM.match(char):
        return decomposed[::-1]

    return decomposed


def visual_to_logical(line: str) -> str:
    """Reorder one visually ordered line back to logical order."""

    expanded = "".join(_decompose_visual(char) for char in line)
    return get_display(expanded)


def looks_visual_order(text: str) -> bool:
    """
    Guess whether Arabic text is in visual (reversed) order.

    Two signals: presentation-form glyphs, which only appear in text
    pulled from a PDF in visual order, and the definite article. Many
    Arabic words start with "ال"; reversed, they end with "لا".
    """

    if PRESENTATION_FORM.search(text):
        return True

    words = re.findall(r"[\u0621-\u064A]{3,}", text)
    starts = sum(word.startswith("ال") for word in words)
    reversed_starts = sum(word.endswith("لا") for word in words)

    return reversed_starts > starts


def fix_pdf_visual_order(text: str) -> str:
    """
    Undo the visual ordering pdfplumber produces for Arabic PDFs.

    Logical-order text (OCR output, well-behaved PDFs) is returned
    unchanged.
    """

    if not looks_visual_order(text):
        return text

    return "\n".join(visual_to_logical(line) for line in text.splitlines())


MULTI_SEPARATOR_NUMBER = re.compile(r"(?<![\d.,])\d{1,3}(?:[.,]\d{3})+[.,]\d{2}(?![\d.,])")


SINGLE_COMMA_DECIMAL = re.compile(r"(?<![\d.,])(\d+),(\d{2})(?![\d.,])")


def fix_number_separators(text: str) -> str:
    """
    Repair amounts whose separators were misread.

    OCR often reads the Arabic thousands separator (٬) as a dot, giving
    '9.734.94'. In an amount with several separators, the last one
    before two final digits is the decimal point and the rest are
    thousands separators.
    """

    def repair(match: re.Match) -> str:
        token = match.group(0)
        whole, decimals = token[:-3], token[-2:]
        return re.sub(r"[.,]", ",", whole) + "." + decimals

    text = MULTI_SEPARATOR_NUMBER.sub(repair, text)

    # A single comma before exactly two final digits is a decimal
    # separator read as a comma: '815,88' -> '815.88'.
    return SINGLE_COMMA_DECIMAL.sub(r"\1.\2", text)


def normalize_arabic_text(text: str) -> str:
    """
    Normalise extracted Arabic invoice text for parsing.

    Steps: restore logical order for PDF text, NFKC, drop bidi marks
    and tatweel, convert digits, and tidy whitespace on each line.
    """

    text = fix_pdf_visual_order(text)
    text = unicodedata.normalize("NFKC", text)
    text = BIDI_CONTROLS.sub("", text)
    text = text.replace(TATWEEL, "")
    text = normalize_digits(text)

    text = fix_number_separators(text)

    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)
