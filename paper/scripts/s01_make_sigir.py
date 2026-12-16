"""Write the SIGIR (ACM sigconf) version of the paper from the ECIR (LNCS) one.

The body text, macros (numbers.tex), figures and bibliography are shared: this
script swaps only what the two classes do differently.

  - preamble: acmart sigconf in review mode (natbib); acmart loads hyperref and
    microtype itself, so the LNCS preamble's copies are dropped
  - front matter: ACM authors and affiliations; abstract and keywords before
    \\maketitle; no ACM reference block or copyright notice while in review
  - floats: every figure and table spans both columns (figure*, table*), since
    the LNCS ones are sized to \\textwidth, which in sigconf is the full page
  - bibliography: ACM-Reference-Format

It was run once, on 5 November 2026, to start the SIGIR version; from then on
latex/ecir/sigir.tex is edited directly. Run it again only to start over
(it refuses to overwrite sigir.tex without --force).

Usage: python3 s01_make_sigir.py [--force]
"""

import argparse
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "latex", "ecir", "ecir.tex")
OUT = os.path.join(HERE, "..", "latex", "ecir", "sigir.tex")

PREAMBLE = r"""\documentclass[sigconf,natbib=true,review]{acmart}
% SIGIR resource paper, ACM sigconf (review mode: line numbers). Generated from
% ecir.tex by scripts/s01_make_sigir.py on 5 November 2026; edited directly since.
% No ACM reference block or copyright notice while under review.
\settopmatter{printacmref=false}
\setcopyright{none}
\renewcommand\footnotetextcopyrightpermission[1]{}
\acmConference[SIGIR '27]{The 50th International ACM SIGIR Conference on Research and Development in Information Retrieval}{July 19--24, 2027}{San Jose, CA, USA}
\usepackage{booktabs}
\usepackage{tabularx}
\usepackage{multirow}
\usepackage{xcolor}
\usepackage{tikz}
\usetikzlibrary{arrows.meta,matrix,calc,positioning}
% the figures' palette: blue for systems, aqua for labels, as in Fig. 1
\definecolor{indbblue}{HTML}{2A78D6}
\definecolor{indbaqua}{HTML}{1BAF7A}
\definecolor{indbink}{HTML}{52514E}
% Identifiers such as exclusion_reason break like URLs rather than overflowing.
\DeclareUrlCommand\idt{\urlstyle{tt}}
% Every derived number in this paper is a macro generated from the database by
% scripts/e01_ecir_profile.py and scripts/e02_ecir_macros.py; see `make sigir`.
\input{numbers}
\renewcommand{\topfraction}{0.9}
\renewcommand{\textfraction}{0.08}
\renewcommand{\floatpagefraction}{0.85}
\setcounter{topnumber}{3}
\newcommand{\Res}{INDB}
% Work not yet done is marked in the draft, never written as if it were.
\newcommand{\pending}[1]{\textcolor{red}{\textit{[#1]}}}

\begin{document}

\title{\Res{}: Three Decades of the Indian English-Language Press, Dated and Audited for Temporal Retrieval}

\author{Shuvam Banerji Seal}
\affiliation{%
  \institution{Indian Institute of Science Education and Research Kolkata}
  \city{Kolkata}
  \country{India}}
\author{Gautam Singh}
\affiliation{%
  \institution{Indian Institute of Science Education and Research Kolkata}
  \city{Kolkata}
  \country{India}}
\author{Youktik Sajjan}
\affiliation{%
  \institution{Indian Institute of Science Education and Research Kolkata}
  \city{Kolkata}
  \country{India}}
% \author{Dwaipayan Roy}
% \affiliation{\institution{Indian Institute of Science Education and Research Kolkata}\city{Kolkata}\country{India}}
\renewcommand{\shortauthors}{Banerji Seal et al.}

"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    if os.path.exists(OUT) and not args.force:
        raise SystemExit(f"{os.path.relpath(OUT)} exists: it is edited directly now (--force to start over)")
    src = open(SRC, encoding="utf-8").read()
    # the abstract and keywords, which LNCS sets after \maketitle
    ab = re.search(r"\\begin\{abstract\}(.*?)\\keywords\{(.*?)\}\s*\\end\{abstract\}", src, re.S)
    abstract, keywords = ab.group(1).strip(), ab.group(2)
    keywords = ", ".join(k.strip() for k in re.sub(r"%[^\n]*", "", keywords).split("\\and") if k.strip())
    keywords = re.sub(r"\s+", " ", keywords)
    body = src[ab.end():]
    body = body[:body.index("\\bibliographystyle{splncs04}")]
    # floats sized to the LNCS text width span both columns here
    body = re.sub(r"\\begin\{(figure|table)\}\[[^\]]*\]", lambda m: f"\\begin{{{m.group(1)}*}}[!t]", body)
    body = re.sub(r"\\end\{(figure|table)\}", lambda m: f"\\end{{{m.group(1)}*}}", body)
    out = (PREAMBLE + "\\begin{abstract}\n" + abstract + "\n\\end{abstract}\n\n"
           + "\\keywords{" + keywords + "}\n\n\\maketitle\n" + body
           + "\\bibliographystyle{ACM-Reference-Format}\n\\bibliography{references}\n\n\\end{document}\n")
    open(OUT, "w", encoding="utf-8").write(out)
    print(f"wrote {os.path.relpath(OUT)}: keywords: {keywords}")


if __name__ == "__main__":
    main()
