"""Label each story's desk (national, business, opinion...) from its URL path.

On 2 October 2026, 349,183 of 419,199 stories (83%) carried no section, which
made section-level analysis unsupported for most of the corpus. Outlets almost
always encode the desk in the path, though not in the same position:
indianexpress.com/article/cities/..., aninews.in/news/national/...,
thehindu.com/todays-paper/tp-national/..., and The Tribune's pre-2010 pages are
named for the desk (nation.htm, haryana.htm, edit.htm).

The rule is deliberately conservative. Path segments are read left to right,
segments that carry no desk ("article", "news", "stories", a date) are skipped,
and the first remaining segment that appears in SYNONYMS decides the label. A
path with no recognised segment is left NULL rather than guessed, so a missing
section still means "unknown". Only rows with no section are touched, and each
label records the raw token and rule in provenance so the mapping can be
revised and re-run.

The vocabulary is small on purpose: it is a facet for filtering and for
classification baselines, and the raw path stays in canonical_url for anyone
who needs finer desks.
"""

import argparse
import collections
import datetime
import json
import logging
import re
import sqlite3
import urllib.parse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                    force=True)
logger = logging.getLogger("infer_sections")

DB_PATH = "data/news.db"
RULE = "infer_sections/1"

SYNONYMS = {
    "national": ["india", "nation", "national", "india-news", "india-others", "top-news",
                 "nationalnews", "tp-national", "front-page", "frontpage"],
    "world": ["world", "international", "world-news", "tp-international", "us", "pakistan",
              "south-asia", "world-asia", "nri", "abroad"],
    "business": ["business", "biz", "economy", "money", "finance", "markets", "companies",
                 "industry", "small-biz", "wealth", "personal-finance", "banking",
                 "tp-business", "india-business", "business-news", "economy-policy"],
    "sports": ["sport", "sports", "cricket", "football", "tennis", "hockey", "nfl", "nba",
               "nhl", "athletics", "olympics", "tp-sports", "sport-news"],
    "opinion": ["opinion", "edit", "editorial", "editorials", "columns", "column",
                "commentary", "blogs", "op-ed", "oped", "letters", "cartoon", "tp-opinion",
                "lead", "interview", "interviews", "analysis"],
    "cities": ["city", "cities", "delhi", "mumbai", "kolkata", "chennai", "bangalore",
               "bengaluru", "hyderabad", "pune", "chandigarh", "lucknow", "ahmedabad",
               "jaipur", "patna", "bhopal", "ludhiana", "amritsar", "tp-national-tp-andhra-pradesh"],
    "states": ["states", "haryana", "himachal", "punjab", "j&k", "jammu-kashmir",
               "jammu-and-kashmir", "region", "regional", "kerala", "karnataka",
               "tamil-nadu", "andhra-pradesh", "telangana", "west-bengal", "uttar-pradesh",
               "bihar", "odisha", "assam", "gujarat", "maharashtra", "rajasthan",
               "madhya-pradesh", "tp-states"],
    "politics": ["politics", "political-pulse", "politics-and-nation", "government", "elections", "election",
                 "assembly-elections", "lok-sabha-elections", "polls"],
    "entertainment": ["entertainment", "movies", "bollywood", "tv", "etimes", "music",
                      "celebrities", "cinema", "movie-reviews", "tp-features-tp-cinemaplus"],
    "technology": ["technology", "tech", "tech-news", "gadgets", "tech-and-auto", "gadgets-news"],
    "science": ["sci-tech", "science", "science-news", "space"],
    "environment": ["environment", "climate-change", "energy-and-environment"],
    "lifestyle": ["life-style", "lifestyle", "auto-travel", "travel", "food", "fashion",
                  "astrology", "relationships", "books", "art-and-culture", "culture"],
    "health": ["health", "healthcare", "health-news", "coronavirus", "covid-19"],
    "education": ["education", "exams", "results", "board-exams"],
    "explained": ["explained", "explainers", "explainer"],
    "fact-check": ["webqoof", "fact-check", "fact-checks", "fact-check-news"],
}
LOOKUP = {tok: label for label, toks in SYNONYMS.items() for tok in toks}

# Segments that name the site's structure, not a desk.
GENERIC = {"article", "articles", "news", "story", "stories", "amp", "en", "ie", "home",
           "content", "html", "web", "print", "archive", "archives", "news-archive",
           "todays-paper", "latest-news", "breaking-news", "hot-news", "article1",
           "articleshow", "cms.dll", "fullstory", "full", "page", "pages", "asp", "jsp",
           "hindi", "english", "m", "www", "index"}


def segments(url):
    path = urllib.parse.urlsplit(url or "").path.lower()
    for raw in path.split("/"):
        tok = re.sub(r"\.(s?html?|asp|php|jsp|cms|ece)$", "", raw)
        if not tok or re.fullmatch(r"\d+[a-z]?|[a-z]?\d+|(19|20)\d{2}|[a-z]{3}", tok):
            continue
        yield tok


def label(url):
    """(label, raw token) or (None, None)."""
    for tok in segments(url):
        if tok in GENERIC:
            continue
        if tok in LOOKUP:
            return LOOKUP[tok], tok
        # Tribune desk pages carry an index digit (main1, nation2, punjab3)
        bare = re.sub(r"\d+$", "", tok)
        if bare in LOOKUP:
            return LOOKUP[bare], tok
        # the first non-generic segment decides: a slug means we have passed
        # the desk segments without finding one
        if "-" in tok and len(tok) > 24:
            return None, None
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--show", type=int, default=0)
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    run = "infer_sections-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")

    updates, per_label, per_outlet, unmatched = [], collections.Counter(), collections.Counter(), collections.Counter()
    total = 0
    examples = collections.defaultdict(list)
    for aid, url, slug in conn.execute(
            """SELECT a.article_id, a.canonical_url, o.slug FROM articles a
               JOIN outlets o USING(outlet_id)
               WHERE a.is_complete = 1 AND (a.section IS NULL OR a.section = '')"""):
        total += 1
        lab, tok = label(url)
        if not lab:
            first = next((t for t in segments(url) if t not in GENERIC), "(none)")
            unmatched[(slug, first[:30])] += 1
            continue
        updates.append((lab, aid, tok))
        per_label[lab] += 1
        per_outlet[slug] += 1
        if len(examples[lab]) < args.show:
            examples[lab].append(url)

    logger.info("rows without a section: %d; labelled from URL: %d (%.1f%%)",
                total, len(updates), 100 * len(updates) / max(total, 1))
    logger.info("by label: %s", dict(per_label.most_common()))
    logger.info("by outlet: %s", dict(per_outlet.most_common(10)))
    logger.info("largest unmatched (outlet, first segment): %s", unmatched.most_common(15))
    for lab, urls in examples.items():
        for u in urls:
            logger.info("  %-13s %s", lab, u[:100])

    if args.dry_run:
        logger.info("dry run: nothing written")
        return

    now = datetime.datetime.now().isoformat(timespec="seconds")
    with conn:
        conn.executemany("UPDATE articles SET section = ? WHERE article_id = ?",
                         [(lab, aid) for lab, aid, _ in updates])
        conn.executemany(
            """INSERT OR REPLACE INTO provenance
               (article_id, source_url, source_type, crawl_id, fetched_at, parser_version, notes)
               VALUES (?, ?, 'section_inference', ?, ?, ?, ?)""",
            [(aid, f"section-inference:{run}", run, now, RULE,
              json.dumps({"field": "section", "new": lab, "token": tok})) for lab, aid, tok in updates])
    logger.info("wrote %d section labels (run %s)", len(updates), run)


if __name__ == "__main__":
    main()
