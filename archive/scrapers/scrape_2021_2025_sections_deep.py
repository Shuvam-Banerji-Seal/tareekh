"""Scrape 2021-2025 articles from all major Indian outlets via section pages."""

import sqlite3, time, logging, re
from datetime import datetime
import requests
from bs4 import BeautifulSoup
from trafilatura import extract as te

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2

SECTIONS = [
    ("timesofindia.indiatimes.com", ["/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city"], "?page=", 500),
    ("thehindu.com", ["/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport", "/sci-tech"], "/page/", 200),
    ("indianexpress.com", ["/section/india", "/section/world", "/section/opinion", "/section/politics", "/section/explained"], "/page/", 500),
    ("hindustantimes.com", ["/india-news", "/world-news", "/opinion", "/business", "/sports", "/education", "/cities"], "?page=", 500),
    ("economictimes.indiatimes.com", ["/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech"], "?page=", 500),
    ("moneycontrol.com", ["/news/business", "/news/economy", "/news/markets", "/news/ipo", "/news/commodities"], "/page/", 500),
    ("livemint.com", ["/industry", "/politics", "/opinion", "/markets", "/companies"], "/page/", 200),
    ("firstpost.com", ["/category/india", "/category/world", "/category/politics", "/category/business", "/category/tech"], "/page/", 500),
    ("thewire.in", ["/politics", "/india", "/world", "/economy", "/science", "/culture", "/sports"], "/page/", 500),
    ("scroll.in", ["/category/politics", "/category/india", "/category/world", "/category/culture"], "/page/", 500),
    ("theprint.in", ["/national", "/politics", "/opinion", "/explained", "/world", "/economy"], "/page/", 300),
    ("ndtv.com", ["/india-news", "/world-news", "/business", "/science", "/sports", "/opinion"], "?page=", 300),
    ("altnews.in", ["/fact-check", "/category/news"], "/page/", 200),
    ("indiatoday.in", ["/india", "/world", "/business", "/science", "/opinion"], "?page=", 200),
]


def extract_date_from_html(html, url):
    soup = BeautifulSoup(html, "lxml")
    for meta_name in ["article:published_time", "datePublished", "date"]:
        m = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
        if m and m.get("content"):
            d = m["content"][:10]
            try:
                datetime.strptime(d, "%Y-%m-%d")
                return d
            except:
                pass
    return None


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"})

    total_new = 0

    for domain, sections, page_fmt, max_pages in SECTIONS:
        base = f"https://www.{domain}"

        # Look up outlet
        row = conn.execute("SELECT outlet_id FROM outlets WHERE base_url LIKE ?", (f"%{domain}%",)).fetchone()
        if not row:
            slug = domain.split(".")[0].replace("timesofindia", "toi").replace("economictimes", "economic_times")
            conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, 'digital', 'en', ?)", (domain, slug, base))
            conn.commit()
            row = conn.execute("SELECT outlet_id FROM outlets WHERE base_url LIKE ?", (f"%{domain}%",)).fetchone()
        outlet_id = row[0]

        logger.info(f"\n=== {domain} (outlet_id={outlet_id}) ===")

        for section in sections:
            found_old = False
            for page in range(1, max_pages + 1):
                if found_old:
                    break
                url = f"{base}{section}{page_fmt}{page}"
                try:
                    time.sleep(RATE)
                    resp = session.get(url, timeout=20)
                    if resp.status_code != 200:
                        break

                    soup = BeautifulSoup(resp.text, "lxml")
                    links = set()
                    for a in soup.find_all("a", href=True):
                        href = a["href"]
                        if domain in href or (href.startswith("/") and len(href) > 10):
                            full = href if href.startswith("http") else f"{base}{href}"
                            if domain in full and "/page" not in full and full != base:
                                links.add(full)

                    if not links:
                        break

                    page_new = 0
                    for link in links:
                        existing = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (link, outlet_id)).fetchone()
                        if existing:
                            continue

                        time.sleep(RATE)
                        try:
                            resp2 = session.get(link, timeout=20)
                            if resp2.status_code != 200:
                                continue

                            pub_date = extract_date_from_html(resp2.text, link)
                            if pub_date:
                                year = int(pub_date[:4])
                                if year < 2021:
                                    found_old = True
                                    continue
                                if year > 2025:
                                    continue

                            body = te(resp2.text, include_comments=False, include_tables=True, url=link)
                            if not body or len(body) < 500:
                                continue

                            meta_data = te(resp2.text, output_format="json", url=link, include_comments=False)
                            title = author = None
                            if meta_data:
                                import json
                                try:
                                    meta = json.loads(meta_data)
                                    title = meta.get("title")
                                    author = meta.get("author")
                                except:
                                    pass

                            conn.execute(
                                """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date,
                                   word_count, source_type, is_complete, language, collection_date)
                                   VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'en', ?)""",
                                (link, outlet_id, title, author, body, pub_date, len(body.split()), datetime.utcnow().isoformat()),
                            )
                            conn.commit()
                            page_new += 1
                            total_new += 1

                        except Exception as e:
                            logger.debug(f"Article error: {e}")

                    if page_new > 0 or page % 50 == 0:
                        logger.info(f"  {section} p{page}: +{page_new} ({total_new} total)")

                except Exception as e:
                    logger.debug(f"Page error: {e}")
                    break

    logger.info(f"\nDONE: +{total_new} new articles for 2021-2025")
    conn.close()


if __name__ == "__main__":
    main()
