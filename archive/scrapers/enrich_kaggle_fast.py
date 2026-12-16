"""Fast enrichment of Kaggle ET articles by constructing real URLs and fetching in parallel."""

import sqlite3
import requests
import time
import re
import sys
import logging
import concurrent.futures
from urllib.parse import quote

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"

# Real ET article URL pattern: https://economictimes.indiatimes.com/{section}/{slug}/articleshow/{id}.cms
# But we don't have the article ID. We can try to find it.

# ET sections that commonly have banking/finance/economy articles
ET_SECTIONS = [
    "industry/banking/finance",
    "news/economy",
    "news/politics",
    "news/india",
    "industry",
    "markets",
    "wealth",
    "tech",
]

def get_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    return s

def construct_et_urls(slug):
    """Try to construct real ET URLs from the slug."""
    urls = []
    for section in ET_SECTIONS:
        urls.append(f"https://economictimes.indiatimes.com/{section}/{slug}/articleshow/")
    return urls

def try_fetch_et(session, url):
    """Try to fetch an ET URL and check if it's a real article."""
    try:
        resp = session.get(url, timeout=10, allow_redirects=True)
        if resp.status_code == 200:
            # Check if it's an article page (not a 404 or redirect)
            if 'articleshow' in resp.url and len(resp.text) > 10000:
                return resp.url, resp.text
    except:
        pass
    return None, None

def extract_body(html):
    """Extract article body from ET HTML."""
    # Remove scripts and styles
    html = re.sub(r'<script[^>]*>.*?</script>', '', html, flags=re.DOTALL)
    html = re.sub(r'<style[^>]*>.*?</style>', '', html, flags=re.DOTALL)
    
    # Try to find article body div
    patterns = [
        r'<div[^>]*class="[^"]*article[_-]?body[^"]*"[^>]*>(.*?)</div>',
        r'<div[^>]*data-articlebody[^>]*>(.*?)</div>',
        r'<div[^>]*class="[^"]*Normal[^"]*"[^>]*>(.*?)</div>',
        r'<div[^>]*class="[^"]*story[^"]*"[^>]*>(.*?)</div>',
    ]
    
    for pattern in patterns:
        match = re.search(pattern, html, re.DOTALL | re.IGNORECASE)
        if match:
            text = re.sub(r'<[^>]+>', ' ', match.group(1))
            text = re.sub(r'&nbsp;', ' ', text)
            text = re.sub(r'&amp;', '&', text)
            text = re.sub(r'&lt;', '<', text)
            text = re.sub(r'&gt;', '>', text)
            text = re.sub(r'&#\d+;', '', text)
            text = re.sub(r'\s+', ' ', text).strip()
            if len(text) > 200:
                return text
    
    # Fallback: extract all paragraph text
    paragraphs = re.findall(r'<p[^>]*>(.*?)</p>', html, re.DOTALL)
    if paragraphs:
        text = ' '.join(re.sub(r'<[^>]+>', '', p) for p in paragraphs)
        text = re.sub(r'\s+', ' ', text).strip()
        if len(text) > 200:
            return text
    
    return None

def enrich_article(session, article_id, slug, title):
    """Try to enrich a single article."""
    # Try constructing URLs
    for url in construct_et_urls(slug):
        real_url, html = try_fetch_et(session, url)
        if html:
            body = extract_body(html)
            if body and len(body) > 200:
                return real_url, body
    
    # Try searching ET
    try:
        search_url = f"https://economictimes.indiatimes.com/topic/{slug}"
        resp = session.get(search_url, timeout=10)
        if resp.status_code == 200:
            # Find article links
            links = re.findall(r'href="(/[^"]*articleshow/\d+\.cms)"', resp.text)
            if links:
                article_url = f"https://economictimes.indiatimes.com{links[0]}"
                resp2 = session.get(article_url, timeout=10)
                if resp2.status_code == 200:
                    body = extract_body(resp2.text)
                    if body and len(body) > 200:
                        return article_url, body
    except:
        pass
    
    return None, None

def process_batch(rows, batch_id):
    """Process a batch of articles."""
    session = get_session()
    results = []
    
    for i, (article_id, url, title, slug) in enumerate(rows):
        if not slug:
            continue
        
        real_url, body = enrich_article(session, article_id, slug, title)
        
        if body:
            results.append((article_id, real_url, body))
            if len(results) % 10 == 0:
                logger.info(f"[Batch {batch_id}] {i+1}/{len(rows)}: Enriched {len(results)}")
        
        time.sleep(1)  # Rate limit
    
    return results

def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    
    # Get articles to enrich
    rows = conn.execute("""
        SELECT article_id, canonical_url, title,
               REPLACE(SUBSTR(canonical_url, INSTR(canonical_url, '/kaggle/') + 8), '/', '') as slug
        FROM articles
        WHERE source_type = 'kaggle' AND LENGTH(body_text) < 200
        ORDER BY article_id
    """).fetchall()
    
    logger.info(f"Found {len(rows)} articles to enrich")
    
    # Process in batches with ThreadPoolExecutor
    enriched = 0
    failed = 0
    batch_size = 100
    
    for batch_start in range(0, len(rows), batch_size):
        batch = rows[batch_start:batch_start + batch_size]
        logger.info(f"\nProcessing batch {batch_start//batch_size + 1} ({batch_start}-{batch_start+len(batch)}/{len(rows)})")
        
        # Process sequentially (parallel would be too aggressive)
        session = get_session()
        for i, (article_id, url, title, slug) in enumerate(batch):
            if not slug or len(slug) < 5:
                failed += 1
                continue
            
            # Try topic search first (most reliable)
            try:
                topic_url = f"https://economictimes.indiatimes.com/topic/{slug}"
                resp = session.get(topic_url, timeout=10)
                if resp.status_code == 200:
                    # Find article links
                    links = re.findall(r'href="(/[^"]*articleshow/\d+\.cms)"', resp.text)
                    if links:
                        article_url = f"https://economictimes.indiatimes.com{links[0]}"
                        resp2 = session.get(article_url, timeout=10)
                        if resp2.status_code == 200:
                            body = extract_body(resp2.text)
                            if body and len(body) > 200:
                                try:
                                    conn.execute("""
                                        UPDATE articles 
                                        SET body_text = ?, canonical_url = ?, source_type = 'direct_scrape'
                                        WHERE article_id = ?
                                    """, (body, article_url, article_id))
                                    conn.commit()
                                    enriched += 1
                                    if enriched % 20 == 0:
                                        logger.info(f"  Enriched: {enriched} | Failed: {failed} | Total processed: {batch_start + i + 1}")
                                    continue
                                except:
                                    pass
            except:
                pass
            
            failed += 1
            time.sleep(0.5)  # Rate limit
            
            if (i + 1) % 50 == 0:
                logger.info(f"  Batch progress: {i+1}/{len(batch)}")
        
        time.sleep(1)  # Pause between batches
    
    logger.info(f"\n=== DONE ===")
    logger.info(f"Enriched: {enriched}")
    logger.info(f"Failed: {failed}")
    
    conn.close()

if __name__ == "__main__":
    main()
