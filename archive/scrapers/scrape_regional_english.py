"""Scrape regional Indian news outlets that publish in English."""

import sqlite3
import time
import logging
import re

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0",
}

# Regional English news outlets
REGIONAL_OUTLETS = {
    "greaterkashmir.com": {"slug": "greater_kashmir", "feeds": ["https://greaterkashmir.com/feed"]},
    "kashmirobserver.net": {"slug": "kashmir_observer", "feeds": ["https://kashmirobserver.net/feed"]},
    "theshillongtimes.com": {"slug": "shillong_times", "feeds": ["https://theshillongtimes.com/feed"]},
    "theastuteonline.com": {"slug": "assam_tribune", "feeds": ["https://theastuteonline.com/feed"]},
    "nagalandpost.com": {"slug": "nagaland_post", "feeds": ["https://nagalandpost.com/feed"]},
    "mizorampost.com": {"slug": "mizoram_post", "feeds": ["https://mizorampost.com/feed"]},
    "imphalfreepress.com": {"slug": "imphal_free_press", "feeds": ["https://imphalfreepress.com/feed"]},
    "eastmojo.com": {"slug": "east_mojo", "feeds": ["https://www.eastmojo.com/feed"]},
    "sentinelassam.com": {"slug": "sentinel", "feeds": ["https://www.sentinelassam.com/feed"]},
    "morungexpress.com": {"slug": "morung_express", "feeds": ["https://morungexpress.com/feed"]},
    "arunachaltimes.com": {"slug": "arunachal_times", "feeds": ["https://arunachaltimes.com/feed"]},
    "thesangaiexpress.com": {"slug": "sangai_express", "feeds": ["https://thesangaiexpress.com/feed"]},
    "meghalayatimes.in": {"slug": "meghalaya_times", "feeds": ["https://meghalayatimes.in/feed"]},
    "tripuratimes.com": {"slug": "tripura_times", "feeds": ["https://tripuratimes.com/feed"]},
    "sikkimexpress.com": {"slug": "sikkim_express", "feeds": ["https://sikkimexpress.com/feed"]},
    "telanganatoday.com": {"slug": "telangana_today", "feeds": ["https://telanganatoday.com/feed"]},
    "andhraheadlines.com": {"slug": "andhra_headlines", "feeds": ["https://andhraheadlines.com/feed"]},
    "karnatakanews.com": {"slug": "karnataka_news", "feeds": ["https://karnatakanews.com/feed"]},
    "punenews.com": {"slug": "pune_news", "feeds": ["https://punenews.com/feed"]},
    "ahmedabadmirror.com": {"slug": "ahmedabad_mirror", "feeds": ["https://ahmedabadmirror.com/feed"]},
    "jaipurmirror.com": {"slug": "jaipur_mirror", "feeds": ["https://jaipurmirror.com/feed"]},
    "ludhianatimes.com": {"slug": "ludhiana_times", "feeds": ["https://ludhianatimes.com/feed"]},
    "dehradunnewsnetwork.com": {"slug": "dehradun_news", "feeds": ["https://dehradunnewsnetwork.com/feed"]},
    "guwahatilive.com": {"slug": "guwahati_live", "feeds": ["https://guwahatilive.com/feed"]},
    "hyderabadnews.net": {"slug": "hyderabad_news", "feeds": ["https://hyderabadnews.net/feed"]},
    "chennainews.net": {"slug": "chennai_news", "feeds": ["https://chennainews.net/feed"]},
    "kolkata24x7.com": {"slug": "kolkata_news", "feeds": ["https://kolkata24x7.com/feed"]},
    "bangaloremirror.com": {"slug": "bangalore_mirror", "feeds": ["https://bangaloremirror.com/feed"]},
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def parse_date(date_str):
    if not date_str:
        return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", date_str)
    if m:
        return m.group(0)
    return None


def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()

    total_new = 0

    for domain, info in REGIONAL_OUTLETS.items():
        slug = info["slug"]
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
        if not row:
            conn.execute("""
                INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url)
                VALUES (?, ?, 'regional', 'en', ?)
            """, (slug.replace("_", " ").title(), slug, f"https://{domain}"))
            conn.commit()
            row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
            if not row:
                continue

        outlet_id = row[0]
        existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]

        logger.info(f"\n=== {domain} ({slug}) - existing: {existing} ===")
        new_count = 0

        for feed_url in info["feeds"]:
            try:
                feed = feedparser.parse(feed_url)
            except Exception as e:
                logger.debug(f"  Feed error: {e}")
                continue

            for entry in feed.entries:
                url = entry.get("link", "")
                if not url or article_exists(conn, url):
                    continue

                time.sleep(RATE_LIMIT)

                try:
                    resp = session.get(url, timeout=30, allow_redirects=True)
                    if resp.status_code != 200:
                        continue

                    body = trafilatura_extract(resp.text, include_comments=False,
                                               include_tables=True, url=url)
                    if not body or len(body) < MIN_BODY:
                        continue

                    meta = extract_metadata(resp.text, default_url=url)
                    date_str = None
                    if meta and meta.date:
                        date_str = parse_date(meta.date)
                    if not date_str:
                        published = entry.get("published", "") or entry.get("updated", "")
                        date_str = parse_date(published)

                    title = (meta.title if meta else None) or entry.get("title")
                    author = meta.author if meta else None

                    conn.execute("""
                        INSERT OR IGNORE INTO articles
                        (canonical_url, outlet_id, published_date, title, author,
                         body_text, word_count, is_complete, source_type, language, article_type)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', 'en', 'news')
                    """, (url, outlet_id, date_str, title, author, body, len(body.split())))
                    conn.commit()
                    new_count += 1
                    total_new += 1

                    if new_count % 10 == 0:
                        logger.info(f"  +{new_count} new from {domain}")

                except Exception as e:
                    logger.debug(f"  Error: {e}")

        logger.info(f"  Result: +{new_count} new")

    logger.info(f"\nDONE: {total_new} total new articles from regional outlets")
    conn.close()


if __name__ == "__main__":
    main()
