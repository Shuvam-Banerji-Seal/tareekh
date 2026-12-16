"""Scrape 2005 Indian news from Tribune India and other accessible archives.
Tribune India has full archives with embedded article text.
Target: 1250+ new articles to reach 2500+ total for 2005."""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import time
import logging
import re
import gc
from datetime import datetime, timedelta

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from db_queue import enqueue_to_shard

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

RATE_LIMIT = 2.5
MIN_BODY_LEN = 200
SHARD_ID = 9

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def parse_tribune_page(session, url, date_str):
    """Parse a Tribune India section page and extract articles."""
    articles = []
    try:
        r = session.get(url, timeout=20)
        if r.status_code != 200:
            return articles
        
        soup = BeautifulSoup(r.text, 'lxml')
        text = soup.get_text(separator='\n', strip=True)
        
        # Tribune India format: headline, then dateline (city, date), then body
        # Split by patterns that indicate article boundaries
        # Articles are separated by headlines followed by city/date lines
        
        lines = text.split('\n')
        current_headline = None
        current_body_lines = []
        current_city = None
        
        for i, line in enumerate(lines):
            line = line.strip()
            if not line or len(line) < 5:
                continue
            
            # Skip navigation/header lines
            skip_patterns = [
                'NEWS AND VIEWS', 'PUNJAB', 'HARYANA', 'JAMMU & KASHMIR',
                'HIMACHAL', 'REGIONAL BRIEFS', 'NATION', 'OPINIONS',
                'MAILBAG', 'BUSINESS', 'SPORTS', 'WORLD', 'SPECIAL COVERAGE',
                'CHANDIGARH', 'LUDHIANA', 'DELHI', 'THE TRIBUNE SPECIALS',
                '50 YEARS OF INDEPENDENCE', 'TERCENTENARY CELEBRATIONS',
                'N A T I O N', 'O P I N I O N S', 'B U S I N E S S',
                'S P O R T S', 'W O R L D', 'EARLIER STORIES',
                'The Tribune, Chandigarh', 'TRIBUNE NEWS SERVICE',
                'PTI', 'UNI', 'IANS',
            ]
            if any(skip in line for skip in skip_patterns):
                continue
            
            # Check if this looks like a dateline (e.g., "New Delhi, July 27")
            dateline_match = re.match(r'^([A-Za-z\s]+),\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}', line)
            if dateline_match:
                # Save previous article if we have one
                if current_headline and current_body_lines:
                    body = ' '.join(current_body_lines)
                    if len(body) >= MIN_BODY_LEN:
                        articles.append({
                            'title': current_headline,
                            'body_text': body,
                            'published_date': date_str,
                            'author': '',
                        })
                
                # Start new article
                current_city = dateline_match.group(1)
                current_body_lines = []
                # The headline should be before this line
                # Look back for the headline
                for j in range(i-1, max(0, i-5), -1):
                    prev = lines[j].strip()
                    if prev and len(prev) > 15 and not re.match(r'^[A-Z\s]+$', prev):
                        # Check it's not a navigation line
                        if not any(skip in prev for skip in skip_patterns):
                            current_headline = prev
                            break
                continue
            
            # Check if this looks like a headline (short, title case, no period at end)
            if (15 < len(line) < 150 and 
                not line.endswith('.') and 
                not line.endswith(',') and
                line[0].isupper() and
                not re.match(r'^\d+\.', line) and
                'http' not in line.lower()):
                
                # Could be a headline - save previous article
                if current_headline and current_body_lines:
                    body = ' '.join(current_body_lines)
                    if len(body) >= MIN_BODY_LEN:
                        articles.append({
                            'title': current_headline,
                            'body_text': body,
                            'published_date': date_str,
                            'author': '',
                        })
                    current_headline = line
                    current_body_lines = []
                elif not current_headline:
                    current_headline = line
                else:
                    current_body_lines.append(line)
            else:
                current_body_lines.append(line)
        
        # Save last article
        if current_headline and current_body_lines:
            body = ' '.join(current_body_lines)
            if len(body) >= MIN_BODY_LEN:
                articles.append({
                    'title': current_headline,
                    'body_text': body,
                    'published_date': date_str,
                    'author': '',
                })
        
        # Also try trafilatura for better extraction
        if len(articles) < 3:
            trafil_articles = extract_with_trafilatura(r.text, url, date_str)
            if trafil_articles:
                articles.extend(trafil_articles)
        
    except Exception as e:
        logger.debug(f"Error parsing {url}: {e}")
    
    return articles


