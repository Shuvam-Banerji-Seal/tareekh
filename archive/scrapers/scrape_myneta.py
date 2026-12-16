#!/usr/bin/env python3
"""Scrape ALL Indian politicians criminal cases from MyNeta.info API."""

import json
import logging
import os
import sqlite3
import time
import urllib.request
import urllib.error
from datetime import datetime

API_BASE = "https://nish.space/my_neta"
DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
LOG_PATH = "/home/shuvam/codes/indian_news/data/logs/myneta_criminal_cases.log"
SLEEP = 0.1

os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)

logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)

STATES = [
    "andhra_pradesh", "arunachal_pradesh", "assam", "bihar", "chattisgarh",
    "delhi", "goa", "gujarat", "haryana", "himachal_pradesh",
    "jammu_and_kashmir", "jharkhand", "karnataka", "kerala", "madhya_pradesh",
    "maharashtra", "manipur", "meghalaya", "mizoram", "nagaland", "odisha",
    "puducherry", "punjab", "rajasthan", "sikkim", "tamil_nadu", "telangana",
    "tripura", "uttarakhand", "uttar_pradesh", "west_bengal",
]


def fetch_json(url, retries=3):
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            log.warning("Attempt %d/%d failed for %s: %s", attempt + 1, retries, url, e)
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
    return None


def make_canonical(name):
    name = name.strip().lower()
    name = name.replace("(", "").replace(")", "").replace(",", "").replace(".", "")
    parts = name.split()
    return " ".join(sorted(set(parts), key=parts.index))


def upsert_politician(cursor, name, party, constituency, state, position, year=None, source="myneta"):
    canonical = make_canonical(name)
    cursor.execute("""
        SELECT politician_id FROM politicians
        WHERE canonical_name = ? AND party = ? AND constituency = ? AND (term_start = ? OR (term_start IS NULL AND ? IS NULL))
    """, (canonical, party, constituency, str(year) if year else None, str(year) if year else None))
    row = cursor.fetchone()
    if row:
        cid = row[0]
        cursor.execute("""
            UPDATE politicians SET name=?, party=?, constituency=?, state=?,
                position=?, term_start=?, source=?
            WHERE politician_id=?
        """, (name, party, constituency, state, position, str(year) if year else None, source, cid))
        return cid
    cursor.execute("""
        INSERT INTO politicians (name, canonical_name, party, constituency, state, position, term_start, source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (name, canonical, party, constituency, state, position, str(year) if year else None, source))
    return cursor.lastrowid


def insert_case(cursor, pid, case_count):
    cursor.execute("""
        INSERT INTO politician_cases (politician_id, case_number, court, case_status, source)
        VALUES (?, ?, ?, ?, ?)
    """, (pid, f"MYNETA-{pid}-{case_count}", "MyNeta.info", "pending", "myneta"))


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=OFF")
    cursor = conn.cursor()

    # Clean existing junk
    log.info("Cleaning existing placeholder data...")
    cursor.execute("DELETE FROM politician_cases")
    cursor.execute("DELETE FROM politicians WHERE name LIKE '%Winner%' OR name = '' OR name IS NULL")
    conn.commit()

    # Track totals
    total_mps = 0
    total_mlas = 0
    total_criminal = 0
    total_cases = 0

    # ── MPs ──
    log.info("Fetching all MPs...")
    data = fetch_json(f"{API_BASE}/mps")
    if data and "mps" in data:
        mps = data["mps"]
        log.info("Got %d MP records from API", len(mps))
        inserted = 0
        for mp in mps:
            name = mp.get("name", "").strip()
            if not name:
                continue
            party = mp.get("party", "").strip()
            constituency = mp.get("constituency", "").strip()
            state = mp.get("state_or_ut", "").strip()
            year = mp.get("year")
            criminal_count = mp.get("criminal_cases", 0)

            pid = upsert_politician(cursor, name, party, constituency, state, "MP", year)
            if pid:
                inserted += 1
                total_mps += 1
                if criminal_count and criminal_count > 0:
                    total_criminal += 1
                    total_cases += criminal_count
                    for cc in range(criminal_count):
                        insert_case(cursor, pid, cc + 1)

            if inserted % 200 == 0:
                conn.commit()
                log.info("  Inserted/updated %d MPs...", inserted)

        conn.commit()
        log.info("Done with MPs: %d inserted/updated, %d with criminal cases", inserted, total_criminal)
    else:
        log.error("Failed to fetch MPs")

    # ── MLAs ──
    log.info("Fetching MLAs for all states...")
    for state in STATES:
        log.info("  Fetching MLAs for %s...", state)
        data = fetch_json(f"{API_BASE}/mlas/{state}")
        if data and "mlas" in data:
            mlas = data["mlas"]
            log.info("    Got %d MLA records", len(mlas))
            inserted = 0
            for mla in mlas:
                name = mla.get("name", "").strip()
                if not name:
                    continue
                party = mla.get("party", "").strip()
                constituency = mla.get("constituency", "").strip()
                state_name = data.get("state", state.replace("_", " ").title()).strip()
                criminal_count = mla.get("criminal_cases", 0)

                pid = upsert_politician(cursor, name, party, constituency, state_name, "MLA")
                if pid:
                    inserted += 1
                    total_mlas += 1
                    if criminal_count and criminal_count > 0:
                        total_criminal += 1
                        total_cases += criminal_count
                        for cc in range(criminal_count):
                            insert_case(cursor, pid, cc + 1)

            conn.commit()
            log.info("    Inserted/updated %d MLAs for %s", inserted, state)
        else:
            log.warning("    Failed to fetch MLAs for %s", state)
        time.sleep(SLEEP)

    conn.commit()
    conn.close()

    summary = (
        f"Total MPs: {total_mps}\n"
        f"Total MLAs: {total_mlas}\n"
        f"Total with criminal cases: {total_criminal}\n"
        f"Total cases (count): {total_cases}\n"
    )
    log.info("SUMMARY:\n%s", summary)
    print(summary)


if __name__ == "__main__":
    main()
