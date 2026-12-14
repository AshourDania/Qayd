"""
A small recogniser for numbers written with Arabic-Indic digits.

Tesseract's Arabic models read Arabic-Indic digits (٠١٢٣٤٥٦٧٨٩) very
poorly: on our dataset it got almost none of them right, often
returning confident but wrong Latin look-alikes. Arabic text itself is
read well, so the OCR step keeps Tesseract for words and sends the
boxes that look like numbers to this recogniser instead.

How it works:

1. Binarise the word crop and split it into connected components.
   Arabic-Indic digits are not joined, so each digit is one component.
2. Describe each component by its shape (a 16x16 bitmap) and its size
   and vertical position relative to the word. Position is what tells
   a zero (٠, a mid-height dot) from a decimal comma (٫, low) or a
   thousands separator (٬, high).
3. Classify with k-nearest neighbours against glyphs rendered from
   common Arabic fonts, with blur, noise and scaling to look scanned.

The model is a few MB of numpy arrays in ``src/models/``. Rebuild it
with ``python -m src.arabic_digits --train`` (needs the fonts listed
in FONT_GLOBS).
"""

from __future__ import annotations

import argparse
import glob
import random
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

MODEL_PATH = Path(__file__).resolve().parent / "models" / "arabic_digits.npz"

# Glyph classes and the character each one stands for after
# normalisation. Western digits are included so that a Western number
# is recognised as such instead of being forced into an Arabic class.
CLASSES: dict[str, str] = {
    **{chr(0x0660 + i): str(i) for i in range(10)},
    **{str(i): str(i) for i in range(10)},
    "٫": ".",
    "٬": ",",
    ".": ".",
    ",": ",",
    "/": "/",
    "%": "%",
    "٪": "%",
    "-": "-",
    "?": "?",  # anything else: Arabic or Latin letters
}

# Words rendered as negative examples, so letters are not forced into
# a digit class. Covers isolated and joined Arabic letter shapes and
# the Latin letters that show up on invoices.
LETTER_SAMPLES = (
    "فاتورة ضريبية رقم الإصدار التاريخ البائع العميل شركة مؤسسة "
    "الرياض جدة حي شارع طريق الملك الضريبي الآيبان البنود الوصف "
    "الكمية الوحدة سعر المبلغ قبل الضريبة نسبة الإجمالي شامل الملخص "
    "ريال ر.س متجر سوق الشحن إلى الرصيد المستحق الصنف المجموع الفرعي "
    "الخصم ملاحظات الشروط الطلب هـ ا ب ت ث ج ح خ د ذ ر ز س ش ص ض ط ظ ع غ ف ق ك ل م ن ه و ي ى ة ء "
    "SAR Tax Invoice INVOICE IBAN OFF AP TEC PH FUR CH SA ABCDEFGHIJKLMNOPQRSTUVWXYZ"
).split()

FONT_GLOBS = [
    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-*.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabic-*.ttf",
    "/usr/share/fonts/truetype/noto/NotoKufiArabic-*.ttf",
    "/usr/share/fonts/opentype/fonts-hosny-amiri/Amiri-Regular.ttf",
    "/usr/share/fonts/opentype/fonts-hosny-amiri/Amiri-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/tahoma.ttf",
    "C:/Windows/Fonts/times.ttf",
]

GLYPH_SIZE = 16


# ------------------------------------------------------------------ features

def _binarize(gray: np.ndarray) -> np.ndarray:
    """Ink = 255, paper = 0."""

    return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]


