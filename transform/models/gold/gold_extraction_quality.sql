-- Gold: how well the pipeline reads invoices. Built from bronze, not
-- silver, because it has to count the failures too.

with files as (

    select
        case when regexp_matches(source_file, '^inv_ar_')
               or regexp_matches(coalesce(raw_text, ''), '[\x{0600}-\x{06FF}]')
             then 'ar' else 'en' end                          as language,
        case when lower(source_file) like '%.pdf'
             then 'pdf' else 'image' end                      as source_type,
        status
    from {{ source('bronze', 'invoices') }}
    -- latest extraction of each file only (the same file can be uploaded
    -- on two different days, so we match files by their content hash)
    qualify row_number() over (
        partition by coalesce(file_sha256, raw_object_key)
        order by extracted_at desc
    ) = 1

)

select
    language,
    source_type,
    count(*)                                                  as files,
    count(*) filter (where status = 'parsed')                 as parsed,
    count(*) filter (where status = 'validation_failed')      as validation_failed,
    count(*) filter (where status = 'extraction_failed')      as extraction_failed,
    round(100.0 * count(*) filter (where status = 'parsed') / count(*), 1)
                                                              as success_rate_pct
from files
group by all
order by language, source_type
