"""Generate a synthetic Arabic (Saudi style) invoice dataset.

For every invoice this writes:
  pdf/<id>.pdf      clean PDF with a text layer
  images/<id>.jpg   "scanned" JPG (skew, blur, noise, uneven light, JPEG artefacts)
  labels/<id>.json  ground truth, keyed like the invoices table in the ETL repo

Two layouts mirror the English dataset:
  tax    -> the existing 'ocr' layout (Invoice no / Seller / Client / VAT summary)
  store  -> the existing 'superstore' layout (Bill To / Ship To / Subtotal / Discount)

Usage:
  python generate.py --count 200 --out ../arabic_invoices --seed 42
"""

from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import qrcode
from hijridate import Gregorian
from PIL import Image, ImageFilter
from playwright.sync_api import sync_playwright

import data_ar as D

AR_DIGITS = str.maketrans("0123456789.,%", "٠١٢٣٤٥٦٧٨٩٫٬٪")
AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو",
             "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
FONTS = ["Noto Naskh Arabic", "Noto Sans Arabic", "Amiri", "Noto Kufi Arabic"]
CITY_REGION = {
    "الرياض": "منطقة الرياض", "جدة": "منطقة مكة المكرمة", "مكة المكرمة": "منطقة مكة المكرمة",
    "المدينة المنورة": "منطقة المدينة المنورة", "الدمام": "المنطقة الشرقية",
    "الخبر": "المنطقة الشرقية", "أبها": "منطقة عسير", "تبوك": "منطقة تبوك",
    "بريدة": "منطقة القصيم", "حائل": "منطقة حائل",
}
VAT_RATE = 0.15


# ---------------------------------------------------------------- helpers

def money(x: float) -> str:
    return f"{x:,.2f}"


@dataclass
class Style:
    digits: str      # western | arabic | mixed
    font: str
    currency: str
    bilingual: bool
    hijri: bool

    def head(self, s: str) -> str:
        """Digits in header fields (number, date, VAT no)."""
        return s.translate(AR_DIGITS) if self.digits in ("arabic", "mixed") else s

    def body(self, s: str) -> str:
        """Digits in tables and totals."""
        return s.translate(AR_DIGITS) if self.digits == "arabic" else s


def r2(x: float) -> float:
    return round(x + 1e-9, 2)


def vat_number(rng: random.Random) -> str:
    # Saudi VAT registration numbers: 15 digits, start and end with 3.
    return "3" + "".join(str(rng.randint(0, 9)) for _ in range(13)) + "3"


def saudi_iban(rng: random.Random) -> str:
    bank = rng.choice(["10", "15", "20", "30", "40", "45", "50", "55", "60", "80"])
    acct = "".join(str(rng.randint(0, 9)) for _ in range(18))
    bban = bank + acct
    # ISO 13616 check digits: move "SA00" to the end, letters -> numbers, mod 97.
    numeric = bban + "2810" + "00"  # S=28, A=10
    check = 98 - int(numeric) % 97
    return f"SA{check:02d}{bban}"


def person(rng: random.Random) -> str:
    return f"{rng.choice(D.FIRST_NAMES)} {rng.choice(D.FIRST_NAMES)} {rng.choice(D.FAMILY_NAMES)}"


def company(rng: random.Random) -> str:
    parts = [rng.choice(D.COMPANY_PREFIXES), rng.choice(D.COMPANY_CORES),
             rng.choice(D.COMPANY_ACTIVITIES), rng.choice(D.COMPANY_SUFFIXES)]
    return " ".join(p for p in parts if p)


def address(rng: random.Random) -> dict:
    city = rng.choice(list(D.CITIES))
    return {
        "building": str(rng.randint(1000, 9999)),
        "street": rng.choice(D.STREETS),
        "district": rng.choice(D.CITIES[city]),
        "city": city,
        "postal_code": str(rng.randint(11000, 34999)),
        "additional": str(rng.randint(1000, 9999)),
    }