def _components(ink: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Bounding boxes of glyphs, left to right, with fragments merged."""

    count, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    height = ink.shape[0]
    min_area = max(2, int((height * 0.06) ** 2))

    boxes = [
        tuple(int(v) for v in stats[i, :4])
        for i in range(1, count)
        if stats[i, cv2.CC_STAT_AREA] >= min_area
    ]
    boxes.sort(key=lambda b: b[0])

    merged: list[list[int]] = []
    for x, y, w, h in boxes:
        if merged:
            mx, my, mw, mh = merged[-1]
            overlap = min(mx + mw, x + w) - max(mx, x)
            # Merge fragments (a broken stroke, the parts of '%'),
            # but never two full-height glyphs such as '/' and a digit.
            fragment = min(mh, h) < 0.6 * max(mh, h)
            if overlap > 0.5 * min(mw, w) and fragment:
                nx, ny = min(mx, x), min(my, y)
                merged[-1] = [nx, ny, max(mx + mw, x + w) - nx, max(my + mh, y + h) - ny]
                continue
        merged.append([x, y, w, h])

    return [tuple(b) for b in merged]


def _features(ink: np.ndarray, box: tuple[int, int, int, int], top: int, ref_h: int) -> np.ndarray:
    x, y, w, h = box
    glyph = ink[y:y + h, x:x + w]

    side = max(w, h)
    square = np.zeros((side, side), np.uint8)
    square[(side - h) // 2:(side - h) // 2 + h, (side - w) // 2:(side - w) // 2 + w] = glyph
    bitmap = cv2.resize(square, (GLYPH_SIZE, GLYPH_SIZE), interpolation=cv2.INTER_AREA)

    ref_h = max(ref_h, 1)
    geometry = np.array(
        [
            h / ref_h,
            w / ref_h,
            (y + h / 2 - top) / ref_h,
            glyph.mean() / 255,
        ],
        np.float32,
    )

    # Geometry is weighted up: shape alone cannot tell a zero (٠) from
    # a full stop, only their height on the line can.
    return np.concatenate([bitmap.flatten().astype(np.float32) / 255, geometry * 10])


def _word_features(gray: np.ndarray) -> tuple[list[np.ndarray], list[tuple[int, int, int, int]]]:
    ink = _binarize(gray)
    boxes = _components(ink)

    if not boxes:
        return [], []

    # Reference: the tallest glyphs (the digits) set the line height.
    heights = sorted(b[3] for b in boxes)
    ref_h = heights[-1]
    tall = [b for b in boxes if b[3] >= 0.6 * ref_h] or boxes
    top = int(np.median([b[1] for b in tall]))
    ref_h = int(np.median([b[3] for b in tall]))

    return [_features(ink, box, top, ref_h) for box in boxes], boxes


# ------------------------------------------------------------------ training

def _render_number(font_path: str, size: int, text: str) -> tuple[np.ndarray, list[tuple[str, np.ndarray]]]:
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(font_path, size)
    width = int(sum(font.getlength(c) for c in text)) + 2 * size
    height = size * 3
    canvas = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(canvas)

    singles = []
    x = size
    for char in text:
        draw.text((x, size * 2), char, font=font, fill=0, anchor="ls")
        alone = Image.new("L", (width, height), 255)
        ImageDraw.Draw(alone).text((x, size * 2), char, font=font, fill=0, anchor="ls")
        singles.append((char, np.array(alone)))
        x += font.getlength(char)

    return np.array(canvas), singles


def _random_number(rng: random.Random) -> str:
    arabic = rng.random() < 0.6
    digits = "٠١٢٣٤٥٦٧٨٩" if arabic else "0123456789"
    thousands, decimal = ("٬", "٫") if arabic else (",", ".")
    kind = rng.random()

    def d(n: int) -> str:
        return "".join(rng.choice(digits) for _ in range(n))

    if kind < 0.45:
        whole = d(rng.randint(1, 3))
        for _ in range(rng.randint(0, 2)):
            whole += thousands + d(3)
        return whole + decimal + d(2)
    if kind < 0.65:
        return d(rng.randint(4, 15))
    if kind < 0.8:
        return f"{d(2)}/{d(2)}/{d(4)}"
    if kind < 0.9:
        return d(2) + rng.choice(["%", "٪"])
    return f"{d(4)} - {d(4)}"


def _degrade(gray: np.ndarray, rng: random.Random) -> np.ndarray:
    img = gray.astype(np.float32)
    if rng.random() < 0.8:
        k = rng.choice([0.4, 0.7, 1.0, 1.3])
        img = cv2.GaussianBlur(img, (0, 0), k)
    img += np.random.default_rng(rng.randint(0, 2**31)).normal(0, rng.uniform(0, 14), img.shape)
    return img.clip(0, 255).astype(np.uint8)


def _letter_features(font_path: str, rng: random.Random) -> list[np.ndarray]:
    """Features of letter components, used as the reject class."""

    from PIL import Image, ImageDraw, ImageFont

    size = rng.choice([14, 16, 18, 22, 26, 30])
    font = ImageFont.truetype(font_path, size)
    text = rng.choice(LETTER_SAMPLES)
    if len(text) > 2 and rng.random() < 0.3:
        start = rng.randint(0, len(text) - 2)
        text = text[start:start + rng.randint(1, 3)]

    width = int(font.getlength(text)) + 2 * size
    canvas = Image.new("L", (width, size * 3), 255)
    try:
        ImageDraw.Draw(canvas).text((size, size * 2), text, font=font, fill=0, anchor="ls")
    except OSError:
        return []

    gray = _degrade(np.array(canvas), rng)
    feats, _ = _word_features(gray)
    return feats


def train(samples_per_font: int = 260, seed: int = 7) -> None:
    """Render numbers in every available font and store kNN features."""

    rng = random.Random(seed)
    fonts = [path for pattern in FONT_GLOBS for path in glob.glob(pattern)]
    fonts = [f for f in fonts if not any(s in f for s in ("Italic", "Slanted", "Quran"))]

    if not fonts:
        raise SystemExit("No fonts found; edit FONT_GLOBS.")

    X: list[np.ndarray] = []
    y: list[int] = []
    labels = list(CLASSES)

    for font_path in fonts:
        for _ in range(samples_per_font):
            text = _random_number(rng)
            size = rng.choice([14, 16, 18, 22, 26, 30, 36])
            canvas, singles = _render_number(font_path, size, text)
            # Each glyph's mask comes from rendering it alone, so the
            # label is known exactly; features use the degraded line.
            degraded = _degrade(canvas, rng)
            scale = rng.uniform(0.6, 1.4)
            degraded = cv2.resize(degraded, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

            ink = _binarize(degraded)
            boxes = _components(ink)
            if not boxes:
                continue

            heights = sorted(b[3] for b in boxes)
            tall = [b for b in boxes if b[3] >= 0.6 * heights[-1]] or boxes
            top = int(np.median([b[1] for b in tall]))
            ref_h = int(np.median([b[3] for b in tall]))

            for char, alone in singles:
                if char == " ":
                    continue
                ys, xs = np.where(alone < 128)
                if len(xs) == 0:
                    continue
                cx = (xs.mean()) * scale
                # The component whose centre is nearest this glyph's centre.
                box = min(boxes, key=lambda b: abs(b[0] + b[2] / 2 - cx))
                if abs(box[0] + box[2] / 2 - cx) > max(box[2], 4):
                    continue
                X.append(_features(ink, box, top, ref_h))
                y.append(labels.index(char))

        for _ in range(samples_per_font // 2):
            for feat in _letter_features(font_path, rng):
                X.append(feat)
                y.append(labels.index("?"))

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        MODEL_PATH,
        X=np.array(X, np.float16),
        y=np.array(y, np.int16),
        labels=np.array(labels),
    )
    print(f"Saved {len(X)} glyph samples from {len(fonts)} fonts to {MODEL_PATH}")


# ------------------------------------------------------------------ inference

@lru_cache(maxsize=1)
def _model() -> tuple[np.ndarray, np.ndarray, list[str]] | None:
    if not MODEL_PATH.exists():
        return None
    data = np.load(MODEL_PATH)
    return data["X"].astype(np.float32), data["y"].astype(np.int32), list(data["labels"])


def model_available() -> bool:
    return _model() is not None


def looks_like_hash(ink: np.ndarray, box: tuple[int, int, int, int]) -> bool:
    """
    True for a '#' sign. The k-NN model has no '#' class, so a '#' next
    to an invoice number used to be read as a digit (often 4).

    A '#' is two vertical and two horizontal strokes that stick out past
    each other. So every horizontal line through it crosses ink twice,
    even near the top and bottom, and so do vertical lines near its left
    and right edges. A zero or a loop crosses only once near its edges.
    """

    x, y, w, h = box
    if w < 5 or h < 5:
        return False
    glyph = ink[y:y + h, x:x + w] > 0

    def crossings(line: np.ndarray) -> int:
        return int(line[0]) + int(np.count_nonzero(line[1:] & ~line[:-1]))

    rows = [glyph[int(p * h), :] for p in (0.12, 0.25, 0.75, 0.88)]
    edge_columns = [glyph[:, int(p * w)] for p in (0.12, 0.88)]
    return all(crossings(line) >= 2 for line in rows + edge_columns)


def recognize_number(gray_crop: np.ndarray, k: int = 5) -> tuple[str, float] | None:
    """
    Read a number from a grayscale word crop.

    Returns (text with Western digits, confidence 0..1), or None when
    the crop does not look like a number. A '#' sign at either end
    (glued to the number or caught in the crop) is dropped.
    """

    model = _model()
    if model is None or gray_crop.size == 0:
        return None

    X, y, labels = model
    feats, boxes = _word_features(gray_crop)
    if feats:
        ink = _binarize(gray_crop)
        while feats and looks_like_hash(ink, boxes[-1]):
            feats, boxes = feats[:-1], boxes[:-1]
        while feats and looks_like_hash(ink, boxes[0]):
            feats, boxes = feats[1:], boxes[1:]
    if not feats:
        return None

    glyphs = []
    confidences = []
    for feat in feats:
        distances = np.sum((X - feat) ** 2, axis=1)
        nearest = np.argpartition(distances, k)[:k]
        votes = np.bincount(y[nearest], minlength=len(labels))
        best = int(votes.argmax())
        glyphs.append(labels[best])
        confidences.append(votes[best] / k)

    # A number is written in one digit style. The Arabic zero (٠) is a
    # dot, so in a Western number a "٠" is really a full stop.
    arabic_votes = sum(g in "٢٣٤٥٦٧٨٩" for g in glyphs)
    western_votes = sum(g in "023456789" for g in glyphs)
    if western_votes > arabic_votes:
        glyphs = ["." if g == "٠" else g for g in glyphs]
    elif arabic_votes > western_votes:
        # Arabic numbers use ٫ (a slanted comma) as the decimal mark, so a
        # round dot between Arabic digits is a zero.
        glyphs = ["٠" if g == "." else g for g in glyphs]

    out = [CLASSES[g] for g in glyphs]

    # Letters at either end (a '#' or currency sign touching the number)
    # are trimmed; a letter in the middle means this is not a number.
    while out and out[0] == "?":
        out.pop(0)
        confidences.pop(0)
    while out and out[-1] == "?":
        out.pop()
        confidences.pop()

    text = "".join(out)
    if not text or "?" in text or not any(c.isdigit() for c in text):
        return None

    return text, float(np.mean(confidences))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", action="store_true")
    args = parser.parse_args()
    if args.train:
        train()
