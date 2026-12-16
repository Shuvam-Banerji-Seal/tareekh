#!/usr/bin/env python3
"""2017 Indian news scraper using news site sitemaps.
The Quint has daily sitemaps with 2017 articles.
Also tries other sites' sitemaps and RSS feeds.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import json
import time
import re
import os
import sqlite3
import requests
from datetime import datetime, timedelta
from bs4 import BeautifulSoup
from db_queue import enqueue_to_shard

SHARD_ID = 21
DB_PATH = "data/news.db"
FETCH_DELAY = 1.5  # seconds between article fetches
SITEMAP_DELAY = 3  # seconds between sitemap fetches
TARGET_ARTICLES = 2000


def get_existing_urls():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    c = conn.cursor()
    c.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2017%'")
    urls = set(r[0] for r in c.fetchall())
    conn.close()
    return urls


def fetch_page(session, url, timeout=20):
    """Fetch a URL and return text."""
    try:
        r = session.get(url, timeout=timeout)
        if r.status_code == 200:
            return r.text
    except Exception as e:
        pass
    return None


def extract_title_body(html):
    """Extract title and body from article HTML."""
    if not html or len(html) < 500:
        return None, None

    soup = BeautifulSoup(html, 'lxml')

    # Title
    title = None
    # Try og:title first
    og = soup.find('meta', property='og:title')
    if og and og.get('content'):
        title = og['content'].strip()
    if not title:
        t = soup.find('title')
        if t:
            title = t.get_text().strip()
            for sep in [' - ', ' | ', ' :: ', ' » ', ' – ', ' _ ']:
                if sep in title:
                    title = title.split(sep)[0].strip()
    if not title:
        h1 = soup.find('h1')
        if h1:
            title = h1.get_text().strip()

    # Body - use trafilatura if available, otherwise fallback
    try:
        import trafilatura
        body = trafilatura.extract(html, include_comments=False, include_tables=True)
        if body and len(body) > 200:
            return title, body
    except:
        pass

    # Fallback: extract paragraphs
    paragraphs = []
    for p in soup.find_all('p'):
        text = p.get_text().strip()
        if len(text) > 30:
            paragraphs.append(text)
    body = ' '.join(paragraphs)

    if title and len(title) > 5 and body and len(body) > 100:
        return title.strip(), body.strip()
    return None, None


def extract_date_from_meta(html, url):
    """Extract date from HTML meta tags or URL."""
    soup = BeautifulSoup(html, 'lxml')

    # Try meta tags
    for prop in ['article:published_time', 'datePublished', 'publish-date', 'date']:
        m = soup.find('meta', property=prop) or soup.find('meta', attrs={'name': prop})
        if m and m.get('content'):
            val = m['content'][:10]
            try:
                datetime.strptime(val, '%Y-%m-%d')
                return val
            except:
                pass

    # JSON-LD
    for script in soup.find_all('script', type='application/ld+json'):
        try:
            data = json.loads(script.string)
            if isinstance(data, dict):
                dp = data.get('datePublished', '')
                if dp:
                    return dp[:10]
            elif isinstance(data, list):
                for item in data:
                    dp = item.get('datePublished', '')
                    if dp:
                        return dp[:10]
        except:
            pass

    # URL patterns
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    return None


# ============================================================
# SITE-SPECIFIC SCRAPERS
# ============================================================

def get_quint_urls_2017(session):
    """Get 2017 article URLs from The Quint's daily sitemaps."""
    urls = []
    base = "https://www.thequint.com/sitemap/sitemap-daily-"

    # Generate date range for 2017
    start = datetime(2017, 1, 1)
    end = datetime(2017, 12, 31)
    current = start

    while current <= end:
        date_str = current.strftime('%Y-%m-%d')
        sitemap_url = f"{base}{date_str}.xml"

        time.sleep(SITEMAP_DELAY)
        text = fetch_page(session, sitemap_url)
        if text:
            found = re.findall(r'<loc>(.*?)</loc>', text)
            # Filter for article URLs (not section pages)
            articles = [u for u in found if '/news/' in u or '/opinion/' in u or '/politics/' in u or '/explainers/' in u]
            urls.extend([(u, date_str) for u in articles])

        current += timedelta(days=1)

    return urls


