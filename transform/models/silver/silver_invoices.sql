-- Silver: one clean row per real invoice.
--
-- 1. keep only invoices that passed validation
-- 2. turn the date text (several formats) into a real DATE
-- 3. give both layouts the same amount columns
-- 4. remove duplicates: the same invoice can arrive twice (as a PDF
--    and as a scanned JPG, or re-processed on another day). We keep
--    the PDF when there is one, because its text is exact, then the
--    most recent extraction. This runs twice:
--      a. same invoice number
--      b. same date and same amount, which catches copies whose
--         invoice number OCR misread (e.g. 84277128 read as 847128)

with parsed as (

    select *
    from {{ source('bronze', 'invoices') }}
    where status = 'parsed'

),

cleaned as (

    select
        layout || '-' || invoice_number                       as invoice_key,
        invoice_number,
        layout,

        cast(coalesce(
            try_strptime(invoice_date, '%Y-%m-%d'),           -- 2024-07-28
            try_strptime(invoice_date, '%m/%d/%Y'),           -- 01/31/2021
            try_strptime(invoice_date, '%b %d %Y'),           -- Dec 20 2012
            try_strptime(invoice_date, '%b %d, %Y'),          -- Jun 5, 2023
            try_strptime(invoice_date, '%B %d %Y')            -- April 07 2012
        ) as date)                                            as invoice_date,

        case when regexp_matches(raw_text, '[\x{0600}-\x{06FF}]')
             then 'ar' else 'en' end                          as language,
        case when lower(source_file) like '%.pdf'
             then 'pdf' else 'image' end                      as source_type,
        -- The Arabic dataset is in Saudi riyals and the English one in
        -- US dollars. Real invoices would read the currency off the page.
        case when regexp_matches(raw_text, '[\x{0600}-\x{06FF}]')
             then 'SAR' else 'USD' end                        as currency,

        trim(seller)                                          as seller,
        trim(client)                                          as client,
        seller_tax_id,
        client_tax_id,

        coalesce(net_total, subtotal)                         as net_amount,
        vat_total                                             as vat_amount,
        coalesce(gross_total, total)                          as gross_amount,
        discount,
        shipping,

        source_file,
        raw_object_key,
        extracted_at

    from parsed

),

by_number as (

    select *
    from cleaned
    qualify row_number() over (
        partition by invoice_key
        order by (source_type = 'pdf') desc, extracted_at desc
    ) = 1

),

by_date_and_amount as (

    -- Two different invoices with the same layout, date and total to
    -- the halala are very unlikely, so we treat them as one invoice.
    select *
    from by_number
    qualify row_number() over (
        partition by layout, invoice_date, gross_amount
        order by (source_type = 'pdf') desc, extracted_at desc
    ) = 1

)

select *
from by_date_and_amount
