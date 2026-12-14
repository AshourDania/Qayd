-- Gold: who we buy from the most. The seller on a tax invoice is the
-- supplier. Ranked by total spend within each currency.

select
    rank() over (
        partition by currency
        order by sum(gross_amount) desc
    )                                   as spend_rank,
    seller                              as supplier,
    seller_tax_id                       as supplier_tax_id,
    currency,
    count(*)                            as invoices,
    round(sum(gross_amount), 2)         as total_spend,
    round(sum(vat_amount), 2)           as total_vat,
    min(invoice_date)                   as first_invoice,
    max(invoice_date)                   as last_invoice
from {{ ref('silver_invoices') }}
where layout = 'ocr'
  and seller is not null
group by seller, seller_tax_id, currency
order by currency, spend_rank
