"""Quick CDX fetcher for 2006 Indian news - handles timeouts properly."""

import requests
import json
import time
import sys

session = requests.Session()
session.headers.update({"User-Agent": "IndianNewsResearch/1.0"})

CDX_URL = "http://web.archive.org/cdx/search/cdx"

# Domain -> path patterns to try
DOMAIN_PATTERNS = {
    "www.thehindu.com": [
        "www.thehindu.com/2006/*",
        "www.thehindu.com/thehindu/*",
    ],
    "www.hindustantimes.com": [
        "www.hindustantimes.com/*",
        "www.hindustantimes.com/news/*",
    ],
    "www.ndtv.com": [
        "www.ndtv.com/news/*",
        "www.ndtv.com/pages/*",
    ],
    "www.rediff.com": [
        "www.rediff.com/news/*",
        "www.rediff.com/*",
    ],
    "www.outlookindia.com": [
        "www.outlookindia.com/*",
    ],
    "indiatoday.intoday.in": [
        "indiatoday.intoday.in/*",
    ],
    "www.deccanherald.com": [
        "www.deccanherald.com/*",
    ],
    "www.tribuneindia.com": [
        "www.tribuneindia.com/*",
    ],
    "www.indianexpress.com": [
        "www.indianexpress.com/*",
    ],
    "timesofindia.indiatimes.com": [
        "timesofindia.indiatimes.com/*",
    ],
}


def fetch_cdx(pattern, limit=100):
    """Fetch CDX results for a URL pattern."""
    params = {
        "url": pattern,
        "output": "json",
        "from": "20060101",
        "to": "20061231",
        "limit": limit,
        "fl": "timestamp,original,statuscode",
        "filter": "statuscode:200",
        "collapse": "urlkey",
    }

    try:
        resp = session.get(CDX_URL, params=params, timeout=90)
        if resp.status_code != 200:
            print(f"  HTTP {resp.status_code}")
            return []

        data = resp.json()
        if len(data) <= 1:
            return []

        return [(r[0], r[1]) for r in data[1:]]
    except requests.exceptions.Timeout:
        print(f"  TIMEOUT")
        return []
    except Exception as e:
        print(f"  ERROR: {e}")
        return []


def is_article_url(url):
    """Check if URL looks like an article."""
    skip = ["/photo", "/gallery", "/video", "/slideshow", "/topic/",
            "/tag/", "/login", "/subscribe", "/rss", "/feed",
            ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
            "/print/", "/email/", "/share/", "/archiv", "/sitemap",
            "/search", "/contact", "/index.", "/default."]
    url_l = url.lower()
    return not any(s in url_l for s in skip)


def main():
    all_urls = []

    for domain, patterns in DOMAIN_PATTERNS.items():
        print(f"\n{'='*50}")
        print(f"Domain: {domain}")
        print(f"{'='*50}")

        domain_urls = set()
        for pattern in patterns:
            print(f"  Trying: {pattern}")
            urls = fetch_cdx(pattern, limit=150)
            print(f"  Found: {len(urls)} results")

            for ts, url in urls:
                if is_article_url(url):
                    domain_urls.add((ts, url))

            time.sleep(2)

        # Filter to unique article URLs
        article_urls = list(domain_urls)
        print(f"  Total unique article URLs: {len(article_urls)}")
        all_urls.extend(article_urls)

    # Save to file for processing
    with open("/home/shuvam/codes/indian_news/data/2006_cdx_urls.json", "w") as f:
        json.dump([(ts, url) for ts, url in all_urls], f, indent=2)

    print(f"\n{'='*60}")
    print(f"TOTAL URLS FOUND: {len(all_urls)}")
    print(f"Saved to data/2006_cdx_urls.json")
    print(f"{'='*60}")

    # Print domain breakdown
    from collections import Counter
    from urllib.parse import urlparse
    domain_counts = Counter()
    for _, url in all_urls:
        domain = urlparse(url).netloc
        domain_counts[domain] += 1

    print("\nDomain breakdown:")
    for domain, count in domain_counts.most_common():
        print(f"  {domain}: {count}")


if __name__ == "__main__":
    main()
