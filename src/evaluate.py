"""
Score the extraction pipeline against a labelled invoice dataset.

Runs extract -> parse -> validate on every invoice (no database
writes) and compares each field with the ground-truth JSON label.

Usage:
    python -m src.evaluate --dataset data/arabic_invoices
    python -m src.evaluate --dataset data/arabic_invoices --source image --limit 20

Writes reports/<name>.md (a summary table for the README) and
reports/<name>.json (every field of every invoice, for debugging).
"""

import argparse
from datetime import date, datetime
import json
import os
import re
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from src.service import extract_text_from_file, parse_invoice_text
from src.validate import validate_invoice

# Date formats seen across the supported invoice layouts.
DATE_FORMATS = [
    "%m/%d/%Y",   # OCR layout: 01/28/2021
    "%b %d %Y",   # SuperStore PDFs: Apr 07 2012
    "%B %d %Y",   # SuperStore PDFs: April 07 2012
    "%Y-%m-%d",
]


def normalize_date(date_value: Any) -> date | None:
    """Convert an invoice date string into a Python date object."""

    if date_value in (None, ""):
        return None

    if isinstance(date_value, datetime):
        return date_value.date()

    if isinstance(date_value, date):
        return date_value

    cleaned_value = " ".join(str(date_value).replace(",", " ").split())

    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned_value, date_format).date()
        except ValueError:
            continue

    raise ValueError(f"Unrecognised invoice date: {date_value}")


FIELDS_BY_LAYOUT = {
    "ocr": [
        "invoice_number", "invoice_date", "seller", "client",
        "seller_tax_id", "client_tax_id", "iban",
        "net_total", "vat_total", "gross_total",
    ],
    "superstore": [
        "invoice_number", "invoice_date", "bill_to", "ship_to",
        "ship_mode", "order_id", "subtotal", "discount", "shipping",
        "total", "balance_due",
    ],
}

AMOUNT_FIELDS = {
    "net_total", "vat_total", "gross_total", "subtotal", "discount",
    "shipping", "total", "balance_due",
}

LAYOUT_NAMES = {"ocr": "Tax invoice", "superstore": "Store invoice"}


def _normalize_string(value: Any) -> str:
    text = str(value).replace("،", ",").replace("ـ", "")
    text = re.sub(r"\s*,\s*", ", ", text)
    return " ".join(text.split()).strip(" .:")


def field_matches(field: str, expected: Any, actual: Any) -> bool:
    if expected is None:
        return actual in (None, "")

    if actual in (None, ""):
        return False

    if field in AMOUNT_FIELDS:
        try:
            return abs(float(expected) - float(actual)) <= 0.01
        except (TypeError, ValueError):
            return False

    if field == "invoice_date":
        try:
            return normalize_date(expected) == normalize_date(actual)
        except ValueError:
            return False

    return _normalize_string(expected) == _normalize_string(actual)


def evaluate_one(task: tuple[str, str, dict]) -> dict:
    source, file_path, label = task
    layout = label["layout"]
    fields = FIELDS_BY_LAYOUT[layout]
    started = time.perf_counter()

    result: dict[str, Any] = {
        "id": label["id"],
        "source": source,
        "layout": layout,
        "digits": label.get("render", {}).get("digits"),
        "scan_profile": label.get("scan", {}).get("profile") if source == "image" else "pdf",
        "detected_layout": None,
        "fields": {},
        "valid": False,
        "error": None,
    }

    try:
        text = extract_text_from_file(Path(file_path))
        detected, parsed = parse_invoice_text(text)
        result["detected_layout"] = detected
        result["valid"] = detected == layout and not validate_invoice(parsed, detected)
    except Exception as error:  # noqa: BLE001 - a failure is a data point
        parsed = {}
        result["error"] = f"{type(error).__name__}: {error}"

    for field in fields:
        expected = label.get(field)
        actual = parsed.get(field)
        result["fields"][field] = {
            "expected": expected,
            "actual": actual,
            "correct": field_matches(field, expected, actual),
        }

    result["seconds"] = round(time.perf_counter() - started, 2)
    return result


def _pct(correct: int, total: int) -> str:
    return f"{100 * correct / total:.1f}%" if total else "n/a"


