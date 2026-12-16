"""Helper to extract article content from HTML and enqueue to shard 14."""

import sys
import json
import time
sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

SHARD_ID = 14

def extract_and_enqueue(html_text, original_url, timestamp="20100101"):
    """Extract article from HTML and enqueue."""
    from trafilatura import extract as trafilatura_extract
    from trafilatura.metadata import extract_metadata
    
    body = trafilatura_extract(html_text, include_comments=False, include_tables=True,
                               include_links=False, url=original_url)
    
    if not body or len(body) < 100:
        return False, f"Body too short: {len(body) if body else 0} chars"
    
    meta = extract_metadata(html_text, default_url=original_url)
    title = meta.title if meta and meta.title else ""
    author = meta.author if meta and meta.author else ""
    date = meta.date if meta and meta.date else ""
    
    if not date:
        # Try to derive from timestamp
        if len(timestamp) >= 8:
            date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
        else:
            date = "2010-01-01"
    elif isinstance(date, str) and len(date) >= 4:
        if not date.startswith("2010"):
            if len(date) > 5:
                date = f"2010-{date[5:]}"
            else:
                date = "2010-01-01"
    
    # Derive outlet slug
    url_lower = original_url.lower()
    slug_map = {
        "timesofindia": "toi",
        "thehindu": "the_hindu",
        "indianexpress": "indian_express",
        "hindustantimes": "hindustan_times",
        "ndtv": "ndtv",
        "indiatoday": "india_today",
        "outlookindia": "outlook",
        "frontline": "frontline",
        "telegraphindia": "the_telegraph",
        "deccanherald": "deccan_herald",
        "tribuneindia": "the_tribune",
        "dnaindia": "dna",
        "sify": "sify",
        "rediff": "rediff",
    }
    outlet_slug = "unknown"
    for domain, slug in slug_map.items():
        if domain in url_lower:
            outlet_slug = slug
            break
    
    article = {
        "canonical_url": original_url,
        "title": title,
        "body_text": body,
        "published_date": date,
        "outlet_slug": outlet_slug,
        "source_type": "wayback",
        "author": author,
    }
    
    enqueue_to_shard(article, SHARD_ID)
    return True, f"Enqueued: {title[:50]}... ({len(body)} chars)"


if __name__ == "__main__":
    # Read HTML from stdin
    html_text = sys.stdin.read()
    url = sys.argv[1] if len(sys.argv) > 1 else "unknown"
    ts = sys.argv[2] if len(sys.argv) > 2 else "20100101"
    success, msg = extract_and_enqueue(html_text, url, ts)
    print(f"{'SUCCESS' if success else 'FAILED'}: {msg}")
