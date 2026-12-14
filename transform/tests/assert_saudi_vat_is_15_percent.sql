-- Saudi tax invoices charge VAT at 15% of the amount before VAT.
-- A test in dbt is a query that returns the rows that break the rule:
-- no rows means the test passes.
select
    invoice_key,
    source_file,
    net_amount,
    vat_amount,
    round(net_amount * 0.15, 2) as expected_vat
from {{ ref('silver_invoices') }}
where language = 'ar'
  and layout = 'ocr'
  and abs(vat_amount - round(net_amount * 0.15, 2)) > 0.05