def get_wire_urls_2017(session):
    """Get 2017 article URLs from The Wire."""
    urls = []
    base = "https://thewire.in"

    # The Wire uses page-based pagination
    sections = ['/politics', '/india', '/world', '/economy', '/science', '/culture']
    for section in sections:
        for page in range(1, 50):  # Go deep to find 2017 articles
            time.sleep(SITEMAP_DELAY)
            url = f"{base}{section}/page/{page}"
            text = fetch_page(session, url)
            if not text:
                break

            soup = BeautifulSoup(text, 'lxml')
            links = set()
            for a in soup.find_all('a', href=True):
                href = a['href']
                if re.search(r'thewire\.in/\d+', href):
                    if not href.startswith('http'):
                        href = base + href
                    links.add(href.split('?')[0])

            if not links:
                break

            # Check if any are 2017
            found_2017 = False
            for link in links:
                # Try to determine date from the page content
                urls.append((link, '2017-01-01'))
                found_2017 = True

            if not found_2017 and page > 5:
                break

    return urls


def get_firstpost_urls_2017(session):
    """Get 2017 article URLs from Firstpost."""
    urls = []
    base = "https://www.firstpost.com"

    # Firstpost monthly sitemaps
    for month in range(1, 13):
        sitemap_url = f"{base}/sitemap/{month:02d}-2017.xml"
        time.sleep(SITEMAP_DELAY)
        text = fetch_page(session, sitemap_url)
        if text:
            found = re.findall(r'<loc>(.*?)</loc>', text)
            urls.extend([(u, f'2017-{month:02d}-01') for u in found if '.html' in u])

    return urls


def get_indiatoday_urls_2017(session):
    """Get 2017 article URLs from India Today."""
    urls = []

    # India Today sitemap index
    sitemap_url = "https://www.indiatoday.in/sitemap.xml"
    time.sleep(SITEMAP_DELAY)
    text = fetch_page(session, sitemap_url)
    if text:
        sub_sitemaps = re.findall(r'<loc>(.*?)</loc>', text)
        for sm in sub_sitemaps:
            if '2017' in sm:
                time.sleep(SITEMAP_DELAY)
                sm_text = fetch_page(session, sm)
                if sm_text:
                    found = re.findall(r'<loc>(.*?)</loc>', sm_text)
                    urls.extend([(u, '2017-01-01') for u in found])

    return urls


def get_deccanherald_urls_2017(session):
    """Get 2017 URLs from Deccan Herald."""
    urls = []
    base = "https://www.deccanherald.com"

    # Try sitemap
    sitemap_url = f"{base}/sitemap.xml"
    time.sleep(SITEMAP_DELAY)
    text = fetch_page(session, sitemap_url)
    if text:
        sub_sitemaps = re.findall(r'<loc>(.*?)</loc>', text)
        for sm in sub_sitemaps:
            if '2017' in sm:
                time.sleep(SITEMAP_DELAY)
                sm_text = fetch_page(session, sm)
                if sm_text:
                    found = re.findall(r'<loc>(.*?)</loc>', sm_text)
                    urls.extend([(u, '2017-01-01') for u in found])

    return urls


def get_rediff_urls_2017(session):
    """Get 2017 URLs from Rediff."""
    urls = []
    base = "https://www.rediff.com"

    # Rediff news archive
    sections = ['/news', '/column']
    for section in sections:
        for year_page in range(1, 30):
            time.sleep(SITEMAP_DELAY)
            url = f"{base}{section}/page/{year_page}"
            text = fetch_page(session, url)
            if not text:
                break
            soup = BeautifulSoup(text, 'lxml')
            links = set()
            for a in soup.find_all('a', href=True):
                href = a['href']
                if 'rediff.com' in href and ('/news/' in href or '/column/' in href):
                    links.add(href.split('?')[0])
            urls.extend([(u, '2017-01-01') for u in links])

    return urls


def get_outlook_urls_2017(session):
    """Get 2017 URLs from Outlook India."""
    urls = []
    base = "https://www.outlookindia.com"

    # Outlook sitemap
    sitemap_url = f"{base}/sitemap.xml"
    time.sleep(SITEMAP_DELAY)
    text = fetch_page(session, sitemap_url)
    if text:
        sub_sitemaps = re.findall(r'<loc>(.*?)</loc>', text)
        for sm in sub_sitemaps:
            if '2017' in sm:
                time.sleep(SITEMAP_DELAY)
                sm_text = fetch_page(session, sm)
                if sm_text:
                    found = re.findall(r'<loc>(.*?)</loc>', sm_text)
                    urls.extend([(u, '2017-01-01') for u in found])

    return urls


def get_theprint_urls_2017(session):
    """Get 2017 URLs from The Print."""
    urls = []
    base = "https://theprint.in"

    # The Print sitemap
    sitemap_url = f"{base}/sitemap.xml"
    time.sleep(SITEMAP_DELAY)
    text = fetch_page(session, sitemap_url)
    if text:
        sub_sitemaps = re.findall(r'<loc>(.*?)</loc>', text)
        for sm in sub_sitemaps:
            if '2017' in sm:
                time.sleep(SITEMAP_DELAY)
                sm_text = fetch_page(session, sm)
                if sm_text:
                    found = re.findall(r'<loc>(.*?)</loc>', sm_text)
                    urls.extend([(u, '2017-01-01') for u in found])

    return urls


