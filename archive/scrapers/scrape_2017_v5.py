#!/usr/bin/env python3
"""Scrape 2017 articles using Wayback Machine CDX API and Google News."""

import sqlite3
import time
import logging
import re
import hashlib
import json
from datetime import datetime
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s',
    handlers=[
        logging.FileHandler('/home/shuvam/codes/indian_news/data/logs/scrape_2017_v5.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
RATE_LIMIT = 3  # Slower for Wayback
MIN_BODY_LEN = 500
YEAR = 2017

session = requests.Session()
session.headers.update({
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
})

OUTLETS = {
    'toi': {
        'outlet_id': 1,
        'base': 'https://timesofindia.indiatimes.com',
        'sections': ['/india', '/world', '/business', '/sports', '/opinion'],
    },
    'hindu': {
        'outlet_id': 2,
        'base': 'https://www.thehindu.com',
        'sections': ['/news/national', '/news/international', '/opinion', '/editorial', '/business', '/sport'],
    },
    'ie': {
        'outlet_id': 3,
        'base': 'https://indianexpress.com',
        'sections': ['/section/india', '/section/world', '/section/opinion'],
    },
    'ht': {
        'outlet_id': 4,
        'base': 'https://www.hindustantimes.com',
        'sections': ['/india-news', '/world-news', '/opinion'],
    },
    'et': {
        'outlet_id': 5,
        'base': 'https://economictimes.indiatimes.com',
        'sections': ['/news/economy', '/industry', '/markets'],
    },
    'ndtv': {
        'outlet_id': 7,
        'base': 'https://www.ndtv.com',
        'sections': ['/india-news', '/world-news', '/business'],
    },
    'wire': {
        'outlet_id': 13,
        'base': 'https://thewire.in',
        'sections': ['/politics', '/india', '/world'],
    },
    'scroll': {
        'outlet_id': 14,
        'base': 'https://scroll.in',
        'sections': ['/latest'],
    },
    'firstpost': {
        'outlet_id': 20,
        'base': 'https://www.firstpost.com',
        'sections': ['/category/india', '/category/world'],
    },
}


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def compute_hash(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def hash_exists(conn, content_hash):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?",
        (content_hash,)
    ).fetchone()
    return row is not None


def extract_article(url):
    """Fetch and extract article content from Wayback or live."""
    try:
        resp = session.get(url, timeout=20)
        if resp.status_code != 200:
            return None

        html = resp.text

        # Extract with trafilatura
        result = trafilatura.extract(
            html,
            include_comments=False,
            include_tables=True,
            include_links=False,
            output_format='txt',
            url=url,
        )

        if not result or len(result) < MIN_BODY_LEN:
            return None

        soup = BeautifulSoup(html, 'html.parser')

        # Title
        title = None
        og_title = soup.find('meta', property='og:title')
        if og_title:
            title = og_title.get('content', '').strip()
        if not title:
            title_tag = soup.find('title')
            if title_tag:
                title = title_tag.get_text(strip=True)

        # Author
        author = None
        for meta in soup.find_all('meta'):
            prop = meta.get('property', '') or meta.get('name', '')
            if prop in ('author', 'article:author', 'sailthru.author'):
                author = meta.get('content', '').strip()
                break

        # Date - try multiple approaches
        date_str = None
        for meta in soup.find_all('meta'):
            prop = meta.get('property', '') or meta.get('name', '')
            if prop in ('article:published_time', 'datePublished', 'publish-date', 'date'):
                content = meta.get('content', '')
                if content:
                    date_str = content[:10]
                    break

        if not date_str:
            time_tag = soup.find('time')
            if time_tag and time_tag.get('datetime'):
                date_str = time_tag['datetime'][:10]

        # Section
        section = None
        og_section = soup.find('meta', property='article:section')
        if og_section:
            section = og_section.get('content', '').strip()

        return {
            'title': title,
            'author': author,
            'published_date': date_str,
            'body_text': result,
            'section': section,
            'word_count': len(result.split()),
        }

    except Exception as e:
        logger.debug(f"Error extracting {url}: {e}")
        return None


def get_wayback_urls(domain, path, year=2017, limit=200):
    """Get URLs from Wayback Machine CDX API."""
    urls = []
    cdx_url = f"https://web.archive.org/cdx/search/cdx?url={domain}{path}/*&output=json&from={year}0101&to={year}1231&limit={limit}&filter=statuscode:200"

    try:
        resp = session.get(cdx_url, timeout=30)
        if resp.status_code != 200:
            return urls

        data = resp.json()
        if len(data) <= 1:
            return urls

        for row in data[1:]:
            original_url = row[2]
            timestamp = row[1]
            wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
            urls.append((original_url, wayback_url))

    except Exception as e:
        logger.debug(f"CDX error for {domain}{path}: {e}")

    return urls


def get_google_news_urls(query, year=2017, limit=100):
    """Get URLs from Google News search."""
    urls = []
    search_url = f"https://www.google.com/search?q={quote(query)}&tbs=cdr:1,cd_min:1/1/{year},cd_max:12/31/{year}&num={limit}"

    try:
        resp = session.get(search_url, timeout=15)
        if resp.status_code != 200:
            return urls

        soup = BeautifulSoup(resp.text, 'html.parser')
        for a in soup.find_all('a', href=True):
            href = a['href']
            if href.startswith('/url?q='):
                url = href.split('/url?q=')[1].split('&')[0]
                if url.startswith('http'):
                    urls.append(url)

    except Exception as e:
        logger.debug(f"Google News error: {e}")

    return urls


def insert_article(conn, url, outlet_id, article):
    """Insert article into database."""
    content_hash = compute_hash(article['body_text'])
    if hash_exists(conn, content_hash):
        return False

    try:
        conn.execute("""
            INSERT INTO articles (
                canonical_url, content_hash, outlet_id, published_date,
                published_date_precision, title, author, section,
                article_type, body_text, source_type, collection_date,
                language, word_count, is_complete, quality_score
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            url, content_hash, outlet_id, article['published_date'],
            'day', article['title'], article['author'], article['section'],
            'news', article['body_text'], 'wayback',
            datetime.utcnow().isoformat(), 'en', article['word_count'],
            1, None
        ))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def scrape_outlet_wayback(conn, outlet_name, config):
    """Scrape 2017 articles from an outlet via Wayback Machine."""
    outlet_id = config['outlet_id']
    base = config['base']
    domain = base.replace('https://', '').replace('http://', '')
    total_new = 0

    logger.info(f"=== {outlet_name} (outlet_id={outlet_id}) ===")

    for section in config['sections']:
        logger.info(f"  Section: {section}")
        urls = get_wayback_urls(domain, section, YEAR)

        if not urls:
            logger.info(f"    No Wayback URLs found")
            continue

        logger.info(f"    Found {len(urls)} Wayback URLs")

        for original_url, wayback_url in urls:
            if url_exists(conn, original_url, outlet_id):
                continue

            time.sleep(RATE_LIMIT)
            article = extract_article(wayback_url)

            if not article:
                continue

            # Check date
            if article['published_date'] and article['published_date'].startswith('2017'):
                if insert_article(conn, original_url, outlet_id, article):
                    total_new += 1
                    logger.info(f"    +1 new: {article['title'][:50]}...")

    return total_new


def scrape_google_news(conn, outlet_name, config):
    """Scrape 2017 articles from Google News."""
    outlet_id = config['outlet_id']
    base = config['base']
    domain = base.replace('https://', '').replace('http://', '')
    total_new = 0

    logger.info(f"=== {outlet_name} Google News ===")

    queries = [
        f"site:{domain} 2017",
        f"site:{domain} news 2017",
    ]

    for query in queries:
        logger.info(f"  Query: {query}")
        urls = get_google_news_urls(query, YEAR)

        if not urls:
            logger.info(f"    No Google News URLs found")
            continue

        logger.info(f"    Found {len(urls)} Google News URLs")

        for url in urls[:50]:  # Limit to 50 per query
            if url_exists(conn, url, outlet_id):
                continue

            time.sleep(RATE_LIMIT)
            article = extract_article(url)

            if not article:
                continue

            # Check date
            if article['published_date'] and article['published_date'].startswith('2017'):
                if insert_article(conn, url, outlet_id, article):
                    total_new += 1
                    logger.info(f"    +1 new: {article['title'][:50]}...")

    return total_new


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute('PRAGMA journal_mode=WAL')

    # Get initial count
    initial_count = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    logger.info(f"Initial 2017 articles: {initial_count}")

    total_new = 0

    # Method 1: Wayback Machine
    logger.info("\n=== WAYBACK MACHINE ===")
    for outlet_name, config in OUTLETS.items():
        try:
            new = scrape_outlet_wayback(conn, outlet_name, config)
            total_new += new
            logger.info(f"  {outlet_name}: +{new} new via Wayback")
        except Exception as e:
            logger.error(f"  {outlet_name} Wayback failed: {e}")

    # Method 2: Google News
    logger.info("\n=== GOOGLE NEWS ===")
    for outlet_name, config in OUTLETS.items():
        try:
            new = scrape_google_news(conn, outlet_name, config)
            total_new += new
            logger.info(f"  {outlet_name}: +{new} new via Google News")
        except Exception as e:
            logger.error(f"  {outlet_name} Google News failed: {e}")

    # Final count
    final_count = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    logger.info(f"\n=== DONE ===")
    logger.info(f"Initial 2017 articles: {initial_count}")
    logger.info(f"New articles added: {total_new}")
    logger.info(f"Final 2017 articles: {final_count}")

    conn.close()


if __name__ == '__main__':
    main()
