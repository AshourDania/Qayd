-- A Saudi VAT registration number has 15 digits and starts and ends
-- with 3 (for example 300000000000003). OCR that drops or swaps a
-- digit shows up here.
select
    invoice_key,
    source_file,
    seller_tax_id,
    client_tax_id
from {{ ref('silver_invoices') }}
where language = 'ar'
  and layout = 'ocr'
  and (
      not regexp_full_match(coalesce(seller_tax_id, ''), '3[0-9]{13}3')
      or not regexp_full_match(coalesce(client_tax_id, ''), '3[0-9]{13}3')
  )
