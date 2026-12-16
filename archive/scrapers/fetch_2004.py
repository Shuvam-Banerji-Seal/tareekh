#!/usr/bin/env python3
"""Sequential fetcher with 3s delays, rate-limit aware."""

import json
import re
import sqlite3
import sys
import time
import urllib.request
import urllib.error

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

DB = '/home/shuvam/codes/indian_news/data/news.db'
SHARD = 8
ADDED = 0
EXISTING = set()

SLUGS = {
    'thehindu.com': 'the_hindu', 'timesofindia.indiatimes.com': 'toi',
    'www1.timesofindia.indiatimes.com': 'toi', 'hindustantimes.com': 'hindustan_times',
    'rediff.com': 'rediff', 'in.rediff.com': 'rediff', 'ndtv.com': 'ndtv',
    'indianexpress.com': 'indian_express', 'outlookindia.com': 'outlook_india',
    'indiatoday.intoday.in': 'india_today', 'deccanherald.com': 'deccan_herald',
    'tribuneindia.com': 'tribune_india', 'economictimes.indiatimes.com': 'economic_times',
    'sify.com': 'sify', 'tehelka.com': 'tehelka',
}


def norm(u):
    u = u.replace(':80/', '/').replace(':443/', '/').replace(':80', '').replace(':443', '')
    if '://' in u:
        s, r = u.split('://', 1)
        d = r.split('/')[0].lower()
        p = r[len(d):]
        return f'{s}://{d}{p}'
    return u


def get_slug(u):
    d = u.split('://', 1)[-1].split('/')[0].lower()
    for k, v in SLUGS.items():
        if k in d:
            return v
    return 'unknown'


def get_date(u):
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})', u)
    if m and m.group(1) == '2004':
        return f'{m.group(1)}{m.group(2)}{m.group(3)}'
    m = re.search(r'(\d{8})\d{6}', u)
    if m and m.group(1).startswith('2004'):
        return m.group(1)
    return None


def parse(html):
    t = ''
    m = re.search(r'og:title["\'][^>]*content=["\'](.*?)["\']', html, re.I)
    if m:
        t = m.group(1)
    if not t:
        m = re.search(r'<title>(.*?)</title>', html, re.I | re.S)
        if m:
            t = m.group(1).split('-')[0].strip()

    b = ''
    ps = re.findall(r'<p[^>]*>(.*?)</p>', html, re.I | re.S)
    clean = [re.sub(r'<[^>]+>', '', p).strip() for p in ps if len(re.sub(r'<[^>]+>', '', p).strip()) > 30]
    if clean:
        b = ' '.join(clean)

    if len(b) < 200:
        c = re.sub(r'<script[^>]*>.*?</script>', '', html, flags=re.I | re.S)
        c = re.sub(r'<style[^>]*>.*?</style>', '', c, flags=re.I | re.S)
        c = re.sub(r'<[^>]+>', '\n', c)
        ls = [l.strip() for l in c.split('\n') if len(l.strip()) > 30]
        ls = [l for l in ls if not any(k in l.lower() for k in ['wayback machine', 'crawl data', 'web.archive.org', 'alexa internet'])]
        if ls and len(' '.join(ls)) > len(b):
            b = ' '.join(ls)

    for a, b2 in [('&amp;', '&'), ('&quot;', '"'), ('&#39;', "'"), ('&nbsp;', ' '), ('&rsquo;', "'"), ('&lsquo;', "'")]:
        t = t.replace(a, b2)
        b = b.replace(a, b2)
    t = re.sub(r'\s+', ' ', t).strip()
    b = re.sub(r'\s+', ' ', b).strip()
    return t, b


def main():
    global ADDED
    conn = sqlite3.connect(DB, timeout=60)
    for r in conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2004%'"):
        if r[0]:
            EXISTING.add(norm(r[0]))
    conn.close()
    print(f'Loaded {len(EXISTING)} existing', flush=True)

    with open('/home/shuvam/codes/indian_news/strict_article_urls_2004.txt') as f:
        urls = [norm(l.strip()) for l in f if l.strip()]
    urls = [u for u in urls if u not in EXISTING]
    print(f'To process: {len(urls)}', flush=True)

    for i, u in enumerate(urls):
        if ADDED >= 900:
            break
        try:
            wb = f'https://web.archive.org/web/2004/{u}'
            req = urllib.request.Request(wb, headers={'User-Agent': 'Mozilla/5.0 (compatible; research/1.0)'})
            with urllib.request.urlopen(req, timeout=25) as resp:
                html = resp.read().decode('utf-8', 'replace')
            if len(html) < 500:
                time.sleep(3)
                continue
            t, b = parse(html)
            if not t or len(t) < 5 or not b or len(b) < 80:
                time.sleep(3)
                continue
            ds = get_date(u)
            pd = f'{ds[:4]}-{ds[4:6]}-{ds[6:8]}' if ds and len(ds) == 8 else '2004-01-01'
            if not pd.startswith('2004'):
                pd = '2004-01-01'

            c2 = sqlite3.connect(DB, timeout=60)
            ex = c2.execute('SELECT 1 FROM articles WHERE canonical_url=?', (u,)).fetchone()
            if not ex:
                a1 = u.replace('.com/', '.com:80/')
                a2 = u.replace('.in/', '.in:80/')
                ex = c2.execute('SELECT 1 FROM articles WHERE canonical_url IN (?,?)', (a1, a2)).fetchone()
            c2.close()

            if not ex:
                art = {
                    'canonical_url': u, 'title': t[:500], 'body_text': b[:50000],
                    'published_date': pd, 'outlet_slug': get_slug(u),
                    'source_type': 'wayback', 'language': 'en'
                }
                enqueue_to_shard(art, SHARD)
                EXISTING.add(u)
                ADDED += 1
                print(f'+{ADDED}: {u[:70]}', flush=True)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(30)
        except ConnectionRefusedError:
            time.sleep(60)
        except:
            pass
        if (i + 1) % 25 == 0:
            print(f'Progress: {i+1}/{len(urls)}, Added: {ADDED}', flush=True)
        time.sleep(3)

    print(f'Done. Added: {ADDED}', flush=True)


if __name__ == '__main__':
    main()
