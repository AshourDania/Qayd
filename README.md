# Qayd · قيد — invoice data pipeline for Arabic and English invoices

Qayd reads invoices (PDFs and scanned photos, in Arabic and English), pulls
out the fields a finance team needs, and turns them into clean tables and
reports. It is built as a modern data stack: object storage, Parquet, a
cloud warehouse and dbt, arranged in **raw → bronze → silver → gold** layers.

> *Qayd* (قيد) is the Arabic word for a ledger entry: recording a
> transaction in the books, which is what the pipeline does with each invoice.

![The original invoice next to the data read from it](docs/images/upload.png)

## What it does

- **Upload or batch-load invoices.** A web page and API for one invoice at a
  time, and a batch job for a whole folder.
- **Reads Arabic and English.** PDF text layers with pdfplumber, scans with
  Tesseract OCR (`ara+eng`), and the ZATCA e-invoice QR code on Saudi tax
  invoices.
- **Keeps every original.** Files are stored unchanged in S3-compatible
  object storage, so any step can be re-run from the source.
- **Records every result, including failures.** Each read is a row in a
  Parquet bronze table with its status and the reason it failed.
- **Cleans and tests the data with dbt.** Silver removes duplicates and
  unifies dates, amounts and currency; gold answers business questions.
  18 dbt tests check the data, including the Saudi 15% VAT rule.
- **Shows it.** Three pages: upload, a ledger of every invoice, and a
  management report built from the gold layer.

## Architecture

```mermaid
flowchart LR
    U[Upload page / API] --> R
    B[Batch: data folder] --> R
    R[("RAW<br/>original files<br/>RustFS (S3)")] --> X[Extract<br/>pdfplumber · Tesseract<br/>ZATCA QR]
    X --> BR[("BRONZE<br/>one row per file<br/>Parquet in RustFS")]
    BR --> MD[(MotherDuck)]
    MD --> S[SILVER<br/>clean, deduplicated<br/>dbt]
    S --> G[GOLD<br/>monthly VAT · top suppliers<br/>reading quality · dbt]
    G --> P[Reports page]
    BR --> L[Ledger page]
```

| Layer | Where | What it holds | Question it answers |
| --- | --- | --- | --- |
| **Raw** | RustFS bucket `invoices/raw/ingest_date=…/` | The original PDF or image, never changed | What exactly did we receive? |
| **Bronze** | `invoices/bronze/invoices/ingest_date=…/invoices.parquet`, then `bronze.invoices` in MotherDuck | Every extraction result: fields, status, errors, raw OCR text, extractor version | What did we read from each file? |
| **Silver** | `silver.silver_invoices` (dbt) | Accepted invoices only: dates and amounts in one format, currency added, duplicates removed (the PDF wins over a photo of the same invoice) | Which data can we trust? |
| **Gold** | `gold.*` (dbt) | `gold_monthly_vat`, `gold_top_suppliers`, `gold_extraction_quality` | What does the business need to know? |

Why layers: when the OCR improved, bronze was rebuilt from raw without
re-uploading anything; failed invoices stay visible in bronze so they can be
studied; and each audience reads the layer it needs.

## Results

Measured on a synthetic dataset of 200 Arabic invoices (100 tax invoices,
100 store invoices), each as a PDF and as a scanned JPG, plus 21 English
sample invoices. The raw files were never edited to make them easier to read:
every gain below comes from code.

| Arabic scanned images (200) | Read correctly |
| --- | --- |
| Tesseract only | 26 (13%) |
| + ZATCA QR reader on tax invoices | 38 (19%) |
| + Arabic OCR fixes (digits, `#` marks, dates, invoice numbers, client name) | 71 (35.5%) |

Arabic PDFs: 200 / 200. English images: 16 / 16. Results depend on the
Tesseract build: the same code reads 111 / 200 Arabic scans (55.5%) with
Tesseract 5.3.4 on Linux.

| Speed (421 files, 4 workers) | Time |
| --- | --- |
| Full read | ~14 min |
| Re-run with nothing changed (incremental) | 2 s |

## Arabic: what made it hard

- **Arabic-Indic digits** (٠١٢٣…) are often misread by Tesseract, so a small
  k-nearest-neighbours digit reader ([src/arabic_digits.py](src/arabic_digits.py))
  reads number boxes itself.
- **Right-to-left text** comes out of OCR in visual order; `python-bidi`
  and the parser put it back in reading order.
- **ZATCA QR codes** on Saudi tax invoices carry the seller, VAT number,
  timestamp, total and VAT as base64 TLV. [src/zatca_qr.py](src/zatca_qr.py)
  decodes them with OpenCV (97 of 100 tax scans) and uses them to correct
  the OCR.
- **A `#` before invoice numbers** was read as an extra digit; a shape check
  drops it.

## Data quality (dbt)

