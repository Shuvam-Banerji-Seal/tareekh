"""Deep scrape Times of India archives from Wayback Machine (1996-2010).

Two-phase approach:
  Phase 1 (--collect): CDX URL collection with fast failover + existing file seeding
  Phase 2 (--fetch): Fetch articles from cached URLs
  Default: both phases sequentially

Writes to shard 20 via db_queue. Progress tracked for resume.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import json
import gc
import os
import glob

LOG_PATH = "data/logs/toi_deep_1996_2010.log"
PROGRESS_PATH = "data/toi_deep_progress.json"
URL_CACHE_DIR = "data/toi_urls"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, mode="a"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

CDX_RATE = 5
FETCH_RATE = 3
CDX_URL = "https://web.archive.org/cdx/search/cdx"
WB_BASE = "https://web.archive.org/web"
SHARD_ID = 20
MIN_BODY_LEN = 100

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
}

SKIP_PATTERNS = [
    '.css', '.js', '.gif', '.jpg', '.jpeg', '.png', '.ico', '.svg',
    'logo', 'spacer', 'banner', 'advert', '/img/', '/images/',
    '.xml', '.txt', '.pdf', 'robots.txt', 'favicon', 'stylesheet',
    '/print/', '/printer/', 'printable', '/rss/', '/feed/',
    'videoshow/', '/photo/', '/slide-show/', '/topic/',
    'articlelist/', 'RssArticleShow',
]

# Section patterns for CDX queries
# Early years (1996-2002) had different URL structures
TOI_CDX_QUERIES = [
    # articleshow patterns (main article format)
    "timesofindia.indiatimes.com/articleshow/*",
    "timesofindia.indiatimes.com/cms/*",
    # Section paths
    "timesofindia.indiatimes.com/news/*",
    "timesofindia.indiatimes.com/india/*",
    "timesofindia.indiatimes.com/world/*",
    "timesofindia.indiatimes.com/business/*",
    "timesofindia.indiatimes.com/sports/*",
    "timesofindia.indiatimes.com/entertainment/*",
    "timesofindia.indiatimes.com/sci-tech/*",
    "timesofindia.indiatimes.com/health/*",
    "timesofindia.indiatimes.com/education/*",
    "timesofindia.indiatimes.com/city/*",
    "timesofindia.indiatimes.com/elections/*",
    "timesofindia.indiatimes.com/opinion/*",
    # www1 subdomain (used in early years)
    "www1.timesofindia.indiatimes.com/*",
]


def load_progress():
    if os.path.exists(PROGRESS_PATH):
        with open(PROGRESS_PATH) as f:
            return json.load(f)
    return {}


def save_progress(progress):
    with open(PROGRESS_PATH, "w") as f:
        json.dump(progress, f, indent=2)


def load_url_cache(year):
    os.makedirs(URL_CACHE_DIR, exist_ok=True)
    path = os.path.join(URL_CACHE_DIR, f"toi_{year}.jsonl")
    urls = []
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        d = json.loads(line)
                        urls.append((d["url"], d["ts"], d.get("date", "")))
                    except:
                        pass
    return urls, path


def save_url_cache(url_list, path):
    with open(path, "w") as f:
        for url, ts, date in url_list:
            f.write(json.dumps({"url": url, "ts": ts, "date": date}) + "\n")


def seed_urls_from_existing_files():
    """Pre-seed URL cache from existing CDX JSONL files."""
    existing_files = glob.glob("cdx_urls_*.jsonl") + glob.glob("data/cdx_urls_*.jsonl")
    total_seeded = 0
    for filepath in existing_files:
        try:
            with open(filepath) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                        url = d.get("url", "")
                        if "timesofindia.indiatimes.com" not in url:
                            continue
                        ts = d.get("ts", d.get("timestamp", ""))
                        if not ts:
                            continue
                        year = int(ts[:4])
                        if not (1996 <= year <= 2010):
                            continue
                        if any(skip in url.lower() for skip in SKIP_PATTERNS):
                            continue
                        url_list, cache_path = load_url_cache(year)
                        existing_urls = {u[0] for u in url_list}
                        if url not in existing_urls:
                            date_str = f"{year}-01-01"
                            url_list.append((url, ts, date_str))
                            save_url_cache(url_list, cache_path)
                            total_seeded += 1
                    except:
                        pass
        except:
            pass
    return total_seeded


def cdx_query(url_pattern, from_date, to_date, limit=300):
    """Query CDX API with fast failover. Returns list of (url, timestamp)."""
    params = [
        ("url", url_pattern),
        ("output", "json"),
        ("from", from_date),
        ("to", to_date),
        ("filter", "statuscode:200"),
        ("limit", str(limit)),
        ("fl", "timestamp,original"),
        ("collapse", "urlkey"),
    ]

    for attempt in range(3):
        try:
            resp = requests.get(CDX_URL, params=params, timeout=120, headers=HEADERS)
            if resp.status_code == 200:
                try:
                    data = resp.json()
                except Exception:
                    return []
                if not data or len(data) <= 1:
                    return []
                results = []
                for row in data[1:]:
                    ts, url = row[0], row[1]
                    if any(skip in url.lower() for skip in SKIP_PATTERNS):
                        continue
                    results.append((url, ts))
                return results
            elif resp.status_code == 429:
                logger.warning(f"      CDX 429, sleeping 30s...")
                time.sleep(30)
            elif resp.status_code == 504:
                logger.warning(f"      CDX 504 (attempt {attempt+1}/3), sleeping 15s...")
                time.sleep(15)
            else:
                return []
        except requests.exceptions.Timeout:
            logger.warning(f"      CDX timeout (attempt {attempt+1}/3)")
            time.sleep(10)
        except requests.exceptions.ConnectionError:
            logger.warning(f"      CDX connection refused (attempt {attempt+1}/3)")
            time.sleep(10)
        except Exception as e:
            logger.debug(f"      CDX error: {e}")
            time.sleep(5)
    return []


def collect_urls_for_year(year):
    """Collect TOI URLs for a year using CDX API."""
    url_list, cache_path = load_url_cache(year)
    seen = {u[0] for u in url_list}
    start_count = len(url_list)

    progress = load_progress()
    year_progress = progress.get(f"cdx_{year}", {})
    done_queries = set(year_progress.get("done_queries", []))

    for query in TOI_CDX_QUERIES:
        if query in done_queries:
            continue

        from_date = f"{year}0101"
        to_date = f"{year}1231"
        results = cdx_query(query, from_date, to_date, limit=300)

        new_count = 0
        for url, ts in results:
            if url not in seen:
                seen.add(url)
                date = f"{year}-{ts[4:6]}-{ts[6:8]}"
                url_list.append((url, ts, date))
                new_count += 1

        done_queries.add(query)
        progress[f"cdx_{year}"] = {"done_queries": list(done_queries)}
        save_progress(progress)

        if new_count:
            logger.info(f"    {query.split('com/')[-1]}: +{new_count}")

        save_url_cache(url_list, cache_path)
        time.sleep(CDX_RATE)

    total_new = len(url_list) - start_count
    return url_list, total_new


def fetch_wayback(url, timestamp):
    """Fetch from Wayback Machine. Returns HTML or None."""
    wb_url = f"{WB_BASE}/{timestamp}id_/{url}"
    for attempt in range(3):
        try:
            resp = requests.get(wb_url, timeout=30, headers=HEADERS, allow_redirects=True)
            if resp.status_code == 200:
                return resp.text
            elif resp.status_code in (429, 503):
                time.sleep(2 ** (attempt + 2))
            elif resp.status_code == 404:
                wb_url2 = f"{WB_BASE}/{timestamp}/{url}"
                try:
                    resp2 = requests.get(wb_url2, timeout=30, headers=HEADERS, allow_redirects=True)
                    if resp2.status_code == 200:
                        return resp2.text
                except:
                    pass
                return None
            else:
                return None
        except Exception:
            time.sleep(2 ** attempt)
    return None


def extract_article(html, url):
    """Extract article content using trafilatura."""
    try:
        from trafilatura import extract as te
        body = te(html, include_comments=False, include_tables=True, include_links=False, url=url)
        if not body or len(body) < MIN_BODY_LEN:
            return None

        title = author = date = None
        try:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            if meta:
                title, author, date = meta.title, meta.author, meta.date
        except Exception:
            pass

        if not title:
            m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', html, re.I)
            if m:
                title = m.group(1).strip()
            else:
                m = re.search(r'<title[^>]*>(.*?)</title>', html, re.I | re.S)
                if m:
                    title = re.sub(r'\s+', ' ', m.group(1)).strip()

        return {
            "title": title or "",
            "author": author or "",
            "published_date": date,
            "body_text": body,
        }
    except Exception:
        return None


def run_collect():
    """Phase 1: Collect URLs."""
    logger.info("=" * 70)
    logger.info("PHASE 1: CDX URL Collection")
    logger.info("=" * 70)

    seeded = seed_urls_from_existing_files()
    logger.info(f"  Seeded {seeded} URLs from existing files")

    for year in range(1996, 2011):
        logger.info(f"\n--- Year {year} ---")
        url_list, new_count = collect_urls_for_year(year)
        logger.info(f"  Total: {len(url_list)} URLs (+{new_count} new)")


def run_fetch():
    """Phase 2: Fetch articles."""
    from db_queue import enqueue_to_shard

    logger.info("=" * 70)
    logger.info("PHASE 2: Fetch Articles from Wayback Machine")
    logger.info("=" * 70)

    progress = load_progress()
    year_totals = {}

    for year in range(1996, 2011):
        year_key = f"fetch_{year}"
        logger.info(f"\n{'='*50}")
        logger.info(f"YEAR {year}")
        logger.info(f"{'='*50}")

        if progress.get(year_key, {}).get("status") == "done":
            year_totals[year] = progress[year_key].get("added", 0)
            logger.info(f"  Already completed: {year_totals[year]} articles")
            continue

        all_urls, cache_path = load_url_cache(year)
        logger.info(f"  Cached URLs: {len(all_urls)}")

        if not all_urls:
            year_totals[year] = 0
            progress[year_key] = {"status": "done", "added": 0, "skipped": 0, "errors": 0}
            save_progress(progress)
            continue

        start_idx = progress.get(year_key, {}).get("fetch_idx", 0)
        year_added = progress.get(year_key, {}).get("added", 0)
        year_skipped = progress.get(year_key, {}).get("skipped", 0)
        year_errors = progress.get(year_key, {}).get("errors", 0)

        logger.info(f"  Resuming from {start_idx} (added={year_added})")

        for i, (url, ts, date) in enumerate(all_urls):
            if i < start_idx:
                continue

            time.sleep(FETCH_RATE)

            html = fetch_wayback(url, ts)
            if not html:
                year_errors += 1
                continue

            data = extract_article(html, url)
            if not data:
                year_skipped += 1
                del html
                gc.collect()
                continue

            pub_date = data.get("published_date", "") or date
            if not pub_date or not str(pub_date).startswith(str(year)):
                pub_date = date if date and str(date).startswith(str(year)) else f"{year}-01-01"

            article = {
                'canonical_url': url,
                'title': data.get("title", "") or "",
                'body_text': data.get("body_text", ""),
                'published_date': str(pub_date)[:10],
                'outlet_slug': 'toi',
                'source_type': 'wayback',
                'author': data.get("author", "") or "",
            }

            enqueue_to_shard(article, SHARD_ID)
            year_added += 1

            if year_added % 10 == 0:
                logger.info(
                    f"  [{i+1}/{len(all_urls)}] Y{year} | "
                    f"+{year_added} skip={year_skipped} err={year_errors}"
                )

            if year_added % 50 == 0:
                progress[year_key] = {
                    "status": "partial", "fetch_idx": i + 1,
                    "added": year_added, "skipped": year_skipped, "errors": year_errors,
                }
                save_progress(progress)

            del html, data
            gc.collect()

        year_totals[year] = year_added
        progress[year_key] = {
            "status": "done", "added": year_added,
            "skipped": year_skipped, "errors": year_errors,
        }
        save_progress(progress)
        logger.info(f"  DONE: +{year_added} skip={year_skipped} err={year_errors}")

    logger.info("\n" + "=" * 70)
    logger.info("FINAL SUMMARY")
    logger.info("=" * 70)
    total = 0
    for year in range(1996, 2011):
        count = year_totals.get(year, 0)
        total += count
        logger.info(f"  {year}: {count}")
    logger.info(f"  TOTAL: {total} -> shard {SHARD_ID}")
    return year_totals


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "full"

    if mode == "--collect":
        run_collect()
    elif mode == "--fetch":
        run_fetch()
    else:
        run_collect()
        run_fetch()


if __name__ == "__main__":
    totals = main()
    if totals:
        print(json.dumps(totals, indent=2))
