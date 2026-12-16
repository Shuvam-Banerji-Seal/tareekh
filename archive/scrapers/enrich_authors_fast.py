"""Fast author enrichment using SQL LIKE pre-filtering + precise body extraction."""

import sqlite3
import re
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"

# High-precision byline patterns
PATTERNS = [
    re.compile(r'^By\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){0,4})[\s\n\.\,\;]'),
    re.compile(r'\nBy\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){0,4})[\s\n\.\,\;]'),
    re.compile(r'^(?:Written\s+by|Reported\s+by|Posted\s+by)\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){0,4})[\s\n\.\,\;]', re.IGNORECASE),
]

FALSE_PREFIXES = {'By the ', 'By this ', 'By that ', 'By our ', 'By some ', 'By doing ',
                  'By choosing ', 'By making ', 'By using ', 'By taking ', 'By keeping ',
                  'By providing ', 'By including ', 'By working ', 'By saying ', 'By order ',
                  'By the time ', 'By the way ', 'By the end ', 'By all accounts '}

# Generic bylines that are NOT real author names
GENERIC_BYLINES = {'Our Special Correspondent', 'Our Staff Correspondent', 'Our Staff Reporter',
                   'Our Bureau', 'Our Reporter', 'Our Correspondent', 'Special Correspondent',
                   'Staff Reporter', 'Staff Correspondent', 'Bureau Reporter', 'Our Sports',
                   'Our Legal', 'Our Political', 'Our Diplomatic', 'News Desk',
                   'Editorial', 'Editor', 'PTI', 'IANS', 'Reuters', 'TNN', 'ENS',
                   'Express News Service', 'Express News', 'Press Trust of India',
                   'Indo-Asian News Service', 'Asian News International', 'ANI',
                   'FP Staff', 'Scroll Staff', 'Wire Staff', 'HT News Desk',
                   'Web Desk', 'Online Desk', 'Digital Desk', 'Report Desk'}


def extract_author(body):
    if not body or len(body) < 100:
        return None
    # Check for false prefixes first
    for fp in FALSE_PREFIXES:
        if body.startswith(fp):
            return None
    first_500 = body[:500]
    for p in PATTERNS:
        m = p.search(first_500)
        if m:
            name = m.group(1).strip()
            words = name.split()
            if len(words) < 2 or len(words) > 5:
                continue
            if any(w[0].islower() for w in words):
                continue
            if name in GENERIC_BYLINES or 'Our ' in name or ' Staff ' in name or ' Bureau ' in name:
                continue
            if name.startswith('Our '):
                continue
            return name
    return None


def enrich():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    
    # SQL filter: only articles with "By " near start of body (fast)
    rows = conn.execute("""
        SELECT article_id, SUBSTR(body_text, 1, 500) as body_start
        FROM articles
        WHERE (author IS NULL OR author = '')
          AND LENGTH(body_text) >= 500
          AND (body_text LIKE 'By %' OR body_text LIKE '%\nBy %' 
               OR body_text LIKE 'Written by%' OR body_text LIKE 'Reported by%'
               OR body_text LIKE 'Posted by%')
        ORDER BY article_id
    """).fetchall()
    
    logger.info(f"Found {len(rows)} candidate articles (with byline indicators)")
    
    enriched = 0
    for i, (article_id, body_start) in enumerate(rows):
        author = extract_author(body_start)
        if author:
            conn.execute("UPDATE articles SET author = ? WHERE article_id = ?",
                         (author, article_id))
            conn.commit()
            enriched += 1
            if enriched % 50 == 0:
                logger.info(f"Enriched {enriched}/{len(rows)}: '{author}'")
    
    logger.info(f"\nDone. Enriched: {enriched} out of {len(rows)} candidates")
    conn.close()


if __name__ == "__main__":
    enrich()