def summarise(results: list[dict]) -> dict:
    summary: dict[str, Any] = {}

    for source in sorted({r["source"] for r in results}):
        rows = [r for r in results if r["source"] == source]
        cells = [f for r in rows for f in r["fields"].values()]

        by_field: dict[tuple[str, str], list[bool]] = defaultdict(list)
        by_digits: dict[str, list[bool]] = defaultdict(list)
        by_profile: dict[str, list[bool]] = defaultdict(list)

        for r in rows:
            for name, cell in r["fields"].items():
                by_field[(r["layout"], name)].append(cell["correct"])
                by_digits[r["digits"]].append(cell["correct"])
                by_profile[r["scan_profile"]].append(cell["correct"])

        summary[source] = {
            "invoices": len(rows),
            "field_accuracy": sum(c["correct"] for c in cells) / len(cells),
            "fields_scored": len(cells),
            "documents_fully_correct": sum(
                all(c["correct"] for c in r["fields"].values()) for r in rows
            ) / len(rows),
            "layout_detected": sum(r["detected_layout"] == r["layout"] for r in rows) / len(rows),
            "passed_validation": sum(r["valid"] for r in rows) / len(rows),
            "seconds_per_invoice": sum(r["seconds"] for r in rows) / len(rows),
            "by_field": {
                f"{layout}.{name}": sum(v) / len(v) for (layout, name), v in by_field.items()
            },
            "by_digits": {k: sum(v) / len(v) for k, v in by_digits.items()},
            "by_scan_profile": {k: sum(v) / len(v) for k, v in by_profile.items()},
        }

    return summary


def to_markdown(summary: dict, dataset: str) -> str:
    sources = list(summary)
    titles = {"pdf": "PDF (text layer)", "image": "Scanned JPG (OCR)"}
    head = "| | " + " | ".join(titles.get(s, s) for s in sources) + " |"
    rule = "| --- |" + " --- |" * len(sources)

    def row(label: str, fn) -> str:
        return f"| {label} | " + " | ".join(fn(summary[s]) for s in sources) + " |"

    lines = [
        f"# Extraction accuracy on `{dataset}`",
        "",
        head, rule,
        row("Invoices", lambda s: str(s["invoices"])),
        row("**Field accuracy**", lambda s: f"**{s['field_accuracy'] * 100:.1f}%**"),
        row("Invoices with every field correct", lambda s: f"{s['documents_fully_correct'] * 100:.1f}%"),
        row("Layout detected correctly", lambda s: f"{s['layout_detected'] * 100:.1f}%"),
        row("Passed validation rules", lambda s: f"{s['passed_validation'] * 100:.1f}%"),
        row("Seconds per invoice", lambda s: f"{s['seconds_per_invoice']:.2f}"),
        "",
        "## By field",
        "",
        head, rule,
    ]

    field_keys = list(dict.fromkeys(k for s in sources for k in summary[s]["by_field"]))
    for key in field_keys:
        layout, name = key.split(".", 1)
        lines.append(row(
            f"{LAYOUT_NAMES.get(layout, layout)} · `{name}`",
            lambda s, key=key: f"{s['by_field'].get(key, 0) * 100:.1f}%",
        ))

    lines += ["", "## By digit style", "", head, rule]
    for style in ["western", "mixed", "arabic"]:
        lines.append(row(style, lambda s, style=style: _fmt(s["by_digits"].get(style))))

    if "image" in summary:
        lines += ["", "## Scanned JPG by scan quality", "", "| Profile | Field accuracy |", "| --- | --- |"]
        for profile in ["clean", "light", "medium", "heavy"]:
            value = summary["image"]["by_scan_profile"].get(profile)
            lines.append(f"| {profile} | {_fmt(value)} |")

    return "\n".join(lines) + "\n"


def _fmt(value: float | None) -> str:
    return f"{value * 100:.1f}%" if value is not None else "n/a"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dataset", default="data/arabic_invoices")
    parser.add_argument("--source", choices=["pdf", "image", "both"], default="both")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--name", default="arabic_accuracy")
    args = parser.parse_args()

    dataset = Path(args.dataset)
    labels = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((dataset / "labels").glob("*.json"))
    ][: args.limit]

    sources = ["pdf", "image"] if args.source == "both" else [args.source]
    tasks = [
        (source, str(dataset / label["files"][source]), label)
        for source in sources
        for label in labels
    ]

    # Tesseract is multi-threaded by default; with several worker
    # processes that oversubscribes the CPU and slows everything down.
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")

    print(f"Scoring {len(tasks)} files from {dataset} ...")
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(evaluate_one, tasks, chunksize=4))

    summary = summarise(results)
    report_dir = Path("reports")
    report_dir.mkdir(exist_ok=True)

    markdown = to_markdown(summary, args.dataset)
    (report_dir / f"{args.name}.md").write_text(markdown, encoding="utf-8")
    (report_dir / f"{args.name}.json").write_text(
        json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(markdown)


if __name__ == "__main__":
    main()
