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
        for old in out.glob(f"{pdf.stem}_part*.pdf"):      # (parts from an earlier run)
            old.unlink()
        mb = pdf.stat().st_size / 1e6
        per = max(1, math.floor(n * LIMIT_MB / max(mb, 1e-6)))
        spans = [(s, min(s + per, n)) for s in range(0, n, per)]
        written = []
        while spans:
            a, b = spans.pop(0)
            w = PdfWriter()
            for i in range(a, b):
                w.add_page(reader.pages[i])
            name = out / f"{pdf.stem}_p{a + 1:03d}-{b:03d}.pdf"
            with open(name, "wb") as fh:
                w.write(fh)
            size = name.stat().st_size / 1e6
            if size > LIMIT_MB and b - a > 1:     # pages differ in size: halve a part that is too big
                name.unlink()
                mid = (a + b) // 2
                spans[:0] = [(a, mid), (mid, b)]
                continue
            written.append((name.name, size))
        for nm, size in sorted(written):
            print(f"{nm}: {size:.1f} MB")
    print(f"Done. Upload the files in {out}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
