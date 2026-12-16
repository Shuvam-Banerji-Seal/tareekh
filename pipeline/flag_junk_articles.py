"""Flag rows whose "body" is not article text at all.

Hashing the corpus exposed ~49k rows sharing a body with another row, and the
biggest clusters turned out to be Facebook login pages, 404s, site navigation
menus, newsletter-verification blurbs and Internet Archive crawler notices
stored as articles. They inflate every count and skew any text analysis.

Nothing is deleted. Offending rows get is_complete = 0 and a recomputed
quality_score, so exports and analyses can exclude them while the raw row stays
available for inspection.
"""

import argparse
import collections
import logging
import re
import sqlite3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"

JUNK_PATTERNS = [
    (re.compile(r"these crawls are part of an effort to archive", re.I), "archive_notice"),
    (re.compile(r"the (requested )?page (could not be found|you are seeking cannot be found)", re.I), "not_found"),
    (re.compile(r"\b404\b.{0,40}(not found|error)", re.I), "not_found"),
    (re.compile(r"we have sent you a verification email", re.I), "newsletter_blurb"),
    (re.compile(r"log ?in (with|to) (a managed )?(meta|facebook|google) account", re.I), "login_wall"),
    (re.compile(r"(facebook|twitter|instagram)\.com/login", re.I), "login_wall"),
    (re.compile(r"please enable javascript|javascript is (disabled|required)", re.I), "js_required"),
    (re.compile(r"access denied|403 forbidden|you (don't|do not) have permission", re.I), "access_denied"),
    (re.compile(r"subscribe to (continue|read)|this (content|article) is for subscribers", re.I), "paywall"),
    (re.compile(r"your browser (is not supported|does not support)", re.I), "browser_error"),
    (re.compile(r"service unavailable|gateway time-?out|bad gateway", re.I), "server_error"),
    (re.compile(r"^\s*(\|\s*)+$"), "nav_only"),
]

# Site chrome stored instead of an article: mostly pipe-separated nav links.
NAV_RATIO = 0.04
SHORT_BODY = 900

QUALITY_SQL = """
UPDATE articles SET quality_score = ROUND(
    (CASE WHEN word_count >= 500 THEN 0.3 WHEN word_count >= 200 THEN 0.2
          WHEN word_count >= 100 THEN 0.1 ELSE 0.0 END) +
    (CASE WHEN author IS NOT NULL AND author != '' THEN 0.2 ELSE 0.0 END) +
    (CASE WHEN published_date_precision = 'exact' THEN 0.2
          WHEN published_date_precision = 'day' THEN 0.15
          WHEN published_date_precision = 'month' THEN 0.05 ELSE 0.0 END) +
    (CASE WHEN is_complete = 1 THEN 0.15 ELSE 0.0 END) +
    (CASE WHEN article_type IN ('opinion','editorial','analysis') THEN 0.15
          WHEN article_type = 'news' THEN 0.1 ELSE 0.05 END), 2)
WHERE article_id IN (SELECT article_id FROM articles WHERE is_complete = 0)
"""


def classify(body, title, group_size):
    """Return a junk reason, or None if the row looks like a real article.

    Every test is deliberately narrow. A real article can quote "access denied"
    or carry a pipe-delimited price table, so error strings only count when the
    page opens with them, and nav-density only counts for bodies too short to be
    reporting in the first place.
    """
    if not body:
        return "empty"
    head = body[:300]
    for pattern, reason in JUNK_PATTERNS:
        if pattern.search(head):
            return reason
    if len(body) < 1200 and body.count("|") / max(len(body), 1) > NAV_RATIO:
        return "nav_only"
    # short text repeated across many rows is a teaser or boilerplate block that
    # got scraped in place of the article
    if group_size >= 5 and len(body) < SHORT_BODY:
        return "repeated_boilerplate"
    if len(body) < 200:
        return "too_short"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sample", type=int, default=0, help="inspect N flagged rows and stop")
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH, timeout=300)
    conn.execute("PRAGMA journal_mode=WAL")

    group_size = dict(
        conn.execute(
            """SELECT content_hash, COUNT(*) FROM articles
               WHERE content_hash IS NOT NULL GROUP BY content_hash"""
        )
    )
    logger.info("scanning %d distinct bodies", len(group_size))

    flagged, reasons = [], collections.Counter()
    by_outlet = collections.Counter()
    samples = {}
    for article_id, title, body, content_hash, outlet in conn.execute(
        """SELECT a.article_id, a.title, a.body_text, a.content_hash, o.name
           FROM articles a JOIN outlets o ON o.outlet_id = a.outlet_id
           WHERE a.is_complete = 1"""
    ):
        reason = classify(body, title, group_size.get(content_hash, 1))
        if reason:
            flagged.append((reason, article_id))
            reasons[reason] += 1
            by_outlet[outlet] += 1
            samples.setdefault(reason, (title, (body or "")[:90]))

    logger.info("flagged %d rows", len(flagged))
    for reason, count in reasons.most_common():
        title, snippet = samples[reason]
        logger.info("  %-22s %6d   e.g. %r", reason, count, snippet.strip()[:70])
    logger.info("most affected outlets: %s", by_outlet.most_common(8))

    if args.dry_run:
        logger.info("dry run: nothing written")
        return

    with conn:
        # the reason is recorded with the flag: compute_quality.py derives
        # is_complete from exclusion_reason, so a flag without one would not hold
        conn.executemany(
            "UPDATE articles SET is_complete = 0, exclusion_reason = COALESCE(exclusion_reason, ?) "
            "WHERE article_id = ?",
            flagged,
        )
        conn.execute(QUALITY_SQL)

    usable = conn.execute("SELECT COUNT(*) FROM articles WHERE is_complete = 1").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info("usable articles: %d of %d (%.1f%%)", usable, total, 100 * usable / total)
    conn.close()


if __name__ == "__main__":
    main()
