#!/usr/bin/env python3
"""Targeted 2004 scraper - processes known CDX patterns, tries harder for more URLs."""

import json
import re
import sqlite3
import sys
import time
import urllib.request
import urllib.error
from html.parser import HTMLParser
from datetime import datetime

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
SHARD_ID = 8
RATE_LIMIT = 2  # Slightly faster since we have many URLs to process
ADDED = 0
FETCHED = 0
EXISTING_URLS = set()

# All known-good CDX prefixes (tested above)
CDX_QUERIES = [
    # The Hindu
    ("http://www.thehindu.com/2004/", "the_hindu", 500),
    # TOI - multiple patterns
    ("http://timesofindia.indiatimes.com/articleshow.asp", "toi", 500),
    ("http://timesofindia.indiatimes.com/articleshow.cms", "toi", 500),
    ("http://www1.timesofindia.indiatimes.com/articleshow.cms", "toi", 500),
    ("http://timesofindia.indiatimes.com/2004/", "toi", 300),
    # Hindustan Times
    ("http://www.hindustantimes.com/2004/", "hindustan_times", 500),
    # Rediff
    ("http://www.rediff.com/news/", "rediff", 500),
    ("http://www.rediff.com/election/", "rediff", 300),
    ("http://in.rediff.com/news/", "rediff", 300),
    ("http://in.rediff.com/election/", "rediff", 300),
    # Indian Express (try various subdomains)
    ("http://www.indianexpress.com/ie/", "indian_express", 300),
    ("http://indianexpress.com/ie/", "indian_express", 300),
    ("http://www.indianexpress.com/res/web/ie/20040101/", "indian_express", 300),
    # NDTV
    ("http://www.ndtv.com/morenews/", "ndtv", 300),
    ("http://www.ndtv.com/news/", "ndtv", 300),
    ("http://ndtv.com/morenews/", "ndtv", 300),
    # Outlook India
    ("http://www.outlookindia.com/full.asp", "outlook_india", 300),
    ("http://www.outlookindia.com/article", "outlook_india", 300),
    # India Today
    ("http://indiatoday.intoday.in/story", "india_today", 300),
    ("http://indiatoday.intoday.in/2004", "india_today", 300),
    # Deccan Herald
    ("http://www.deccanherald.com/archives/", "deccan_herald", 300),
    ("http://www.deccanherald.com/article", "deccan_herald", 300),
    ("http://www.deccanherald.com/2004/", "deccan_herald", 300),
    # Tribune India
    ("http://www.tribuneindia.com/2004/", "tribune_india", 300),
    ("http://www.tribuneindia.com/20040101/", "tribune_india", 300),
    # Economic Times
    ("http://economictimes.indiatimes.com/articleshow.cms", "economic_times", 300),
    ("http://economictimes.indiatimes.com/2004/", "economic_times", 300),
    # Moneycontrol
    ("http://www.moneycontrol.com/news/", "moneycontrol", 300),
    # Sify
    ("http://sify.com/news/", "sify", 300),
    ("http://www.sify.com/news/", "sify", 300),
    # Tehelka
    ("http://www.tehelka.com/story/", "tehelka", 300),
    ("http://www.tehelka.com/channels/", "tehelka", 300),
    # Firstpost
    ("http://www.firstpost.com/", "firstpost", 300),
    # Livemint
    ("http://www.livemint.com/", "livemint", 300),
    # Additional patterns
    ("http://www.rediff.com/news/report/", "rediff", 500),
    ("http://www.rediff.com/news/election/", "rediff", 300),
    ("http://www.rediff.com/news/special/", "rediff", 300),
]


class ArticleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self.body_parts = []
        self._in_title = False
        self._in_body = False
        self._skip = False
        self._tag_stack = []

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        self._tag_stack.append(tag)
        if tag == 'title':
            self._in_title = True
        if tag in ('script', 'style', 'nav', 'header', 'footer', 'noscript', 'form', 'select', 'button'):
            self._skip = True
        if tag in ('article', 'div', 'section', 'td', 'span', 'p', 'main'):
            cls = attrs_dict.get('class', '').lower()
            aid = attrs_dict.get('id', '').lower()
            combined = cls + ' ' + aid
            if any(k in combined for k in ['article', 'story', 'content', 'body', 'main', 'post', 'arttext', 'storycontent', 'normal', 'articlebody', 'entry-content']):
                self._in_body = True

    def handle_endtag(self, tag):
        if self._tag_stack and self._tag_stack[-1] == tag:
            self._tag_stack.pop()
        if tag == 'title':
            self._in_title = False
        if tag in ('script', 'style', 'nav', 'header', 'footer', 'noscript', 'form', 'select', 'button'):
            self._skip = False
        if tag == 'p' and self._in_body:
            self.body_parts.append('\n')

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title and not self.title:
            self.title = data.strip()
        if self._in_body:
            text = data.strip()
            if text and len(text) > 15:
                self.body_parts.append(text + ' ')

    def get_body(self):
        return ' '.join(''.join(self.body_parts).split())


