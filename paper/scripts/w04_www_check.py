"""Gate for the WWW paper build: fail unless latex/www/www-main.pdf is a clean
submission. Checks:
  - at most 4 pages, references included (WWW '27 resource track);
  - no LaTeX error, no overfull box, no undefined reference or citation;
  - no BibTeX warning or error;
  - every macro in the text is defined (no 'Undefined control sequence');
  - no leftover draft markers (\\pending, \\hl, TODO, ??).
Prints what it found and exits 1 on any failure.
"""

import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WWW = os.path.join(HERE, "..", "latex", "www")
LOG, BLG, PDF = (os.path.join(WWW, f"www-main.{e}") for e in ("log", "blg", "pdf"))
SRC = os.path.join(WWW, "WWW-27-resource")      # the co-authors' layout: www-main.tex and its sections
TEX = os.path.join(SRC, "www-main.tex")
MAX_PAGES = 4


def main():
    bad = []
    log = open(LOG, encoding="latin-1").read()
    pages = int(re.search(r"Pages:\s+(\d+)", subprocess.run(
        ["pdfinfo", PDF], capture_output=True, text=True).stdout).group(1))
    if pages > MAX_PAGES:
        bad.append(f"{pages} pages (limit {MAX_PAGES}, references included)")
    for pat, what in ((r"^! ", "LaTeX error"), (r"Overfull \\[hv]box", "overfull box"),
                      (r"Reference `[^']*' on page \d+ undefined", "undefined reference"),
                      (r"Citation `[^']*' on page \d+ undefined", "undefined citation"),
                      (r"Undefined control sequence", "undefined macro"),
                      (r"There were undefined references", "undefined references"),
                      (r"Label\(s\) may have changed", "labels changed (rerun)"),
                      (r"Class acmart Warning", "acmart template warning")):
        hits = re.findall(pat, log, flags=re.M)
        if hits:
            bad.append(f"{len(hits)} x {what}")
    under = len(re.findall(r"Underfull \\[hv]box", log))
    if os.path.exists(BLG):
        blg = open(BLG, encoding="latin-1").read()
        warns = re.findall(r"^Warning--.*$", blg, flags=re.M)
        errs = re.findall(r"error message", blg)
        if warns or errs:
            bad.append(f"{len(warns)} BibTeX warnings, {len(errs)} errors: " + "; ".join(warns[:6]))
    tex = open(TEX, encoding="utf-8").read()
    body = tex.split("\\begin{document}", 1)[1] + "".join(
        open(os.path.join(SRC, f), encoding="utf-8").read() for f in sorted(os.listdir(SRC))
        if f.endswith(".tex") and f != "www-main.tex")
    body = re.sub(r"(?m)^\s*%.*$", "", body)
    for pat, what in ((r"\\pending\{", "\\pending marker"), (r"\\hl\{", "\\hl highlight"),
                      (r"\bTODO\b|\bFIXME\b|\bXXX\b(?!X)", "TODO marker"), (r"\\cite\{\?\}", "\\cite{?}"),
                      (r"(?<![\w{])\?\?(?![\w}])", "?? placeholder")):
        if re.search(pat, body):
            bad.append(what)
    m = re.search(r"\\newcommand\{\\RelZstGB\}\{([0-9.]+)\}", tex)
    if m and float(m.group(1)) < 0.1:
        bad.append(f"release size {m.group(1)} GB is implausible (profiled mid-compression?)")
    print(f"www-main.pdf: {pages} pages; underfull boxes: {under}")
    if bad:
        print("FAIL:\n  " + "\n  ".join(bad))
        sys.exit(1)
    print("OK: clean build")


if __name__ == "__main__":
    main()
