## What It Does
1. Monitors an **input folder** for new PDF invoices.
2. Detects which wholesaler the invoice belongs to (e.g., EE / GS).
3. Parses the PDF into structured line items.
4. Writes the output to an **output folder** in the required import format.
5. Moves the processed PDF to an **archive folder** (and optionally saves failures to an error folder).
6. Logs success/failure so you can see what happened.

## Folder Structure
The application expects a consistent folder layout (you can place it anywhere on the PC; these are typical examples):