def zatca_qr(seller: str, vat_no: str, ts: datetime, total: float, vat: float) -> tuple[str, str]:
    """ZATCA phase-1 style TLV payload, base64 encoded, rendered as a PNG data URI."""
    tlv = b""
    for tag, value in enumerate(
        [seller, vat_no, ts.strftime("%Y-%m-%dT%H:%M:%SZ"), f"{total:.2f}", f"{vat:.2f}"], start=1
    ):
        v = value.encode("utf-8")
        tlv += bytes([tag, len(v)]) + v
    payload = base64.b64encode(tlv).decode()
    img = qrcode.make(payload, box_size=4, border=1)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return payload, "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def random_date(rng: random.Random) -> date:
    start, end = date(2024, 1, 1), date(2026, 10, 31)
    return start + timedelta(days=rng.randint(0, (end - start).days))


def hijri_str(d: date) -> str:
    h = Gregorian(d.year, d.month, d.day).to_hijri()
    return f"{h.day:02d}/{h.month:02d}/{h.year} هـ"


# ---------------------------------------------------------------- invoices

def build_tax(rng: random.Random, style: Style) -> dict:
    d = random_date(rng)
    ts = datetime.combine(d, time(rng.randint(8, 21), rng.randint(0, 59), rng.randint(0, 59)))
    seller, client = company(rng), company(rng)
    items = []
    for i, (desc, unit, lo, hi) in enumerate(rng.sample(D.TAX_ITEMS, rng.randint(1, 6)), 1):
        qty = rng.choice([1, 1, 1, 2, 2, 3, 4, 5, 10, 12, 20]) if hi < 500 else rng.choice([1, 1, 2, 3])
        price = r2(rng.uniform(lo, hi))
        net = r2(qty * price)
        vat = r2(net * VAT_RATE)
        items.append({"no": i, "description": desc, "quantity": qty, "unit": unit,
                      "unit_price": price, "net_amount": net, "vat_rate": 15,
                      "vat_amount": vat, "gross_amount": r2(net + vat)})
    net_total = r2(sum(x["net_amount"] for x in items))
    vat_total = r2(sum(x["vat_amount"] for x in items))
    gross_total = r2(net_total + vat_total)
    seller_vat, client_vat = vat_number(rng), vat_number(rng)
    qr_payload, qr_img = zatca_qr(seller, seller_vat, ts, gross_total, vat_total)
    label = {
        "layout": "ocr",
        "invoice_number": str(rng.randint(10_000_000, 99_999_999)),
        "invoice_date": d.isoformat(),
        "issue_time": ts.strftime("%H:%M:%S"),
        "seller": seller, "client": client,
        "seller_address": address(rng), "client_address": address(rng),
        "seller_tax_id": seller_vat, "client_tax_id": client_vat,
        "iban": saudi_iban(rng),
        "currency": "SAR",
        "net_total": net_total, "vat_total": vat_total, "gross_total": gross_total,
        "items": items,
        "qr_payload": qr_payload,
    }
    return {"label": label, "html": render_tax(label, style, qr_img)}


