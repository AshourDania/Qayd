# Arabic Invoice Dataset (synthetic, Saudi style)

200 synthetic Arabic invoices for testing and benchmarking the invoice ETL pipeline.
Every invoice comes as a clean PDF, a "scanned" JPG and a JSON file with the correct answers.
All names, companies, VAT numbers and IBANs are randomly generated and do not belong to anyone.

## Contents

```
arabic_invoices/
  pdf/inv_ar_0001.pdf       clean A4 PDF (has a text layer)
  images/inv_ar_0001.jpg    scanned-looking image, ~1588x2246 px
  labels/inv_ar_0001.json   ground truth
  manifest.csv              one row per invoice (layout, digits, font, scan profile, total)
generator/
  generate.py               the generator (seeded, reproducible)
  data_ar.py                Arabic word lists (names, companies, cities, products)
  requirements.txt
```

## Layouts

The two layouts mirror the English dataset in the repo, so the `layout` value matches the
`invoices` table.

| layout | Arabic invoice | Key fields | Validation rule |
| --- | --- | --- | --- |
| `ocr` (100) | فاتورة ضريبية (tax invoice) with ZATCA-style QR | invoice_number, invoice_date, seller, client, seller_tax_id, client_tax_id, iban, net_total, vat_total, gross_total, items | net + VAT = gross, VAT 15% |
| `superstore` (100) | فاتورة متجر (store invoice) | invoice_number, invoice_date, bill_to, ship_to, ship_mode, order_id, subtotal, discount, shipping, total, balance_due, items | subtotal - discount + shipping = total |

All 200 labels pass these rules.

## Variation built in

| Dimension | Values |
| --- | --- |
| Digits | `western` 1,234.56 (80) · `arabic` ١٬٢٣٤٫٥٦ (68) · `mixed` Arabic-Indic in the header, Western in tables (52) |
| Font | Noto Naskh Arabic, Amiri, Noto Kufi Arabic, Noto Sans Arabic |
| Currency label | ر.س · ريال · SAR |
| Extras | English subtitle on ~35%, Hijri date on ~40% of tax invoices |
| Scan profile | `clean` (17) · `light` (81) · `medium` (71) · `heavy` (31): paper tint, perspective warp, rotation up to 4°, blur, sensor noise, uneven lighting, low-res rescan, JPEG quality 50 to 95 |

## Saudi specifics

- VAT numbers are 15 digits starting and ending with 3. VAT rate is 15%.
- IBANs are `SA` + 22 characters with valid ISO 13616 check digits.
- Addresses follow the national address shape: building number, street, district, city, postal code, additional number.
- Tax invoices carry a QR code with the ZATCA phase-1 TLV payload (seller name, VAT number, timestamp, total, VAT), base64 encoded. The decoded value is in `qr_payload`.

## Label format

Amounts are numbers in SAR, dates are ISO (`YYYY-MM-DD`), and digits in labels are always Western,
whatever the invoice shows. Extra keys record how the invoice was drawn, so you can break accuracy
down by difficulty:

```json
{
  "id": "inv_ar_0001",
  "layout": "ocr",
  "invoice_number": "94374605",
  "invoice_date": "2024-07-28",
  "seller": "مكتب الريادة للمستلزمات الطبية القابضة",
  "seller_tax_id": "394026542351163",
  "iban": "SA1950475255341928327648",
  "net_total": 11251.89, "vat_total": 1687.78, "gross_total": 12939.67,
  "items": [ ... ],
  "render": { "digits": "arabic", "font": "Noto Naskh Arabic", ... },
  "scan":   { "profile": "light", "rotation_deg": -0.57, "blur_radius": 0.35, ... }
}
```

## Known challenges for the parser (on purpose)

- **PDF text layer.** pdfplumber returns Arabic from these PDFs in visual order with presentation-form
  glyphs (for example `ةرﻮﺗﺎﻓ`). It needs `unicodedata.normalize("NFKC", ...)` and right-to-left line
  reordering before regexes will match. Real Arabic PDFs behave the same way.
- **Digits.** Arabic-Indic digits and the Arabic decimal (٫) and thousands (٬) separators need
  normalising to Western before `parse_amount`.
- **OCR.** Tesseract needs the Arabic model: `tesseract ... -l ara+eng`.

## Regenerate

```bash
pip install -r generator/requirements.txt
playwright install chromium
# Arabic fonts (Debian/Ubuntu): sudo apt install fonts-noto-core fonts-hosny-amiri
cd generator
python generate.py --count 200 --out ../arabic_invoices --seed 42
```

Same seed and same fonts give the same dataset. Use `--count 1000` for a bigger set.