def extract_with_trafilatura(html, url, date_str):
    """Extract articles using trafilatura as fallback."""
    articles = []
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if body and len(body) >= MIN_BODY_LEN:
        # Try to split multiple articles
        # Look for headline patterns
        parts = re.split(r'\n(?=[A-Z][^\n]{15,100}(?:\n|$))', body)
        if len(parts) > 1:
            for part in parts:
                part = part.strip()
                if len(part) >= MIN_BODY_LEN:
                    lines = part.split('\n')
                    title = lines[0].strip() if lines else ''
                    body_text = '\n'.join(lines[1:]).strip() if len(lines) > 1 else part
                    if len(body_text) >= MIN_BODY_LEN:
                        articles.append({
                            'title': title,
                            'body_text': body_text,
                            'published_date': date_str,
                            'author': '',
                        })
        else:
            articles.append({
                'title': '',
                'body_text': body,
                'published_date': date_str,
                'author': '',
            })
    return articles


def scrape_rediff_archive(session, year, month):
    """Scrape Rediff archive for a given month."""
    articles = []
    # Rediff archive format: /news/year/month/section.htm
    sections = ['news', 'money', 'sports', 'movies']
    
    for section in sections:
        url = f"https://www.rediff.com/{section}/{year}/{month:02d}/"
        try:
            time.sleep(RATE_LIMIT)
            r = session.get(url, timeout=15)
            if r.status_code != 200:
                continue
            
            soup = BeautifulSoup(r.text, 'lxml')
            for a in soup.find_all('a', href=True):
                href = a['href']
                text = a.get_text(strip=True)
                if text and len(text) > 20 and year in href:
                    if not href.startswith('http'):
                        href = f"https://www.rediff.com{href}"
                    articles.append({
                        'title': text,
                        'url': href,
                        'published_date': f"{year}-{month:02d}-01",
                        'body_text': '',
                    })
        except Exception as e:
            logger.debug(f"Rediff archive error: {e}")
    
    return articles


def main():
    session = get_session()
    total_added = 0
    total_skipped = 0
    urls_seen = set()

    # Generate all dates in 2005
    start = datetime(2005, 1, 1)
    end = datetime(2005, 12, 31)
    current = start
    
    while current <= end:
        date_str = current.strftime('%Y-%m-%d')
        date_compact = current.strftime('%Y%m%d')
        
        logger.info(f"\n{'='*50}")
        logger.info(f"Scraping: {date_str}")
        logger.info(f"{'='*50}")
        
        day_added = 0
        
        # Tribune India sections
        tribune_sections = [
            'nation', 'edit', 'j&k', 'himachal', 'region', 'sports',
            'business', 'world', 'chandigarh', 'ludhiana', 'delhi',
        ]
        
        for section in tribune_sections:
            url = f"https://www.tribuneindia.com/2005/{date_compact}/{section}.htm"
            
            if url in urls_seen:
                continue
            urls_seen.add(url)
            
            time.sleep(RATE_LIMIT)
            articles = parse_tribune_page(session, url, date_str)
            
            for art in articles:
                if not art.get('body_text') or len(art['body_text']) < MIN_BODY_LEN:
                    total_skipped += 1
                    continue
                
                enqueue_to_shard({
                    'canonical_url': f"{url}#{art.get('title', '')[:30]}",
                    'title': art.get('title', ''),
                    'body_text': art.get('body_text', ''),
                    'published_date': art.get('published_date', date_str),
                    'outlet_slug': 'the_tribune',
                    'source_type': 'wayback',
                    'author': art.get('author', ''),
                }, SHARD_ID)
                
                day_added += 1
                total_added += 1
                
                if total_added % 50 == 0:
                    logger.info(f"  Progress: {total_added} total added")
                    gc.collect()
        
        if day_added > 0:
            logger.info(f"  Day {date_str}: {day_added} articles added")
        
        current += timedelta(days=1)
    
    logger.info(f"\n{'='*60}")
    logger.info(f"COMPLETE: {total_added} articles added to shard {SHARD_ID}")
    logger.info(f"Skipped: {total_skipped}")
    logger.info(f"{'='*60}")


if __name__ == "__main__":
    main()
