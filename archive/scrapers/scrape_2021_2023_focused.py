"""Focused scraper for 2021-2023 articles - the biggest year gap."""

import sqlite3, time, logging, re, json
from datetime import datetime
import requests
from bs4 import BeautifulSoup
from trafilatura import extract as te
import feedparser

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2

# Google News RSS queries for 2021-2023
GOOGLE_NEWS_QUERIES = [
    # Major outlet + year combinations
    "site:timesofindia.indiatimes.com 2021",
    "site:timesofindia.indiatimes.com 2022",
    "site:timesofindia.indiatimes.com 2023",
    "site:thehindu.com 2021",
    "site:thehindu.com 2022",
    "site:thehindu.com 2023",
    "site:indianexpress.com 2021",
    "site:indianexpress.com 2022",
    "site:indianexpress.com 2023",
    "site:hindustantimes.com 2021",
    "site:hindustantimes.com 2022",
    "site:hindustantimes.com 2023",
    "site:ndtv.com 2021",
    "site:ndtv.com 2022",
    "site:ndtv.com 2023",
    "site:economictimes.indiatimes.com 2021",
    "site:economictimes.indiatimes.com 2022",
    "site:economictimes.indiatimes.com 2023",
    "site:moneycontrol.com 2021",
    "site:moneycontrol.com 2022",
    "site:moneycontrol.com 2023",
    "site:firstpost.com 2021",
    "site:firstpost.com 2022",
    "site:firstpost.com 2023",
    "site:thewire.in 2021",
    "site:thewire.in 2022",
    "site:thewire.in 2023",
    "site:scroll.in 2021",
    "site:scroll.in 2022",
    "site:scroll.in 2023",
    "site:theprint.in 2021",
    "site:theprint.in 2022",
    "site:theprint.in 2023",
    "site:indiatoday.in 2021",
    "site:indiatoday.in 2022",
    "site:indiatoday.in 2023",
    "site:livemint.com 2021",
    "site:livemint.com 2022",
    "site:livemint.com 2023",
    "site:republicworld.com 2021",
    "site:republicworld.com 2022",
    "site:republicworld.com 2023",
    # Major events
    "India COVID 2021",
    "India farmers protest 2021",
    "India elections 2022",
    "India economy 2021",
    "India Supreme Court 2021",
    "India parliament 2021",
    "BJP Congress 2021",
    "India Ukraine 2022",
    "India G20 2023",
    "India Manipur 2023",
    "India Chandrayaan 2023",
    "India elections 2023",
    "India economy 2022",
    "India economy 2023",
    "India Supreme Court 2022",
    "India Supreme Court 2023",
]


