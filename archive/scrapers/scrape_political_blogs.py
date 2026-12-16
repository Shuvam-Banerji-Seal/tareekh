"""Scrape political blogs, opinion sites, and defunct newspapers for historical Indian news."""

import sqlite3
import time
import logging
import re
import gc

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
WAYBACK_LIMIT = 3
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0",
}

# Political blogs and opinion sites
BLOG_SOURCES = {
    "kafila.org": {"slug": "kafila", "feeds": ["https://kafila.org/feed/"]},
    "thehoot.org": {"slug": "the_hoot", "feeds": ["https://thehoot.org/feed/"]},
    "countercurrents.org": {"slug": "countercurrents", "feeds": ["https://countercurrents.org/feed"]},
    "thecitizen.in": {"slug": "the_citizen", "feeds": ["https://thecitizen.in/feed"]},
    "newslaundry.com": {"slug": "newslaundry", "feeds": ["https://www.newslaundry.com/feed"]},
    "caravanmagazine.in": {"slug": "caravan", "feeds": ["https://caravanmagazine.in/feed"]},
    "frontline.in": {"slug": "frontline", "feeds": ["https://frontline.in/feed/"]},
    "newsclick.in": {"slug": "newsclick", "feeds": ["https://www.newsclick.in/feed"]},
    "twocircles.net": {"slug": "two_circles", "feeds": ["https://twocircles.net/feed/"]},
    "groundreport.in": {"slug": "ground_report", "feeds": ["https://groundreport.in/feed"]},
    "thelogicalindian.com": {"slug": "logical_indian", "feeds": ["https://thelogicalindian.com/feed/"]},
    "factly.in": {"slug": "factly", "feeds": ["https://factly.in/feed/"]},
    "article-14.com": {"slug": "article14", "feeds": ["https://article-14.com/feed"]},
    "livelaw.in": {"slug": "livewire", "feeds": ["https://www.livelaw.in/feed"]},
    "barandbench.com": {"slug": "bar_bench", "feeds": ["https://www.barandbench.com/feed"]},
    "theleaflet.in": {"slug": "the_leaflet", "feeds": ["https://theleaflet.in/feed"]},
    "sabrangindia.in": {"slug": "sabrang", "feeds": ["https://sabrangindia.in/feed"]},
    "indiaresists.com": {"slug": "india_resists", "feeds": ["https://indiaresists.com/feed"]},
    "mediavigil.com": {"slug": "media_vigil", "feeds": ["https://mediavigil.com/feed"]},
    "thequint.com": {"slug": "the_quint", "feeds": ["https://www.thequint.com/feed"]},
    "scroll.in": {"slug": "scroll", "feeds": [
        "https://scroll.in/feed",
        "https://scroll.in/category/75/politics/feed",
        "https://scroll.in/category/80/india/feed",
    ]},
    "thewire.in": {"slug": "the_wire", "feeds": [
        "https://thewire.in/politics/feed",
        "https://thewire.in/india/feed",
        "https://thewire.in/world/feed",
    ]},
    "theprint.in": {"slug": "the_print", "feeds": [
        "https://theprint.in/feed",
        "https://theprint.in/politics/feed",
    ]},
    "openthemagazine.com": {"slug": "open_mag", "feeds": ["https://openthemagazine.com/feed"]},
    "theweek.in": {"slug": "the_week", "feeds": ["https://www.theweek.in/feeds/rss/news.rss"]},
    "outlookindia.com": {"slug": "outlook", "feeds": [
        "https://www.outlookindia.com/rss/main/news",
        "https://www.outlookindia.com/rss/main/national",
    ]},
    "epw.in": {"slug": "epw", "feeds": ["https://www.epw.in/feed"]},
    "india-seminar.com": {"slug": "seminar", "feeds": ["http://www.india-seminar.com/feed"]},
    "mainstreamweekly.net": {"slug": "mainstream", "feeds": ["https://mainstreamweekly.net/feed"]},
    # Additional blogs and opinion sites
    "nationalherald.com": {"slug": "national_herald", "feeds": ["https://www.nationalherald.com/feed"]},
    "janataweekly.org": {"slug": "janata_weekly", "feeds": ["https://janataweekly.org/feed"]},
    "infochangeindia.org": {"slug": "infochangeindia", "feeds": ["https://infochangeindia.org/feed"]},
    "india Together.org": {"slug": "india_together", "feeds": ["https://www.indiatogether.org/feed"]},
    "youthkiawaaz.com": {"slug": "youth_ki_awaaz", "feeds": ["https://www.youthkiawaaz.com/feed"]},
    "satyaagrah.com": {"slug": "satyaagrah", "feeds": ["https://satyaagrah.com/feed"]},
    "theprobe.in": {"slug": "the_probe", "feeds": ["https://theprobe.in/feed"]},
    "thenewsminute.com": {"slug": "news_minute", "feeds": ["https://www.thenewsminute.com/feed"]},
    "reporters-collective.in": {"slug": "reporters_collective", "feeds": ["https://reporters-collective.in/feed"]},
    "factordaily.com": {"slug": "factor_daily", "feeds": ["https://factordaily.com/feed"]},
    "boomlive.in": {"slug": "boom_live", "feeds": ["https://www.boomlive.in/feed"]},
    "governancenow.com": {"slug": "governance_now", "feeds": ["https://governancenow.com/feed"]},
    "the-ken.com": {"slug": "the_ken", "feeds": ["https://the-ken.com/feed"]},
}

