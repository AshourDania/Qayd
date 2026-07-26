import traceback
from pathlib import Path

import pytesseract

from src.database import init_schema
from src.service import (
    SUPPORTED_EXTENSIONS,
    UnsupportedInvoiceError,
    process_uploaded_invoice,
)


def get_invoice_files(raw_folder: Path) -> list[Path]:
    """Return all supported invoice files in a folder."""

    return sorted(
        file_path
        for file_path in raw_folder.iterdir()
        if (
            file_path.is_file()
            and file_path.suffix.lower() in SUPPORTED_EXTENSIONS
        )
    )


def process_invoice(invoice_path: Path) -> str:
    """
    Process one invoice through the ETL pipeline.

    Returns:
        loaded, duplicate, or validation_failed
    """

    result = process_uploaded_invoice(
        invoice_path,
        invoice_path.name,
    )

    if result["status"] == "validation_failed":
        print(f"Validation failed ({result['layout']} layout):")

        for error in result["errors"]:
            print(f"- {error}")

        return "validation_failed"

    invoice_number = result["invoice_data"].get("invoice_number")

    if result["status"] == "loaded":
        print(f"Invoice {invoice_number} loaded successfully.")
    else:
        print(f"Invoice {invoice_number} already exists.")

    return result["status"]


def main() -> None:
    """Run the batch invoice ETL pipeline over data/raw."""

    project_root = Path(__file__).resolve().parent.parent
    raw_folder = project_root / "data" / "raw"

    if not raw_folder.exists():
        print(f"Folder not found: {raw_folder}")
        return

    invoice_files = get_invoice_files(raw_folder)

    if not invoice_files:
        print("No invoice files found in data/raw.")
        return

    init_schema()

    counters = {
        "loaded": 0,
        "duplicate": 0,
        "validation_failed": 0,
        "unsupported": 0,
        "failed": 0,
    }

    total_files = len(invoice_files)

    print(f"Found {total_files} invoice files.")

    for index, invoice_path in enumerate(invoice_files, start=1):
        print(f"\n{'=' * 55}")
        print(
            f"Processing {index}/{total_files}: "
            f"{invoice_path.name}"
        )

        try:
            counters[process_invoice(invoice_path)] += 1

        except pytesseract.TesseractNotFoundError:
            print(
                "Tesseract OCR is not installed "
                "or its path is incorrect."
            )
            break

        except UnsupportedInvoiceError as error:
            counters["unsupported"] += 1
            print(f"Skipped: {error}")

        except Exception:
            counters["failed"] += 1

            print(
                f"Unexpected error while processing "
                f"{invoice_path.name}:"
            )

            traceback.print_exc()

    print(f"\n{'=' * 55}")
    print("Pipeline Summary")
    print(f"Total files:       {total_files}")
    print(f"Loaded:            {counters['loaded']}")
    print(f"Duplicates:        {counters['duplicate']}")
    print(f"Validation failed: {counters['validation_failed']}")
    print(f"Unsupported:       {counters['unsupported']}")
    print(f"Processing failed: {counters['failed']}")


if __name__ == "__main__":
    main()
