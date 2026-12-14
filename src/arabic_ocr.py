"""
OCR for Arabic invoice pages: Tesseract for words, a custom reader for numbers.

Tesseract reads Arabic words well, but on Arabic pages it reads
Arabic-Indic digits as Latin look-alikes (٩٤٣٧ -> 'AeYV') and often
garbles Western numbers too. So the page is read in two steps:

1. Tesseract (``image_to_data``) gives words, boxes and confidences.
   Words that are clearly text (confident Arabic, real Latin words and
   codes) are kept as they are.
2. Every other word box is cropped from the page and read by
   :func:`src.arabic_digits.recognize_number`. If that reader is not
   confident, Tesseract's word is kept.

Lines are rebuilt in Tesseract's reading order.
"""

from __future__ import annotations

import re

import cv2
import numpy as np
import pytesseract

from src.arabic_digits import recognize_number

ARABIC_LETTER = re.compile(r"[ء-ي]")
LATIN_LETTER = re.compile(r"[A-Za-z]")
BIDI_MARKS = re.compile(r"[‎‏‪-‮⁦-⁩]")

# Latin characters Tesseract produces when it misreads Arabic-Indic
# digits (٨ -> A, ٧ -> V, ٢ -> Y, ٤ -> E, ٣ -> W, ٥ -> O, ...). Words
# made only of these are not trusted as text.
LOOKALIKE_WORD = re.compile(r"^[AVYETOolIi|rWwEeF£$:;.,/()%\-\d]+$")

MIN_ARABIC_CONFIDENCE = 60
MIN_LATIN_CONFIDENCE = 85
MIN_DIGIT_CONFIDENCE = 0.6

# Tesseract reads Western digits and the '#' sign well when it is sure
# of them; the digit reader is only needed for the uncertain ones.
WESTERN_NUMBER = re.compile(r"^[0-9][0-9.,/:\-]*$")
MIN_WESTERN_NUMBER_CONFIDENCE = 85
SYMBOL_WORD = re.compile(r"^#$")
MIN_SYMBOL_CONFIDENCE = 40


def is_trusted_text(word: str, confidence: float) -> bool:
    """Words kept from Tesseract as they are."""

    if SYMBOL_WORD.match(word):
        return confidence >= MIN_SYMBOL_CONFIDENCE

    if WESTERN_NUMBER.match(word):
        return confidence >= MIN_WESTERN_NUMBER_CONFIDENCE

    if ARABIC_LETTER.search(word):
        # Short low-confidence "words" such as 'اا' are usually digits.
        letters = len(ARABIC_LETTER.findall(word))
        return confidence >= MIN_ARABIC_CONFIDENCE or (letters >= 3 and confidence >= 30)

    if LATIN_LETTER.search(word) and not LOOKALIKE_WORD.match(word):
        long_code = len(word) >= 8 and re.search(r"\d{4}", word)
        return confidence >= MIN_LATIN_CONFIDENCE or bool(long_code)

    return False


def ocr_arabic_page(image: np.ndarray, processed: np.ndarray, lang: str, config: str) -> str:
    """OCR one Arabic page image and return its text in logical order."""

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    data = pytesseract.image_to_data(
        processed,
        lang=lang,
        config=config,
        output_type=pytesseract.Output.DICT,
    )

    lines: dict[tuple[int, int, int], list[str]] = {}

    for i, raw_word in enumerate(data["text"]):
        word = BIDI_MARKS.sub("", raw_word).strip()

        if not word:
            continue

        confidence = float(data["conf"][i])

        if not is_trusted_text(word, confidence):
            x, y = data["left"][i], data["top"][i]
            w, h = data["width"][i], data["height"][i]
            pad = max(3, h // 4)
            crop = gray[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
            reading = recognize_number(crop)

            if reading and reading[1] >= MIN_DIGIT_CONFIDENCE:
                word = reading[0]

        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)

    return "\n".join(" ".join(words) for words in lines.values())
