"""FastAPI application for uploading invoices into the ETL pipeline."""

import shutil
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from src.database import check_connection, init_schema
from src.load import fetch_invoice_by_number, fetch_invoices
from src.service import (
    SUPPORTED_EXTENSIONS,
    UnsupportedInvoiceError,
    process_uploaded_invoice,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
UPLOAD_FOLDER = PROJECT_ROOT / "data" / "uploads"
RAW_FOLDER = PROJECT_ROOT / "data" / "raw"
TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "upload.html"

# Files are only ever served back from these two folders: uploads made
# through the API, and the raw invoices the batch pipeline reads from.
SERVABLE_FOLDERS = [UPLOAD_FOLDER, RAW_FOLDER]

MAX_UPLOAD_BYTES = 15 * 1024 * 1024

MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}

app = FastAPI(
    title="Invoice ETL API",
    description=(
        "Upload PDF or image invoices, extract their data with OCR, "
        "validate the results, and load them into PostgreSQL."
    ),
    version="2.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.on_event("startup")
def on_startup() -> None:
    """Ensure the upload folder and database schema exist."""

    UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)

    try:
        init_schema()
    except Exception as error:
        # The API still starts so that /health can report the problem.
        print(f"Warning: could not apply database schema: {error}")


def save_upload(upload: UploadFile) -> Path:
    """
    Persist an uploaded invoice under data/uploads.

    The stored name is prefixed with a random token so that two
    uploads of the same filename never overwrite each other.
    """

    if not upload.filename:
        raise HTTPException(
            status_code=400,
            detail="The uploaded file has no filename.",
        )

    suffix = Path(upload.filename).suffix.lower()

    if suffix not in SUPPORTED_EXTENSIONS:
        allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))

        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type '{suffix}'. Allowed: {allowed}.",
        )

    UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)

    destination = UPLOAD_FOLDER / f"{uuid4().hex}{suffix}"

    with destination.open("wb") as buffer:
        shutil.copyfileobj(upload.file, buffer)

    upload.file.close()

    if destination.stat().st_size == 0:
        destination.unlink(missing_ok=True)

        raise HTTPException(
            status_code=400,
            detail="The uploaded file is empty.",
        )

    if destination.stat().st_size > MAX_UPLOAD_BYTES:
        destination.unlink(missing_ok=True)

        raise HTTPException(
            status_code=413,
            detail=(
                "The uploaded file exceeds the "
                f"{MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit."
            ),
        )

    return destination


def find_servable_file(filename: str) -> Path:
    """
    Locate a stored invoice file by its bare filename.

    Only a bare filename is accepted (no path separators, no ".."), and
    only files inside SERVABLE_FOLDERS are ever returned, so a filename
    coming from user input or the database can't escape those folders.
    """

    if not filename or Path(filename).name != filename:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    for folder in SERVABLE_FOLDERS:
        candidate = folder / filename

        if candidate.is_file():
            return candidate

    raise HTTPException(status_code=404, detail="File not found.")


def file_url_for(stored_filename: str | None) -> str | None:
    """Build the browser-facing URL for a stored invoice file."""

    return f"/files/{stored_filename}" if stored_filename else None


@app.get("/files/{filename}", include_in_schema=False)
def get_file(filename: str) -> FileResponse:
    """Serve a stored invoice file so it can be opened in the browser."""

    resolved_path = find_servable_file(filename)
    media_type = MEDIA_TYPES.get(resolved_path.suffix.lower())

    return FileResponse(
        resolved_path,
        media_type=media_type,
        filename=resolved_path.name,
        content_disposition_type="inline",
    )


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def upload_page() -> HTMLResponse:
    """Serve the invoice upload page."""

    return HTMLResponse(TEMPLATE_PATH.read_text(encoding="utf-8"))


@app.get("/health")
def health_check() -> dict[str, Any]:
    """Report API and database status."""

    database_ok = check_connection()

    return {
        "status": "healthy" if database_ok else "degraded",
        "database": "connected" if database_ok else "unavailable",
    }


@app.post("/invoices/upload")
def upload_invoice(file: UploadFile = File(...)) -> dict[str, Any]:
    """
    Upload one invoice and run it through the ETL pipeline.

    Steps:
        1. Save the uploaded PDF or image.
        2. Extract text (PDF text layer, or OCR for images and scans).
        3. Detect the invoice layout and parse structured fields.
        4. Validate the extracted data.
        5. Load valid data into PostgreSQL.
    """

    saved_path = save_upload(file)

    try:
        result = process_uploaded_invoice(
            saved_path,
            file.filename,
        )

    except UnsupportedInvoiceError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    except FileNotFoundError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Invoice processing failed: {error}",
        ) from error

    messages = {
        "loaded": "Invoice loaded successfully.",
        "duplicate": "Invoice already exists.",
        "validation_failed": "Extracted invoice data failed validation.",
    }

    response: dict[str, Any] = {
        "status": result["status"],
        "message": messages[result["status"]],
        "layout": result["layout"],
        "source_file": file.filename,
        "stored_file": saved_path.name,
        "file_url": file_url_for(saved_path.name),
        "invoice": result["invoice_data"],
        "errors": result["errors"],
    }

    if result["status"] == "validation_failed":
        response["raw_text"] = result["raw_text"]

    return response


@app.get("/invoices")
def list_invoices(limit: int = 50) -> dict[str, Any]:
    """Return the most recently uploaded invoices."""

    if not 1 <= limit <= 500:
        raise HTTPException(
            status_code=400,
            detail="limit must be between 1 and 500.",
        )

    try:
        invoices = fetch_invoices(limit=limit)

    except Exception as error:
        raise HTTPException(
            status_code=503,
            detail=f"Could not read invoices: {error}",
        ) from error

    for invoice in invoices:
        invoice["file_url"] = file_url_for(invoice.get("stored_filename"))

    return {"count": len(invoices), "invoices": invoices}


@app.get("/invoices/{invoice_number}")
def get_invoice(invoice_number: str) -> dict[str, Any]:
    """Return a single stored invoice by its invoice number."""

    try:
        invoice = fetch_invoice_by_number(invoice_number)

    except Exception as error:
        raise HTTPException(
            status_code=503,
            detail=f"Could not read invoice: {error}",
        ) from error

    if invoice is None:
        raise HTTPException(
            status_code=404,
            detail=f"No invoice found with number {invoice_number}.",
        )

    invoice["file_url"] = file_url_for(invoice.get("stored_filename"))

    return {"invoice": invoice}
