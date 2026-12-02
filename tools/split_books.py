"""Split big PDF books into parts small enough to upload to a chat (about 20 MB each).

Put the PDFs in the project's books folder, then run (from the project folder):
    .venv\\Scripts\\python -m pip install pypdf
    .venv\\Scripts\\python tools\\split_books.py
The parts are written to books\\parts. The books folder is never committed.
"""
import math
import sys
from pathlib import Path

LIMIT_MB = 20.0


def main() -> int:
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError:
        print("pypdf is missing: run  .venv\\Scripts\\python -m pip install pypdf")
        return 1
    root = Path(__file__).resolve().parent.parent / "books"
    pdfs = sorted(root.glob("*.pdf"))
    if not pdfs:
        print(f"No PDF found in {root}. Copy the books there and run again.")
        return 1
    out = root / "parts"
    out.mkdir(exist_ok=True)
    for pdf in pdfs:
        reader = PdfReader(str(pdf))
        n = len(reader.pages)
        mb = pdf.stat().st_size / 1e6
        per = max(1, math.floor(n * LIMIT_MB / max(mb, 1e-6)))
        for k, start in enumerate(range(0, n, per), 1):
            w = PdfWriter()
            for i in range(start, min(start + per, n)):
                w.add_page(reader.pages[i])
            name = out / f"{pdf.stem}_part{k}_p{start + 1}-{min(start + per, n)}.pdf"
            with open(name, "wb") as fh:
                w.write(fh)
            print(f"{name.name}: {name.stat().st_size / 1e6:.1f} MB")
    print(f"Done. Upload the files in {out}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
