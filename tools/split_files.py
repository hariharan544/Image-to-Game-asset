"""Cut big files (3D models, videos) into parts small enough to upload to a chat.

Put the files in the project's share folder, then run (from the project folder):
    .venv\\Scripts\\python tools\\split_files.py
Parts of at most 20 MB go to share\\parts as <name>.part01, <name>.part02, ...; files that are
already small are copied as they are. Upload every file from share\\parts. The share folder is
never committed. (The parts are joined again on the other side by putting them back in order.)
"""
import shutil
import sys
from pathlib import Path

LIMIT = 20 * 1000 * 1000


def main() -> int:
    root = Path(__file__).resolve().parent.parent / "share"
    files = sorted(p for p in root.glob("*") if p.is_file())
    if not files:
        print(f"No file found in {root}. Copy the files there and run again.")
        return 1
    out = root / "parts"
    out.mkdir(exist_ok=True)
    for f in files:
        for old in out.glob(f"{f.name}*"):
            old.unlink()
        size = f.stat().st_size
        if size <= LIMIT:
            shutil.copy2(f, out / f.name)
            print(f"{f.name}: {size / 1e6:.1f} MB (as it is)")
            continue
        with open(f, "rb") as src:
            k = 0
            while True:
                chunk = src.read(LIMIT)
                if not chunk:
                    break
                k += 1
                (out / f"{f.name}.part{k:02d}").write_bytes(chunk)
        print(f"{f.name}: {size / 1e6:.1f} MB in {k} parts")
    print(f"Done. Upload the files in {out} (at most five per message).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
