#!/usr/bin/env python3
"""Deep scrape Rediff 1998-2005 via Wayback Machine CDX.

Uses small, targeted CDX queries (monthly + section) to avoid timeouts.
For each year, queries each section-month combination separately.
"""
import json, time, logging, re, os, sys, sqlite3, hashlib
import requests
from urllib.parse import urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

SHARD_ID = 9
DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
LOG_DIR = '/home/shuvam/codes/indian_news/data/logs'
os.makedirs(LOG_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s',
    handlers=[
        logging.FileHandler(f'{LOG_DIR}/rediff_deep_1996_2005.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('rediff_deep')

CDX_RATE = 6.0
FETCH_RATE = 3.0
MIN_BODY = 100
MAX_PER_YEAR = 2500

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36'
}

SKIP_URL = [
    r'\.(jpg|jpeg|png|gif|css|js|ico|xml|rss|pdf|mp3|mp4|zip)$',
    r'/search', r'/login', r'/register', r'/subscribe', r'/about',
    r'/contact', r'/privacy', r'/terms', r'/help/', r'/faq/',
    r'/sitemap', r'/robots\.txt', r'/favicon',
    r'/ads/', r'/advertisement', r'/tag/', r'/category/', r'/author/',
    r'/gallery/', r'/video/', r'/podcast/', r'/$', r'/index\.',
]


def is_article_url(url):
    path = urlparse(url).path.lower()
    if len(path) < 8:
        return False
    for pat in SKIP_URL:
        if re.search(pat, path):
            return False
    signals = [r'/news/', r'/columns/', r'/money/', r'/sports/', r'/entertainment/',
               r'/india/', r'/world/', r'/politics/', r'/business/',
               r'/cricket/', r'/movies/', r'/technology/', r'/sci-tech/',
               r'/opinion/', r'/editorial/', r'/report/', r'/feature/',
               r'/\d{4}/', r'/\d{2}/\d{2}']
    for pat in signals:
        if re.search(pat, path):
            return True
    segments = [s for s in path.split('/') if s]
    if len(segments) >= 3 and len(segments[-1]) > 8:
        return True
    return False


def cdx_query(session, url_pattern, from_date, to_date, limit=500):
    """Small, reliable CDX query with retries."""
    api = 'http://web.archive.org/cdx/search/cdx'
    params = {
        'url': url_pattern,
        'output': 'json',
        'from': from_date,
        'to': to_date,
        'filter': 'statuscode:200',
        'limit': limit,
        'fl': 'original,timestamp',
        'collapse': 'urlkey',
    }
    for attempt in range(2):
        try:
            time.sleep(CDX_RATE + attempt * 5)
            resp = session.get(api, params=params, timeout=90)
            if resp.status_code == 200:
                data = resp.json()
                if data and len(data) > 1:
                    return data[1:]
                return []
            elif resp.status_code in (429, 504):
                time.sleep(15 * (attempt + 1))
            else:
                return []
        except requests.exceptions.Timeout:
            time.sleep(10)
        except Exception:
            time.sleep(10)
    return []


def fetch_article(session, url, timestamp):
    wb_url = f'https://web.archive.org/web/{timestamp}id_/{url}'
    try:
        time.sleep(FETCH_RATE)
        resp = session.get(wb_url, timeout=45, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        if not html or len(html) < 500:
            return None
    except Exception:
        return None

    body = None
    title = None
    author = None
    date = None

    try:
        from trafilatura import extract as te
        from trafilatura.metadata import extract_metadata
        body = te(html, include_comments=False, include_tables=True,
                   include_links=False, url=url)
        if body and len(body) >= MIN_BODY:
            meta = extract_metadata(html, default_url=url)
            if meta:
                title = meta.title
                author = meta.author
                date = meta.date[:10] if meta.date else None
    except Exception:
        pass

    if not body or len(body) < MIN_BODY:
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, 'html.parser')
            for div_id in ['wm-ipp-base', 'wm-ipp', '__wbToolbar', 'donato']:
                el = soup.find(id=div_id)
                if el:
                    el.decompose()
            for tag in soup.find_all(['script', 'style', 'iframe', 'noscript']):
                tag.decompose()

            if not title:
                for b in soup.find_all('b'):
                    t = b.get_text(strip=True)
                    if 15 < len(t) < 200:
                        if not any(s in t.lower() for s in [
                            'search', 'login', 'register', 'rediff', 'home',
                            'sports', 'business', 'entertainment', 'news'
                        ]):
                            title = t
                            break
            if not title:
                for font in soup.find_all('font', size=True):
                    if font.get('size') in ['4', '5', '6', '+1', '+2', '+3']:
                        t = font.get_text(strip=True)
                        if 15 < len(t) < 200:
                            title = t
                            break
            if not title:
                h1 = soup.find('h1')
                if h1:
                    title = h1.get_text(strip=True)
            if not title and soup.title:
                title = soup.title.get_text(strip=True)
            if not title or len(title) < 5:
                return None

            body = ''
            for td in soup.find_all('td'):
                t = td.get_text(separator='\n', strip=True)
                if len(t) > 200:
                    if any(kw in t.lower() for kw in [
                        'said', 'according', 'reported', 'told',
                        'news', 'agency', 'correspondent', 'minister',
                        'government', 'india', 'state'
                    ]):
                        body = t
                        break
            if len(body) < MIN_BODY:
                for div in soup.find_all('div'):
                    t = div.get_text(separator='\n', strip=True)
                    if len(t) > 300:
                        body = t
                        break
            if len(body) < MIN_BODY:
                paras = soup.find_all('p')
                body = '\n\n'.join(
                    p.get_text(strip=True) for p in paras
                    if len(p.get_text(strip=True)) > 40
                )

            if not body or len(body) < MIN_BODY:
                return None
            body = re.sub(r'(Rediff\.com|Get Rediff|Subscribe|Sign up|Click here).*$', '', body, flags=re.I)
            body = re.sub(r'\s+', ' ', body).strip()

            if not author:
                for m in soup.find_all('meta'):
                    if m.get('name', '').lower() == 'author' and m.get('content'):
                        author = m['content']
                        break
        except Exception:
            return None

    if not body or len(body) < MIN_BODY:
        return None

    return {
        'title': (title or '').strip()[:500],
        'author': (author or '').strip()[:200] if author else None,
        'body_text': body,
        'published_date': date,
    }


def extract_date_from_url(url, year):
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})', url)
    if m:
        return f'{m.group(1)}-{m.group(2)}-{m.group(3)}'
    months = {
        'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04',
        'may': '05', 'jun': '06', 'jul': '07', 'aug': '08',
        'sep': '09', 'oct': '10', 'nov': '11', 'dec': '12'
    }
    m = re.search(r'/(\d{4})/(\w{3})/(\d{2})', url)
    if m:
        month = months.get(m.group(2).lower())
        if month:
            return f'{m.group(1)}-{month}-{int(m.group(3)):02d}'
    m = re.search(r'report/(\d{4})/(\d{2})/(\d{2})', url)
    if m:
        return f'{m.group(1)}-{m.group(2)}-{m.group(3)}'
    m = re.search(r'/news/(\d{4})/(\d{2})(\d{2})', url)
    if m:
        return f'{m.group(1)}-{m.group(2)}-{m.group(3)}'
    return f'{year}-01-01'


