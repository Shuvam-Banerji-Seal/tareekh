"""Generate a diagram with OpenAI gpt-image-2 and save it into paper/figs/.

Raster art in a paper is a risk: image models garble small text, and a figure a
reviewer cannot read is worse than no figure. So this is used only for the
conceptual pipeline illustration, the labels are kept few and short, and the
result is checked by eye before it goes in. Data figures are vector
(scripts/a06_figures.py) and always will be.

Usage: python3 gen_diagram.py <name> [--size 1536x1024]
Reads OPENAI_API_KEY from the repository .env (gitignored).
"""

import argparse
import base64
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
OUT = os.path.join(HERE, "..", "figs", "src")

PROMPTS = {
 # Wide, for a two-column figure*.
 "pipeline": """Flat vector technical illustration for an academic paper. Pure white
background. Thin dark charcoal strokes about 2px. Restrained palette: muted
teal fill (#dbe9ef) with deep teal outline (#00658a), one rust accent (#c1440e)
used sparingly, light grey (#f2f2f2) for secondary boxes. No gradients, no
shadows, no 3D, no photographs, no people, no decorative icons, no logos.

TYPOGRAPHY AND SPACING ARE THE PRIORITY. Clean geometric sans-serif. Every label
sits fully inside its own box or in clear white space beside it. No text touches,
crosses or overlaps any arrow, line, brace or box edge. Leave at least one line
of white space between any label and any stroke. Labels are large and set
horizontally. Spell every label exactly as written and add no text that is not
specified.

A wide horizontal process diagram with a strong left-to-right reading order.

Four large rounded rectangles in a row, evenly spaced, joined by short thick
charcoal arrows that sit in the gaps between boxes and touch no text. Each box
has a bold heading inside its top edge and a vertical stack of three or four
smaller white sub-boxes below the heading:

Box 1 heading "COLLECT", sub-boxes "Direct scrape", "Wayback CDX",
"Common Crawl", "RSS".
Box 2 heading "AUDIT", sub-boxes "Title-normalised hash", "URL host resolution",
"Document identity".
Box 3 heading "LINK", sub-boxes "Politicians", "Parties", "Places", "Events".
Box 4 heading "RELEASE", sub-boxes "SQLite", "JSONL", "Datasheet".

Below box 2 only, two short vertical arrows descend into two small rounded
rectangles set well apart from each other and well below the row: a rust-outlined
one labelled "EXCLUDED" and a grey one labelled "DUPLICATES". Each arrow is
entirely clear of the labels.""",

 # Tall and narrow, for a single-column figure.
 "hashing": """Flat vector technical illustration for an academic paper. Pure white
background. Thin dark charcoal strokes about 2px. Restrained palette: muted
teal fill (#dbe9ef) with deep teal outline (#00658a), one rust accent (#c1440e)
used sparingly, light grey (#f2f2f2) for secondary boxes. No gradients, no
shadows, no 3D, no photographs, no people, no decorative icons, no logos.

TYPOGRAPHY AND SPACING ARE THE PRIORITY. Clean geometric sans-serif. Every label
sits fully inside its own box or in clear white space beside it. No text touches,
crosses or overlaps any arrow, line, brace or box edge. Leave at least one line
of white space between any label and any stroke. Labels are large and set
horizontally. Spell every label exactly as written and add no text that is not
specified.

A tall narrow explanatory schematic in three stacked rows, each row separated by
a thin full-width horizontal rule, with a small bold heading on the left of each
row and the drawing on the right.

Row 1, heading "NORMALISE": on the left a document drawn as a rounded rectangle
containing one thick dark bar at the top and three thin grey lines below. A short
rust arrow points right to an identical rectangle with the dark bar gone. A
single caption in clear space beneath the row reads "hash the body, not the
title".

Row 2, heading "ONE DOCUMENT": three small document rectangles in a horizontal
row, all with identical teal bodies, with a single wide brace below them that
gathers all three and points down to one teal rounded label reading
"same article id". Beneath, in clear space, the caption "repeated capture".

Row 3, heading "THREE DOCUMENTS": three small document rectangles in a horizontal
row, all with identical teal bodies, each with its own short line dropping to its
own rust circle, the three circles labelled "id 1", "id 2" and "id 3". Beneath,
in clear space, the caption "extraction failure".""",

 # Single column, for the measurement-protocol section.
 "panel": """Flat vector technical illustration for an academic paper. Pure white
background. Thin dark charcoal strokes about 2px. Restrained palette: muted
teal fill (#dbe9ef) with deep teal outline (#00658a), one rust accent (#c1440e)
used sparingly, light grey (#f2f2f2) for secondary boxes. No gradients, no
shadows, no 3D, no photographs, no people, no decorative icons, no logos.

TYPOGRAPHY AND SPACING ARE THE PRIORITY. Clean geometric sans-serif. Every label
sits fully inside its own box or in clear white space beside it. No text touches,
crosses or overlaps any arrow, line, brace or box edge. Leave at least one line
of white space between any label and any stroke. Labels are large and set
horizontally. Spell every label exactly as written and add no text that is not
specified.

A schematic explaining why a rate is used instead of a count, in two halves
separated by a thick vertical rule, each half with a bold heading at the top.

Left half, heading "COUNT": a grid of five columns of small squares of very
unequal height, the tallest column about eight squares and the shortest one
square, sitting on a horizontal baseline. Below the baseline a single rust label
reads "measures the crawl".

Right half, heading "RATE": the same five columns, but each column is now the
same height and is drawn as a tall outlined rectangle partly filled from the
bottom in teal to a different level. Below the baseline a single teal label
reads "measures the press".

Above both halves, one short line of centred text reading
"one outlet-year cell per column".""",

 "quality": """Flat vector technical illustration for an academic paper. Pure white
background. Thin dark charcoal strokes about 2px. Restrained palette: muted
teal fill (#dbe9ef) with deep teal outline (#00658a), one rust accent (#c1440e)
used sparingly, light grey (#f2f2f2) for secondary boxes. No gradients, no
shadows, no 3D, no photographs, no people, no decorative icons, no logos.

TYPOGRAPHY AND SPACING ARE THE PRIORITY. Clean geometric sans-serif. Every label
sits fully inside its own box or in clear white space beside it. No text touches,
crosses or overlaps any arrow, line, brace or box edge. Leave at least one line
of white space between any label and any stroke. Labels are large and set
horizontally. Spell every label exactly as written and add no text that is not
specified.

A taxonomy diagram with generous vertical spacing.

At the top centre, one wide teal rounded rectangle labelled "COLLECTED ROWS".
Two arrows descend and diverge to two rounded rectangles placed far apart: a
teal one on the left labelled "ARTICLES" and a rust-outlined one on the right
labelled "NOT ARTICLES".

Below "ARTICLES", two small teal rounded rectangles side by side, each joined by
its own short vertical line, labelled "Distinct stories" and "Repeated captures".

Below "NOT ARTICLES", six small grey rounded rectangles in two columns of three,
each joined to a single vertical spine by its own short horizontal line, labelled
exactly: "Generated decoy pages", "Section fronts", "Shared boilerplate",
"Non-news hosts", "Author biography pages", "Archive crawl notices".""",
}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", choices=sorted(PROMPTS))
    ap.add_argument("--size", default="1536x1024")
    ap.add_argument("--quality", default="high")
    args = ap.parse_args()

    key = None
    envf = os.path.join(ROOT, ".env")
    if os.path.exists(envf):
        for line in open(envf):
            if line.startswith("OPENAI_API_KEY="):
                key = line.split("=", 1)[1].strip()
    key = key or os.environ.get("OPENAI_API_KEY")
    if not key:
        sys.exit("no OPENAI_API_KEY in .env or environment")

    body = json.dumps({
        "model": "gpt-image-2",
        "prompt": PROMPTS[args.name],
        "size": args.size,
        "quality": args.quality,
        "n": 1,
    }).encode()
    req = urllib.request.Request(
        "https://api.openai.com/v1/images/generations", data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        data = json.load(r)

    os.makedirs(OUT, exist_ok=True)
    item = data["data"][0]
    path = os.path.join(OUT, f"{args.name}.png")
    if item.get("b64_json"):
        open(path, "wb").write(base64.b64decode(item["b64_json"]))
    else:
        urllib.request.urlretrieve(item["url"], path)
    print("wrote", os.path.relpath(path, ROOT), os.path.getsize(path), "bytes")


if __name__ == "__main__":
    main()