def extract_date_from_html(html, url):
    soup = BeautifulSoup(html, "lxml")
    for meta_name in ["article:published_time", "datePublished", "date", "pubdate"]:
        m = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
        if m and m.get("content"):
            d = m["content"][:10]
            try:
                datetime.strptime(d, "%Y-%m-%d")
                return d
            except:
                pass
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string)
            if isinstance(data, list):
                data = data[0]
            if "datePublished" in data:
                d = data["datePublished"][:10]
                datetime.strptime(d, "%Y-%m-%d")
                return d
        except:
            pass
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def get_outlet_id(conn, url):
    """Determine outlet_id from URL."""
    domain_map = {
        "timesofindia.indiatimes.com": "toi",
        "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express",
        "hindustantimes.com": "hindustan_times",
        "ndtv.com": "ndtv",
        "economictimes.indiatimes.com": "economic_times",
        "moneycontrol.com": "moneycontrol",
        "firstpost.com": "firstpost",
        "thewire.in": "the_wire",
        "scroll.in": "scroll",
        "theprint.in": "the_print",
        "indiatoday.in": "india_today",
        "livemint.com": "livemint",
        "republicworld.com": "republic",
        "altnews.in": "alt_news",
        "boomlive.in": "boom_live",
        "thelogicalindian.com": "logical_indian",
        "newsclick.in": "newsclick",
        "countercurrents.org": "countercurrents",
        "caravanmagazine.in": "caravan",
        "frontline.in": "frontline",
        "outlookindia.com": "outlook",
        "thequint.com": "the_quint",
        "kafila.org": "kafila",
        "greaterkashmir.com": "greater_kashmir",
        "tribuneindia.com": "the_tribune",
        "deccanherald.com": "deccan_herald",
        "ani.in": "ani",
        "dailythanthi.com": "daily_thanthi",
    }
    for domain, slug in domain_map.items():
        if domain in url:
            row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
            if row:
                return row[0]
            # Create outlet if missing
            conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, 'digital', 'en', ?)",
                        (domain, slug, f"https://www.{domain}"))
            conn.commit()
            row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
            if row:
                return row[0]
    return None


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"})

    # Load existing URLs
    existing = set(r[0] for r in conn.execute("SELECT canonical_url FROM articles"))
    logger.info(f"Existing URLs: {len(existing)}")

    total_new = 0

    # Phase 1: Google News RSS
    logger.info("=== Phase 1: Google News RSS ===")
    for query in GOOGLE_NEWS_QUERIES:
        try:
            rss_url = f"https://news.google.com/rss/search?q={query.replace(' ', '+')}&hl=en-IN&gl=IN&ceid=IN:en"
            time.sleep(RATE)
            feed = feedparser.parse(rss_url)

            if not feed.entries:
                continue

            logger.info(f"  {query}: {len(feed.entries)} entries")

            for entry in feed.entries:
                link = entry.get("link", "")
                if not link or link in existing:
                    continue

                # Follow redirect if it's a Google News URL
                if "news.google.com" in link:
                    try:
                        time.sleep(1)
                        resp = session.get(link, timeout=15, allow_redirects=True)
                        if resp.url and resp.url != link:
                            link = resp.url
                    except:
                        continue

                if link in existing:
                    continue

                existing.add(link)
                outlet_id = get_outlet_id(conn, link)
                if not outlet_id:
                    continue

                try:
                    time.sleep(RATE)
                    resp = session.get(link, timeout=20)
                    if resp.status_code != 200:
                        continue

                    pub_date = extract_date_from_html(resp.text, link)
                    if pub_date:
                        year = int(pub_date[:4])
                        if year < 2021 or year > 2023:
                            continue

                    body = te(resp.text, include_comments=False, include_tables=True, url=link)
                    if not body or len(body) < 500:
                        continue

                    meta_data = te(resp.text, output_format="json", url=link, include_comments=False)
                    title = author = None
                    if meta_data:
                        try:
                            meta = json.loads(meta_data)
                            title = meta.get("title")
                            author = meta.get("author")
                        except:
                            pass

                    if not title:
                        og = BeautifulSoup(resp.text, "lxml").find("meta", property="og:title")
                        if og and og.get("content"):
                            title = og["content"].strip()

                    word_count = len(body.split())
                    conn.execute(
                        """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date,
                           word_count, source_type, is_complete, language, collection_date)
                           VALUES (?, ?, ?, ?, ?, ?, ?, 'rss', 1, 'en', ?)""",
                        (link, outlet_id, title, author, body, pub_date, word_count, datetime.utcnow().isoformat()),
                    )
                    conn.commit()
                    total_new += 1
                    logger.info(f"    +1 ({pub_date}): {title[:60] if title else link}")

                except Exception as e:
                    logger.debug(f"Article error: {e}")

        except Exception as e:
            logger.debug(f"Query error: {e}")

    # Phase 2: Wayback Machine for 2021-2023
    logger.info("\n=== Phase 2: Wayback Machine ===")
    wayback_targets = [
        ("timesofindia.indiatimes.com", 2021),
        ("timesofindia.indiatimes.com", 2022),
        ("timesofindia.indiatimes.com", 2023),
        ("thehindu.com", 2021),
        ("thehindu.com", 2022),
        ("thehindu.com", 2023),
        ("indianexpress.com", 2021),
        ("indianexpress.com", 2022),
        ("indianexpress.com", 2023),
        ("hindustantimes.com", 2021),
        ("hindustantimes.com", 2022),
        ("hindustantimes.com", 2023),
        ("ndtv.com", 2021),
        ("ndtv.com", 2022),
        ("ndtv.com", 2023),
    ]

    for domain, year in wayback_targets:
        try:
            cdx_url = f"https://web.archive.org/cdx/search/cdx?url={domain}/*&output=json&from={year}0101&to={year}1231&filter=statuscode:200&limit=100"
            time.sleep(RATE)
            resp = session.get(cdx_url, timeout=30)
            if resp.status_code != 200:
                continue

            data = resp.json()
            if len(data) < 2:
                continue

            logger.info(f"  {domain} {year}: {len(data)-1} snapshots")

            for row in data[1:]:  # Skip header
                original_url = row[2]
                timestamp = row[1]
                wayback_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"

                if original_url in existing:
                    continue

                existing.add(original_url)
                outlet_id = get_outlet_id(conn, original_url)
                if not outlet_id:
                    continue

                try:
                    time.sleep(RATE)
                    resp2 = session.get(wayback_url, timeout=30)
                    if resp2.status_code != 200:
                        continue

                    body = te(resp2.text, include_comments=False, include_tables=True, url=original_url)
                    if not body or len(body) < 500:
                        continue

                    pub_date = extract_date_from_html(resp2.text, original_url)
                    if not pub_date:
                        pub_date = f"{year}-06-15"  # Approximate

                    meta_data = te(resp2.text, output_format="json", url=original_url, include_comments=False)
                    title = author = None
                    if meta_data:
                        try:
                            meta = json.loads(meta_data)
                            title = meta.get("title")
                            author = meta.get("author")
                        except:
                            pass

                    word_count = len(body.split())
                    conn.execute(
                        """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date,
                           word_count, source_type, is_complete, language, collection_date)
                           VALUES (?, ?, ?, ?, ?, ?, ?, 'wayback', 1, 'en', ?)""",
                        (original_url, outlet_id, title, author, body, pub_date, word_count, datetime.utcnow().isoformat()),
                    )
                    conn.commit()
                    total_new += 1
                    logger.info(f"    +1 ({pub_date}): {title[:60] if title else original_url}")

                except Exception as e:
                    logger.debug(f"Wayback error: {e}")

        except Exception as e:
            logger.debug(f"Wayback domain error: {e}")

    logger.info(f"\nDONE: +{total_new} new articles for 2021-2023")
    conn.close()


if __name__ == "__main__":
    main()
