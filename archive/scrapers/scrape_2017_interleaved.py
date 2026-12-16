#!/usr/bin/env python3
"""2017 Indian news scraper - interleaved sitemap fetching and article processing.
Processes one day at a time: fetch sitemap -> extract URLs -> fetch articles -> enqueue.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import json
import time
import re
import sqlite3
import requests
from datetime import datetime, timedelta
from bs4 import BeautifulSoup
from db_queue import enqueue_to_shard

SHARD_ID = 21
DB_PATH = "data/news.db"
ARTICLE_DELAY = 1.5
SITEMAP_DELAY = 2
TARGET = 2000

SLUG_MAP = {
    'thequint.com': 'the_quint',
    'thewire.in': 'the_wire',
    'firstpost.com': 'firstpost',
    'indiatoday.in': 'india_today',
    'deccanherald.com': 'deccan_herald',
    'rediff.com': 'rediff',
    'outlookindia.com': 'outlook',
    'theprint.in': 'the_print',
    'tribuneindia.com': 'tribune',
    'ndtv.com': 'ndtv',
    'thehindu.com': 'the_hindu',
    'indianexpress.com': 'indian_express',
    'hindustantimes.com': 'hindustan_times',
    'timesofindia.indiatimes.com': 'toi',
    'economictimes.indiatimes.com': 'economic_times',
    'livemint.com': 'livemint',
    'moneycontrol.com': 'moneycontrol',
    'scroll.in': 'scroll',
}


def get_existing_urls():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    c = conn.cursor()
    c.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2017%'")
    urls = set(r[0] for r in c.fetchall())
    conn.close()
    return urls


def get_slug(url):
    for domain, slug in SLUG_MAP.items():
        if domain in url:
            return slug
    return None


def fetch_page(session, url, timeout=20):
    try:
        r = session.get(url, timeout=timeout)
        if r.status_code == 200:
            return r.text
    except:
        pass
    return None


def extract_title_body(html):
    if not html or len(html) < 500:
        return None, None

    try:
        import trafilatura
        body = trafilatura.extract(html, include_comments=False, include_tables=True)
        if body and len(body) > 200:
            # Get title from meta
            soup = BeautifulSoup(html, 'lxml')
            title = None
            og = soup.find('meta', property='og:title')
            if og and og.get('content'):
                title = og['content'].strip()
            if not title:
                t = soup.find('title')
                if t:
                    title = t.get_text().strip()
                    for sep in [' - ', ' | ', ' :: ', ' » ', ' – ']:
                        if sep in title:
                            title = title.split(sep)[0].strip()
            if not title:
                h1 = soup.find('h1')
                if h1:
                    title = h1.get_text().strip()
            return title, body
    except:
        pass

    # Fallback
    soup = BeautifulSoup(html, 'lxml')
    title = None
    og = soup.find('meta', property='og:title')
    if og and og.get('content'):
        title = og['content'].strip()
    if not title:
        t = soup.find('title')
        if t:
            title = t.get_text().strip()
            for sep in [' - ', ' | ', ' :: ', ' » ', ' – ']:
                if sep in title:
                    title = title.split(sep)[0].strip()

    paragraphs = []
    for p in soup.find_all('p'):
        text = p.get_text().strip()
        if len(text) > 30:
            paragraphs.append(text)
    body = ' '.join(paragraphs)

    if title and len(title) > 5 and body and len(body) > 100:
        return title.strip(), body.strip()
    return None, None


def extract_date(html, url):
    soup = BeautifulSoup(html, 'lxml')
    for prop in ['article:published_time', 'datePublished', 'publish-date']:
        m = soup.find('meta', property=prop) or soup.find('meta', attrs={'name': prop})
        if m and m.get('content'):
            val = m['content'][:10]
            try:
                datetime.strptime(val, '%Y-%m-%d')
                return val
            except:
                pass

    for script in soup.find_all('script', type='application/ld+json'):
        try:
            data = json.loads(script.string)
            if isinstance(data, dict):
                dp = data.get('datePublished', '')
                if dp:
                    return dp[:10]
        except:
            pass

    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def fetch_and_enqueue(session, url, slug, existing_urls):
    """Fetch a single article and enqueue it."""
    norm_url = url.split('?')[0].split('#')[0]
    if norm_url in existing_urls:
        return False

    html = fetch_page(session, url)
    if not html:
        return False

    title, body = extract_title_body(html)
    if not title or not body:
        return False

    date = extract_date(html, url)
    if not date or not date.startswith('2017'):
        return False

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
    return True


def process_quint_day(session, date_str, existing_urls):
    """Process one day of The Quint sitemap."""
    sitemap_url = f"https://www.thequint.com/sitemap/sitemap-daily-{date_str}.xml"
    text = fetch_page(session, sitemap_url)
    if not text:
        return 0

    urls = re.findall(r'<loc>(.*?)</loc>', text)
    article_urls = [u for u in urls if '/news/' in u or '/opinion/' in u or '/politics/' in u or '/explainers/' in u]

    added = 0
    for url in article_urls:
        time.sleep(ARTICLE_DELAY)
        if fetch_and_enqueue(session, url, 'the_quint', existing_urls):
            added += 1

    return added


def process_ndtv_section(session, section, page, existing_urls):
    """Process one page of NDTV section."""
    url = f"https://www.ndtv.com{section}?page={page}"
    html = fetch_page(session, url)
    if not html:
        return 0, []

    soup = BeautifulSoup(html, 'lxml')
    links = set()
    for a in soup.find_all('a', href=True):
        href = a['href']
        if re.search(r'ndtv\.com/.+/\d{5,}$', href):
            if not href.startswith('http'):
                href = 'https://www.ndtv.com' + href
            links.add(href.split('?')[0])

    added = 0
    for link in links:
        time.sleep(ARTICLE_DELAY)
        if fetch_and_enqueue(session, link, 'ndtv', existing_urls):
            added += 1

    return added, list(links)


def process_hindu_section(session, section, page, existing_urls):
    """Process one page of The Hindu section."""
    if page == 1:
        url = f"https://www.thehindu.com{section}/"
    else:
        url = f"https://www.thehindu.com{section}/?page={page}"
    html = fetch_page(session, url)
    if not html:
        return 0, []

    soup = BeautifulSoup(html, 'lxml')
    links = set()
    for a in soup.find_all('a', href=True):
        href = a['href']
        if '.ece' in href:
            if not href.startswith('http'):
                href = 'https://www.thehindu.com' + href
            links.add(href.split('?')[0])

    added = 0
    for link in links:
        time.sleep(ARTICLE_DELAY)
        if fetch_and_enqueue(session, link, 'the_hindu', existing_urls):
            added += 1

    return added, list(links)


def process_ie_section(session, section, page, existing_urls):
    """Process one page of Indian Express section."""
    url = f"https://indianexpress.com{section}/page/{page}/"
    html = fetch_page(session, url)
    if not html:
        return 0, []

    soup = BeautifulSoup(html, 'lxml')
    links = set()
    for a in soup.find_all('a', href=True):
        href = a['href']
        if '/article/' in href and 'indianexpress.com' in href:
            links.add(href.split('?')[0])

    added = 0
    for link in links:
        time.sleep(ARTICLE_DELAY)
        if fetch_and_enqueue(session, link, 'indian_express', existing_urls):
            added += 1

    return added, list(links)


def process_ht_section(session, section, page, existing_urls):
    """Process one page of Hindustan Times section."""
    url = f"https://www.hindustantimes.com{section}?page={page}"
    html = fetch_page(session, url)
    if not html:
        return 0, []

    soup = BeautifulSoup(html, 'lxml')
    links = set()
    for a in soup.find_all('a', href=True):
        href = a['href']
        if '/story-' in href or '/story/' in href:
            if not href.startswith('http'):
                href = 'https://www.hindustantimes.com' + href
            links.add(href.split('?')[0])

    added = 0
    for link in links:
        time.sleep(ARTICLE_DELAY)
        if fetch_and_enqueue(session, link, 'hindustan_times', existing_urls):
            added += 1

    return added, list(links)


def process_wire_section(session, section, page, existing_urls):
    """Process one page of The Wire section."""
    url = f"https://thewire.in{section}/page/{page}"
    html = fetch_page(session, url)
    if not html:
        return 0, []

    soup = BeautifulSoup(html, 'lxml')
    links = set()
    for a in soup.find_all('a', href=True):
        href = a['href']
        if re.search(r'thewire\.in/\d+', href):
            if not href.startswith('http'):
                href = 'https://thewire.in' + href
            links.add(href.split('?')[0])

    added = 0
    for link in links:
        time.sleep(ARTICLE_DELAY)
        if fetch_and_enqueue(session, link, 'the_wire', existing_urls):
            added += 1

    return added, list(links)


def main():
    print("=" * 60)
    print("2017 Indian News - Interleaved Sitemap Scraper")
    print("=" * 60)

    existing = get_existing_urls()
    print(f"Existing 2017 URLs: {len(existing)}")
    total_added = 0

    session = requests.Session()
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    })

    # Phase 1: The Quint daily sitemaps (highest yield)
    print("\n=== Phase 1: The Quint daily sitemaps ===")
    start = datetime(2017, 1, 1)
    end = datetime(2017, 12, 31)
    current = start
    day_count = 0

    while current <= end and total_added < TARGET:
        date_str = current.strftime('%Y-%m-%d')
        time.sleep(SITEMAP_DELAY)
        added = process_quint_day(session, date_str, existing)
        total_added += added
        day_count += 1

        if added > 0:
            print(f"  {date_str}: +{added} (total: {total_added})")

        current += timedelta(days=1)

    print(f"  Quint: {day_count} days processed, {total_added} total added")

    if total_added >= TARGET:
        print(f"\nTARGET REACHED: {total_added}")
        return

    # Phase 2: NDTV section pages
    print("\n=== Phase 2: NDTV section pages ===")
    ndtv_sections = ['/india-news', '/world-news', '/business', '/science', '/sports']
    ndtv_added = 0
    for section in ndtv_sections:
        consecutive_old = 0
        for page in range(1, 100):
            time.sleep(SITEMAP_DELAY)
            added, links = process_ndtv_section(session, section, page, existing)
            ndtv_added += added
            total_added += added

            if added == 0:
                consecutive_old += 1
                if consecutive_old >= 3:
                    break
            else:
                consecutive_old = 0
                print(f"  NDTV {section} p{page}: +{added} (total: {total_added})")

            if total_added >= TARGET:
                break
        if total_added >= TARGET:
            break

    print(f"  NDTV: +{ndtv_added}")

    if total_added >= TARGET:
        print(f"\nTARGET REACHED: {total_added}")
        return

    # Phase 3: The Hindu section pages
    print("\n=== Phase 3: The Hindu section pages ===")
    hindu_sections = ['/news/national', '/news/international', '/opinion', '/editorial', '/business', '/sport']
    hindu_added = 0
    for section in hindu_sections:
        consecutive_old = 0
        for page in range(1, 80):
            time.sleep(SITEMAP_DELAY)
            added, links = process_hindu_section(session, section, page, existing)
            hindu_added += added
            total_added += added

            if added == 0:
                consecutive_old += 1
                if consecutive_old >= 3:
                    break
            else:
                consecutive_old = 0
                print(f"  Hindu {section} p{page}: +{added} (total: {total_added})")

            if total_added >= TARGET:
                break
        if total_added >= TARGET:
            break

    print(f"  Hindu: +{hindu_added}")

    if total_added >= TARGET:
        print(f"\nTARGET REACHED: {total_added}")
        return

    # Phase 4: Indian Express
    print("\n=== Phase 4: Indian Express section pages ===")
    ie_sections = ['/section/india', '/section/world', '/section/opinion', '/section/politics']
    ie_added = 0
    for section in ie_sections:
        consecutive_old = 0
        for page in range(1, 100):
            time.sleep(SITEMAP_DELAY)
            added, links = process_ie_section(session, section, page, existing)
            ie_added += added
            total_added += added

            if added == 0:
                consecutive_old += 1
                if consecutive_old >= 3:
                    break
            else:
                consecutive_old = 0
                print(f"  IE {section} p{page}: +{added} (total: {total_added})")

            if total_added >= TARGET:
                break
        if total_added >= TARGET:
            break

    print(f"  IE: +{ie_added}")

    if total_added >= TARGET:
        print(f"\nTARGET REACHED: {total_added}")
        return

    # Phase 5: Hindustan Times
    print("\n=== Phase 5: Hindustan Times section pages ===")
    ht_sections = ['/india-news', '/world-news', '/opinion', '/business']
    ht_added = 0
    for section in ht_sections:
        consecutive_old = 0
        for page in range(1, 100):
            time.sleep(SITEMAP_DELAY)
            added, links = process_ht_section(session, section, page, existing)
            ht_added += added
            total_added += added

            if added == 0:
                consecutive_old += 1
                if consecutive_old >= 3:
                    break
            else:
                consecutive_old = 0
                print(f"  HT {section} p{page}: +{added} (total: {total_added})")

            if total_added >= TARGET:
                break
        if total_added >= TARGET:
            break

    print(f"  HT: +{ht_added}")

    if total_added >= TARGET:
        print(f"\nTARGET REACHED: {total_added}")
        return

    # Phase 6: The Wire
    print("\n=== Phase 6: The Wire section pages ===")
    wire_sections = ['/politics', '/india', '/world', '/economy', '/science', '/culture']
    wire_added = 0
    for section in wire_sections:
        consecutive_old = 0
        for page in range(1, 80):
            time.sleep(SITEMAP_DELAY)
            added, links = process_wire_section(session, section, page, existing)
            wire_added += added
            total_added += added

            if added == 0:
                consecutive_old += 1
                if consecutive_old >= 3:
                    break
            else:
                consecutive_old = 0
                print(f"  Wire {section} p{page}: +{added} (total: {total_added})")

            if total_added >= TARGET:
                break
        if total_added >= TARGET:
            break

    print(f"  Wire: +{wire_added}")

    print(f"\n{'='*60}")
    print(f"TOTAL ENQUEUED: {total_added}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
