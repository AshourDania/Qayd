"""
FastAPI application for uploading invoices into the pipeline.

An uploaded invoice goes through the same steps as the batch job:
it is stored in the raw zone (RustFS / S3), extracted and validated,
and its row is added to the bronze Parquet file of the day. dbt then
builds silver and gold from bronze. There is no separate database.
The Reports page reads the gold tables that dbt built in MotherDuck.
"""

import tempfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from src.bronze import read_all_bronze
from src.ingest import ingest_file
from src.reports import GoldNotAvailable, load_reports
from src.service import SUPPORTED_EXTENSIONS
from src.storage import RAW_PREFIX, get_bucket_name, get_s3_client

TEMPLATES = Path(__file__).resolve().parent / "templates"
STATIC = Path(__file__).resolve().parent / "static"

MAX_UPLOAD_BYTES = 15 * 1024 * 1024

MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}

MESSAGES = {
    "parsed": "Invoice read and stored successfully.",
    "duplicate": "This file was already uploaded today.",
    "validation_failed": "Invoice stored, but some fields could not be read.",
    "extraction_failed": "Invoice stored, but it could not be read.",
}

# The fields read from an invoice, shown on the upload page.
EXTRACTED_FIELDS = [
    "invoice_number", "invoice_date", "seller", "client", "seller_tax_id",
    "client_tax_id", "iban", "net_total", "vat_total", "gross_total",
    "bill_to", "ship_to", "ship_mode", "order_id", "subtotal", "discount",
    "shipping", "total", "balance_due",
]

# Columns returned by /invoices. raw_text is left out (too long).
INVOICE_FIELDS = [
    "status", "errors", "layout", "qr_decoded", *EXTRACTED_FIELDS,
    "source_file", "raw_object_key", "extracted_at",
]

app = FastAPI(
    title="Invoice ETL API",
    description=(
        "Upload PDF or image invoices. Each one is stored in the raw zone, "
        "read with OCR, validated, and added to the bronze layer."
    ),
    version="3.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

# Shared CSS and JavaScript for the pages.
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def save_upload_to_temp(upload: UploadFile, folder: Path) -> Path:
    """Check the upload and save it to a temporary folder."""

    if not upload.filename:
        raise HTTPException(status_code=400, detail="The uploaded file has no filename.")

    suffix = Path(upload.filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type '{suffix}'. Allowed: {allowed}.",
        )

    content = upload.file.read(MAX_UPLOAD_BYTES + 1)
    upload.file.close()

    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"The uploaded file exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.",
        )

    # Keep only the bare name: a filename from the browser is user input.
    path = folder / Path(upload.filename).name
    path.write_bytes(content)
    return path


def file_url_for(raw_object_key: str | None) -> str | None:
    return f"/files/{raw_object_key}" if raw_object_key else None


def public_invoice(row: dict[str, Any]) -> dict[str, Any]:
    invoice = {field: row.get(field) for field in INVOICE_FIELDS}
    invoice["file_url"] = file_url_for(row.get("raw_object_key"))
    return invoice


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def upload_page() -> HTMLResponse:
    """The upload page: the original file next to what was extracted."""

    return HTMLResponse((TEMPLATES / "upload.html").read_text(encoding="utf-8"))


@app.get("/browse", response_class=HTMLResponse, include_in_schema=False)
def invoices_page() -> HTMLResponse:
    """The invoice list page: search, filter, and open any invoice."""

    return HTMLResponse((TEMPLATES / "invoices.html").read_text(encoding="utf-8"))


@app.get("/reports", response_class=HTMLResponse, include_in_schema=False)
def reports_page() -> HTMLResponse:
    """The reports page: the gold layer (VAT per month, suppliers, read quality)."""

    return HTMLResponse((TEMPLATES / "reports.html").read_text(encoding="utf-8"))


@app.get("/reports/data")
def reports_data() -> dict[str, Any]:
    """The gold tables as JSON. 503 until dbt has built them."""

    try:
        return load_reports()
    except GoldNotAvailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.get("/health")
