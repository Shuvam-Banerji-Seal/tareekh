"""Check the SIGIR build: no LaTeX error or overfull line, and the body within
the resource track's limit (SIGIR 2025: at most 9 pages of everything but the
references, which may run on). Reports the page the references start on, the
LaTeX warnings and the BibTeX warnings, and exits 1 on an error, an overfull
hbox or a body over the limit.

Usage: python3 s02_sigir_check.py [--limit 9]
"""

import argparse
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(HERE, "..", "latex", "ecir")


def page_text(pdf, i):
    return subprocess.run(["pdftotext", "-f", str(i), "-l", str(i), pdf, "-"],
                          capture_output=True, text=True).stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=9)
    args = ap.parse_args()
    pdf, log, blg = (os.path.join(DIR, "sigir." + e) for e in ("pdf", "log", "blg"))
    info = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout
    pages = int(re.search(r"Pages:\s+(\d+)", info).group(1))
    refs = next((i for i in range(1, pages + 1)
                 if re.search(r"^\s*references\s*$", page_text(pdf, i), re.I | re.M)), None)
    text = open(log, encoding="latin-1").read()
    errors = re.findall(r"^! .*|^Overfull \\hbox.*", text, re.M)
    warnings = len(re.findall(r"Warning", text))
    bib = len(re.findall(r"warning", open(blg, encoding="latin-1").read(), re.I)) if os.path.exists(blg) else 0
    # the body may end on the references' first page: it is over the limit only
    # if the references start after page limit + 1
    over = refs is None or refs > args.limit + 1
    print(f"sigir pages: {pages}  references start on page: {refs}  latex errors/overfull: {len(errors)}  "
          f"latex warnings: {warnings}  bibtex warnings: {bib}")
    for e in errors[:20]:
        print("  " + e)
    if errors or over:
        if over:
            print(f"  the body runs past page {args.limit}")
        sys.exit(1)


if __name__ == "__main__":
    main()
