"""Push the corpus counts from the analysis JSON into the prose documents.

The paper cannot drift, because it quotes only macros. The README, the dataset
card and the datasheet are prose and can, and did: the repository described a
464,289-article corpus for months after that number stopped being true.

This rewrites the count-bearing numbers in those three files from
data/corpus_profile.json. It matches on magnitude (a comma-grouped number in the
right range) rather than on the exact previous value, so it keeps working as the
corpus grows, and it reports every substitution so a surprising one is visible
rather than silent.
"""

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
PROFILE = os.path.join(HERE, "..", "data", "corpus_profile.json")

DOCS = [
    os.path.join(ROOT, "README.md"),
    os.path.join(ROOT, "data", "exports", "README.md"),
    os.path.join(HERE, "..", "docs", "datasheet.md"),
]


def main():
    P = json.load(open(PROFILE))
    ex = P["exclusion_reasons"]

    def n(v):
        return f"{v:,}"

    # (what it is, pattern that matches only this quantity, new text)
    rules = [
        ("distinct stories",   r"\b41[0-9],\d{3}\b",  n(P["stories"])),
        ("usable captures",    r"\b45[0-9],\d{3}\b",  n(P["captures_usable"])),
        ("rows collected",     r"\b47[0-9],\d{3}\b",  n(P["rows_total"])),
        ("rows excluded",      r"\b2[01],\d{3}\b",    n(P["rows_excluded"])),
        ("duplicate captures", r"\b3[45],\d{3}\b",    n(P["duplicate_captures"])),
        ("junk_first_pass",    r"(?<=\| )8,\d{3}(?= \|)",  n(ex.get("junk_first_pass", 0))),
        ("cloudflare",         r"\b6,0\d{2}\b",       n(ex.get("cloudflare_labyrinth", 0))),
        ("section_or_index",   r"(?<=\| )2,3\d{2}(?= \|)", n(ex.get("section_or_index", 0))),
        ("shared_boilerplate", r"(?<=\| )1,9\d{2}(?= \|)", n(ex.get("shared_boilerplate", 0))),
        ("non_news_source",    r"(?<=\| )1,3\d{2}(?= \|)", n(ex.get("non_news_source", 0))),
        ("story-politician",   r"\b169,\d{3}\b",      n(P["article_politician_links"])),
        ("story-entity",       r"\b8[67][0-9],\d{3}\b", n(P["article_entity_links"])),
        ("story-event",        r"\b26,\d{3}\b",       n(P["article_topic_links"])),
    ]

    changed = 0
    for path in DOCS:
        if not os.path.exists(path):
            print(f"  missing, skipped: {path}", file=sys.stderr)
            continue
        text = original = open(path).read()
        hits = []
        for label, pattern, value in rules:
            text, k = re.subn(pattern, value, text)
            if k:
                hits.append(f"{label}={value}({k})")
        if text != original:
            open(path, "w").write(text)
            changed += 1
        print(f"{os.path.relpath(path, ROOT):32s} {' '.join(hits) if hits else '(no change)'}")
    print(f"\n{changed} document(s) rewritten from {os.path.relpath(PROFILE, ROOT)}")


if __name__ == "__main__":
    main()
