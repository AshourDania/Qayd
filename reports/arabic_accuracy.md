# Extraction accuracy on `data/arabic_invoices`

| | Scanned JPG (OCR) | PDF (text layer) |
| --- | --- | --- |
| Invoices | 200 | 200 |
| **Field accuracy** | **58.8%** | **100.0%** |
| Invoices with every field correct | 4.5% | 100.0% |
| Layout detected correctly | 99.5% | 100.0% |
| Passed validation rules | 16.5% | 100.0% |
| Seconds per invoice | 3.76 | 0.06 |

## By field

| | Scanned JPG (OCR) | PDF (text layer) |
| --- | --- | --- |
| Tax invoice · `invoice_number` | 64.0% | 100.0% |
| Tax invoice · `invoice_date` | 52.0% | 100.0% |
| Tax invoice · `seller` | 58.0% | 100.0% |
| Tax invoice · `client` | 54.0% | 100.0% |
| Tax invoice · `seller_tax_id` | 51.0% | 100.0% |
| Tax invoice · `client_tax_id` | 34.0% | 100.0% |
| Tax invoice · `iban` | 66.0% | 100.0% |
| Tax invoice · `net_total` | 73.0% | 100.0% |
| Tax invoice · `vat_total` | 73.0% | 100.0% |
| Tax invoice · `gross_total` | 73.0% | 100.0% |
| Store invoice · `invoice_number` | 3.0% | 100.0% |
| Store invoice · `invoice_date` | 56.0% | 100.0% |
| Store invoice · `bill_to` | 46.0% | 100.0% |
| Store invoice · `ship_to` | 34.0% | 100.0% |
| Store invoice · `ship_mode` | 63.0% | 100.0% |
| Store invoice · `order_id` | 79.0% | 100.0% |
| Store invoice · `subtotal` | 61.0% | 100.0% |
| Store invoice · `discount` | 51.0% | 100.0% |
| Store invoice · `shipping` | 74.0% | 100.0% |
| Store invoice · `total` | 85.0% | 100.0% |
| Store invoice · `balance_due` | 84.0% | 100.0% |

## By digit style

| | Scanned JPG (OCR) | PDF (text layer) |
| --- | --- | --- |
| western | 63.9% | 100.0% |
| mixed | 60.0% | 100.0% |
| arabic | 51.7% | 100.0% |

## Scanned JPG by scan quality

| Profile | Field accuracy |
| --- | --- |
| clean | 62.4% |
| light | 69.8% |
| medium | 59.1% |
| heavy | 27.3% |