def get_tribune_urls_2017(session):
    """Get 2017 URLs from Tribune India."""
    urls = []
    base = "https://www.tribuneindia.com"

    # Tribune sitemap
    sitemap_url = f"{base}/sitemap.xml"
    time.sleep(SITEMAP_DELAY)
    text = fetch_page(session, sitemap_url)
    if text:
        sub_sitemaps = re.findall(r'<loc>(.*?)</loc>', text)
        for sm in sub_sitemaps:
            if '2017' in sm:
                time.sleep(SITEMAP_DELAY)
                sm_text = fetch_page(session, sm)
                if sm_text:
                    found = re.findall(r'<loc>(.*?)</loc>', sm_text)
                    urls.extend([(u, '2017-01-01') for u in found])

    return urls


# ============================================================
# MAIN SCRAPER
# ============================================================

OUTLET_SLUGS = {
    'thequint.com': 'the_quint',
    'thewire.in': 'the_wire',
    'firstpost.com': 'firstpost',
    'indiatoday.in': 'india_today',
    'deccanherald.com': 'deccan_herald',
    'rediff.com': 'rediff',
    'outlookindia.com': 'outlook',
    'theprint.in': 'the_print',
    'tribuneindia.com': 'tribune',
}


def get_slug(url):
    """Get outlet slug from URL."""
    for domain, slug in OUTLET_SLUGS.items():
        if domain in url:
            return slug
    return None


def process_url_list(url_date_pairs, session, existing_urls, label=""):
    """Fetch articles from URL list and enqueue."""
    added = 0
    failed = 0
    skipped = 0
    total = len(url_date_pairs)

    print(f"\n  Processing {total} URLs from {label}...")

    for i, (url, est_date) in enumerate(url_date_pairs):
        # Check existing
        norm_url = url.split('?')[0].split('#')[0]
        if norm_url in existing_urls:
            skipped += 1
            continue

        slug = get_slug(url)
        if not slug:
            continue

        time.sleep(FETCH_DELAY)

        html = fetch_page(session, url)
        if not html:
            failed += 1
            continue

        title, body = extract_title_body(html)
        if not title or not body:
            failed += 1
            continue

        date = extract_date_from_meta(html, url)
        if not date:
            date = est_date

        # Only keep 2017 articles
        if not date.startswith('2017'):
            skipped += 1
            continue

        article = {
            'canonical_url': norm_url,
            'title': title,
            'body_text': body,
            'published_date': date,
            'outlet_slug': slug,
            'source_type': 'direct_scrape',
        }

        enqueue_to_shard(article, SHARD_ID)
        existing_urls.add(norm_url)
        added += 1

        if added % 25 == 0:
            print(f"    [{i+1}/{total}] +{added} enqueued, {failed} failed, {skipped} skipped")

    print(f"  {label} DONE: {added} enqueued, {failed} failed, {skipped} skipped")
    return added


def main():
    print("=" * 60)
    print("2017 Indian News - Sitemap Scraper")
    print("=" * 60)

    existing = get_existing_urls()
    print(f"Existing 2017 URLs in DB: {len(existing)}")
    total_added = 0

    session = requests.Session()
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    })

    # 1. The Quint - daily sitemaps (highest yield)
    print("\n--- The Quint (daily sitemaps) ---")
    try:
        quint_urls = get_quint_urls_2017(session)
        print(f"  Found {len(quint_urls)} URLs from Quint sitemaps")
        added = process_url_list(quint_urls, session, existing, "The Quint")
        total_added += added
    except Exception as e:
        print(f"  Quint error: {e}")
        import traceback; traceback.print_exc()

    # Check if we've reached target
    if total_added >= TARGET_ARTICLES:
        print(f"\nTARGET REACHED: {total_added} articles enqueued")
        return

    # 2. Other outlets
    scrapers = [
        ("Firstpost", get_firstpost_urls_2017),
        ("India Today", get_indiatoday_urls_2017),
        ("Deccan Herald", get_deccanherald_urls_2017),
        ("Outlook", get_outlook_urls_2017),
        ("The Print", get_theprint_urls_2017),
        ("Tribune", get_tribune_urls_2017),
    ]

    for label, scraper in scrapers:
        if total_added >= TARGET_ARTICLES:
            break
        print(f"\n--- {label} ---")
        try:
            urls = scraper(session)
            print(f"  Found {len(urls)} URLs")
            if urls:
                added = process_url_list(urls, session, existing, label)
                total_added += added
        except Exception as e:
            print(f"  {label} error: {e}")

    print(f"\n{'='*60}")
    print(f"TOTAL ENQUEUED: {total_added}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
