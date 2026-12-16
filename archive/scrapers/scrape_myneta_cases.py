"""Scrape criminal cases and politician data from MyNeta.info (ADR).

Two approaches combined:
1. Election-page approach: Scrape constituency tables for ALL candidates (fast, bulk)
2. Profile-page approach: Visit individual profiles for detailed case info (thorough)

Covers: Lok Sabha, Rajya Sabha, State Assembly elections (1999-2024).
"""

import sqlite3
import re
import time
import logging

import requests
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
MYNETA_BASE = "https://www.myneta.info"
RATE_LIMIT = 2.0

# Election pages to scrape
ELECTIONS = [
    ("LokSabha2024", "MP", None),
    ("LokSabha2019", "MP", None),
    ("LokSabha2014", "MP", None),
    ("LokSabha2009", "MP", None),
    ("LokSabha2004", "MP", None),
    ("LokSabha1999", "MP", None),
]

STATE_ELECTIONS = [
    ("Andhra_Pradesh2024", "MLA", "Andhra Pradesh"),
    ("Andhra_Pradesh2019", "MLA", "Andhra Pradesh"),
    ("Andhra_Pradesh2014", "MLA", "Andhra Pradesh"),
    ("Bihar2020", "MLA", "Bihar"),
    ("Bihar2015", "MLA", "Bihar"),
    ("Chhattisgarh2023", "MLA", "Chhattisgarh"),
    ("Delhi2020", "MLA", "Delhi"),
    ("Delhi2015", "MLA", "Delhi"),
    ("Goa2022", "MLA", "Goa"),
    ("Gujarat2022", "MLA", "Gujarat"),
    ("Gujarat2017", "MLA", "Gujarat"),
    ("Haryana2024", "MLA", "Haryana"),
    ("Haryana2019", "MLA", "Haryana"),
    ("Himachal_Pradesh2022", "MLA", "Himachal Pradesh"),
    ("Jharkhand2024", "MLA", "Jharkhand"),
    ("Jharkhand2019", "MLA", "Jharkhand"),
    ("Karnataka2023", "MLA", "Karnataka"),
    ("Karnataka2018", "MLA", "Karnataka"),
    ("Kerala2021", "MLA", "Kerala"),
    ("Kerala2016", "MLA", "Kerala"),
    ("Madhya_Pradesh2023", "MLA", "Madhya Pradesh"),
    ("Madhya_Pradesh2018", "MLA", "Madhya Pradesh"),
    ("Maharashtra2024", "MLA", "Maharashtra"),
    ("Maharashtra2019", "MLA", "Maharashtra"),
    ("Punjab2022", "MLA", "Punjab"),
    ("Punjab2017", "MLA", "Punjab"),
    ("Rajasthan2023", "MLA", "Rajasthan"),
    ("Rajasthan2018", "MLA", "Rajasthan"),
    ("Tamil_Nadu2021", "MLA", "Tamil Nadu"),
    ("Telangana2023", "MLA", "Telangana"),
    ("Telangana2018", "MLA", "Telangana"),
    ("Uttar_Pradesh2022", "MLA", "Uttar Pradesh"),
    ("Uttar_Pradesh2017", "MLA", "Uttar Pradesh"),
    ("Uttarakhand2022", "MLA", "Uttarakhand"),
    ("West_Bengal2021", "MLA", "West Bengal"),
    ("West_Bengal2016", "MLA", "West Bengal"),
    ("Odisha2024", "MLA", "Odisha"),
    ("Odisha2019", "MLA", "Odisha"),
    ("Sikkim2024", "MLA", "Sikkim"),
    ("Manipur2022", "MLA", "Manipur"),
    ("Meghalaya2023", "MLA", "Meghalaya"),
    ("Mizoram2023", "MLA", "Mizoram"),
    ("Nagaland2023", "MLA", "Nagaland"),
    ("Tripura2023", "MLA", "Tripura"),
]


def get_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    return s


