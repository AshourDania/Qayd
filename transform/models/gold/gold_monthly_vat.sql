-- Gold: VAT per month, the numbers a finance team files in its VAT
-- return. Only tax invoices ('ocr' layout) carry a VAT breakdown.
-- Amounts in different currencies are never added together.

select
    date_trunc('month', invoice_date)::date      as month,
    currency,
    count(*)                                     as invoices,
    round(sum(net_amount), 2)                    as net_amount,
    round(sum(vat_amount), 2)                    as vat_amount,
    round(sum(gross_amount), 2)                  as gross_amount,
    round(sum(vat_amount) / sum(net_amount), 4)  as effective_vat_rate
from {{ ref('silver_invoices') }}
where layout = 'ocr'
group by all
order by month, currency