def build_store(rng: random.Random, style: Style) -> dict:
    d = random_date(rng)
    store = rng.choice(D.STORE_NAMES)
    items = []
    for prod, cat, code, lo, hi in rng.sample(D.STORE_ITEMS, rng.randint(1, 4)):
        qty = rng.randint(1, 9)
        rate = r2(rng.uniform(lo, hi))
        items.append({"description": prod, "category": cat,
                      "product_code": f"{code}-{rng.randint(1000, 9999)}",
                      "quantity": qty, "rate": rate, "amount": r2(qty * rate)})
    subtotal = r2(sum(x["amount"] for x in items))
    disc_rate = rng.choice([0, 0, 5, 10, 10, 15, 20])
    discount = r2(subtotal * disc_rate / 100)
    shipping = r2(rng.uniform(15, 250))
    total = r2(subtotal - discount + shipping)
    ship_city = rng.choice(list(D.CITIES))
    label = {
        "layout": "superstore",
        "store_name": store,
        "invoice_number": str(rng.randint(10_000, 99_999)),
        "invoice_date": d.isoformat(),
        "bill_to": person(rng),
        "ship_to": f"{ship_city}، {CITY_REGION[ship_city]}، المملكة العربية السعودية",
        "ship_mode": rng.choice(D.SHIP_MODES),
        "order_id": f"SA-{d.year}-{rng.randint(100000, 999999)}-{rng.randint(10000, 99999)}",
        "currency": "SAR",
        "subtotal": subtotal, "discount_rate": disc_rate, "discount": discount,
        "shipping": shipping, "total": total, "balance_due": total,
        "net_total": subtotal, "gross_total": total,  # mirrors the repo's cross-layout columns
        "items": items,
    }
    return {"label": label, "html": render_store(label, style)}


# ---------------------------------------------------------------- HTML

BASE_CSS = """
@page { size: A4; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: #fff; color: #111; }
body { width: 794px; min-height: 1123px; padding: 56px 64px; direction: rtl;
       font-family: '%FONT%', 'Noto Naskh Arabic', sans-serif; font-size: 14px; line-height: 1.55; }
h1 { font-size: 26px; margin: 0; }
.en { direction: ltr; unicode-bidi: isolate; font-family: 'DejaVu Sans', sans-serif; }
.ltr { direction: ltr; unicode-bidi: isolate; display: inline-block; }
table { width: 100%; border-collapse: collapse; }
th { font-weight: 700; }
.num { text-align: left; white-space: nowrap; }
"""


def addr_lines(a: dict, s: Style) -> str:
    return (f"{s.head(a['building'])} {a['street']}<br>{a['district']}<br>"
            f"{a['city']} {s.head(a['postal_code'])} - {s.head(a['additional'])}")


def render_tax(L: dict, s: Style, qr_img: str) -> str:
    cur = s.currency
    rows = "".join(
        f"<tr><td>{s.body(str(it['no']))}</td><td>{it['description']}</td>"
        f"<td class='num'>{s.body(str(it['quantity']))}</td><td>{it['unit']}</td>"
        f"<td class='num'>{s.body(money(it['unit_price']))}</td>"
        f"<td class='num'>{s.body(money(it['net_amount']))}</td>"
        f"<td class='num'>{s.body('15%')}</td>"
        f"<td class='num'>{s.body(money(it['gross_amount']))}</td></tr>"
        for it in L["items"])
    date_str = s.head(datetime.fromisoformat(L["invoice_date"]).strftime("%d/%m/%Y"))
    hijri = (f"<div class='row'><span>التاريخ الهجري:</span><span>{s.head(hijri_str(date.fromisoformat(L['invoice_date'])))}</span></div>"
             if s.hijri else "")
    en = "<div class='en sub'>Tax Invoice</div>" if s.bilingual else ""
    css = BASE_CSS.replace("%FONT%", s.font) + """
    .top { display: flex; justify-content: space-between; align-items: flex-start; }
    .row { display: flex; gap: 40px; font-size: 16px; margin-top: 8px; }
    .row span:first-child { min-width: 160px; }
    .sub { color: #555; font-size: 15px; }
    .parties { display: flex; gap: 40px; margin-top: 70px; }
    .parties > div { flex: 1; }
    .sec { font-size: 20px; font-weight: 700; margin: 0 0 10px; border-right: 6px solid #ccc; padding-right: 10px; }
    .items { margin-top: 30px; }
    .items table, .sum table { border: 1px solid #ccc; font-size: 12.5px; }
    .items th, .sum th { border-bottom: 1px solid #ccc; padding: 8px 6px; text-align: right; }
    .items td, .sum td { padding: 8px 6px; vertical-align: top; }
    .items tbody tr:nth-child(odd) { background: #e6e6e6; }
    .sum { margin-top: 30px; }
    .sum .tot td { font-weight: 700; border-top: 1px solid #ccc; }
    """
    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><style>{css}</style></head><body>