def health_check() -> dict[str, Any]:
    """Report API and object storage status."""

    try:
        get_s3_client().head_bucket(Bucket=get_bucket_name())
        storage_ok = True
    except Exception:
        storage_ok = False

    return {
        "status": "healthy" if storage_ok else "degraded",
        "storage": "connected" if storage_ok else "unavailable",
    }


@app.post("/invoices/upload")
def upload_invoice(file: UploadFile = File(...)) -> dict[str, Any]:
    """
    Upload one invoice and run it through the pipeline.

    Steps:
        1. Check and save the uploaded PDF or image.
        2. Store the original in the raw zone.
        3. Extract text (PDF text layer, or OCR) and parse the fields.
        4. Validate them.
        5. Add the result to today's bronze Parquet file.
    """

    with tempfile.TemporaryDirectory() as tmp:
        path = save_upload_to_temp(file, Path(tmp))
        try:
            result = ingest_file(path, original=path.name)
        except Exception as error:
            raise HTTPException(
                status_code=503,
                detail=f"Could not store the invoice (is the storage running?): {error}",
            ) from error

    row = result["record"]
    status = "duplicate" if result["duplicate"] else row["status"]

    response: dict[str, Any] = {
        "status": status,
        "message": MESSAGES[status],
        "layout": row.get("layout"),
        "source_file": row.get("source_file"),
        "file_url": file_url_for(row.get("raw_object_key")),
        "qr_decoded": row.get("qr_decoded"),
        "raw_object_key": row.get("raw_object_key"),
        "extracted_at": row.get("extracted_at"),
        # Every field, also the ones not found (None), so the page can
        # show what is missing next to the original.
        "invoice": {field: row.get(field) for field in EXTRACTED_FIELDS},
        "errors": row.get("errors") or [],
    }
    if row["status"] != "parsed":
        response["raw_text"] = row.get("raw_text")
    return response


def _bronze_rows() -> list[dict[str, Any]]:
    try:
        return read_all_bronze(get_s3_client(), get_bucket_name())
    except Exception as error:
        raise HTTPException(status_code=503, detail=f"Could not read invoices: {error}") from error


@app.get("/invoices")
def list_invoices(limit: int = 50) -> dict[str, Any]:
    """Return the most recently read invoices, newest first."""

    if not 1 <= limit <= 500:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 500.")

    rows = sorted(_bronze_rows(), key=lambda row: row["extracted_at"], reverse=True)[:limit]
    invoices = [public_invoice(row) for row in rows]
    return {"count": len(invoices), "invoices": invoices}


@app.get("/invoices/{invoice_number}")
def get_invoice(invoice_number: str) -> dict[str, Any]:
    """Return the latest successfully read invoice with this number."""

    matches = [
        row for row in _bronze_rows()
        if row.get("invoice_number") == invoice_number and row.get("status") == "parsed"
    ]
    if not matches:
        raise HTTPException(status_code=404, detail=f"No invoice found with number {invoice_number}.")

    latest = max(matches, key=lambda row: row["extracted_at"])
    return {"invoice": public_invoice(latest)}


@app.get("/files/{key:path}", include_in_schema=False)
def get_file(key: str) -> Response:
    """Stream an original invoice from the raw zone so it opens in the browser."""

    # Only raw files, and no tricks like 'raw/../bronze/...'.
    if not key.startswith(RAW_PREFIX + "/") or ".." in key.split("/"):
        raise HTTPException(status_code=400, detail="Invalid file key.")

    client = get_s3_client()
    try:
        body = client.get_object(Bucket=get_bucket_name(), Key=key)["Body"].read()
    except client.exceptions.NoSuchKey as error:
        raise HTTPException(status_code=404, detail="File not found.") from error

    name = key.rsplit("/", 1)[-1]
    return Response(
        content=body,
        media_type=MEDIA_TYPES.get(Path(name).suffix.lower(), "application/octet-stream"),
        headers={"Content-Disposition": "inline"},
    )