- `unique` and `not_null` on the silver invoice key, `not_null` on the gold keys
- `accepted_values` for layout, language and currency
- `assert_saudi_vat_is_15_percent`: VAT = 15% of net on Saudi tax invoices
- `assert_saudi_vat_number_format`: VAT numbers are 15 digits that start and end with 3
- `assert_gold_vat_matches_silver`: gold totals reconcile with silver

## Tech stack

| Part | Tool |
| --- | --- |
| API and pages | FastAPI, plain HTML/CSS/JS |
| Extraction | pdfplumber, Tesseract OCR, OpenCV, python-bidi |
| Object storage | RustFS (S3-compatible, Docker), boto3 |
| File format | Parquet (pyarrow) |
| Warehouse | MotherDuck (cloud DuckDB), DuckDB locally |
| Transformations and tests | dbt (dbt-duckdb) |
| Tests | pytest (72 tests) |

## Quick start (Windows, PowerShell)

You need Python 3.11+, Docker Desktop, and Tesseract OCR with the Arabic
language pack (`ara.traineddata`).

```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # then fill in MOTHERDUCK_TOKEN
docker compose up -d        # starts RustFS on :9000 (console on :9001)
```

Run the layers:

```powershell
python -m scripts.upload_to_storage                       # English samples -> raw
python -m scripts.upload_to_storage data/arabic_invoices  # Arabic dataset -> raw
python -m scripts.raw_to_bronze                           # raw -> bronze (new or changed files only)
python -m scripts.bronze_to_motherduck                    # bronze -> MotherDuck
python -m scripts.run_dbt build                           # silver + gold, with tests
```

Start the site and open <http://127.0.0.1:8000>:

```powershell
python -m uvicorn src.api:app
```

No MotherDuck account? `python -m scripts.run_dbt build --target local`
builds silver and gold in a local DuckDB file, and the Reports page reads it
when `MOTHERDUCK_TOKEN` is not set.

### Configuration (`.env`)

| Variable | Meaning |
| --- | --- |
| `S3_ENDPOINT_URL`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_REGION`, `S3_BUCKET` | Object storage (RustFS locally, any S3 in the cloud) |
| `TESSERACT_PATH` | Path to `tesseract.exe` |
| `TESSDATA_DIR` | Optional folder with `ara` / `eng` traineddata |
| `OCR_LANG` | `auto` (default) picks Arabic or English per page |
| `MOTHERDUCK_TOKEN` | MotherDuck access token. Never commit it. |
| `MOTHERDUCK_DATABASE` | Warehouse database, default `invoice_etl` |

## Pages and API

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Upload page: the original next to the extracted fields |
| `GET` | `/browse` | Ledger: every invoice in bronze, with search and filters |
| `GET` | `/reports` | Management report from the gold layer |
| `POST` | `/invoices/upload` | Upload one invoice: raw → extract → bronze |
| `GET` | `/invoices?limit=50` | Latest invoices from bronze |
| `GET` | `/invoices/{invoice_number}` | One invoice |
| `GET` | `/files/{raw key}` | The original file from object storage |
| `GET` | `/reports/data` | Gold tables as JSON (503 until dbt has built them) |
| `GET` | `/health` | API and storage status |

| Ledger | Reports |
| --- | --- |
| ![Ledger](docs/images/ledger.png) | ![Reports](docs/images/reports.png) |

## Project layout

```
src/
  api.py               FastAPI app (pages + JSON)
  ingest.py            one file: raw -> extract -> bronze (shared by API and batch)
  service.py           extraction: text, layout detection, parsing, validation
  ocr_extract.py       Tesseract OCR
  arabic_ocr.py        Arabic OCR clean-up
  arabic_digits.py     Arabic-Indic digit reader
  arabic_parser.py     Arabic invoice parser
  zatca_qr.py          ZATCA QR decoder
  storage.py           S3 / RustFS helpers
  bronze.py            bronze Parquet schema, read and write
  warehouse.py         MotherDuck connection and bronze load
  reports.py           reads the gold tables for the Reports page
  static/, templates/  the three pages
scripts/               batch steps (upload, raw_to_bronze, bronze_to_motherduck, run_dbt)
transform/             dbt project: silver and gold models, tests
tools/                 generator for the synthetic Arabic invoice dataset
data/                  English samples and the Arabic dataset (PDF, JPG, labels)
tests/                 pytest
```

## Known limitations

- Arabic store invoices (no QR code) are the weakest case; amounts and
  invoice numbers are sometimes read with a missing digit.
- About 23 scanned invoices pass validation with a wrong invoice number.
  Silver prefers the PDF copy, so reports are not affected in this dataset.
- Currency is inferred from the language of the dataset (Arabic → SAR,
  English → USD).

## Next steps

- One command to run every layer, and scheduled runs
- GitHub Actions CI (pytest + dbt)
- A stronger OCR engine for Arabic store invoices
