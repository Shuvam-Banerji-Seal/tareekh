"""Scrape MyNeta criminal case data using the search feature."""

import sqlite3
import re
import time
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
MYNETA_BASE = "https://www.myneta.info"


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def search_politician(page, name):
    """Search for a politician on MyNeta and extract their data."""
    results = []

    try:
        # Navigate to search page
        url = f"{MYNETA_BASE}/search_myneta.php?q={name.replace(' ', '+')}"
        page.goto(url, wait_until="networkidle", timeout=20000)
        time.sleep(1)

        # Parse the search results table
        tables = page.query_selector_all("table")

        for table in tables:
            rows = table.query_selector_all("tr")
            if len(rows) < 2:
                continue

            # Check if this is the results table
            header_row = rows[0]
            headers = [th.inner_text().strip().lower() for th in header_row.query_selector_all("th, td")]

            if not any("name" in h for h in headers):
                continue

            name_idx = next((i for i, h in enumerate(headers) if "name" in h), None)
            party_idx = next((i for i, h in enumerate(headers) if "party" in h), None)
            const_idx = next((i for i, h in enumerate(headers) if "constituency" in h or "const" in h), None)
            election_idx = next((i for i, h in enumerate(headers) if "election" in h), None)
            criminal_idx = next((i for i, h in enumerate(headers) if "criminal" in h or "case" in h), None)

            if name_idx is None:
                continue

            for row in rows[1:]:
                cells = row.query_selector_all("td")
                if len(cells) < 3:
                    continue

                texts = [c.inner_text().strip() for c in cells]

                candidate_name = texts[name_idx] if name_idx < len(texts) else None
                party = texts[party_idx] if party_idx is not None and party_idx < len(texts) else None
                constituency = texts[const_idx] if const_idx is not None and const_idx < len(texts) else None
                election = texts[election_idx] if election_idx is not None and election_idx < len(texts) else None
                criminal = texts[criminal_idx] if criminal_idx is not None and criminal_idx < len(texts) else None

                if candidate_name and len(candidate_name) > 2:
                    results.append({
                        "name": candidate_name,
                        "party": party,
                        "constituency": constituency,
                        "election": election,
                        "criminal": criminal,
                    })

    except Exception as e:
        logger.debug(f"Search error for {name}: {e}")

    return results


def insert_politician(conn, name, party=None, constituency=None, position=None):
    """Insert or update a politician in the database."""
    if not name or len(name.strip()) < 3:
        return None

    name = re.sub(r"\s+", " ", name).strip()
    # Remove titles
    name = re.sub(r"^(Shri|Smt|Dr|Mr|Mrs|Ms)\.?\s+", "", name, flags=re.IGNORECASE).strip()

    row = conn.execute("SELECT politician_id FROM politicians WHERE name = ?", (name,)).fetchone()
    if row:
        # Update if we have new info
        if party:
            conn.execute("UPDATE politicians SET party = ? WHERE politician_id = ? AND (party IS NULL OR party = '')", (party, row[0]))
        if constituency:
            conn.execute("UPDATE politicians SET constituency = ? WHERE politician_id = ? AND (constituency IS NULL OR constituency = '')", (constituency, row[0]))
        conn.commit()
        return row[0]

    try:
        cur = conn.execute(
            "INSERT INTO politicians (name, party, constituency, position) VALUES (?, ?, ?, ?)",
            (name, party, constituency, position)
        )
        conn.commit()
        return cur.lastrowid
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return None


def insert_case(conn, pol_id, has_criminal, election=None):
    """Insert a criminal case record."""
    if not has_criminal or has_criminal.upper() not in ["Y", "YES"]:
        return False

    try:
        conn.execute(
            "INSERT INTO politician_cases (politician_id, case_number, court, ipc_sections, status, verdict) VALUES (?, ?, ?, ?, ?, ?)",
            (pol_id, None, None, None, "declared", f"Criminal cases declared in {election or 'election affidavit'}")
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert case error: {e}")
        return False


def main():
    from playwright.sync_api import sync_playwright

    conn = get_db()

    # Get all politicians from the database
    politicians = conn.execute("SELECT politician_id, name FROM politicians").fetchall()
    logger.info(f"Found {len(politicians)} politicians to search")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(20000)

        total_cases = 0

        for i, (pol_id, name) in enumerate(politicians):
            # Clean name for search
            search_name = re.sub(r"[^\w\s]", "", name).strip()
            if len(search_name) < 3:
                continue

            results = search_politician(page, search_name)

            for result in results:
                # Check if this matches our politician
                if result["name"].lower() == name.lower() or name.lower() in result["name"].lower():
                    # Insert case if criminal = Y
                    if result["criminal"] and result["criminal"].upper() in ["Y", "YES"]:
                        if insert_case(conn, pol_id, result["criminal"], result["election"]):
                            total_cases += 1
                            logger.info(f"  Case found: {name} ({result['election']})")

            if (i + 1) % 10 == 0:
                logger.info(f"Progress: {i + 1}/{len(politicians)}, {total_cases} cases found")

            time.sleep(2)

        browser.close()

    # Final stats
    total_pol = conn.execute("SELECT COUNT(*) FROM politicians").fetchone()[0]
    total_cases_db = conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]

    logger.info(f"\nDONE: {total_pol} politicians, {total_cases_db} cases in DB. This run found {total_cases} new cases.")
    conn.close()


if __name__ == "__main__":
    main()
