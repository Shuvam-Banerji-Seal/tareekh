"""Monitor scraping agents - tracks progress and restarts stuck ones."""

import subprocess
import time
import os
import sys
import logging
import sqlite3
import json
from datetime import datetime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
LOG_DIR = "/home/shuvam/codes/indian_news/data/logs"

# Years that need more articles (target: 2000+ each)
TARGET_YEARS = {
    1996: 477, 1999: 519, 2001: 396, 2003: 528, 2010: 403, 2017: 599
}

def get_year_counts():
    """Get current article counts per year."""
    conn = sqlite3.connect(DB, timeout=10)
    try:
        rows = conn.execute("""
            SELECT SUBSTR(published_date,1,4) as year, COUNT(*) 
            FROM articles 
            WHERE year BETWEEN '1996' AND '2026'
            GROUP BY year
        """).fetchall()
        return {int(r[0]): r[1] for r in rows if r[0]}
    except:
        return {}
    finally:
        conn.close()

def launch_agent(year, method="all"):
    """Launch a scraping agent for a specific year."""
    script = f"""
import sys, os, requests, re, time, sqlite3, logging, feedparser
from bs4 import BeautifulSoup
sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", 
    handlers=[logging.FileHandler('{LOG_DIR}/monitor_{year}.log'), logging.StreamHandler()])
logger = logging.getLogger(__name__)

YEAR = {year}
SHARD = YEAR - 1996
SESSION = requests.Session()
SESSION.headers.update({{'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36'}})

def rate_limit(t=2):
    time.sleep(t)

def fetch(url, timeout=15):
    rate_limit()
    try:
        resp = SESSION.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200:
            return resp
    except:
        pass
    return None

def extract(html, url):
    import trafilatura
    from trafilatura.settings import use_config
    cfg = use_config()
    cfg.set("DEFAULT", "MIN_OUTPUT_SIZE", "100")
    try:
        result = trafilatura.bare_extraction(html, url=url, config=cfg, include_comments=False, include_tables=True)
        if result and result.get('text') and len(result['text']) >= 100 and result.get('title'):
            return {{
                'canonical_url': url,
                'title': result['title'],
                'body_text': result['text'],
                'author': result.get('author', ''),
                'published_date': result.get('date', ''),
                'outlet_slug': 'unknown',
                'source_type': 'wayback',
            }}
    except:
        pass
    return None

def scrape_cdx(domain, year_str):
    articles = []
    url = f"http://web.archive.org/cdx/search/cdx?url={{domain}}/*&output=json&from={{year_str}}0101&to={{year_str}}1231&filter=statuscode:200&limit=200&collapse=urlkey"
    resp = fetch(url, timeout=30)
    if resp and resp.status_code == 200:
        try:
            data = resp.json()
            for row in data[1:]:
                if len(row) >= 3 and '/tag/' not in row[2] and '/category/' not in row[2]:
                    wb_url = f"http://web.archive.org/web/{{row[1]}}/{{row[2]}}"
                    resp2 = fetch(wb_url)
                    if resp2:
                        article = extract(resp2.text, row[2])
                        if article:
                            article['published_date'] = f'{year_str}-01-01'
                            articles.append(article)
        except:
            pass
    return articles

domains = [
    'timesofindia.indiatimes.com', 'www.thehindu.com', 'indianexpress.com',
    'www.hindustantimes.com', 'ndtv.com', 'rediff.com', 'www.outlookindia.com',
    'indiatoday.in', 'www.deccanherald.com', 'www.tribuneindia.com',
    'www.firstpost.com', 'www.livemint.com', 'www.moneycontrol.com',
    'economictimes.indiatimes.com', 'www.dnaindia.com', 'www.thestatesman.com',
    'www.telegraphindia.com', 'www.dailypioneer.com', 'www.thequint.com',
    'thewire.in', 'scroll.in', 'www.theprint.in', 'www.altnews.in',
]

total = 0
year_str = str(YEAR)
logger.info(f"Starting scrape for year {{YEAR}}")

for domain in domains:
    articles = scrape_cdx(domain, year_str)
    for a in articles:
        enqueue_to_shard(a, SHARD)
        total += 1
    if articles:
        logger.info(f"  {{domain}}: {{len(articles)}} articles")
    if total >= 2000:
        break

logger.info(f"Year {{YEAR}} done: {{total}} articles queued")
"""
    
    log_path = os.path.join(LOG_DIR, f"monitor_{year}.log")
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=open(log_path, "w"),
        stderr=subprocess.STDOUT,
        cwd="/home/shuvam/codes/indian_news",
    )
    return proc

def monitor_loop():
    """Main monitoring loop."""
    logger.info("Monitor started")
    
    # Start queue consumer
    queue_proc = subprocess.Popen(
        [sys.executable, "db_queue.py"],
        stdout=open(os.path.join(LOG_DIR, "monitor_queue.log"), "w"),
        stderr=subprocess.STDOUT,
        cwd="/home/shuvam/codes/indian_news",
    )
    logger.info(f"Queue consumer started: PID {queue_proc.pid}")
    
    # Launch agents for weak years
    agents = {}
    for year in TARGET_YEARS:
        proc = launch_agent(year)
        agents[year] = {"proc": proc, "started": time.time(), "restarts": 0}
        logger.info(f"Launched agent for {year}: PID {proc.pid}")
        time.sleep(1)
    
    # Monitoring loop
    while True:
        time.sleep(60)  # Check every minute
        
        # Get current counts
        counts = get_year_counts()
        
        # Check agent status
        for year, info in list(agents.items()):
            proc = info["proc"]
            
            if proc.poll() is not None:
                # Agent finished
                current = counts.get(year, 0)
                target = TARGET_YEARS.get(year, 0)
                elapsed = time.time() - info["started"]
                
                logger.info(f"Year {year} agent finished: {current} articles (was {target}), took {elapsed:.0f}s")
                
                # Restart if still below target and hasn't been restarted too many times
                if current < 2000 and info["restarts"] < 3:
                    new_proc = launch_agent(year)
                    agents[year] = {"proc": new_proc, "started": time.time(), "restarts": info["restarts"] + 1}
                    logger.info(f"Restarted year {year} agent: PID {new_proc.pid}")
                else:
                    del agents[year]
                    logger.info(f"Year {year} done: {current} articles")
        
        # Print status
        status = {y: counts.get(y, 0) for y in TARGET_YEARS}
        logger.info(f"Status: {status} | Active agents: {len(agents)}")
        
        # Stop if all agents done
        if not agents:
            logger.info("All agents completed")
            break
    
    # Keep queue consumer running
    logger.info(f"Queue consumer still running: PID {queue_proc.pid}")

if __name__ == "__main__":
    monitor_loop()
