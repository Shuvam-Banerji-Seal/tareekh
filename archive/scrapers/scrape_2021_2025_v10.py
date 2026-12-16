"""Scrape articles from major Indian news outlets.

Simple approach: fetch articles from section pages, insert if not already in DB.
No date filtering from listing pages - dates are extracted from article pages.
"""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger(__name__)

DB = '/home/shuvam/codes/indian_news/data/news.db'
RATE_LIMIT = 2

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36',
    'Accept': 'text/html,application/xhtml+xml',
}


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA synchronous=NORMAL')
    conn.execute('PRAGMA cache_size=-64000')
    return conn


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < 500:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta else None
    author = meta.author if meta else None
    date = meta.date if meta else None

    if not title:
        soup = BeautifulSoup(html, 'lxml')
        og = soup.find('meta', property='og:title')
        if og and og.get('content'):
            title = og['content'].strip()
        else:
            h1 = soup.find('h1')
            if h1:
                title = h1.get_text(strip=True)

    if not author:
        soup = BeautifulSoup(html, 'lxml')
        for meta_name in ['author', 'article:author']:
            m = soup.find('meta', attrs={'name': meta_name}) or soup.find('meta', property=meta_name)
            if m and m.get('content'):
                author = m['content'].strip()
                break

    if not date:
        soup = BeautifulSoup(html, 'lxml')
        for meta_name in ['article:published_time', 'datePublished']:
            m = soup.find('meta', property=meta_name) or soup.find('meta', attrs={'name': meta_name})
            if m and m.get('content'):
                date = m['content'][:10]
                break

    return {
        'title': title,
        'author': author,
        'body_text': body,
        'published_date': date,
        'word_count': len(body.split()),
    }


