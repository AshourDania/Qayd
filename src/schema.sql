-- Invoice ETL pipeline schema.
--
-- A single invoices table holds both supported invoice layouts:
--   'ocr'        - scanned invoices (Invoice no / Seller / Client / VAT summary)
--   'superstore' - text-based SuperStore PDFs (Bill To / Ship To / Subtotal)
--
-- Columns that only apply to one layout are nullable; the layout column
-- records which parser produced the row.
--
-- This script is idempotent and doubles as a migration: it creates the
-- table on a fresh database and brings an existing single-layout
-- invoices table up to the superset shape without losing rows.

CREATE TABLE IF NOT EXISTS invoices (
    id              SERIAL PRIMARY KEY,
    layout          TEXT NOT NULL DEFAULT 'ocr',
    invoice_number  TEXT NOT NULL UNIQUE,
    invoice_date    DATE,

    -- Shared / OCR layout
    seller          TEXT,
    client          TEXT,
    seller_tax_id   TEXT,
    client_tax_id   TEXT,
    iban            TEXT,
    net_total       NUMERIC(12, 2),
    vat_total       NUMERIC(12, 2),
    gross_total     NUMERIC(12, 2),

    -- SuperStore PDF layout
    bill_to         TEXT,
    ship_to         TEXT,
    ship_mode       TEXT,
    order_id        TEXT,
    subtotal        NUMERIC(12, 2),
    discount        NUMERIC(12, 2),
    shipping        NUMERIC(12, 2),
    total           NUMERIC(12, 2),
    balance_due     NUMERIC(12, 2),

    source_file     TEXT,
    stored_filename TEXT,
    uploaded_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Earlier versions of this pipeline named the timestamp created_at.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'invoices' AND column_name = 'created_at'
    ) AND NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'invoices' AND column_name = 'uploaded_at'
    ) THEN
        ALTER TABLE invoices RENAME COLUMN created_at TO uploaded_at;
    END IF;
END $$;

ALTER TABLE invoices
    ADD COLUMN IF NOT EXISTS layout       TEXT NOT NULL DEFAULT 'ocr',
    ADD COLUMN IF NOT EXISTS bill_to      TEXT,
    ADD COLUMN IF NOT EXISTS ship_to      TEXT,
    ADD COLUMN IF NOT EXISTS ship_mode    TEXT,
    ADD COLUMN IF NOT EXISTS order_id     TEXT,
    ADD COLUMN IF NOT EXISTS subtotal     NUMERIC(12, 2),
    ADD COLUMN IF NOT EXISTS discount     NUMERIC(12, 2),
    ADD COLUMN IF NOT EXISTS shipping     NUMERIC(12, 2),
    ADD COLUMN IF NOT EXISTS total        NUMERIC(12, 2),
    ADD COLUMN IF NOT EXISTS balance_due  NUMERIC(12, 2),
    ADD COLUMN IF NOT EXISTS source_file  TEXT,
    ADD COLUMN IF NOT EXISTS stored_filename TEXT,
    ADD COLUMN IF NOT EXISTS uploaded_at  TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- Rows loaded before the layout column existed came from the OCR parser.
UPDATE invoices SET layout = 'ocr' WHERE layout IS NULL;

-- A renamed created_at column arrives without a default or NOT NULL.
UPDATE invoices SET uploaded_at = NOW() WHERE uploaded_at IS NULL;

ALTER TABLE invoices
    ALTER COLUMN uploaded_at SET DEFAULT NOW(),
    ALTER COLUMN uploaded_at SET NOT NULL;

-- The SuperStore layout carries no VAT breakdown and no reliable date,
-- so these columns must accept NULL.
ALTER TABLE invoices
    ALTER COLUMN invoice_date DROP NOT NULL,
    ALTER COLUMN net_total    DROP NOT NULL,
    ALTER COLUMN vat_total    DROP NOT NULL,
    ALTER COLUMN gross_total  DROP NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'invoices'::regclass
          AND conname = 'invoices_layout_check'
    ) THEN
        ALTER TABLE invoices
            ADD CONSTRAINT invoices_layout_check
            CHECK (layout IN ('ocr', 'superstore'));
    END IF;
END $$;

-- Duplicate detection in load_invoice relies on this constraint.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'invoices'::regclass
          AND contype IN ('u', 'p')
          AND pg_get_constraintdef(oid) LIKE '%(invoice_number)%'
    ) THEN
        ALTER TABLE invoices
            ADD CONSTRAINT invoices_invoice_number_key
            UNIQUE (invoice_number);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS invoices_layout_idx
    ON invoices (layout);

CREATE INDEX IF NOT EXISTS invoices_uploaded_at_idx
    ON invoices (uploaded_at DESC);
