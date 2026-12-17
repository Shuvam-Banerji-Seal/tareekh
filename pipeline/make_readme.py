"""Render the public repository's README.md from docs/www/README.template.md.

Placeholders {Name} take the paper's macro values (paper/latex/ecir/numbers.tex),
the release file's profile (paper/data/www_release.json) and the independent
check (paper/data/www_independent_check.json), so the README never states a
number the analysis did not produce.

  python pipeline/make_readme.py [OUT]     (default: README.md)
"""

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "README.md")
    s = open(os.path.join(ROOT, "paper/latex/ecir/numbers.tex"), encoding="utf-8").read()
    M = {}
    for m in re.finditer(r"\\newcommand\{\\([A-Za-z]+)\}\{", s):
        i, depth, j = m.end(), 1, m.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(s[j], 0)
            j += 1
        M[m.group(1)] = s[i:j - 1].replace("{,}", ",")
    p = json.load(open(os.path.join(ROOT, "paper/data/www_release.json")))
    chk = json.load(open(os.path.join(ROOT, "paper/data/www_independent_check.json")))
    M.update({"RelZstMB": f"{p['zst_bytes'] / 1e6:,.0f}", "RelSqliteGB": f"{p['sqlite_bytes'] / 1e9:.2f}",
              "NVerified": str(sum(1 for r in chk if r["ok"] is True))})
    # the paper's own numbers block (w03): release, drift and assessor-robustness macros
    www = open(os.path.join(ROOT, "paper/latex/www/WWW-27-resource/www-main.tex"), encoding="utf-8").read()
    for name, val in re.findall(r"\\newcommand\{\\(Rel[A-Za-z]+)\}\{(.*)\}\s*$", www, re.M):
        M.setdefault(name, val.replace("{,}", ",").replace("\\%", "%").replace("$p<0.001$", "p < 0.001")
                     .replace("$p=", "p = ").replace("$", ""))
    t = open(os.path.join(ROOT, "docs/www/README.template.md"), encoding="utf-8").read()
    missing = sorted(set(re.findall(r"\{([A-Za-z]+)\}", t)) - set(M))
    # BibTeX braces such as {{TAREEKH}} are not placeholders
    missing = [k for k in missing if k not in ("TAREEKH",)]
    if missing:
        sys.exit(f"README placeholders without a value: {missing}")
    r = re.sub(r"(?<!\{)\{([A-Za-z]+)\}(?!\})", lambda m: M.get(m.group(1), m.group(0)), t)
    open(out, "w", encoding="utf-8").write(r)
    print("wrote", out)


if __name__ == "__main__":
    main()
