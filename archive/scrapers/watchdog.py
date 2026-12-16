"""Watchdog: keeps all scrapers running by restarting stopped ones."""

import subprocess
import time
import os
import logging
import psutil

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

WORKDIR = "/home/shuvam/codes/indian_news"
LOGDIR = f"{WORKDIR}/data/logs"

SCRAPERS = [
    # Per-outlet, per-year scrapers
    "scrape_wire_years.py",
    "scrape_scroll_years.py",
    "scrape_ie_years.py",
    "scrape_ht_years.py",
    "scrape_toi_years.py",
    "scrape_hindu_years.py",
    "scrape_ndtv_years.py",
    "scrape_print_years.py",
    "scrape_altnews_years.py",
    "scrape_quint_years.py",
    "scrape_mc_years.py",
    "scrape_livemint_years.py",
    "scrape_et_years.py",
    "scrape_firstpost_years.py",
    # New source scrapers
    "scrape_old_blogs.py",
    "scrape_newspaper_archives.py",
    "scrape_google_news_archive.py",
    "scrape_reddit_archives.py",
    "scrape_regional_news.py",
    "scrape_magazines.py",
    "scrape_wire_services.py",
    "scrape_common_crawl.py",
    "scrape_wayback_archives.py",
    "scrape_wayback_deep.py",
    "scrape_2021_2025.py",
    "scrape_google_news_deep.py",
    "enrich_kaggle_articles.py",
    # Original scrapers
    "scrape_direct.py",
    "scrape_rss_outlets.py",
    "run_scrape_myneta.py",
]

running_processes = {}


def is_process_running(name):
    """Check if a scraper process is running."""
    try:
        for proc in psutil.process_iter(['cmdline']):
            cmdline = proc.info.get('cmdline', [])
            if cmdline and name in ' '.join(cmdline):
                return True
    except:
        pass
    return False


def start_scraper(script_name):
    """Start a scraper as a background process."""
    script_path = os.path.join(WORKDIR, script_name)
    if not os.path.exists(script_path):
        return None

    log_path = os.path.join(LOGDIR, f"{script_name.replace('.py', '')}_watchdog.log")

    proc = subprocess.Popen(
        ["python3", script_path],
        cwd=WORKDIR,
        stdout=open(log_path, 'a'),
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    running_processes[script_name] = proc
    return proc


def main():
    os.makedirs(LOGDIR, exist_ok=True)

    logger.info(f"Watchdog starting. Monitoring {len(SCRAPERS)} scrapers.")

    while True:
        for scraper in SCRAPERS:
            if not is_process_running(scraper):
                logger.info(f"Restarting: {scraper}")
                try:
                    start_scraper(scraper)
                except Exception as e:
                    logger.error(f"Failed to start {scraper}: {e}")

        # Print status
        active = sum(1 for s in SCRAPERS if is_process_running(s))
        logger.info(f"Status: {active}/{len(SCRAPERS)} scrapers active")

        time.sleep(120)  # Check every 2 minutes


if __name__ == "__main__":
    main()
