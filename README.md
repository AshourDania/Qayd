# invoice-etl-pipeline

An end-to-end ETL pipeline that extracts structured data from invoices and
loads it into PostgreSQL. Invoices can be submitted two ways:

- **Upload API** — a web page and JSON endpoints for one invoice at a time
- **Batch runner** — processes everything in `data/raw/`

Both paths share the same extract → parse → validate → load code.

## How it works

```
upload (PDF / JPG / PNG)
        |
        v
  text extraction          PDF text layer (pdfplumber)
                           image or scanned PDF -> Tesseract OCR
        |
        v
  layout detection         'ocr'        Invoice no / Seller / Client
                           'superstore' Bill To / Ship To / Subtotal
        |
        v
  parse -> validate -> INSERT into invoices (ON CONFLICT DO NOTHING)
```

Scanned PDFs with no text layer are rasterised at ~300 DPI and sent through
the same OCR pipeline used for photographed invoices.

### Supported layouts

Both layouts live in one `invoices` table, tagged by a `layout` column.
Columns that do not apply to a layout are `NULL`.

| Layout | Source | Key fields |
| --- | --- | --- |
| `ocr` | Photographed / scanned invoices | `seller`, `client`, tax IDs, `iban`, `net_total`, `vat_total`, `gross_total` |
| `superstore` | Text-based SuperStore PDFs | `bill_to`, `ship_to`, `ship_mode`, `order_id`, `subtotal`, `discount`, `shipping`, `total` |

For `superstore` rows, `net_total` mirrors `subtotal` and `gross_total`
mirrors `total` so that cross-layout queries stay useful.

Validation is per layout: `ocr` checks `net + vat = gross`, while
`superstore` checks `subtotal - discount + shipping = total`.

## Setup

**1. Install Tesseract OCR.** On Windows the default path is
`C:\Program Files\Tesseract-OCR\tesseract.exe`. If yours differs, set
`TESSERACT_PATH` in `.env`.

**2. Install Python dependencies:**

```bash
python -m venv venv
venv\Scripts\activate          # Windows
pip install -r requirements.txt
```

**3. Configure the database** in `.env`:

```
DB_HOST=localhost
DB_PORT=5432
DB_NAME=invoice_etl
DB_USER=postgres
DB_PASSWORD=your-password
TESSERACT_PATH=C:\Program Files\Tesseract-OCR\tesseract.exe
```

**4. Create the schema:**

```bash
python -m src.database
```

This applies [src/schema.sql](src/schema.sql), which is idempotent — safe to
re-run, and it migrates an existing single-layout `invoices` table to the
superset shape without losing rows.

## Running the API

```bash
uvicorn src.api:app --reload
```

| URL | Purpose |
| --- | --- |
| <http://127.0.0.1:8000/> | Upload page (drag and drop, shows extracted fields) |

The auto-generated OpenAPI docs (`/docs`, `/redoc`, `/openapi.json`) are
disabled.

### Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Upload page |
| `GET` | `/health` | API and database status |
| `POST` | `/invoices/upload` | Upload one invoice, run the pipeline |
| `GET` | `/invoices?limit=50` | Most recently uploaded invoices |
| `GET` | `/invoices/{invoice_number}` | One stored invoice |
| `GET` | `/files/{filename}` | The original uploaded file, served inline |

Upload accepts `.pdf`, `.jpg`, `.jpeg`, `.png` up to 15 MB. Files are saved
under `data/uploads/` with a random name so repeat filenames never collide.

```bash
curl -X POST http://127.0.0.1:8000/invoices/upload \
  -F "file=@data/raw/invoice1.pdf"
```

```json
{
  "status": "loaded",
  "message": "Invoice loaded successfully.",
  "layout": "superstore",
  "source_file": "invoice1.pdf",
  "stored_file": "8f0e...ad3.pdf",
  "file_url": "/files/8f0e...ad3.pdf",
  "invoice": { "invoice_number": "22902", "total": 9118.21, "...": "..." },
  "errors": []
}
```

`status` is one of `loaded`, `duplicate`, or `validation_failed`. A
`validation_failed` response also returns `raw_text` so you can see what the
extractor actually read.

`file_url` opens the original file — PDFs and images render directly in the
browser tab instead of downloading (`Content-Disposition: inline`). It is set
on every upload response regardless of status, since the file is saved
before the pipeline runs. On `/invoices` and `/invoices/{invoice_number}`,
`file_url` is only present for invoices whose `stored_filename` is on
record — rows loaded before this feature was added will have it as `null`.
`/files/{filename}` only accepts a bare filename (no path segments) and only
serves files inside `data/uploads/` or `data/raw/`, so it can't be used to
read arbitrary paths.

**Status codes:** `400` empty file or unreadable input · `413` over the size
limit · `415` unsupported extension · `422` invoice layout not recognised ·
`500` processing error · `503` database unavailable.

## Running the batch pipeline

```bash
python -m src.main
```

Processes every supported file in `data/raw/` and prints a summary of loaded,
duplicate, validation-failed, unsupported, and failed counts.

## Tests

```bash
python -m pytest
```

Tests cover the parsers, layout detection, field mapping, and the upload
service. The service tests stub out OCR and the database, so no Tesseract
install or running PostgreSQL is needed.

## Project layout

| File | Role |
| --- | --- |
| [src/api.py](src/api.py) | FastAPI app: upload page and JSON endpoints |
| [src/templates/upload.html](src/templates/upload.html) | Upload page |
| [src/service.py](src/service.py) | Shared pipeline: extract, detect, parse, validate, load |
| [src/ocr_extract.py](src/ocr_extract.py) | Tesseract OCR for images and scanned PDFs |
| [src/pdf_extract.py](src/pdf_extract.py) | PDF text-layer extraction |
| [src/ocr_parser.py](src/ocr_parser.py) | Parser for the `ocr` layout |
| [src/pdf_parser.py](src/pdf_parser.py) | Parser for the `superstore` layout |
| [src/validate.py](src/validate.py) | Per-layout validation rules |
| [src/load.py](src/load.py) | Inserts and queries against PostgreSQL |
| [src/database.py](src/database.py) | Engine, connection check, schema migration |
| [src/schema.sql](src/schema.sql) | Idempotent schema / migration |
| [src/main.py](src/main.py) | Batch runner over `data/raw/` |

## Known limitations

- OCR accuracy depends on image quality. On some invoices where the seller
  and client columns sit close together, `ocr_parser` merges both names into
  one field. Check `raw_text` in the API response when a field looks wrong.
- The `superstore` name/address split in [src/pdf_parser.py](src/pdf_parser.py) is
  heuristic; a two-word customer name can be split between `bill_to` and
  `ship_to`.
