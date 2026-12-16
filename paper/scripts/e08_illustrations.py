"""Illustrations for the ECIR paper, drawn by OpenAI gpt-image-2 from the
authors' specification.

Springer Nature permits AI-generated visual content only when it is derived
from author-developed content, disclosed with the model and purpose in its
caption, and covered by the manuscript's AI declaration; opaque or decorative
generated imagery is not permitted. So each prompt below is a precise
specification of the authors' own pipeline, every label in the output is
checked by eye against it before the image is used, and the caption says how
it was made. Numbers are never drawn into an illustration: they change with
the collection and live in the text, from the database.

Usage: python3 e08_illustrations.py <name> [--size 1536x1024] [--quality high]
Reads OPENAI_API_KEY from the repository .env (gitignored). Writes
latex/ecir/ill_<name>.png. Costs money; the PNGs are committed.
"""

import argparse
import base64
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
OUT = os.path.join(HERE, "..", "latex", "ecir")

STYLE = """Flat vector technical illustration for a computer-science conference paper,
printed small, so it must stay legible at 12 cm wide. Pure white background.
Thin dark charcoal strokes about 2 px. Restrained palette only: blue #2a78d6 for
the archive route and its arrows, orange #eb6834 for the publisher route and its
arrows, aqua #1baf7a for the verified collection and tasks, light grey #f1f1ef
fills for neutral boxes, charcoal #2b2b2b text. No gradients, no shadows, no 3D,
no photographs, no people, no logos, no decorative icons, no clip art.

TYPOGRAPHY IS THE PRIORITY. One clean geometric sans-serif font, large, set
horizontally. Every label sits fully inside its own box with generous padding.
No text touches or crosses any arrow, line or box edge. Spell every label
exactly as written below, in the case shown, and add no other words, numbers,
captions, titles or legends anywhere in the image."""

PROMPTS = {
 "overview": STYLE + """

LAYOUT: a left-to-right flow in five columns of equal width with generous white
space between columns, joined by short thick arrows in the gaps.

COLUMN 1, two stacked rounded boxes, one above the other, with a clear gap:
 - Upper box, blue outline, bold heading "Web archive", below it three small
   white pills stacked vertically: "CDX index", "Era URL patterns",
   "Archived capture".
 - Lower box, orange outline, bold heading "Publisher sitemaps", below it two
   small white pills stacked vertically: "Daily / monthly filing",
   "Same-page check".
A blue arrow leaves the upper box and an orange arrow leaves the lower box; both
point right and converge on column 2.

COLUMN 2, one grey rounded box, bold heading "Page to story", with three small
white pills stacked vertically: "Extract text", "Quality gates",
"Headline repair".

COLUMN 3, one grey rounded box shaped as a vertical ladder, bold heading
"Date evidence", containing four rungs stacked top to bottom, each a white pill
with a small number in a circle at its left: "1  URL date", "2  Sitemap filing",
"3  Printed dateline", "4  Metadata, not 1 January". Below the four rungs, a
fifth pill in dashed outline: "else undated".

COLUMN 4, one grey rounded box, bold heading "Verify", with three small white
pills stacked vertically: "Exclude with reason", "Repair, keep old value",
"Provenance log".

COLUMN 5, one aqua-outlined rounded box, bold heading "INDB", with three small
white pills stacked vertically: "Document dating", "Temporal retrieval",
"Wire attribution".

All arrows are thick, short, and lie entirely in the white gaps between
columns.""",

 "segmentation": STYLE + """

TWO PANELS side by side, separated by a thin vertical grey rule, each with a
small bold heading above it.

LEFT PANEL heading "Split at datelines". It shows one tall newspaper section
page as a grey rectangle containing three stacked stories. Each story is drawn
as: a bold headline bar, a short thin dateline bar, and four thin grey text
lines. Three horizontal orange dashed cut lines cross the page, each placed
exactly at a dateline bar rather than between stories, so that each cut piece
holds the end of one story plus the headline bar of the next. To the right of
the page, three small orange-outlined boxes labelled "row 1", "row 2", "row 3",
each joined by a thin orange arrow to one cut piece.

RIGHT PANEL heading "Split at anchors". The same page and the same three
stories. Three horizontal blue solid cut lines cross the page, each placed
exactly between two stories, above each headline bar. To the right of the page,
three small blue-outlined boxes labelled "story 1", "story 2", "story 3", each
joined by a thin blue arrow to one whole story.""",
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
    body = json.dumps({"model": "gpt-image-2", "prompt": PROMPTS[args.name],
                       "size": args.size, "quality": args.quality, "n": 1}).encode()
    req = urllib.request.Request("https://api.openai.com/v1/images/generations", data=body,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        data = json.load(r)
    item = data["data"][0]
    path = os.path.join(OUT, f"ill_{args.name}.png")
    if item.get("b64_json"):
        open(path, "wb").write(base64.b64decode(item["b64_json"]))
    else:
        urllib.request.urlretrieve(item["url"], path)
    print("wrote", os.path.relpath(path, ROOT), os.path.getsize(path), "bytes")


if __name__ == "__main__":
    main()