def load_existing_urls():
    global EXISTING_URLS
    conn = sqlite3.connect(DB_PATH, timeout=60)
    rows = conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2004%'").fetchall()
    EXISTING_URLS = set()
    for r in rows:
        if r[0]:
            url = r[0].replace(':80/', '/').replace(':443/', '/').replace(':80', '').replace(':443', '')
            EXISTING_URLS.add(url)
    conn.close()
    print(f"Loaded {len(EXISTING_URLS)} existing 2004 URLs")


def fetch_url(url, timeout=30):
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; research/1.0)'})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode('utf-8', errors='replace')
    except:
        return None


def fetch_cdx(prefix, limit=200):
    url = (
        f"https://web.archive.org/cdx/search/cdx?"
        f"url={prefix}&matchType=prefix&output=json"
        f"&from=20040101&to=20041231"
        f"&filter=statuscode:200&filter=mimetype:text/html"
        f"&limit={limit}&collapse=urlkey"
    )
    try:
        data = fetch_url(url, timeout=120)
        if not data:
            return []
        rows = json.loads(data)
        if len(rows) <= 1:
            return []
        return rows[1:]
    except Exception as e:
        print(f"  CDX error: {e}")
        return []


def normalize_url(url):
    url = url.replace(':80/', '/').replace(':443/', '/').replace(':80', '').replace(':443', '')
    if '://' in url:
        scheme, rest = url.split('://', 1)
        domain = rest.split('/')[0].lower()
        path = rest[len(domain):]
        return f"{scheme}://{domain}{path}"
    return url


def is_article_url(url):
    url_lower = url.lower()
    skip = ['/tag/', '/category/', '/author/', '/page/', '/search', '/sitemap',
            '/rss', '/feed', '/login', '/register', '/contact', '/about',
            '/privacy', '/terms', '/advert', '.jpg', '.png', '.gif', '.css',
            '.js', '.xml', '.json', '/gallery/', '/video/', '/podcast/',
            '/newsletter', '/archivelist', '/print/', '/email/', '/printer/',
            '/cgi-bin/', '.swf', '.ico', '/ad/', '/ads/', '/banner/',
            '/scripts/', '/images/', '/img/', '/icon', '/navigation/',
            '/menu/', '/sidebar/', '/footer/', '/header/', '/widget']
    if any(p in url_lower for p in skip):
        return False

    path = url.split('://', 1)[-1].split('/', 1)
    if len(path) < 2:
        return False
    if len(path[1]) < 5:
        return False

    article_indicators = ['/stories/', 'articleshow', '/article', '/news/', '/story',
                          '/report/', '/fullstory', '/columns/', '/printedition/',
                          'hdline.htm', 'art_id=', '/2004/', '/election/',
                          '/special/', '/full.asp', '/morenews/']
    has_indicator = any(ind in url_lower for ind in article_indicators)

    if not has_indicator:
        return False

    # Skip very short paths
    if len(path[1]) < 8:
        return False

    return True


def extract_date_from_url(url):
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})', url)
    if m and m.group(1) == '2004':
        return f"{m.group(1)}{m.group(2)}{m.group(3)}"
    m = re.search(r'/(\d{4})/(\w{3})/(\d{2})', url)
    if m:
        months = {'jan':'01','feb':'02','mar':'03','apr':'04','may':'05','jun':'06',
                  'jul':'07','aug':'08','sep':'09','oct':'10','nov':'11','dec':'12'}
        mon = months.get(m.group(2).lower(), '')
        if mon and m.group(1) == '2004':
            return f"2004{mon}{m.group(3).zfill(2)}"
    m = re.search(r'/web/(\d{8})', url)
    if m:
        return m.group(1)
    m = re.search(r'(\d{8})\d{6}', url)
    if m and m.group(1).startswith('2004'):
        return m.group(1)
    m = re.search(r'(\d{8})\.htm', url)
    if m and m.group(1).startswith('2004'):
        return m.group(1)
    return None


