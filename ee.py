from __future__ import annotations

from typing import List, Dict, Optional, Tuple
import re
import pdfplumber


_CURRENCY_RE = re.compile(r"[£$,]")
_WS_RE = re.compile(r"\s+")


def _clean_text(s: str) -> str:
    s = (s or "").strip()
    s = _WS_RE.sub(" ", s)
    return s


def _to_float(val) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s:
        return None
    s = _CURRENCY_RE.sub("", s)
    s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _norm(s: str) -> str:
    return _clean_text(s).lower()


def _find_header_map(row: List[str]) -> Optional[dict]:
    """
    Identify which columns correspond to code/description/unit price.
    Returns dict mapping keys to index.
    """
    cells = [_norm(c) for c in row]

    def find_any(options) -> Optional[int]:
        for opt in options:
            opt = opt.lower()
            for i, c in enumerate(cells):
                if c == opt or opt in c:
                    return i
        return None

    code_i = find_any(["code", "item code", "product code", "stock code", "sku"])
    desc_i = find_any(["description", "item", "product", "details"])
    price_i = find_any(["unit price", "price", "unit cost", "net unit price", "unit"])

    # Sometimes price column is "net" and there is "total"
    # We prefer unit price; if missing, we'll try to infer later.
    if code_i is None and desc_i is None:
        return None

    return {"code": code_i, "description": desc_i, "unit_price": price_i}


def _extract_tables(pdf_path: str) -> List[List[List[str]]]:
    tables = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            # Using lines strategy tends to be best for invoices
            page_tables = page.extract_tables(
                {
                    "vertical_strategy": "lines",
                    "horizontal_strategy": "lines",
                    "intersection_tolerance": 5,
                    "snap_tolerance": 3,
                    "join_tolerance": 3,
                    "edge_min_length": 3,
                }
            )
            for t in page_tables or []:
                if t and len(t) >= 2:
                    tables.append(t)
    return tables


def _parse_table(table: List[List[str]]) -> List[Dict]:
    # Locate the header row
    header_map = None
    header_row_idx = None

    for idx, row in enumerate(table[:10]):  # header is usually near the top
        hm = _find_header_map(row)
        if hm:
            header_map = hm
            header_row_idx = idx
            break

    if header_map is None or header_row_idx is None:
        return []

    items: List[Dict] = []
    for row in table[header_row_idx + 1 :]:
        cells = [_clean_text(c) for c in row]
        if not any(cells):
            continue

        # Heuristic stop conditions (totals/subtotals)
        joined = " ".join(_norm(c) for c in cells if c)
        if any(k in joined for k in ["subtotal", "sub total", "total", "vat", "carriage"]):
            # do not hard stop; just skip that row
            continue

        code_i = header_map["code"]
        desc_i = header_map["description"]
        price_i = header_map["unit_price"]

        code = cells[code_i] if code_i is not None and code_i < len(cells) else ""
        desc = cells[desc_i] if desc_i is not None and desc_i < len(cells) else ""

        unit_price = None
        if price_i is not None and price_i < len(cells):
            unit_price = _to_float(cells[price_i])

        # Fallback: try to find the last currency-like number in the row
        if unit_price is None:
            candidates = [_to_float(c) for c in cells]
            candidates = [c for c in candidates if c is not None]
            if candidates:
                unit_price = candidates[-1]

        # Skip junk
        if not code and not desc and unit_price is None:
            continue

        items.append(
            {
                "code": code.strip(),
                "description": desc.strip(),
                "unit_price": unit_price,
            }
        )

    return items


def parse_invoice(pdf_path: str) -> List[Dict]:
    """
    Main entry point used by main.py.
    Returns list of {code, description, unit_price}.
    """
    tables = _extract_tables(pdf_path)
    all_items: List[Dict] = []
    for t in tables:
        all_items.extend(_parse_table(t))

    # Final cleanup: remove obvious duplicates (same code+price+desc)
    seen = set()
    deduped: List[Dict] = []
    for r in all_items:
        key = (r.get("code") or "", r.get("description") or "", r.get("unit_price"))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(r)

    return deduped