def get_existing_urls_for_year(year):
    conn = sqlite3.connect(DB_PATH, timeout=30)
    rows = conn.execute(
        "SELECT canonical_url FROM articles a JOIN outlets o ON a.outlet_id = o.outlet_id "
        "WHERE o.slug = 'rediff' AND a.published_date LIKE ?",
        (f'{year}%',)
    ).fetchall()
    conn.close()
    return {r[0] for r in rows}


def get_all_rediff_urls():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    rows = conn.execute(
        "SELECT canonical_url FROM articles a JOIN outlets o ON a.outlet_id = o.outlet_id WHERE o.slug = 'rediff'"
    ).fetchall()
    conn.close()
    return {r[0] for r in rows}


def collect_urls(session, year):
    """Collect CDX URLs using year-in-path queries (small and fast)."""
    all_urls = {}

    def add(results):
        for row in results:
            url, ts = row[0], row[1]
            if url not in all_urls:
                all_urls[url] = ts

    # Strategy 1: /news/YYYY/* (works for all years)
    for prefix in ['www.rediff.com', 'rediff.com']:
        add(cdx_query(session, f'{prefix}/news/{year}/*', f'{year}0101', f'{year}1231'))

    # Strategy 2: Section-specific with year constraints
    for sec in ['columns', 'money', 'sports', 'entertainment']:
        for prefix in ['www.rediff.com', 'rediff.com']:
            add(cdx_query(session, f'{prefix}/{sec}/*', f'{year}0101', f'{year}1231'))

    # Strategy 3: /report/YYYY/* for report-style URLs
    for prefix in ['www.rediff.com', 'rediff.com']:
        add(cdx_query(session, f'{prefix}/news/report/{year}/*', f'{year}0101', f'{year}1231'))

    # Strategy 4: Quarterly broad wildcard if few results
    if len(all_urls) < 100:
        for qfrom, qto in [
            (f'{year}0101', f'{year}0401'),
            (f'{year}0401', f'{year}0701'),
            (f'{year}0701', f'{year}1001'),
            (f'{year}1001', f'{year}1231'),
        ]:
            add(cdx_query(session, f'www.rediff.com/news/{year}/*', qfrom, qto))

    return list(all_urls.items())


