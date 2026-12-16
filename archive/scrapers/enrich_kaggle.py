"""Enrich Kaggle Economic Times articles by finding real ET URLs and fetching full body text."""

import sqlite3
import requests
import time
import re
import sys
import logging
from urllib.parse import quote_plus

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
})

def search_et_article(title):
    """Search for ET article using DuckDuckGo or construct likely URL."""
    # Try constructing URL from title slug
    slug = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')
    if len(slug) > 10:
        # Common ET URL patterns
        urls_to_try = [
            f"https://economictimes.indiatimes.com/industry/banking/finance/{slug}/articleshow/",
            f"https://economictimes.indiatimes.com/news/economy/{slug}/articleshow/",
            f"https://economictimes.indiatimes.com/news/politics/{slug}/articleshow/",
            f"https://economictimes.indiatimes.com/{slug}/articleshow/",
        ]
        for base_url in urls_to_try:
            try:
                time.sleep(1)
                resp = SESSION.get(base_url, timeout=10, allow_redirects=True)
                if resp.status_code == 200 and len(resp.text) > 5000:
                    return resp.url, resp.text
            except:
                continue
    return None, None

def extract_body_from_html(html):
    """Extract article body from ET HTML using simple regex."""
    # Try to find article body
    patterns = [
        r'<div[^>]*class="[^"]*article[^"]*"[^>]*>(.*?)</div>',
        r'<div[^>]*data-articlebody[^>]*>(.*?)</div>',
        r'<section[^>]*class="[^"]*article[^"]*"[^>]*>(.*?)</section>',
    ]
    for pattern in patterns:
        match = re.search(pattern, html, re.DOTALL | re.IGNORECASE)
        if match:
            text = re.sub(r'<[^>]+>', ' ', match.group(1))
            text = re.sub(r'\s+', ' ', text).strip()
            if len(text) > 200:
                return text
    return None

def try_et_search(title):
    """Try to find article via ET search."""
    try:
        query = quote_plus(title[:80])
        url = f"https://economictimes.indiatimes.com/search?q={query}"
        time.sleep(2)
        resp = SESSION.get(url, timeout=15)
        if resp.status_code == 200:
            # Find article links in search results
            links = re.findall(r'href="(https://economictimes\.indiatimes\.com/[^"]*articleshow/\d+\.cms)"', resp.text)
            if links:
                return links[0]
    except:
        pass
    return None

def try_google_search(title):
    """Try to find article via Google."""
    try:
        query = quote_plus(f"site:economictimes.indiatimes.com {title[:60]}")
        url = f"https://www.google.com/search?q={query}&num=1"
        time.sleep(2)
        resp = SESSION.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code == 200:
            links = re.findall(r'(https://economictimes\.indiatimes\.com/[^"&]*articleshow/\d+\.cms)', resp.text)
            if links:
                return links[0]
    except:
        pass
    return None

def try_ddg_search(title):
    """Try to find article via DuckDuckGo."""
    try:
        import subprocess
        query = f"site:economictimes.indiatimes.com {title[:60]}"
        result = subprocess.run(
            ["python3", "-c", f"""
import requests
resp = requests.get("https://html.duckduckgo.com/html/", params={{"q": "{query}"}}, timeout=10)
import re
links = re.findall(r'href="(https://economictimes\\.indiatimes\\.com/[^"]*articleshow/\\d+\\.cms)"', resp.text)
if links: print(links[0])
"""],
            capture_output=True, text=True, timeout=15
        )
        if result.stdout.strip():
            return result.stdout.strip()
    except:
        pass
    return None

def fetch_article(url):
    """Fetch and extract article text from URL."""
    try:
        time.sleep(2)
        resp = SESSION.get(url, timeout=15)
        if resp.status_code == 200:
            # Simple extraction
            html = resp.text
            # Remove scripts and styles
            html = re.sub(r'<script[^>]*>.*?</script>', '', html, flags=re.DOTALL)
            html = re.sub(r'<style[^>]*>.*?</style>', '', html, flags=re.DOTALL)
            # Find main content
            body = extract_body_from_html(html)
            if body and len(body) > 200:
                return body
            # Fallback: extract all paragraph text
            paragraphs = re.findall(r'<p[^>]*>(.*?)</p>', html, re.DOTALL)
            text = ' '.join(re.sub(r'<[^>]+>', '', p) for p in paragraphs)
            text = re.sub(r'\s+', ' ', text).strip()
            if len(text) > 200:
                return text
    except Exception as e:
        logger.debug(f"Fetch error: {e}")
    return None

def enrich_batch():
    """Main enrichment loop."""
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")

    # Get articles to enrich
    rows = conn.execute("""
        SELECT article_id, canonical_url, title, body_text
        FROM articles
        WHERE source_type = 'kaggle' AND LENGTH(body_text) < 200
        ORDER BY article_id
        LIMIT 5000
    """).fetchall()

    logger.info(f"Found {len(rows)} articles to enrich")

    enriched = 0
    failed = 0
    skipped = 0

    for i, (article_id, url, title, body) in enumerate(rows):
        if not title:
            skipped += 1
            continue

        logger.info(f"[{i+1}/{len(rows)}] {title[:60]}...")

        # Try multiple approaches to find the real article
        real_url = None
        full_body = None

        # Approach 1: Try ET search
        real_url = try_et_search(title)
        if real_url:
            full_body = fetch_article(real_url)

        # Approach 2: Try Google search
        if not full_body:
            real_url = try_google_search(title)
            if real_url:
                full_body = fetch_article(real_url)

        # Approach 3: Try DuckDuckGo
        if not full_body:
            real_url = try_ddg_search(title)
            if real_url:
                full_body = fetch_article(real_url)

        if full_body and len(full_body) > 200:
            try:
                conn.execute("""
                    UPDATE articles 
                    SET body_text = ?, canonical_url = ?, source_type = 'direct_scrape'
                    WHERE article_id = ?
                """, (full_body, real_url or url, article_id))
                conn.commit()
                enriched += 1
                logger.info(f"  ENRICHED ({len(full_body)} chars)")
            except Exception as e:
                logger.debug(f"  DB error: {e}")
                failed += 1
        else:
            failed += 1
            logger.info(f"  FAILED - could not find article")

        if (i + 1) % 100 == 0:
            logger.info(f"Progress: {i+1}/{len(rows)} | Enriched: {enriched} | Failed: {failed}")

    logger.info(f"\n=== DONE ===")
    logger.info(f"Processed: {len(rows)}")
    logger.info(f"Enriched: {enriched}")
    logger.info(f"Failed: {failed}")
    logger.info(f"Skipped: {skipped}")

    conn.close()

if __name__ == "__main__":
    enrich_batch()
