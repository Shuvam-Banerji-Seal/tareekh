"""Scrape MyNeta election summary pages for politician data and criminal case counts."""

import sqlite3
import re
import time
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
MYNETA_BASE = "https://www.myneta.info"

ELECTIONS = [
    ("Lok Sabha 2024", f"{MYNETA_BASE}/LokSabha2024/"),
    ("Lok Sabha 2019", f"{MYNETA_BASE}/LokSabha2019/"),
    ("Lok Sabha 2014", f"{MYNETA_BASE}/LokSabha2014/"),
    ("Lok Sabha 2009", f"{MYNETA_BASE}/LokSabha2009/"),
    ("Lok Sabha 2004", f"{MYNETA_BASE}/LokSabha2004/"),
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def insert_politician(conn, name, party=None, constituency=None, state=None, position=None):
    name = re.sub(r"\s+", " ", name).strip()
    if not name or len(name) < 3:
        return None
    row = conn.execute("SELECT politician_id FROM politicians WHERE name = ?", (name,)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute(
            "INSERT INTO politicians (name, party, constituency, state, position) VALUES (?, ?, ?, ?, ?)",
            (name, party, constituency, state, position)
        )
        conn.commit()
        return cur.lastrowid
    except:
        return None


def insert_case(conn, pol_id, num_cases, description=None):
    for i in range(num_cases):
        try:
            conn.execute(
                "INSERT INTO politician_cases (politician_id, case_number, court, ipc_sections, status, verdict) VALUES (?, ?, ?, ?, ?, ?)",
                (pol_id, None, None, None, "pending", description)
            )
            conn.commit()
        except:
            pass


def scrape_election_page(page, url, conn, election_name):
    stats = {"politicians": 0, "cases": 0}
    page.goto(url, wait_until="networkidle", timeout=30000)
    time.sleep(2)

    tables = page.query_selector_all("table")
    logger.info(f"  Found {len(tables)} tables")

    for table in tables:
        header_row = table.query_selector("tr")
        if not header_row:
            continue
        headers = [th.inner_text().strip().lower() for th in header_row.query_selector_all("th, td")]

        if not any("name" in h for h in headers):
            continue
        if not any("party" in h for h in headers):
            continue

        name_idx = next((i for i, h in enumerate(headers) if "name" in h), None)
        party_idx = next((i for i, h in enumerate(headers) if "party" in h), None)
        cases_idx = next((i for i, h in enumerate(headers) if "criminal" in h or "case" in h), None)

        rows = table.query_selector_all("tr")[1:]
        for row in rows:
            cells = row.query_selector_all("td")
            if len(cells) < 3:
                continue
            texts = [c.inner_text().strip() for c in cells]

            name = texts[name_idx] if name_idx is not None and name_idx < len(texts) else None
            party = texts[party_idx] if party_idx is not None and party_idx < len(texts) else None
            cases_text = texts[cases_idx] if cases_idx is not None and cases_idx < len(texts) else None

            if not name or len(name) < 3 or name.lower() in ["name", "candidate", ""]:
                continue

            name = re.sub(r'\s*Winner\s*$', '', name, flags=re.IGNORECASE).strip()
            position = "MP" if "lok sabha" in election_name.lower() else "MLA"

            pol_id = insert_politician(conn, name, party=party, position=position)
            if pol_id:
                stats["politicians"] += 1
                if cases_text:
                    try:
                        num_cases = int(re.search(r'\d+', cases_text).group())
                        if num_cases > 0:
                            insert_case(conn, pol_id, num_cases, f"Criminal cases from {election_name}")
                            stats["cases"] += num_cases
                    except (ValueError, AttributeError):
                        pass
    return stats


def main():
    from playwright.sync_api import sync_playwright
    conn = get_db()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(30000)
        total_stats = {"politicians": 0, "cases": 0}

        for election_name, url in ELECTIONS:
            logger.info(f"\n=== {election_name} ===")
            try:
                stats = scrape_election_page(page, url, conn, election_name)
                total_stats["politicians"] += stats["politicians"]
                total_stats["cases"] += stats["cases"]
                logger.info(f"  {stats['politicians']} politicians, {stats['cases']} cases")
            except Exception as e:
                logger.error(f"  Error: {e}")

        browser.close()

    total_pol = conn.execute("SELECT COUNT(*) FROM politicians").fetchone()[0]
    total_cases = conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
    logger.info(f"\nDONE: {total_pol} politicians, {total_cases} cases. This run: {total_stats}")
    conn.close()


if __name__ == "__main__":
    main()
