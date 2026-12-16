#!/usr/bin/env python3
"""Scrape 2021-2025 articles from all major Indian news outlets via section pages."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger(__name__)

DB = '/home/shuvam/codes/indian_news/data/news.db'
RATE = 2
MIN_YEAR = 2021
MAX_YEAR = 2025

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
}

OUTLETS = [
    {
        'name': 'toi', 'base': 'https://timesofindia.indiatimes.com',
        'sections': [
            ('/india', '?page={N}'), ('/world', '?page={N}'), ('/business', '?page={N}'),
            ('/sports', '?page={N}'), ('/opinion', '?page={N}'), ('/elections', '?page={N}'),
            ('/city', '?page={N}'), ('/environment', '?page={N}'),
        ],
        'max_pages': 500, 'link_pattern': r'/articleshow/\d+\.cms',
    },
    {
        'name': 'the_hindu', 'base': 'https://www.thehindu.com',
        'sections': [
            ('/news/national', '/page/{N}/'), ('/news/international', '/page/{N}/'),
            ('/opinion', '/page/{N}/'), ('/editorial', '/page/{N}/'),
            ('/business', '/page/{N}/'), ('/sport', '/page/{N}/'), ('/sci-tech', '/page/{N}/'),
        ],
        'max_pages': 200, 'link_pattern': r'/article\d+\.ece',
    },
    {
        'name': 'indian_express', 'base': 'https://indianexpress.com',
        'sections': [
            ('/section/india', '/page/{N}/'), ('/section/world', '/page/{N}/'),
            ('/section/opinion', '/page/{N}/'), ('/section/politics', '/page/{N}/'),
            ('/section/explained', '/page/{N}/'), ('/section/business', '/page/{N}/'),
            ('/section/sports', '/page/{N}/'),
        ],
        'max_pages': 300, 'link_pattern': r'/article/',
    },
    {
        'name': 'hindustan_times', 'base': 'https://www.hindustantimes.com',
        'sections': [
            ('/india-news', '?page={N}'), ('/world-news', '?page={N}'),
            ('/opinion', '?page={N}'), ('/business', '?page={N}'),
            ('/sports', '?page={N}'), ('/education', '?page={N}'), ('/cities', '?page={N}'),
        ],
        'max_pages': 300, 'link_pattern': r'/story-',
    },
    {
        'name': 'economic_times', 'base': 'https://economictimes.indiatimes.com',
        'sections': [
            ('/news/economy', '?page={N}'), ('/industry', '?page={N}'),
            ('/markets', '?page={N}'), ('/news', '?page={N}'),
            ('/opinion', '?page={N}'), ('/tech', '?page={N}'),
        ],
        'max_pages': 300, 'link_pattern': r'/articleshow/\d+\.cms',
    },
    {
        'name': 'moneycontrol', 'base': 'https://www.moneycontrol.com',
        'sections': [
            ('/news/business', '/page/{N}'), ('/news/economy', '/page/{N}'),
            ('/news/markets', '/page/{N}'), ('/news/ipo', '/page/{N}'),
            ('/news/commodities', '/page/{N}'), ('/news/technology', '/page/{N}'),
        ],
        'max_pages': 300, 'link_pattern': r'/news/',
    },
    {
        'name': 'livemint', 'base': 'https://www.livemint.com',
        'sections': [
            ('/industry', '/page/{N}'), ('/politics', '/page/{N}'),
            ('/opinion', '/page/{N}'), ('/markets', '/page/{N}'),
            ('/companies', '/page/{N}'), ('/technology', '/page/{N}'),
        ],
        'max_pages': 200, 'link_pattern': r'/\w+/',
    },
    {
        'name': 'firstpost', 'base': 'https://www.firstpost.com',
        'sections': [
            ('/category/india', '/page/{N}/'), ('/category/world', '/page/{N}/'),
            ('/category/politics', '/page/{N}/'), ('/category/business', '/page/{N}/'),
            ('/category/tech', '/page/{N}/'), ('/category/sports', '/page/{N}/'),
        ],
        'max_pages': 300, 'link_pattern': r'/category/',
    },
    {
        'name': 'the_wire', 'base': 'https://thewire.in',
        'sections': [
            ('/politics', '/page/{N}/'), ('/india', '/page/{N}/'),
            ('/world', '/page/{N}/'), ('/economy', '/page/{N}/'),
            ('/science', '/page/{N}/'), ('/culture', '/page/{N}/'), ('/sports', '/page/{N}/'),
        ],
        'max_pages': 300, 'link_pattern': r'/\w+/',
    },
    {
        'name': 'scroll', 'base': 'https://scroll.in',
        'sections': [
            ('/category/politics', '/page/{N}'), ('/category/india', '/page/{N}'),
            ('/category/world', '/page/{N}'), ('/category/culture', '/page/{N}'),
            ('/category/business-and-economy', '/page/{N}'),
        ],
        'max_pages': 300, 'link_pattern': r'/article/',
    },
    {
        'name': 'the_print', 'base': 'https://theprint.in',
        'sections': [
            ('/national', '/page/{N}/'), ('/politics', '/page/{N}/'),
            ('/opinion', '/page/{N}/'), ('/explained', '/page/{N}/'),
            ('/world', '/page/{N}/'), ('/economy', '/page/{N}/'),
        ],
        'max_pages': 200, 'link_pattern': r'/',
    },
    {
        'name': 'ndtv', 'base': 'https://www.ndtv.com',
        'sections': [
            ('/india-news', '?page={N}'), ('/world-news', '?page={N}'),
            ('/business', '?page={N}'), ('/science', '?page={N}'),
            ('/sports', '?page={N}'), ('/opinion', '?page={N}'),
        ],
        'max_pages': 200, 'link_pattern': r'/\d{5,}',
    },
    {
        'name': 'alt_news', 'base': 'https://www.altnews.in',
        'sections': [
            ('/fact-check', '/page/{N}/'), ('/category/news', '/page/{N}/'),
        ],
        'max_pages': 200, 'link_pattern': r'/',
    },
    {
        'name': 'india_today', 'base': 'https://www.indiatoday.in',
        'sections': [
            ('/india', '?page={N}'), ('/world', '?page={N}'),
            ('/business', '?page={N}'), ('/science', '?page={N}'),
            ('/opinion', '?page={N}'), ('/sports', '?page={N}'),
        ],
        'max_pages': 200, 'link_pattern': r'/',
    },
]


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (slug, name, type) VALUES (?, ?, 'digital')", (slug, slug))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()[0]


def url_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone() is not None


def extract_date(html, url):
    """Try to extract published date from article."""
    soup = BeautifulSoup(html, 'html.parser')
    # meta tags
    for tag in soup.find_all('meta'):
        prop = tag.get('property', '') or tag.get('name', '')
        content = tag.get('content', '')
        if prop in ('article:published_time', 'publish-date', 'date', 'og:article:published_time') and content:
            try:
                return datetime.fromisoformat(content.replace('Z', '+00:00')).strftime('%Y-%m-%d')
            except:
                pass
    # Try URL patterns
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r'/(\d{4})-(\d{2})-(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def extract_body(html, url):
    body = trafilatura_extract(html, url=url, include_comments=False, include_tables=True)
    return body if body and len(body) >= 500 else None


def extract_links(html, base, pattern):
    soup = BeautifulSoup(html, 'html.parser')
    links = set()
    for a in soup.find_all('a', href=True):
        href = a['href']
        if href.startswith('/'):
            href = base + href
        if base in href and re.search(pattern, href):
            links.add(href.split('?')[0].split('#')[0])
    return links


def scrape_outlet(conn, outlet, session):
    name = outlet['name']
    base = outlet['base']
    outlet_id = get_outlet_id(conn, name)
    total_new = 0
    total_dup = 0

    for section_path, page_pattern in outlet['sections']:
        old_articles = 0
        consecutive_old = 0

        for page in range(1, outlet['max_pages'] + 1):
            if page_pattern.startswith('?'):
                url = f"{base}{section_path}{page_pattern.format(N=page)}"
            else:
                url = f"{base}{section_path}{page_pattern.format(N=page)}"

            try:
                time.sleep(RATE)
                resp = session.get(url, headers=HEADERS, timeout=15)
                if resp.status_code != 200:
                    break
            except Exception as e:
                logger.debug(f"  Fetch error {url}: {e}")
                break

            links = extract_links(resp.text, base, outlet['link_pattern'])
            if not links:
                break

            page_new = 0
            page_old = 0
            for link in links:
                if url_exists(conn, link):
                    total_dup += 1
                    page_old += 1
                    continue

                try:
                    time.sleep(RATE)
                    art_resp = session.get(link, headers=HEADERS, timeout=15)
                    if art_resp.status_code != 200:
                        continue
                except:
                    continue

                body = extract_body(art_resp.text, link)
                if not body:
                    continue

                date_str = extract_date(art_resp.text, link)
                if date_str:
                    try:
                        year = int(date_str[:4])
                        if year < MIN_YEAR or year > MAX_YEAR:
                            page_old += 1
                            continue
                    except:
                        continue
                else:
                    continue

                # Extract title
                soup = BeautifulSoup(art_resp.text, 'html.parser')
                title_tag = soup.find('h1')
                title = title_tag.get_text(strip=True) if title_tag else ''

                # Extract author
                author = ''
                for tag in soup.find_all('meta'):
                    prop = tag.get('property', '') or tag.get('name', '')
                    if prop in ('article:author', 'author', 'sailthru.author'):
                        author = tag.get('content', '')
                        break
                if not author:
                    byline = soup.find(class_=re.compile(r'author|byline', re.I))
                    if byline:
                        author = byline.get_text(strip=True)

                word_count = len(body.split())

                try:
                    conn.execute("""
                        INSERT OR IGNORE INTO articles
                        (canonical_url, outlet_id, title, author, body_text, published_date,
                         word_count, source_type, collection_date, language, article_type, is_complete)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (link, outlet_id, title[:500], author[:200], body, date_str,
                          word_count, 'direct_scrape', datetime.utcnow().isoformat(), 'en', 'news', 1))
                    conn.commit()
                    page_new += 1
                    total_new += 1
                except Exception as e:
                    logger.debug(f"  Insert error: {e}")

            old_articles += page_old
            consecutive_old = consecutive_old + 1 if page_old > page_new else 0

            if total_new % 20 == 0 and total_new > 0:
                logger.info(f"  [{name}] {section_path} p{page}: +{total_new} total")

            if consecutive_old >= 3:
                break

    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    grand_total = 0
    for outlet in OUTLETS:
        logger.info(f"=== {outlet['name']} ===")
        try:
            n = scrape_outlet(conn, outlet, session)
            grand_total += n
            logger.info(f"  {outlet['name']}: +{n} articles")
        except Exception as e:
            logger.error(f"  {outlet['name']} failed: {e}")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\nTotal articles in DB: {total}")
    logger.info(f"This run: +{grand_total}")
    conn.close()


if __name__ == '__main__':
    main()
