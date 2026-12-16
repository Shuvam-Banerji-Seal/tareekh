"""Scrape 2021-2025 articles from all major Indian outlets via section pages - v4 optimized."""

import sqlite3, time, logging, re, json
from datetime import datetime
import requests
from bs4 import BeautifulSoup
from trafilatura import extract as te

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 1.5

SECTIONS = [
    # (domain, sections, page_format, max_pages)
    ("timesofindia.indiatimes.com", ["/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city", "/environment"], "?page=", 500),
    ("thehindu.com", ["/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport", "/sci-tech", "/society"], "/page/", 200),
    ("indianexpress.com", ["/section/india", "/section/world", "/section/opinion", "/section/politics", "/section/explained", "/section/business", "/section/sports"], "/page/", 500),
    ("hindustantimes.com", ["/india-news", "/world-news", "/opinion", "/business", "/sports", "/education", "/cities", "/science"], "?page=", 500),
    ("economictimes.indiatimes.com", ["/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech", "/wealth"], "?page=", 500),
    ("moneycontrol.com", ["/news/business", "/news/economy", "/news/markets", "/news/ipo", "/news/commodities", "/news/technology"], "/page/", 500),
    ("livemint.com", ["/industry", "/politics", "/opinion", "/markets", "/companies", "/technology"], "/page/", 200),
    ("firstpost.com", ["/category/india", "/category/world", "/category/politics", "/category/business", "/category/tech", "/category/sports", "/category/entertainment"], "/page/", 500),
    ("thewire.in", ["/politics", "/india", "/world", "/economy", "/science", "/culture", "/sports", "/health", "/environment"], "/page/", 500),
    ("scroll.in", ["/category/politics", "/category/india", "/category/world", "/category/culture", "/category/film-and-tv", "/category/business-and-economy"], "/page/", 500),
    ("theprint.in", ["/national", "/politics", "/opinion", "/explained", "/world", "/economy", "/defence", "/science"], "/page/", 300),
    ("ndtv.com", ["/india-news", "/world-news", "/business", "/science", "/sports", "/opinion", "/cities", "/offbeat"], "?page=", 300),
    ("altnews.in", ["/fact-check", "/category/news"], "/page/", 200),
    ("indiatoday.in", ["/india", "/world", "/business", "/science", "/opinion", "/technology"], "?page=", 200),
    ("republicworld.com", ["/india-news", "/world-news", "/politics", "/business", "/sports", "/entertainment", "/technology"], "?page=", 200),
    ("ani.in", ["/category/national", "/category/world", "/category/sports", "/category/business"], "/page/", 200),
    ("greaterkashmir.com", ["/category/national", "/category/jammu-kashmir", "/category/opinion"], "/page/", 100),
    ("tribuneindia.com", ["/news/national", "/news/world", "/news/punjab", "/news/sports", "/news/business"], "/page/", 100),
    ("outlookindia.com", ["/national", "/world", "/business", "/sports", "/opinion", "/society"], "?page=", 100),
    ("deccanherald.com", ["/national", "/international", "/opinion", "/business", "/sports", "/science-technology"], "/page/", 100),
    ("countercurrents.org", ["/category/articles", "/category/politics"], "/page/", 100),
    ("sabrangindia.in", ["/category/national", "/category/politics", "/category/human-rights"], "/page/", 50),
    ("thecitizen.in", ["/category/national", "/category/politics", "/category/opinion"], "/page/", 50),
    ("newslaundry.com", ["/category/media", "/category/politics", "/category/india"], "/page/", 100),
    ("caravanmagazine.in", ["/politics", "/society", "/economy"], "/page/", 50),
    ("frontline.in", ["/politics", "/society", "/economy", "/international"], "/page/", 50),
    ("theprint.in", ["/national", "/politics", "/opinion", "/explained", "/world", "/economy"], "/page/", 300),
    ("thequint.com", ["/news", "/politics", "/opinion", "/business", "/technology"], "/page/", 100),
    ("boomlive.in", ["/fact-check", "/news"], "/page/", 50),
    ("thelogicalindian.com", ["/category/news", "/category/politics", "/category/fact-check"], "/page/", 50),
    ("newsclick.in", ["/national", "/international", "/politics", "/economy"], "/page/", 100),
    ("livelaw.in", ["/top-stories", "/news", "/court-news"], "/page/", 100),
    ("barandbench.com", ["/news", "/news-litigation"], "/page/", 100),
    ("epw.in", ["/engage"], "/page/", 50),
]