def parse_date(d):
    if not d or len(d) != 8:
        return None
    try:
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    except:
        return None


def process_article(original_url, timestamp, slug):
    global ADDED, FETCHED
    norm = normalize_url(original_url)
    if norm in EXISTING_URLS:
        return False

    wb_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"
    html = fetch_url(wb_url, timeout=20)
    FETCHED += 1
    if not html or len(html) < 500:
        return False

    parser = ArticleParser()
    try:
        parser.feed(html)
    except:
        return False

    title = parser.title
    body = parser.get_body()

    if not title or len(title) < 5:
        m = re.search(r'<meta[^>]*property=["\']og:title["\'][^>]*content=["\'](.*?)["\']', html, re.I)
        if m:
            title = m.group(1)
        else:
            m = re.search(r'<title>(.*?)</title>', html, re.I | re.S)
            if m:
                title = m.group(1).split('-')[0].strip()

    if not body or len(body) < 100:
        paragraphs = re.findall(r'<p[^>]*>(.*?)</p>', html, re.I | re.S)
        clean = []
        for p in paragraphs:
            text = re.sub(r'<[^>]+>', '', p).strip()
            if len(text) > 30:
                clean.append(text)
        if clean:
            body = ' '.join(clean)

    title = re.sub(r'<[^>]+>', '', title).strip() if title else ''
    title = title.replace('&amp;', '&').replace('&#39;', "'").replace('&quot;', '"')
    title = title.replace('&nbsp;', ' ').replace('&rsquo;', "'").replace('&lsquo;', "'")
    title = title.replace('&rdquo;', '"').replace('&ldquo;', '"')
    title = re.sub(r'\s+', ' ', title).strip()

    if not title or len(title) < 5:
        return False
    if not body or len(body) < 80:
        return False

    date_str = extract_date_from_url(original_url) or timestamp[:8]
    pub_date = parse_date(date_str)
    if not pub_date or not pub_date.startswith('2004'):
        pub_date = '2004-01-01'

    canonical = normalize_url(original_url)

    article = {
        'canonical_url': canonical,
        'title': title[:500],
        'body_text': body[:50000],
        'published_date': pub_date,
        'outlet_slug': slug,
        'source_type': 'wayback',
        'language': 'en',
    }

    conn = sqlite3.connect(DB_PATH, timeout=60)
    exists = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (canonical,)).fetchone()
    if not exists:
        alt1 = canonical.replace('.com/', '.com:80/')
        alt2 = canonical.replace('.in/', '.in:80/')
        exists = conn.execute("SELECT 1 FROM articles WHERE canonical_url IN (?, ?)", (alt1, alt2)).fetchone()
    conn.close()

    if not exists:
        enqueue_to_shard(article, SHARD_ID)
        EXISTING_URLS.add(canonical)
        ADDED += 1
        return True
    return False


def main():
    global ADDED, FETCHED
    load_existing_urls()
    total_cdx = 0

    for prefix, slug, limit in CDX_QUERIES:
        if ADDED >= 900:
            break
        print(f"\nCDX: {prefix} -> {slug}")
        rows = fetch_cdx(prefix, limit)
        total_cdx += len(rows)
        print(f"  Got {len(rows)} URLs")

        article_urls = [r for r in rows if is_article_url(r[2])]
        print(f"  Articles: {len(article_urls)}")

        new_count = 0
        for row in article_urls:
            if ADDED >= 900:
                break
            try:
                original = row[2]
                timestamp = row[1]
                norm = normalize_url(original)
                if norm in EXISTING_URLS:
                    continue
                if process_article(original, timestamp, slug):
                    new_count += 1
                    if new_count % 5 == 0:
                        print(f"  +{ADDED}: {original[:70]}")
                time.sleep(RATE_LIMIT)
            except:
                continue

        print(f"  Added {new_count} from this query")

    # Run queue consumer to flush remaining
    print(f"\n{'='*60}")
    print(f"Total CDX URLs: {total_cdx}")
    print(f"Fetched: {FETCHED}")
    print(f"Articles added: {ADDED}")
    print(f"{'='*60}")


if __name__ == '__main__':
    main()
