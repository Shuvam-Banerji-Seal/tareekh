"""Enrich articles with missing published_date by extracting dates from URLs and body text."""

import re
import sqlite3
import logging
from datetime import datetime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
BATCH_SIZE = 5000
MAX_BATCHES = 20

MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def extract_date_from_url(url: str) -> str | None:
    if not url:
        return None

    # /2024/01/15/ or /2024/01/15
    m = re.search(r"/(20[0-2]\d)/(0[1-9]|1[0-2])/(0[1-9]|[12]\d|3[01])/", url + "/")
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    # /2024-01-15/ or /2024-01-15
    m = re.search(r"/(20[0-2]\d)-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])", url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    # /2024/01/ (no day)
    m = re.search(r"/(20[0-2]\d)/(0[1-9]|1[0-2])/", url + "/")
    if m:
        return f"{m.group(1)}-{m.group(2)}-01"

    return None


def extract_date_from_body(body: str) -> str | None:
    if not body:
        return None

    snippet = body[:800]

    # --- Patterns WITH year ---

    # "Published on Jan 15, 2024" / "Updated: January 15, 2024"
    m = re.search(
        r"(?:published|updated|posted|date)[:\s]*(?:on\s+)?"
        r"(\d{1,2})\s+([A-Za-z]+)\s+(20[0-2]\d)",
        snippet, re.IGNORECASE
    )
    if m:
        day, mon, year = m.group(1), m.group(2).lower(), m.group(3)
        if mon in MONTH_MAP:
            return f"{year}-{MONTH_MAP[mon]:02d}-{int(day):02d}"

    m = re.search(
        r"(?:published|updated|posted|date)[:\s]*(?:on\s+)?"
        r"([A-Za-z]+)\s+(\d{1,2}),?\s+(20[0-2]\d)",
        snippet, re.IGNORECASE
    )
    if m:
        mon, day, year = m.group(1).lower(), m.group(2), m.group(3)
        if mon in MONTH_MAP:
            return f"{year}-{MONTH_MAP[mon]:02d}-{int(day):02d}"

    # "15 January 2024"
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(20[0-2]\d)", snippet)
    if m:
        day, mon, year = m.group(1), m.group(2).lower(), m.group(3)
        if mon in MONTH_MAP:
            return f"{year}-{MONTH_MAP[mon]:02d}-{int(day):02d}"

    # "January 15, 2024"
    m = re.search(r"([A-Za-z]+)\s+(\d{1,2}),?\s+(20[0-2]\d)", snippet)
    if m:
        mon, day, year = m.group(1).lower(), m.group(2), m.group(3)
        if mon in MONTH_MAP:
            return f"{year}-{MONTH_MAP[mon]:02d}-{int(day):02d}"

    # "2024-01-15" or "2024/01/15" in body
    m = re.search(r"(20[0-2]\d)[-/](0[1-9]|1[0-2])[-/](0[1-9]|[12]\d|3[01])", snippet)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    # --- Patterns WITHOUT year (assume 2026 for recent articles) ---

    # "on Friday (May 15)" / "on Saturday evening (May 16)"
    m = re.search(
        r"\bon\s+\w+\s*(?:evening|morning|afternoon)?\s*\(([A-Za-z]+)\s+(\d{1,2})\)",
        snippet, re.IGNORECASE
    )
    if m:
        mon, day = m.group(1).lower(), int(m.group(2))
        if mon in MONTH_MAP:
            return f"2026-{MONTH_MAP[mon]:02d}-{day:02d}"

    # "on May 15" / "on March 18"
    m = re.search(
        r"\bon\s+([A-Za-z]+)\s+(\d{1,2})(?:\s|,|$)",
        snippet, re.IGNORECASE
    )
    if m:
        mon, day = m.group(1).lower(), int(m.group(2))
        if mon in MONTH_MAP and 1 <= day <= 31:
            return f"2026-{MONTH_MAP[mon]:02d}-{day:02d}"

    # "Feb 28" / "Mar 16" standalone (common in Indian news)
    m = re.search(
        r"([A-Za-z]+)\s+(\d{1,2})(?:\s|,|$)",
        snippet[:200], re.IGNORECASE
    )
    if m:
        mon, day = m.group(1).lower(), int(m.group(2))
        if mon in MONTH_MAP and 1 <= day <= 31:
            return f"2026-{MONTH_MAP[mon]:02d}-{day:02d}"

    # "in March" / "in February" - month-only fallback
    m = re.search(r"\bin\s+([A-Za-z]+)\b", snippet[:300], re.IGNORECASE)
    if m:
        mon = m.group(1).lower()
        if mon in MONTH_MAP:
            return f"2026-{MONTH_MAP[mon]:02d}-01"

    return None


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    total = conn.execute("""
        SELECT COUNT(*) FROM articles
        WHERE (published_date IS NULL OR published_date = '')
        AND LENGTH(body_text) >= 500
    """).fetchone()[0]
    logger.info(f"Total articles with missing dates and body >= 500: {total}")

    total_enriched = 0
    total_url_enriched = 0
    total_body_enriched = 0
    total_processed = 0

    for batch in range(MAX_BATCHES):
        cursor = conn.execute("""
            SELECT article_id, canonical_url, body_text
            FROM articles
            WHERE (published_date IS NULL OR published_date = '')
            AND LENGTH(body_text) >= 500
            LIMIT ?
        """, (BATCH_SIZE,))

        enriched = 0
        url_enriched = 0
        body_enriched = 0
        processed = 0
        updates = []

        for row in cursor:
            article_id, url, body = row
            processed += 1

            date = extract_date_from_url(url)
            if date:
                url_enriched += 1
            else:
                date = extract_date_from_body(body)
                if date:
                    body_enriched += 1

            if date:
                updates.append((date, article_id))
                enriched += 1

        if not updates:
            logger.info(f"Batch {batch + 1}: No more articles to enrich")
            break

        logger.info(f"Batch {batch + 1}: Applying {len(updates)} updates...")
        conn.executemany(
            "UPDATE articles SET published_date = ? WHERE article_id = ?", updates
        )
        conn.commit()

        total_enriched += enriched
        total_url_enriched += url_enriched
        total_body_enriched += body_enriched
        total_processed += processed

        logger.info(f"Batch {batch + 1}: Processed {processed}, enriched {enriched}")

    logger.info(f"Done! Total processed: {total_processed}")
    logger.info(f"  Total enriched: {total_enriched}")
    logger.info(f"    From URL: {total_url_enriched}")
    logger.info(f"    From body: {total_body_enriched}")
    logger.info(f"  Remaining: {total - total_enriched}")

    conn.close()


if __name__ == "__main__":
    main()
