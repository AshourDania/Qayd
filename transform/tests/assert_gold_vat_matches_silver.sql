-- Reconciliation: the VAT in the monthly report must add up to the
-- VAT on the individual invoices. If a join or filter ever drops or
-- doubles rows, the two totals drift apart and this test fails.
with report as (
    select currency, sum(vat_amount) as vat
    from {{ ref('gold_monthly_vat') }}
    group by currency
),

invoices as (
    select currency, sum(vat_amount) as vat
    from {{ ref('silver_invoices') }}
    where layout = 'ocr'
    group by currency
)

select
    invoices.currency,
    invoices.vat as invoice_vat,
    report.vat   as report_vat
from invoices
full outer join report using (currency)
where abs(coalesce(invoices.vat, 0) - coalesce(report.vat, 0)) > 0.05