def process_urls(session, urls, year, existing_global, stats):
    existing = get_existing_urls_for_year(year)
    existing.update(existing_global)

    article_urls = [(u, t) for u, t in urls if is_article_url(u) and u not in existing]
    logger.info(f'  [{year}] {len(article_urls)} article URLs to fetch')

    count = 0
    errors = 0
    for url, ts in article_urls:
        if url in existing:
            continue

        article = fetch_article(session, url, ts)
        if not article:
            errors += 1
            continue

        pub_date = article.get('published_date')
        if not pub_date or len(pub_date) < 10:
            pub_date = extract_date_from_url(url, year)
        elif not pub_date.startswith(str(year)):
            pub_date = extract_date_from_url(url, year)

        if not pub_date.startswith(str(year)):
            ts_str = str(ts)
            if ts_str.startswith(str(year)):
                pub_date = f'{ts_str[:4]}-{ts_str[4:6]}-{ts_str[6:8]}'
            else:
                pub_date = f'{year}-06-15'

        enqueue = {
            'canonical_url': url,
            'title': article['title'],
            'body_text': article['body_text'],
            'published_date': pub_date,
            'outlet_slug': 'rediff',
            'source_type': 'wayback',
        }
        if article.get('author'):
            enqueue['author'] = article['author']

        enqueue_to_shard(enqueue, SHARD_ID)
        existing.add(url)
        existing_global.add(url)
        count += 1
        stats[year] = stats.get(year, 0) + 1

        if count % 25 == 0:
            logger.info(f'  [{year}] {count} extracted, {errors} errors')

        if count >= MAX_PER_YEAR:
            break

    return count


def main():
    session = requests.Session()
    session.headers.update(HEADERS)

    stats = {}
    all_existing = get_all_rediff_urls()
    logger.info(f'Existing rediff articles in DB: {len(all_existing)}')

    years = range(1998, 2006)

    for year in years:
        logger.info(f'\n{"="*60}')
        logger.info(f'YEAR {year}')
        logger.info(f'{"="*60}')

        existing_count = len(get_existing_urls_for_year(year))
        logger.info(f'Existing {year}: {existing_count}')

        urls = collect_urls(session, year)
        logger.info(f'  CDX: {len(urls)} URLs')

        count = process_urls(session, urls, year, all_existing, stats)
        logger.info(f'  YEAR {year} DONE: +{count} articles')

    # Summary
    logger.info(f'\n{"="*60}')
    logger.info(f'DEEP SCRAPE COMPLETE')
    logger.info(f'{"="*60}')
    grand_total = 0
    for y in sorted(stats.keys()):
        logger.info(f'  {y}: +{stats[y]}')
        grand_total += stats[y]
    logger.info(f'  TOTAL: +{grand_total}')

    # DB stats
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        rows = conn.execute(
            "SELECT substr(a.published_date,1,4) as yr, COUNT(*) "
            "FROM articles a JOIN outlets o ON a.outlet_id = o.outlet_id "
            "WHERE o.slug = 'rediff' AND substr(a.published_date,1,4) BETWEEN '1996' AND '2005' "
            "GROUP BY yr ORDER BY yr"
        ).fetchall()
        conn.close()
        logger.info(f'\nFinal DB counts (rediff 1996-2005):')
        for yr, cnt in rows:
            logger.info(f'  {yr}: {cnt}')
    except Exception as e:
        logger.debug(f'DB stats error: {e}')


if __name__ == '__main__':
    main()