def fetch(session, url, retries=3):
    for attempt in range(retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
        except Exception as e:
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
    return None


def insert_politician(conn, name, party=None, constituency=None, state=None, position=None):
    if not name or len(name) < 3:
        return None
    name = re.sub(r"\s+", " ", name).strip()
    name_clean = re.sub(r"\s*Winner\s*$", "", name, flags=re.IGNORECASE).strip()

    row = conn.execute("SELECT politician_id FROM politicians WHERE name = ?", (name_clean,)).fetchone()
    if row:
        conn.execute(
            "UPDATE politicians SET party = COALESCE(?, party), constituency = COALESCE(?, constituency), state = COALESCE(?, state), position = COALESCE(?, position) WHERE politician_id = ?",
            (party, constituency, state, position, row[0])
        )
        conn.commit()
        return row[0]

    try:
        cur = conn.execute(
            "INSERT INTO politicians (name, party, constituency, state, position) VALUES (?, ?, ?, ?, ?)",
            (name_clean, party, constituency, state, position)
        )
        conn.commit()
        return cur.lastrowid
    except Exception as e:
        logger.debug(f"Insert politician error: {e}")
        return None


def insert_case(conn, pol_id, case_number=None, court=None, ipc_sections=None, status=None, verdict=None):
    try:
        conn.execute(
            "INSERT INTO politician_cases (politician_id, case_number, court, ipc_sections, status, verdict) VALUES (?, ?, ?, ?, ?, ?)",
            (pol_id, case_number, court, ipc_sections, status, verdict)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert case error: {e}")
        return False


def insert_property(conn, pol_id, year, asset_type, description, value):
    try:
        conn.execute(
            "INSERT INTO politician_properties (politician_id, year, asset_type, description, value) VALUES (?, ?, ?, ?, ?)",
            (pol_id, year, asset_type, description, value)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert property error: {e}")
        return False


def parse_amount(value):
    if not value or value.lower() in ["nil", "none", "-", "n/a", ""]:
        return None
    multiplier = 1
    if "crore" in value.lower():
        multiplier = 10000000
    elif "lacs" in value.lower() or "lac" in value.lower():
        multiplier = 100000
    cleaned = re.sub(r"[^0-9.]", "", value)
    try:
        return float(cleaned) * multiplier
    except ValueError:
        return None


def scrape_candidate_profile(session, profile_url, conn, pol_id):
    """Scrape detailed case info from a candidate profile page."""
    resp = fetch(session, profile_url)
    if not resp:
        return 0, 0

    soup = BeautifulSoup(resp.text, "lxml")
    cases_inserted = 0
    props_inserted = 0

    tables = soup.find_all("table")

    for table in tables:
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue

        header_row = rows[0]
        headers = [th.get_text(strip=True).lower() for th in header_row.find_all(["th", "td"])]
        header_str = " ".join(headers)

        # Criminal cases tables
        if ("ipc" in header_str or "case no" in header_str or "fir" in header_str) and "section" in header_str:
            for row in rows[1:]:
                cells = row.find_all("td")
                if len(cells) < 3:
                    continue
                texts = [c.get_text(strip=True) for c in cells]

                case_number = None
                court = None
                ipc_sections = None
                status = "pending"
                verdict = None

                for i, header in enumerate(headers):
                    if i >= len(texts):
                        break
                    val = texts[i]
                    if not val:
                        continue
                    if "fir" in header or ("case" in header and "no" in header):
                        case_number = val
                    elif "court" in header:
                        court = val
                    elif "ipc" in header or ("section" in header and "applicable" in header):
                        ipc_sections = val
                    elif "punishment" in header:
                        verdict = val
                        if val and val.lower() not in ["no", "nil", "n/a", ""]:
                            status = "convicted"
                    elif "status" in header:
                        if "convict" in val.lower():
                            status = "convicted"
                        elif "pend" in val.lower():
                            status = "pending"

                if ipc_sections or case_number:
                    if insert_case(conn, pol_id, case_number=case_number, court=court,
                                   ipc_sections=ipc_sections, status=status, verdict=verdict):
                        cases_inserted += 1

    return cases_inserted, props_inserted


def scrape_election(session, election_slug, conn, position, state):
    """Scrape all candidates from an election."""
    stats = {"politicians": 0, "cases": 0, "properties": 0, "profiles": 0}

    resp = fetch(session, f"{MYNETA_BASE}/{election_slug}/")
    if not resp:
        logger.error(f"Failed to fetch {election_slug}")
        return stats

    soup = BeautifulSoup(resp.text, "lxml")
    const_links = soup.find_all("a", href=lambda h: h and "show_candidates" in str(h))
    logger.info(f"  Found {len(const_links)} constituencies")

    for idx, const_link in enumerate(const_links):
        href = const_link["href"]
        constituency_name = const_link.get_text(strip=True)

        if idx > 0 and idx % 10 == 0:
            logger.info(f"  Progress: {idx}/{len(const_links)} constituencies, {stats['politicians']} politicians, {stats['cases']} cases")

        if not href.startswith("http"):
            const_url = f"{MYNETA_BASE}/{election_slug}/{href}"
        else:
            const_url = href

        resp2 = fetch(session, const_url)
        if not resp2:
            continue

        soup2 = BeautifulSoup(resp2.text, "lxml")
        tables = soup2.find_all("table")

        for table in tables:
            rows = table.find_all("tr")
            if len(rows) < 3:
                continue

            header_row = rows[0]
            headers = [th.get_text(strip=True).lower() for th in header_row.find_all(["th", "td"])]

            if "candidate" not in " ".join(headers) or "party" not in " ".join(headers):
                continue

            for row in rows[1:]:
                cells = row.find_all("td")
                if len(cells) < 4:
                    continue

                texts = [c.get_text(strip=True) for c in cells]
                candidate_name = None
                party = None
                criminal_cases = 0
                total_assets = None

                for i, header in enumerate(headers):
                    if i >= len(texts):
                        break
                    val = texts[i]
                    if not val:
                        continue
                    if "candidate" in header:
                        candidate_name = val
                    elif "party" in header:
                        party = val
                    elif "criminal" in header:
                        try:
                            criminal_cases = int(re.search(r"\d+", val).group())
                        except (AttributeError, ValueError):
                            criminal_cases = 0
                    elif "assets" in header:
                        total_assets = val

                if not candidate_name or len(candidate_name) < 3:
                    continue

                pol_id = insert_politician(conn, candidate_name, party=party,
                                           constituency=constituency_name, state=state, position=position)
                if not pol_id:
                    continue

                stats["politicians"] += 1

                if total_assets:
                    amount = parse_amount(total_assets)
                    if amount and amount > 0:
                        insert_property(conn, pol_id, 2024, "total_assets", "Election affidavit", amount)
                        stats["properties"] += 1

                if criminal_cases > 0:
                    profile_link = None
                    for a in row.find_all("a", href=True):
                        ahref = a["href"]
                        if "candidate" in ahref.lower():
                            profile_link = ahref
                            break

                    if profile_link:
                        if not profile_link.startswith("http"):
                            profile_link = f"{MYNETA_BASE}/{election_slug}/{profile_link}"

                        stats["profiles"] += 1
                        c, p = scrape_candidate_profile(session, profile_link, conn, pol_id)
                        stats["cases"] += c
                        stats["properties"] += p
                    else:
                        for _ in range(criminal_cases):
                            insert_case(conn, pol_id, description="Criminal case (from affidavit)")
                            stats["cases"] += 1

    return stats


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()
    total = {"politicians": 0, "cases": 0, "properties": 0, "profiles": 0}

    # 1. Lok Sabha elections
    for slug, pos, state in ELECTIONS:
        logger.info(f"\n=== {slug} ===")
        try:
            stats = scrape_election(session, slug, conn, pos, state)
            total["politicians"] += stats["politicians"]
            total["cases"] += stats["cases"]
            total["properties"] += stats["properties"]
            total["profiles"] += stats["profiles"]
            logger.info(f"  {stats['politicians']} politicians, {stats['cases']} cases, {stats['properties']} assets, {stats['profiles']} profiles")
        except Exception as e:
            logger.error(f"  Failed: {e}")

    # 2. State Assembly elections
    for slug, pos, state in STATE_ELECTIONS:
        logger.info(f"\n=== {slug} ({state}) ===")
        try:
            stats = scrape_election(session, slug, conn, pos, state)
            total["politicians"] += stats["politicians"]
            total["cases"] += stats["cases"]
            total["properties"] += stats["properties"]
            total["profiles"] += stats["profiles"]
            logger.info(f"  {stats['politicians']} politicians, {stats['cases']} cases, {stats['properties']} assets, {stats['profiles']} profiles")
        except Exception as e:
            logger.error(f"  Failed: {e}")

    total_pol = conn.execute("SELECT COUNT(*) FROM politicians").fetchone()[0]
    total_cases = conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
    total_props = conn.execute("SELECT COUNT(*) FROM politician_properties").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Total politicians: {total_pol}")
    logger.info(f"  Total cases: {total_cases}")
    logger.info(f"  Total properties: {total_props}")
    logger.info(f"  This run: {total}")

    conn.close()


if __name__ == "__main__":
    main()