# Defunct sites to scrape via Wayback Machine
DEFUNCT_SOURCES = {
    "tehelka.com": {"slug": "tehelka", "years": list(range(2000, 2016))},
    "dnaindia.com": {"slug": "dna_india", "years": list(range(2005, 2019))},
    "niticentral.com": {"slug": "niti_central", "years": list(range(2012, 2016))},
    "thehardnews.com": {"slug": "the_hard_news", "years": list(range(2005, 2015))},
    "governancedaily.com": {"slug": "governance_daily", "years": list(range(2008, 2015))},
    "kashmirtimes.com": {"slug": "kashmir_times", "years": list(range(2000, 2020))},
    "thestatesman.com": {"slug": "the_statesman", "years": list(range(2000, 2020))},
    "theshillongtimes.com": {"slug": "shillong_times", "years": list(range(2005, 2020))},
    "assamtribune.com": {"slug": "assam_tribune", "years": list(range(2005, 2020))},
    "telegraphindia.com": {"slug": "telegraph_india", "years": list(range(2000, 2020))},
    "asianage.com": {"slug": "asian_age", "years": list(range(2000, 2020))},
    "dailypioneer.com": {"slug": "pioneer", "years": list(range(2000, 2020))},
    "freepressjournal.in": {"slug": "free_press_journal", "years": list(range(2005, 2020))},
    "deccanherald.com": {"slug": "deccan_herald", "years": list(range(2000, 2020))},
    "deccanchronicle.com": {"slug": "deccan_chronicle", "years": list(range(2005, 2020))},
    "newindianexpress.com": {"slug": "new_indian_express", "years": list(range(2005, 2020))},
    "thehansindia.com": {"slug": "hans_india", "years": list(range(2010, 2020))},
    "orissapost.com": {"slug": "orissa_post", "years": list(range(2010, 2020))},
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


def get_or_create_outlet(conn, slug, name, domain):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    conn.execute("""
        INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url)
        VALUES (?, ?, 'digital', 'en', ?)
    """, (name, slug, f"https://{domain}"))
    conn.commit()
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def scrape_wayback_site(conn, session, domain, slug, years):
    """Scrape a defunct site via Wayback Machine CDX API."""
    stats = {"found": 0, "new": 0}

    outlet_id = get_or_create_outlet(conn, slug, slug.replace("_", " ").title(), domain)
    if not outlet_id:
        return stats

    for year in years:
        cdx_url = f"https://web.archive.org/cdx/search/cdx?url={domain}/*&output=json&from={year}0101&to={year}1231&limit=100&filter=statuscode:200&fl=timestamp,original"
        time.sleep(WAYBACK_LIMIT)

        try:
            resp = session.get(cdx_url, timeout=30)
            if resp.status_code != 200:
                continue
            data = resp.json()
        except Exception as e:
            logger.debug(f"  CDX error for {domain}/{year}: {e}")
            continue

        if not data or len(data) < 2:
            continue

        # Skip header row
        for record in data[1:]:
            if len(record) < 2:
                continue
            timestamp, original_url = record[0], record[1]

            # Skip non-article URLs
            skip = ["/tag/", "/category/", "/author/", "/page/", "/wp-", "/feed",
                    "/login", "/search", "/about", "/contact", ".css", ".js", ".jpg", ".png",
                    "/index.", "/rss", "/sitemap"]
            if any(s in original_url.lower() for s in skip):
                continue

            if article_exists(conn, original_url):
                continue

            wb_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"
            time.sleep(WAYBACK_LIMIT)
            stats["found"] += 1

            try:
                resp2 = session.get(wb_url, timeout=30)
                if resp2.status_code != 200:
                    continue

                body = trafilatura_extract(resp2.text, include_comments=False,
                                           include_tables=True, url=original_url)
                if not body or len(body) < MIN_BODY:
                    continue

                meta = extract_metadata(resp2.text, default_url=original_url)
                date_str = None
                if meta and meta.date:
                    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", meta.date)
                    if m:
                        date_str = m.group(0)

                title = meta.title if meta else None
                author = meta.author if meta else None

                conn.execute("""
                    INSERT OR IGNORE INTO articles
                    (canonical_url, outlet_id, published_date, title, author,
                     body_text, word_count, is_complete, source_type, language, article_type)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'wayback', 'en', 'news')
                """, (original_url, outlet_id, date_str, title, author, body, len(body.split())))
                conn.commit()
                stats["new"] += 1

                if stats["new"] % 10 == 0:
                    logger.info(f"  [{slug}] +{stats['new']} new from Wayback {year}")

            except Exception as e:
                logger.debug(f"  Wayback error: {e}")

    return stats


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()

    total_new = 0

    # Phase 1: RSS-based scraping for live sites
    logger.info("=== Phase 1: Live RSS feeds ===")
    for domain, info in BLOG_SOURCES.items():
        slug = info["slug"]
        outlet_id = get_or_create_outlet(conn, slug, slug.replace("_", " ").title(), domain)
        if not outlet_id:
            continue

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
                        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", meta.date)
                        if m:
                            date_str = m.group(0)
                    if not date_str:
                        published = entry.get("published", "") or entry.get("updated", "")
                        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", published)
                        if m:
                            date_str = m.group(0)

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
        gc.collect()

    # Phase 2: Wayback Machine for defunct sites
    logger.info("\n=== Phase 2: Wayback Machine (defunct sites) ===")
    for domain, info in DEFUNCT_SOURCES.items():
        slug = info["slug"]
        years = info["years"]
        logger.info(f"\n=== {domain} ({slug}) - Wayback {years[0]}-{years[-1]} ===")

        wb_stats = scrape_wayback_site(conn, session, domain, slug, years)
        total_new += wb_stats["new"]
        logger.info(f"  Wayback result: +{wb_stats['new']} new ({wb_stats['found']} found)")
        gc.collect()

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_source = conn.execute("""
        SELECT source_type, COUNT(*) FROM articles GROUP BY source_type
    """).fetchall()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_new} new articles from blogs/magazines/defunct sites")
    logger.info(f"Total articles in DB: {total}")
    for st, cnt in by_source:
        logger.info(f"  {st}: {cnt}")
    conn.close()


if __name__ == "__main__":
    main()
