"""Carefully enrich missing authors from body text bylines and URL metatags.
Precision > recall — never assign wrong authors."""

import sqlite3
import re
import requests
import time
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"

# High-precision byline patterns — checked against body text start
BYLINE_PATTERNS = [
    re.compile(r'^By\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})[\s\n,;]'),  # "By John Smith" at start
    re.compile(r'^By\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})\n'),  # "By John Smith\n"
    re.compile(r'\nBy\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})[\s\n]'),  # "\nBy John Smith" mid text
    re.compile(r'^(?:Written\s+by|Reported\s+by|Posted\s+by)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})', re.IGNORECASE),
    re.compile(r'\bby\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})\s*\|\s*', re.IGNORECASE),  # "by John Smith |"
]

# False positives to skip
FALSE_POSITIVES = {'By doing', 'By choosing', 'By making', 'By using', 'By taking',
                   'By keeping', 'By giving', 'By providing', 'By including', 'By adding',
                   'By creating', 'By building', 'By working', 'By saying', 'By claiming',
                   'By the', 'By this', 'By that', 'By our', 'By all', 'By some',
                   'By order', 'By about', 'By any', 'By these', 'By those',
                   'But this', 'But the', 'But the', 'But they', 'But we', 'But there',
                   'But it', 'But if', 'But how', 'But why', 'But what'}


def extract_author_from_body(body_text):
    """Extract author from body text with high precision. Returns None if uncertain."""
    if not body_text or len(body_text) < 100:
        return None
    
    first_500 = body_text[:500]
    
    for pattern in BYLINE_PATTERNS:
        match = pattern.search(first_500)
        if match:
            author = match.group(1).strip()
            # Skip known false positives
            if author in FALSE_POSITIVES or any(fp in author for fp in FALSE_POSITIVES):
                continue
            # Must have at least first name + last name (2 words)
            words = author.split()
            if len(words) < 2:
                continue
            # Skip if too many words (not a real name)
            if len(words) > 5:
                continue
            # Skip if any word starts with lowercase (likely not a name)
            if any(w[0].islower() for w in words if len(w) > 1):
                continue
            # Skip common non-author phrases
            if author.lower() in ['the time', 'the way', 'the end', 'the same', 'the fact',
                                   'the world', 'the country', 'the government', 'the people']:
                continue
            return author
    
    return None


def fetch_author_from_url(url, timeout=10):
    """Try to extract author from webpage meta tags."""
    try:
        resp = requests.get(url, timeout=timeout, allow_redirects=True,
                           headers={'User-Agent': 'Mozilla/5.0'})
        if resp.status_code == 200:
            html = resp.text[:50000]  # Only scan first 50K chars
            # Look for meta author
            m = re.search(r'<meta\s+name="author"\s+content="([^"]+)"', html, re.IGNORECASE)
            if m:
                name = m.group(1).strip()
                if name and len(name) > 3 and len(name) < 80:
                    return name
            # Look for meta name="article:author"
            m = re.search(r'<meta\s+property="article:author"\s+content="([^"]+)"', html, re.IGNORECASE)
            if m:
                name = m.group(1).strip()
                if name and len(name) > 3 and len(name) < 80:
                    return name
    except:
        pass
    return None


def enrich_authors():
    """Main enrichment loop."""
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    
    # Get articles missing author with body >= 500 chars
    rows = conn.execute("""
        SELECT article_id, body_text, SUBSTR(canonical_url, 1, 200) as url
        FROM articles
        WHERE (author IS NULL OR author = '') 
          AND LENGTH(body_text) >= 500
        ORDER BY article_id
    """).fetchall()
    
    logger.info(f"Found {len(rows)} articles missing authors")
    
    enriched_body = 0
    enriched_url = 0
    failed = 0
    skipped = 0
    
    for i, (article_id, body_text, url) in enumerate(rows):
        if not body_text or len(body_text) < 100:
            skipped += 1
            continue
        
        author = None
        
        # Method 1: Extract from body text byline
        author = extract_author_from_body(body_text)
        
        # Method 2: If no byline found, try fetching URL
        if not author and url and (url.startswith('http') or url.startswith('https')):
            author = fetch_author_from_url(url)
            time.sleep(1)
        
        if author:
            try:
                conn.execute("UPDATE articles SET author = ? WHERE article_id = ?",
                             (author, article_id))
                conn.commit()
                enriched_body += 1
                if enriched_body % 100 == 0:
                    logger.info(f"Enriched {enriched_body}/{len(rows)}: '{author}'")
            except:
                conn.rollback()
                failed += 1
        else:
            failed += 1
        
        if (i + 1) % 500 == 0:
            logger.info(f"Progress: {i+1}/{len(rows)} | Enriched: {enriched_body} | Failed: {failed}")
    
    logger.info(f"\n=== DONE ===")
    logger.info(f"Processed: {len(rows)}")
    logger.info(f"Enriched from body: {enriched_body}")
    logger.info(f"Enriched from URL: {enriched_url}")
    logger.info(f"Failed/skipped: {failed + skipped}")
    
    conn.close()


if __name__ == "__main__":
    enrich_authors()