<div class="top"><div>
  <h1>فاتورة ضريبية</h1>{en}
  <div class="row"><span><b>رقم الفاتورة:</b></span><span><b>{s.head(L['invoice_number'])}</b></span></div>
  <div class="row"><span>تاريخ الإصدار:</span><span>{date_str}</span></div>{hijri}
</div><img src="{qr_img}" width="120" height="120" alt=""></div>
<div class="parties">
 <div><div class="sec">البائع:</div>{L['seller']}<br>{addr_lines(L['seller_address'], s)}<br><br>
   الرقم الضريبي: {s.head(L['seller_tax_id'])}<br>الآيبان: <span class="ltr">{L['iban']}</span></div>
 <div><div class="sec">العميل:</div>{L['client']}<br>{addr_lines(L['client_address'], s)}<br><br>
   الرقم الضريبي: {s.head(L['client_tax_id'])}</div>
</div>
<div class="items"><div class="sec">البنود</div><table>
<thead><tr><th>م</th><th>الوصف</th><th>الكمية</th><th>الوحدة</th><th>سعر الوحدة</th>
<th>المبلغ قبل الضريبة</th><th>نسبة الضريبة</th><th>الإجمالي شامل الضريبة</th></tr></thead>
<tbody>{rows}</tbody></table></div>
<div class="sum"><div class="sec">الملخص</div><table>
<thead><tr><th></th><th>نسبة الضريبة</th><th>الإجمالي قبل الضريبة</th><th>ضريبة القيمة المضافة</th><th>الإجمالي شامل الضريبة</th></tr></thead>
<tbody><tr style="background:#e6e6e6"><td></td><td class="num">{s.body('15%')}</td><td class="num">{s.body(money(L['net_total']))}</td>
<td class="num">{s.body(money(L['vat_total']))}</td><td class="num">{s.body(money(L['gross_total']))}</td></tr>
<tr class="tot"><td>الإجمالي</td><td></td><td class="num">{s.body(money(L['net_total']))} {cur}</td>
<td class="num">{s.body(money(L['vat_total']))} {cur}</td><td class="num">{s.body(money(L['gross_total']))} {cur}</td></tr></tbody></table></div>
</body></html>"""


def render_store(L: dict, s: Style) -> str:
    cur = s.currency
    d = date.fromisoformat(L["invoice_date"])
    date_str = s.head(f"{d.day:02d} {AR_MONTHS[d.month - 1]} {d.year}")
    rows = "".join(
        f"<tr><td>{it['description']}<div class='cat'>{it['category']}، <span class='ltr'>{it['product_code']}</span></div></td>"
        f"<td class='num'>{s.body(str(it['quantity']))}</td>"
        f"<td class='num'>{s.body(money(it['rate']))} {cur}</td>"
        f"<td class='num'>{s.body(money(it['amount']))} {cur}</td></tr>"
        for it in L["items"])
    disc_label = f"الخصم ({s.body(str(L['discount_rate']) + '%')}):"
    css = BASE_CSS.replace("%FONT%", s.font) + """
    .hdr { display: flex; justify-content: space-between; }
    .store { font-size: 24px; font-weight: 700; }
    .inv { text-align: left; }
    .inv h1 { font-size: 30px; letter-spacing: 1px; }
    .meta { display: flex; justify-content: space-between; margin-top: 40px; }
    .meta .k { color: #666; }
    .due { background: #f2f2f2; padding: 10px 14px; border-radius: 4px; font-weight: 700; margin-top: 10px; display: inline-block; }
    .items { margin-top: 40px; }
    .items th { background: #333; color: #fff; padding: 8px; text-align: right; }
    .items td { padding: 10px 8px; border-bottom: 1px solid #ddd; vertical-align: top; }
    .cat { color: #666; font-size: 11.5px; }
    .totals { width: 320px; margin-right: auto; margin-top: 24px; }
    .totals td { padding: 5px 4px; }
    .totals .grand td { font-weight: 700; border-top: 2px solid #333; }
    .notes { margin-top: 60px; color: #444; }
    """
    en = "<div class='en' style='color:#666'>INVOICE</div>" if s.bilingual else ""
    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><style>{css}</style></head><body>
<div class="hdr"><div class="store">{L['store_name']}</div>
<div class="inv"><h1>فاتورة</h1>{en}<div># {s.head(L['invoice_number'])}</div></div></div>
<div class="meta">
 <div><div class="k">فاتورة إلى:</div><div><b>{L['bill_to']}</b></div></div>
 <div><div class="k">الشحن إلى:</div><div>{L['ship_to']}</div></div>
 <div><div>التاريخ: {date_str}</div><div>طريقة الشحن: {L['ship_mode']}</div>
   <div class="due">الرصيد المستحق: {s.body(money(L['balance_due']))} {cur}</div></div>
</div>
<div class="items"><table><thead><tr><th>الصنف</th><th>الكمية</th><th>السعر</th><th>المبلغ</th></tr></thead>
<tbody>{rows}</tbody></table></div>
<table class="totals">
<tr><td>المجموع الفرعي:</td><td class="num">{s.body(money(L['subtotal']))} {cur}</td></tr>
<tr><td>{disc_label}</td><td class="num">{s.body(money(L['discount']))} {cur}</td></tr>
<tr><td>الشحن:</td><td class="num">{s.body(money(L['shipping']))} {cur}</td></tr>
<tr class="grand"><td>الإجمالي:</td><td class="num">{s.body(money(L['total']))} {cur}</td></tr>
</table>
<div class="notes"><b>ملاحظات:</b><br>شكراً لتعاملكم معنا!<br>الأسعار شاملة ضريبة القيمة المضافة.<br><br>
<b>الشروط:</b><br>رقم الطلب: <span class="ltr">{L['order_id']}</span></div>
</body></html>"""


# ---------------------------------------------------------------- scan effects

SCAN_PROFILES = {
    #         angle  blur        noise    jpeg      perspective
    "clean":  (0.0, (0.0, 0.0), (0, 0),  (90, 95), 0.0),
    "light":  (1.0, (0.2, 0.5), (2, 5),  (78, 90), 0.004),
    "medium": (2.5, (0.5, 0.9), (5, 9),  (65, 80), 0.010),
    "heavy":  (4.0, (0.9, 1.4), (9, 14), (50, 65), 0.018),
}


def scan(img: Image.Image, profile: str, rng: random.Random) -> tuple[Image.Image, dict, int]:
    max_angle, blur_rng, noise_rng, jpeg_rng, persp = SCAN_PROFILES[profile]
    params: dict = {"profile": profile}
    dim = rng.uniform(0, 10 if profile != "clean" else 0)
    warm = rng.uniform(0, 14 if profile != "clean" else 0)
    paper = (int(255 - dim), int(253 - dim - warm * 0.3), int(250 - dim - warm))
    img = img.convert("RGB")
    if profile != "clean":
        # tint paper
        arr = np.asarray(img).astype(np.float32) * (np.array(paper) / 255.0)
        img = Image.fromarray(arr.clip(0, 255).astype(np.uint8))
        # slight perspective warp
        w, h = img.size
        j = lambda: rng.uniform(-persp, persp)
        quad = (w * j(), h * j(), w * j(), h * (1 + j()), w * (1 + j()), h * (1 + j()), w * (1 + j()), h * j())
        img = img.transform(img.size, Image.Transform.QUAD, quad, Image.Resampling.BICUBIC, fillcolor=paper)
        angle = rng.uniform(-max_angle, max_angle)
        img = img.rotate(angle, Image.Resampling.BICUBIC, expand=False, fillcolor=paper)
        params["rotation_deg"] = round(angle, 2)
        blur = rng.uniform(*blur_rng)
        img = img.filter(ImageFilter.GaussianBlur(blur))
        params["blur_radius"] = round(blur, 2)
        # uneven lighting + sensor noise
        arr = np.asarray(img).astype(np.float32)
        h, w = arr.shape[:2]
        gx = np.linspace(0, 1, w)[None, :]
        gy = np.linspace(0, 1, h)[:, None]
        cx, cy = rng.random(), rng.random()
        light = 1 - rng.uniform(0.02, 0.10) * np.sqrt((gx - cx) ** 2 + (gy - cy) ** 2)
        arr *= light[..., None]
        sigma = rng.uniform(*noise_rng)
        nprng = np.random.default_rng(rng.randint(0, 2**31))
        arr += nprng.normal(0, sigma, arr.shape)
        img = Image.fromarray(arr.clip(0, 255).astype(np.uint8))
        params["noise_sigma"] = round(sigma, 1)
        if profile == "heavy" and rng.random() < 0.5:
            # low-resolution scanner: downscale then back up
            f = rng.uniform(0.55, 0.75)
            small = img.resize((int(w * f), int(h * f)), Image.Resampling.BILINEAR)
            img = small.resize((w, h), Image.Resampling.BILINEAR)
            params["resample_factor"] = round(f, 2)
    quality = rng.randint(*jpeg_rng)
    params["jpeg_quality"] = quality
    return img, params, quality


# ---------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--out", default="arabic_invoices")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--chromium", default=None, help="path to a Chromium binary (optional)")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    out = Path(args.out)
    for sub in ("pdf", "images", "labels"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    manifest = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium) if args.chromium else p.chromium.launch()
        page = browser.new_page(viewport={"width": 794, "height": 1123}, device_scale_factor=2)
        for n in range(1, args.count + 1):
            inv_id = f"inv_ar_{n:04d}"
            style = Style(
                digits=rng.choices(["western", "arabic", "mixed"], [0.45, 0.30, 0.25])[0],
                font=rng.choice(FONTS),
                currency=rng.choice(["ر.س", "ريال", "SAR"]),
                bilingual=rng.random() < 0.35,
                hijri=rng.random() < 0.4,
            )
            kind = "tax" if n % 2 else "store"
            inv = build_tax(rng, style) if kind == "tax" else build_store(rng, style)
            page.set_content(inv["html"], wait_until="load")
            page.evaluate("document.fonts.ready")
            page.pdf(path=str(out / "pdf" / f"{inv_id}.pdf"), format="A4", print_background=True)
            shot = Image.open(io.BytesIO(page.screenshot(full_page=False)))
            profile = rng.choices(list(SCAN_PROFILES), [0.10, 0.35, 0.35, 0.20])[0]
            img, scan_params, q = scan(shot, profile, rng)
            img.save(out / "images" / f"{inv_id}.jpg", quality=q)

            label = {"id": inv_id, **inv["label"],
                     "render": {"digits": style.digits, "font": style.font, "currency_label": style.currency,
                                "bilingual_title": style.bilingual, "hijri_date_shown": style.hijri},
                     "scan": scan_params,
                     "files": {"pdf": f"pdf/{inv_id}.pdf", "image": f"images/{inv_id}.jpg"}}
            (out / "labels" / f"{inv_id}.json").write_text(json.dumps(label, ensure_ascii=False, indent=2), "utf-8")
            manifest.append({
                "id": inv_id, "layout": label["layout"], "invoice_number": label["invoice_number"],
                "invoice_date": label["invoice_date"], "digits": style.digits, "font": style.font,
                "scan_profile": profile, "total": label.get("gross_total"),
            })
            if n % 25 == 0:
                print(f"{n}/{args.count}")
        browser.close()

    with open(out / "manifest.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(manifest[0]))
        w.writeheader()
        w.writerows(manifest)


if __name__ == "__main__":
    main()
