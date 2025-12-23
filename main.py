from __future__ import annotations

import time
import shutil
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

from utils.export_fergus import write_fergus_pricebook_csv


@dataclass(frozen=True)
class SupplierConfig:
    prefix: str
    in_dir_name: str
    parser_module: str


def project_root() -> Path:
    # main.py is in ...\app\main.py so root is parent of app
    return Path(__file__).resolve().parents[1]


SUPPLIERS = [
    SupplierConfig(prefix="EE", in_dir_name="EE", parser_module="parsers.ee"),
    SupplierConfig(prefix="GS", in_dir_name="GS", parser_module="parsers.gs"),
]

ALLOWED_EXTENSIONS = {".pdf"}

COPY_STABLE_SECONDS = 1.0
COPY_TIMEOUT_SECONDS = 45.0

# You can change to False if you want to overwrite the CSV each run
APPEND_TO_PRICEBOOK = True


def log(msg: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def safe_mkdir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def wait_for_file_ready(path: Path,
                        stable_seconds: float = COPY_STABLE_SECONDS,
                        timeout_seconds: float = COPY_TIMEOUT_SECONDS) -> None:
    """
    Wait until file size stays constant for stable_seconds.
    Prevents parsing half-copied PDFs.
    """
    start = time.time()
    last_size = -1
    stable_start: Optional[float] = None

    while True:
        if not path.exists():
            time.sleep(0.1)
            if time.time() - start > timeout_seconds:
                raise TimeoutError(f"File never appeared: {path}")
            continue

        size = path.stat().st_size

        if size == last_size and size > 0:
            if stable_start is None:
                stable_start = time.time()
            if time.time() - stable_start >= stable_seconds:
                return
        else:
            stable_start = None

        last_size = size

        if time.time() - start > timeout_seconds:
            raise TimeoutError(f"File did not stabilise in time: {path}")

        time.sleep(0.2)


def import_parser(module_name: str):
    __import__(module_name)
    import sys
    return sys.modules[module_name]


def resolve_parse_fn(parser_module) -> Callable[[str], List[Dict]]:
    for fn_name in ("parse_invoice", "parse", "extract_line_items"):
        fn = getattr(parser_module, fn_name, None)
        if callable(fn):
            return fn
    raise AttributeError(
        f"Parser {parser_module.__name__} must expose one of: "
        f"parse_invoice(path), parse(path), extract_line_items(path)"
    )


def move_file(src: Path, dst_dir: Path) -> Path:
    safe_mkdir(dst_dir)
    dst = dst_dir / src.name

    if dst.exists():
        stem = src.stem
        suffix = src.suffix
        i = 1
        while True:
            candidate = dst_dir / f"{stem} ({i}){suffix}"
            if not candidate.exists():
                dst = candidate
                break
            i += 1

    shutil.move(str(src), str(dst))
    return dst


def process_invoice(pdf_path: Path, supplier: SupplierConfig) -> None:
    root = project_root()

    in_dir = root / "Invoices_In" / supplier.in_dir_name
    processed_dir = root / "Invoices_Processed" / supplier.prefix
    failed_dir = root / "Invoices_Failed" / supplier.prefix

    safe_mkdir(processed_dir)
    safe_mkdir(failed_dir)
    safe_mkdir(root / "Invoices_Out")

    # Only process files from this supplier folder
    try:
        pdf_path.relative_to(in_dir)
    except ValueError:
        return

    log(f"Processing: {pdf_path.name} ({supplier.prefix})")

    try:
        wait_for_file_ready(pdf_path)

        parser_module = import_parser(supplier.parser_module)
        parse_fn = resolve_parse_fn(parser_module)

        rows = parse_fn(str(pdf_path))  # must return list of dicts

        if not rows:
            raise ValueError("Parser returned no line items.")

        # Optional overwrite behaviour
        if not APPEND_TO_PRICEBOOK:
            out_csv = root / "Invoices_Out" / f"fergus_custom_price_book-{supplier.prefix}.csv"
            if out_csv.exists():
                out_csv.unlink()

        csv_path = write_fergus_pricebook_csv(
            wholesaler_prefix=supplier.prefix,
            rows=rows,
            base_dir=root,
            append=APPEND_TO_PRICEBOOK,
        )

        log(f"OK: {pdf_path.name} ({supplier.prefix}) -> {csv_path.name} [{len(rows)} lines]")

        moved = move_file(pdf_path, processed_dir)
        log(f"Moved to processed: {moved.name}")

    except Exception as e:
        err_text = f"{type(e).__name__}: {e}\n\n{traceback.format_exc()}"
        log(f"FAILED: {pdf_path.name} ({supplier.prefix}) - {type(e).__name__}: {e}")

        # Move PDF to failed
        moved_name = None
        try:
            moved = move_file(pdf_path, failed_dir)
            moved_name = moved.name
            log(f"Moved to failed: {moved.name}")
        except Exception:
            log("Also failed to move PDF into failed folder.")
            log(traceback.format_exc())

        # Write error sidecar
        try:
            sidecar_name = pdf_path.stem if moved_name is None else Path(moved_name).stem
            sidecar = failed_dir / f"{sidecar_name} - ERROR.txt"
            sidecar.write_text(err_text, encoding="utf-8")
        except Exception:
            log("Also failed writing error sidecar.")
            log(traceback.format_exc())


class InvoiceHandler(FileSystemEventHandler):
    def __init__(self, supplier: SupplierConfig):
        super().__init__()
        self.supplier = supplier

    def on_created(self, event):
        if event.is_directory:
            return
        path = Path(event.src_path)
        if path.suffix.lower() not in ALLOWED_EXTENSIONS:
            return
        time.sleep(0.2)
        process_invoice(path, self.supplier)

    def on_moved(self, event):
        if event.is_directory:
            return
        path = Path(event.dest_path)
        if path.suffix.lower() not in ALLOWED_EXTENSIONS:
            return
        time.sleep(0.2)
        process_invoice(path, self.supplier)


def ensure_structure() -> None:
    root = project_root()
    safe_mkdir(root / "Invoices_In" / "EE")
    safe_mkdir(root / "Invoices_In" / "GS")
    safe_mkdir(root / "Invoices_Out")
    safe_mkdir(root / "Invoices_Processed" / "EE")
    safe_mkdir(root / "Invoices_Processed" / "GS")
    safe_mkdir(root / "Invoices_Failed" / "EE")
    safe_mkdir(root / "Invoices_Failed" / "GS")
    safe_mkdir(root / "Logs")
    safe_mkdir(root / "templates")


def main() -> None:
    ensure_structure()
    root = project_root()

    log("Starting invoice monitor...")
    log(f"Project root: {root}")

    observers: List[Observer] = []

    try:
        for supplier in SUPPLIERS:
            watch_dir = root / "Invoices_In" / supplier.in_dir_name
            safe_mkdir(watch_dir)

            handler = InvoiceHandler(supplier)
            observer = Observer()
            observer.schedule(handler, str(watch_dir), recursive=False)
            observer.start()
            observers.append(observer)

            log(f"Watching: {watch_dir} ({supplier.prefix})")

        log("Monitor running. Press Ctrl+C to stop.")
        while True:
            time.sleep(1)

    except KeyboardInterrupt:
        log("Stopping monitor (Ctrl+C).")

    finally:
        for obs in observers:
            obs.stop()
        for obs in observers:
            obs.join()
        log("Stopped.")


if __name__ == "__main__":
    main()