def extract_date_from_html(html, url):
    """Extract published date from article HTML."""
    soup = BeautifulSoup(html, "lxml")
    for meta_name in ["article:published_time", "datePublished", "date", "pubdate", "publish_date"]:
        m = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
        if m and m.get("content"):
            d = m["content"][:10]
            try:
                datetime.strptime(d, "%Y-%m-%d")
                return d
            except:
                pass
    # Try JSON-LD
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
    # Try URL pattern
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r'/(\d{4})-(\d{2})-(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def extract_links(soup, domain, base):
    """Extract article links from a section page."""
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href or href == "/" or len(href) < 5:
            continue
        # Must contain domain or start with /
        if domain not in href and not href.startswith("/"):
            continue
        full = href if href.startswith("http") else f"{base}{href}"
        # Must be on the target domain
        if domain not in full:
            continue
        # Skip pagination, category, tag pages
        if any(skip in full for skip in ["/page/", "/tag/", "/category/", "?page=", "/author/", "/search"]):
            continue
        # Must look like an article (has path segments)
        path = full.split(domain)[-1] if domain in full else full
        if path.count("/") < 2:
            continue
        links.add(full)
    return links


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })

    total_new = 0
    total_skipped = 0

    for domain, sections, page_fmt, max_pages in SECTIONS:
        base = f"https://www.{domain}" if not domain.startswith("www.") else f"https://{domain}"

        # Look up outlet
        row = conn.execute("SELECT outlet_id FROM outlets WHERE base_url LIKE ?", (f"%{domain}%",)).fetchone()
        if not row:
            slug = domain.split(".")[0].replace("timesofindia", "toi").replace("economictimes", "economic_times")
            conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, 'digital', 'en', ?)",
                        (domain, slug, base))
            conn.commit()
            row = conn.execute("SELECT outlet_id FROM outlets WHERE base_url LIKE ?", (f"%{domain}%",)).fetchone()
        outlet_id = row[0]

        # Pre-load existing URLs for this outlet to avoid DB lookups per article
        existing_urls = set()
        for r in conn.execute("SELECT canonical_url FROM articles WHERE outlet_id = ?", (outlet_id,)):
            existing_urls.add(r[0])

        outlet_new = 0
        logger.info(f"\n=== {domain} (outlet_id={outlet_id}, existing={len(existing_urls)}) ===")

        for section in sections:
            section_new = 0
            old_count = 0  # consecutive old articles

            for page in range(1, max_pages + 1):
                url = f"{base}{section}{page_fmt}{page}"

                try:
                    time.sleep(RATE)
                    resp = session.get(url, timeout=20)
                    if resp.status_code != 200:
                        break

                    soup = BeautifulSoup(resp.text, "lxml")
                    links = extract_links(soup, domain, base)

                    if not links:
                        break

                    page_new = 0
                    for link in links:
                        if link in existing_urls:
                            continue

                        existing_urls.add(link)  # avoid re-checking

                        time.sleep(RATE)
                        try:
                            resp2 = session.get(link, timeout=20)
                            if resp2.status_code != 200:
                                continue

                            pub_date = extract_date_from_html(resp2.text, link)
                            if pub_date:
                                year = int(pub_date[:4])
                                if year < 2021:
                                    old_count += 1
                                    if old_count >= 5:  # 5 consecutive old articles = stop
                                        break
                                    continue
                                if year > 2025:
                                    continue
                            else:
                                continue  # skip if no date

                            old_count = 0  # reset on valid article

                            body = te(resp2.text, include_comments=False, include_tables=True, url=link)
                            if not body or len(body) < 500:
                                total_skipped += 1
                                continue

                            meta_data = te(resp2.text, output_format="json", url=link, include_comments=False)
                            title = author = subtitle = section_name = None
                            if meta_data:
                                try:
                                    meta = json.loads(meta_data)
                                    title = meta.get("title")
                                    author = meta.get("author")
                                    subtitle = meta.get("subtitle")
                                    section_name = meta.get("categories", [None])[0] if meta.get("categories") else None
                                except:
                                    pass

                            if not title:
                                og = BeautifulSoup(resp2.text, "lxml").find("meta", property="og:title")
                                if og and og.get("content"):
                                    title = og["content"].strip()

                            word_count = len(body.split())

                            conn.execute(
                                """INSERT INTO articles (canonical_url, outlet_id, title, subtitle, author, section,
                                   body_text, published_date, word_count, source_type, is_complete, language, collection_date)
                                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'en', ?)""",
                                (link, outlet_id, title, subtitle, author, section_name, body, pub_date,
                                 word_count, datetime.utcnow().isoformat()),
                            )
                            conn.commit()
                            page_new += 1
                            section_new += 1
                            outlet_new += 1
                            total_new += 1

                        except Exception as e:
                            logger.debug(f"Article error: {e}")

                    if page_new > 0 or page % 50 == 0:
                        logger.info(f"  {section} p{page}: +{page_new} ({total_new} total)")

                    # Stop section if too many consecutive old articles
                    if old_count >= 5:
                        break

                except Exception as e:
                    logger.debug(f"Page error: {e}")
                    break

            if section_new > 0:
                logger.info(f"  {section}: {section_new} new articles")

        if outlet_new > 0:
            logger.info(f"  {domain}: {outlet_new} new articles total")

    logger.info(f"\nDONE: +{total_new} new articles for 2021-2025 (skipped {total_skipped} short)")
    conn.close()


if __name__ == "__main__":
    main()
