from __future__ import annotations

from pathlib import Path
import csv
from typing import List, Dict, Optional


def _norm(s: str) -> str:
    return (s or "").strip().lower()


def _pick_header(headers: List[str], candidates: List[str]) -> Optional[str]:
    """
    Choose the first header whose normalised form matches any candidate.
    Falls back to partial matching where candidate is contained in header.
    """
    hn = [_norm(h) for h in headers]
    for c in candidates:
        c = _norm(c)
        for i, h in enumerate(hn):
            if h == c:
                return headers[i]
    for c in candidates:
        c = _norm(c)
        for i, h in enumerate(hn):
            if c and c in h:
                return headers[i]
    return None


def write_fergus_pricebook_csv(
    wholesaler_prefix: str,
    rows: List[Dict],
    base_dir: Path,
    template_filename: str = "fergus_custom_price_book_template.csv",
    output_dirname: str = "Invoices_Out",
    append: bool = True,
) -> Path:
    """
    Writes/updates a Fergus import CSV using the headers from the template CSV.

    Output name:
        fergus_custom_price_book-<PREFIX>.csv

    rows: list of dicts with keys:
        code, description, unit_price
    """
    template_path = base_dir / "templates" / template_filename
    out_dir = base_dir / output_dirname
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = out_dir / f"fergus_custom_price_book-{wholesaler_prefix.upper()}.csv"

    if not template_path.exists():
        raise FileNotFoundError(
            f"Missing template CSV: {template_path}\n"
            f"Save the Fergus import template there (headers exactly as Fergus expects)."
        )

    # Read template headers (first row)
    with template_path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        template_headers = next(reader, None)

    if not template_headers:
        raise ValueError(f"Template CSV has no header row: {template_path}")

    # Try to detect the correct columns in the template.
    # You can keep your own exact names; this detection makes it resilient.
    code_header = _pick_header(template_headers, ["Code", "Item Code", "Product Code", "SKU"])
    desc_header = _pick_header(template_headers, ["Description", "Item", "Item Name", "Product Description", "Name"])
    price_header = _pick_header(template_headers, ["Unit Price", "Price", "Unit Cost", "Cost"])

    if not code_header or not desc_header or not price_header:
        raise ValueError(
            "Could not identify Code / Description / Unit Price columns in the Fergus template.\n"
            f"Detected: code={code_header}, desc={desc_header}, price={price_header}\n"
            "Open the template CSV and ensure it has sensible column names (e.g. Code, Description, Unit Price)."
        )

    mode = "a" if (append and out_path.exists()) else "w"

    with out_path.open(mode, newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=template_headers, extrasaction="ignore")

        if mode == "w":
            writer.writeheader()

        for r in rows or []:
            out_row = {h: "" for h in template_headers}
            out_row[code_header] = (r.get("code") or "").strip()
            out_row[desc_header] = (r.get("description") or "").strip()

            up = r.get("unit_price")
            out_row[price_header] = "" if up is None else str(up)

            writer.writerow(out_row)

    return out_path
