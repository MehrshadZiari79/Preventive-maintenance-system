"""
Gela PM System - what makes the installed program big (READ ONLY)
================================================================

    python build_size_report.py            (after release.bat or build_release_qt.bat)

Lists the size of dist\\PM_System, the 30 largest files and the largest
packages, and points out libraries known to be much bigger than needed
(for example Intel MKL, which Anaconda's numpy brings along: hundreds of MB
that this program does not use).  Nothing is changed.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist" / "PM_System"

KNOWN_HEAVY = {
    "mkl_": "Intel MKL (from Anaconda numpy). A numpy installed with pip uses "
            "OpenBLAS (about 30 MB) instead.",
    "libiomp": "Intel OpenMP runtime (comes with MKL).",
    "tbb": "Intel TBB (comes with MKL).",
    "icu": "ICU Unicode data (often pulled in by Anaconda's Qt/other packages).",
    "qt": "Qt GUI libraries - not used by this Tkinter program.",
    "libcrypto": "OpenSSL - small, needed by Python itself.",
}


def human(size: int) -> str:
    return f"{size / 1024 / 1024:,.1f} MB"


def main() -> int:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else DIST
    if not folder.exists():
        print(f"{folder} not found - run build_release_qt.bat first.")
        return 1
    files = [p for p in folder.rglob("*") if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    print(f"{folder}: {len(files):,} files, {human(total)}")

    print("\n30 largest files:")
    for p in sorted(files, key=lambda p: p.stat().st_size, reverse=True)[:30]:
        print(f"  {human(p.stat().st_size):>10}  {p.relative_to(folder)}")

    groups: dict[str, int] = defaultdict(int)
    for p in files:
        rel = p.relative_to(folder).parts
        key = rel[1] if len(rel) > 2 and rel[0] == "_internal" else rel[0]
        groups[key] += p.stat().st_size
    print("\nLargest folders / packages:")
    for name, size in sorted(groups.items(), key=lambda kv: kv[1], reverse=True)[:20]:
        print(f"  {human(size):>10}  {name}")

    print("\nKnown heavy libraries found:")
    found = False
    for marker, why in KNOWN_HEAVY.items():
        hits = [p for p in files if p.name.lower().startswith(marker) or f"\\{marker}" in str(p).lower()]
        if hits:
            found = True
            print(f"  {marker}*: {len(hits)} file(s), {human(sum(p.stat().st_size for p in hits))} - {why}")
    if not found:
        print("  none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