def insert_article(conn, url, outlet_id, data):
    if url_exists(conn, url, outlet_id):
        return False
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
                published_date, word_count, source_type, language, is_complete,
                quality_score, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 'en', 1, 0.8, ?)
        """, (
            url, outlet_id, data.get('title'), data.get('author'),
            data['body_text'], data.get('published_date'), data.get('word_count'),
            datetime.utcnow().isoformat(),
        ))
        conn.commit()
        return True
    except Exception:
        return False


def fetch_page(session, url):
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code == 200:
            return resp
    except Exception:
        pass
    return None


def scrape_outlet(conn, session, outlet_id, base_url, sections, paginate, link_pattern, slug, max_pages=20):
    """Scrape articles from outlet section pages."""
    total_new = 0

    for section in sections:
        section_new = 0
        empty_pages = 0

        for page_num in range(1, max_pages + 1):
            if page_num == 1:
                url = base_url + section
            else:
                url = base_url + section + paginate.format(page=page_num)

            time.sleep(RATE_LIMIT)
            resp = fetch_page(session, url)
            if not resp:
                break

            soup = BeautifulSoup(resp.text, 'lxml')

            # Find article links
            links = set()
            for a in soup.find_all('a', href=True):
                href = a['href']
                if href.startswith('/'):
                    href = base_url + href
                if re.search(link_pattern, href):
                    href = href.split('?')[0].split('#')[0]
                    links.add(href)

            if not links:
                empty_pages += 1
                if empty_pages >= 3:
                    break
                continue

            empty_pages = 0
            page_new = 0

            for link in links:
                if url_exists(conn, link, outlet_id):
                    continue

                time.sleep(RATE_LIMIT)
                art_resp = fetch_page(session, link)
                if not art_resp:
                    continue

                data = extract_article(art_resp.text, link)
                if data:
                    if insert_article(conn, link, outlet_id, data):
                        page_new += 1
                        total_new += 1
                        section_new += 1

            if page_new > 0:
                logger.info(f"  [{slug}] {section} p{page_num}: +{page_new} ({total_new} total)")

            if page_new == 0:
                empty_pages += 1
                if empty_pages >= 5:
                    break

        logger.info(f"  [{slug}] {section}: {section_new} new")

    return total_new


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)
    grand_total = 0

    outlets = [
        {'slug': 'toi', 'outlet_id': 1,
         'base': 'https://timesofindia.indiatimes.com',
         'sections': ['/india', '/world', '/business', '/sports', '/opinion', '/elections', '/city'],
         'paginate': '?page={page}',
         'link_pattern': r'timesofindia\.indiatimes\.com/.+/articleshow/'},
        {'slug': 'the_hindu', 'outlet_id': 2,
         'base': 'https://www.thehindu.com',
         'sections': ['/news/national', '/news/international', '/opinion', '/editorial', '/business', '/sport'],
         'paginate': '?page={page}',
         'link_pattern': r'thehindu\.com/.+/\d+\.ece'},
        {'slug': 'indian_express', 'outlet_id': 3,
         'base': 'https://indianexpress.com',
         'sections': ['/section/india', '/section/world', '/section/opinion', '/section/politics'],
         'paginate': '/page/{page}/',
         'link_pattern': r'indianexpress\.com/article/'},
        {'slug': 'hindustan_times', 'outlet_id': 4,
         'base': 'https://www.hindustantimes.com',
         'sections': ['/india-news', '/world-news', '/opinion', '/business', '/sports'],
         'paginate': '?page={page}',
         'link_pattern': r'hindustantimes\.com/.+/\w{10,}'},
        {'slug': 'economic_times', 'outlet_id': 5,
         'base': 'https://economictimes.indiatimes.com',
         'sections': ['/news/economy', '/industry', '/markets', '/news', '/opinion'],
         'paginate': '?page={page}',
         'link_pattern': r'economictimes\.indiatimes\.com/.+/articleshow/'},
        {'slug': 'moneycontrol', 'outlet_id': 19,
         'base': 'https://www.moneycontrol.com',
         'sections': ['/news/business', '/news/economy', '/news/markets'],
         'paginate': '/page/{page}',
         'link_pattern': r'moneycontrol\.com/news/'},
        {'slug': 'firstpost', 'outlet_id': 20,
         'base': 'https://www.firstpost.com',
         'sections': ['/category/india', '/category/world', '/category/politics', '/category/business'],
         'paginate': '/page/{page}/',
         'link_pattern': r'firstpost\.com/\w+/'},
        {'slug': 'the_wire', 'outlet_id': 13,
         'base': 'https://thewire.in',
         'sections': ['/politics', '/india', '/world', '/economy', '/science', '/culture'],
         'paginate': '/page/{page}/',
         'link_pattern': r'thewire\.in/\w+/'},
        {'slug': 'scroll', 'outlet_id': 14,
         'base': 'https://scroll.in',
         'sections': ['/category/politics', '/category/india', '/category/world'],
         'paginate': '/page/{page}',
         'link_pattern': r'scroll\.in/article/'},
        {'slug': 'the_print', 'outlet_id': 15,
         'base': 'https://theprint.in',
         'sections': ['/national', '/politics', '/opinion', '/explained', '/world'],
         'paginate': '/page/{page}/',
         'link_pattern': r'theprint\.in/\w+/'},
        {'slug': 'ndtv', 'outlet_id': 7,
         'base': 'https://www.ndtv.com',
         'sections': ['/india-news', '/world-news', '/business', '/science', '/sports', '/opinion'],
         'paginate': '?page={page}',
         'link_pattern': r'ndtv\.com/.+/\d+'},
        {'slug': 'alt_news', 'outlet_id': 16,
         'base': 'https://www.altnews.in',
         'sections': ['/fact-check', '/category/news'],
         'paginate': '/page/{page}/',
         'link_pattern': r'altnews\.in/'},
        {'slug': 'india_today', 'outlet_id': 8,
         'base': 'https://www.indiatoday.in',
         'sections': ['/india', '/world', '/business', '/science', '/opinion'],
         'paginate': '?page={page}',
         'link_pattern': r'indiatoday\.in/.+/\d{4}-\d{2}-\d{2}'},
    ]

    for outlet in outlets:
        logger.info(f"=== {outlet['slug']} ===")
        try:
            n = scrape_outlet(
                conn, session, outlet['outlet_id'], outlet['base'],
                outlet['sections'], outlet['paginate'], outlet['link_pattern'],
                outlet['slug'], max_pages=15,
            )
            grand_total += n
            logger.info(f"  {outlet['slug']}: {n} new")
        except Exception as e:
            logger.error(f"  {outlet['slug']} failed: {e}")

    # Summary
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    y2021 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2021%'").fetchone()[0]
    y2022 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2022%'").fetchone()[0]
    y2023 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2023%'").fetchone()[0]
    y2024 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2024%'").fetchone()[0]
    y2025 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2025%'").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {grand_total} new articles")
    logger.info(f"Total: {total}")
    logger.info(f"2021: {y2021} | 2022: {y2022} | 2023: {y2023} | 2024: {y2024} | 2025: {y2025}")

    conn.close()


if __name__ == '__main__':
    main()
