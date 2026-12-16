import sys, time, json, re, requests, os
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
os.chdir('/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

session = requests.Session()
session.headers.update({"User-Agent": "IndianNewsResearch/1.0"})

with open("data/2006_hindu_urls.json") as f:
    url_data = json.load(f)

existing = set()
try:
    with open("data/queue_shards/shard_010.jsonl") as f:
        for line in f:
            try:
                art = json.loads(line)
                if art.get("canonical_url"): existing.add(art["canonical_url"])
            except: pass
except: pass

new_urls = [(ts, url) for ts, url in url_data if url.replace(":80/", "/") not in existing]
print(f"Processing {len(new_urls)} remaining URLs")

added = errors = 0
for i, (ts, url) in enumerate(new_urls[:100]):
    clean_url = url.replace(":80/", "/")
    wayback_url = f"https://web.archive.org/web/{ts}/{clean_url}"
    try:
        time.sleep(3)
        resp = session.get(wayback_url, timeout=45)
        if resp.status_code != 200: errors += 1; continue
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, include_links=False, url=url)
        if not body or len(body) < 100: errors += 1; continue
        meta = extract_metadata(resp.text, default_url=url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else None
        if not date:
            url_date = re.search(r'/2006/(\d{2})/(\d{2})/', url)
            date = f"2006-{url_date.group(1)}-{url_date.group(2)}" if url_date else "2006-01-01"
        enqueue_to_shard({"canonical_url": clean_url, "title": title, "body_text": body, "published_date": date, "outlet_slug": "the_hindu", "source_type": "wayback", "author": author}, 10)
        added += 1
        if added % 10 == 0: print(f"Progress: {added} added, {errors} errors")
    except Exception as e: errors += 1

print(f"\nDone: {added} added, {errors} errors")
