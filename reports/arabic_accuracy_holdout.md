# Extraction accuracy on `data/arabic_invoices_holdout`

| | Scanned JPG (OCR) | PDF (text layer) |
| --- | --- | --- |
| Invoices | 100 | 100 |
| **Field accuracy** | **60.9%** | **99.8%** |
| Invoices with every field correct | 4.0% | 99.0% |
| Layout detected correctly | 100.0% | 100.0% |
| Passed validation rules | 14.0% | 100.0% |
| Seconds per invoice | 3.57 | 0.06 |

## By field

| | Scanned JPG (OCR) | PDF (text layer) |
| --- | --- | --- |
| Tax invoice · `invoice_number` | 70.0% | 100.0% |
| Tax invoice · `invoice_date` | 46.0% | 100.0% |
| Tax invoice · `seller` | 60.0% | 100.0% |
| Tax invoice · `client` | 60.0% | 100.0% |
| Tax invoice · `seller_tax_id` | 58.0% | 100.0% |
| Tax invoice · `client_tax_id` | 42.0% | 100.0% |
| Tax invoice · `iban` | 66.0% | 100.0% |
| Tax invoice · `net_total` | 76.0% | 100.0% |
| Tax invoice · `vat_total` | 76.0% | 100.0% |
| Tax invoice · `gross_total` | 76.0% | 100.0% |
| Store invoice · `invoice_number` | 8.0% | 100.0% |
| Store invoice · `invoice_date` | 58.0% | 100.0% |
| Store invoice · `bill_to` | 42.0% | 98.0% |
| Store invoice · `ship_to` | 50.0% | 100.0% |
| Store invoice · `ship_mode` | 66.0% | 98.0% |
| Store invoice · `order_id` | 88.0% | 100.0% |
| Store invoice · `subtotal` | 48.0% | 100.0% |
| Store invoice · `discount` | 52.0% | 100.0% |
| Store invoice · `shipping` | 68.0% | 100.0% |
| Store invoice · `total` | 82.0% | 100.0% |
| Store invoice · `balance_due` | 86.0% | 100.0% |

## By digit style

| | Scanned JPG (OCR) | PDF (text layer) |
| --- | --- | --- |
| western | 67.2% | 100.0% |
| mixed | 57.9% | 99.2% |
| arabic | 50.6% | 100.0% |

## Scanned JPG by scan quality

| Profile | Field accuracy |
| --- | --- |
| clean | 72.4% |
| light | 65.5% |
| medium | 58.4% |
| heavy | 34.3% |
