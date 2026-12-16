"""Scrape Tribune India archive pages for 1996-2004.

Strategy:
- Tribune India old section pages: /YYYY/YYYYMMDD/section.htm
- Years 2000, 2002, 2003, 2004: live site works
- Years 1996-1999, 2001: try Wayback Machine, skip if unavailable
- Each section page has ~10 articles inline
- Enqueue to shard (year - 1996)
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import time
import logging
import re
import gc
import calendar
from datetime import datetime, timedelta

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("data/logs/tribune_1996_2004.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

RATE_LIMIT = 3.0
MIN_BODY_LEN = 100

SECTIONS_V1 = ['nation', 'edit', 'punjab', 'haryana', 'himachal', 'j&k', 'region', 'sports', 'biz', 'world']
SECTIONS_V2 = ['nation', 'edit', 'punjab', 'haryana', 'himachal', 'j&k', 'region', 'sports', 'business', 'world']

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def get_sections(year):
    if year <= 2000:
        return SECTIONS_V1
    return SECTIONS_V2


def build_url(year, month, day, section):
    return f"https://www.tribuneindia.com/{year}/{year}{month:02d}{day:02d}/{section}.htm"


def build_wayback_url(year, month, day, section):
    ts = f"{year}{month:02d}{day:02d}120000"
    orig = f"https://www.tribuneindia.com/{year}/{year}{month:02d}{day:02d}/{section}.htm"
    return f"https://web.archive.org/web/{ts}/{orig}"


def fetch_page(session, url, timeout=15):
    try:
        r = session.get(url, timeout=timeout, allow_redirects=True)
        return r.status_code, r.text
    except Exception as e:
        return None, None


def test_year_availability(session, year):
    """Quick test: try one URL to see if this year is available on live or Wayback."""
    # Try live first
    url = build_url(year, 6, 15, 'nation')
    status, html = fetch_page(session, url, timeout=10)
    if status == 200 and html and len(html) > 1000:
        return 'live'
    
    # Try Wayback
    wb_url = build_wayback_url(year, 6, 15, 'nation')
    time.sleep(2)
    status, html = fetch_page(session, wb_url, timeout=15)
    if status == 200 and html and len(html) > 1000:
        return 'wayback'
    
    return None


def extract_articles_from_html(html):
    """Extract articles from old Tribune section page HTML."""
    soup = BeautifulSoup(html, 'lxml')
    articles = []
    
    for td in soup.find_all('td'):
        width = td.get('width')
        if width and width not in ('568', '560', '570', '100%'):
            continue
        
        anchor = td.find('a', attrs={'name': True})
        if not anchor or anchor['name'] == 'top':
            continue
        
        fonts = td.find_all('font')
        headline_parts = []
        body_parts = []
        in_headline = False
        
        for font in fonts:
            size = font.get('size')
            text = font.get_text(strip=True)
            if not text:
                continue
            if size == '4':
                in_headline = True
                headline_parts.append(text)
            elif size in ('2', '3') and in_headline:
                if text.strip() in ('Tribune News Service', 'PTI', 'UNI', 'IANS', 'TNS', 'AFP', 'Reuters'):
                    continue
                body_parts.append(text)
        
        headline = ' '.join(headline_parts)
        headline = re.sub(r'\s+', ' ', headline).strip()
        body = ' '.join(body_parts)
        body = re.sub(r'\s+', ' ', body).strip()
        
        if headline and body and len(body) >= MIN_BODY_LEN:
            articles.append({'title': headline, 'body_text': body})
    
    return articles


def extract_with_trafilatura(html, url):
    """Fallback: trafilatura extraction split by datelines."""
    articles = []
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if not body or len(body) < MIN_BODY_LEN:
        return articles
    
    parts = re.split(r'\n(?=[A-Z][a-z]+(?:\s[A-Z][a-z]+)*,\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d)', body)
    
    if len(parts) > 1:
        for part in parts:
            part = part.strip()
            if len(part) >= MIN_BODY_LEN:
                plines = part.split('\n')
                title = plines[0].strip() if plines else ''
                body_text = ' '.join(plines[1:]).strip() if len(plines) > 1 else part
                body_text = re.sub(r'\s+', ' ', body_text).strip()
                if len(body_text) >= MIN_BODY_LEN:
                    articles.append({'title': title, 'body_text': body_text})
    elif len(body) >= MIN_BODY_LEN:
        articles.append({'title': '', 'body_text': body})
    
    return articles


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=int, default=1996)
    parser.add_argument('--end', type=int, default=2004)
    args = parser.parse_args()
    
    session = get_session()
    year_counts = {}
    
    # First, test which years are available
    logger.info("Testing year availability...")
    year_sources = {}
    for year in range(args.start, args.end + 1):
        source = test_year_availability(session, year)
        year_sources[year] = source
        logger.info(f"  {year}: {source or 'UNAVAILABLE'}")
        time.sleep(1)
    
    for year in range(args.start, args.end + 1):
        shard_id = year - 1996
        year_counts[year] = {'added': 0, 'skipped': 0, 'errors': 0, 'pages': 0}
        
        source = year_sources.get(year)
        if not source:
            logger.info(f"\n  Skipping {year}: no archive available")
            continue
        
        sections = get_sections(year)
        is_wayback = (source == 'wayback')
        
        logger.info(f"\n{'='*60}")
        logger.info(f"YEAR {year} (shard {shard_id}) [{source.upper()}]")
        logger.info(f"{'='*60}")
        
        days_in_year = 366 if calendar.isleap(year) else 365
        sampled_days = list(range(1, days_in_year + 1, 2))
        
        consecutive_errors = 0
        
        for day_of_year in sampled_days:
            if consecutive_errors >= 100:
                logger.info(f"  [{year}] Too many consecutive errors, skipping remaining days")
                break
            
            try:
                dt = datetime(year, 1, 1) + timedelta(days=day_of_year - 1)
            except:
                continue
            
            month = dt.month
            day = dt.day
            date_str = dt.strftime('%Y-%m-%d')
            
            day_has_content = False
            
            for section in sections:
                if source == 'live':
                    url = build_url(year, month, day, section)
                    status, html = fetch_page(session, url, timeout=15)
                    if status != 200 or not html or len(html) < 1000:
                        consecutive_errors += 1
                        continue
                    source_url = url
                    source_type = 'direct_scrape'
                else:
                    url = build_wayback_url(year, month, day, section)
                    time.sleep(RATE_LIMIT)
                    status, html = fetch_page(session, url, timeout=15)
                    if status != 200 or not html or len(html) < 1000:
                        consecutive_errors += 1
                        continue
                    source_url = url
                    source_type = 'wayback'
                
                consecutive_errors = 0
                
                articles = extract_articles_from_html(html)
                if len(articles) < 2:
                    trafil_articles = extract_with_trafilatura(html, source_url)
                    articles.extend(trafil_articles)
                
                year_counts[year]['pages'] += 1
                
                for art in articles:
                    body = art.get('body_text', '')
                    if not body or len(body) < MIN_BODY_LEN:
                        year_counts[year]['skipped'] += 1
                        continue
                    title = art.get('title', '')
                    if not title or len(title) < 5:
                        continue
                    
                    canonical_url = f"{source_url}#{title[:50]}"
                    article = {
                        'canonical_url': canonical_url,
                        'title': title,
                        'body_text': body,
                        'published_date': date_str,
                        'outlet_slug': 'the_tribune',
                        'source_type': source_type,
                    }
                    enqueue_to_shard(article, shard_id)
                    year_counts[year]['added'] += 1
                    day_has_content = True
                
                if articles:
                    logger.info(f"  {date_str} {section}: {len(articles)} articles")
                
                time.sleep(RATE_LIMIT)
            
            if day_of_year % 20 == 0:
                yc = year_counts[year]
                logger.info(f"  [{year}] Day {day_of_year}/{days_in_year}: {yc['added']} added, {yc['pages']} pages, {yc['errors']} errors")
                gc.collect()
        
        yc = year_counts[year]
        logger.info(f"  YEAR {year} DONE: {yc['added']} added, {yc['pages']} pages, {yc['skipped']} skipped")
    
    logger.info(f"\n{'='*60}")
    logger.info(f"FINAL SUMMARY")
    logger.info(f"{'='*60}")
    total_all = 0
    for year in range(args.start, args.end + 1):
        count = year_counts[year]['added']
        total_all += count
        logger.info(f"  {year}: {count} articles (shard {year-1996})")
    logger.info(f"  TOTAL: {total_all} articles")
    logger.info(f"{'='*60}")


if __name__ == "__main__":
    main()
