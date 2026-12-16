"""Scrape MyNeta.info politician data with criminal cases using Playwright."""

import sqlite3
import re
import time
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"

ELECTIONS = [
    ("LokSabha2024", "MP (Lok Sabha)", None),
    ("LokSabha2019", "MP (Lok Sabha)", None),
    ("LokSabha2014", "MP (Lok Sabha)", None),
    ("LokSabha2009", "MP (Lok Sabha)", None),
    ("LokSabha2004", "MP (Lok Sabha)", None),
    ("LokSabha1999", "MP (Lok Sabha)", None),
    ("uttarpradesh2022", "MLA", "Uttar Pradesh"),
    ("uttarpradesh2017", "MLA", "Uttar Pradesh"),
    ("maharashtra2024", "MLA", "Maharashtra"),
    ("maharashtra2019", "MLA", "Maharashtra"),
    ("bihar2020", "MLA", "Bihar"),
    ("bihar2015", "MLA", "Bihar"),
    ("westbengal2021", "MLA", "West Bengal"),
    ("westbengal2016", "MLA", "West Bengal"),
    ("tamilnadu2021", "MLA", "Tamil Nadu"),
    ("tamilnadu2016", "MLA", "Tamil Nadu"),
    ("karnataka2023", "MLA", "Karnataka"),
    ("karnataka2018", "MLA", "Karnataka"),
    ("gujarat2022", "MLA", "Gujarat"),
    ("gujarat2017", "MLA", "Gujarat"),
    ("rajasthan2023", "MLA", "Rajasthan"),
    ("rajasthan2018", "MLA", "Rajasthan"),
    ("madhyapradesh2023", "MLA", "Madhya Pradesh"),
    ("madhyapradesh2018", "MLA", "Madhya Pradesh"),
    ("telangana2023", "MLA", "Telangana"),
    ("telangana2018", "MLA", "Telangana"),
    ("kerala2021", "MLA", "Kerala"),
    ("kerala2016", "MLA", "Kerala"),
    ("andhrapradesh2024", "MLA", "Andhra Pradesh"),
    ("andhrapradesh2019", "MLA", "Andhra Pradesh"),
    ("odisha2024", "MLA", "Odisha"),
    ("odisha2019", "MLA", "Odisha"),
    ("punjab2022", "MLA", "Punjab"),
    ("punjab2017", "MLA", "Punjab"),
    ("haryana2024", "MLA", "Haryana"),
    ("haryana2019", "MLA", "Haryana"),
    ("jharkhand2024", "MLA", "Jharkhand"),
    ("jharkhand2019", "MLA", "Jharkhand"),
    ("chhattisgarh2023", "MLA", "Chhattisgarh"),
    ("chhattisgarh2018", "MLA", "Chhattisgarh"),
    ("assam2021", "MLA", "Assam"),
    ("assam2016", "MLA", "Assam"),
    ("delhi2020", "MLA", "Delhi"),
    ("delhi2015", "MLA", "Delhi"),
]


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def insert_politician(conn, name, party=None, constituency=None, state=None, position=None):
    if not name or len(name.strip()) < 2:
        return None
    name = re.sub(r"\s+", " ", name).strip()
    # Remove "Winner" suffix
    name = re.sub(r'\s*Winner\s*$', '', name, flags=re.IGNORECASE)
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
    except Exception:
        return None


def insert_case(conn, pol_id, case_number=None, court=None, ipc_sections=None, case_status=None, charges_summary=None):
    try:
        conn.execute(
            "INSERT INTO politician_cases (politician_id, case_number, court, ipc_sections, case_status, charges_summary, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (pol_id, case_number, court, ipc_sections, case_status, charges_summary, "myneta.info")
        )
        conn.commit()
        return True
    except Exception:
        return False


def insert_property(conn, pol_id, total_assets=None, liabilities=None):
    try:
        if total_assets:
            conn.execute(
                "INSERT INTO politician_properties (politician_id, year, asset_type, description, value) VALUES (?, ?, ?, ?, ?)",
                (pol_id, 2024, "total_assets", "Election affidavit", total_assets)
            )
        if liabilities:
            conn.execute(
                "INSERT INTO politician_properties (politician_id, year, asset_type, description, value) VALUES (?, ?, ?, ?, ?)",
                (pol_id, 2024, "liabilities", "Election affidavit", liabilities)
            )
        conn.commit()
        return True
    except Exception:
        return False


def parse_amount(value):
    if not value:
        return None
    cleaned = re.sub(r"[Rs\$\s,~]", "", str(value))
    # Handle crore/lacs
    m = re.search(r'([\d.]+)', cleaned)
    if m:
        return float(m.group(1))
    return None


def get_constituency_urls(session, election_path):
    """Get all constituency URLs for an election."""
    base_url = f"https://www.myneta.info/{election_path}/"
    try:
        r = session.get(base_url, timeout=30)
        if r.status_code != 200 or not r.text:
            return []
    except Exception as e:
        logger.debug(f"Error fetching {base_url}: {e}")
        return []

    # Find constituency links - href may not have quotes
    urls = re.findall(r'(index\.php\?action=show_candidates&constituency_id=\d+)', r.text)

    # Deduplicate and construct full URLs
    seen = set()
    result = []
    for url in urls:
        if url not in seen:
            seen.add(url)
            result.append(f"{base_url}{url}")
    return result


def scrape_constituency_page(session, url, conn, position, state):
    """Scrape candidates from a constituency page."""
    stats = {"politicians": 0, "cases": 0, "properties": 0}

    for attempt in range(3):
        try:
            r = session.get(url, timeout=30)
            if r.status_code == 200 and r.text:
                break
        except Exception as e:
            if attempt < 2:
                time.sleep(2)
            else:
                return stats
    else:
        return stats

    if 'Page Not Found' in r.text[:500]:
        return stats

    # Find the candidate table
    # Pattern: SNoCandidatePartyCriminal CasesEducationAgeTotal AssetsLiabilities
    # Extract table rows
    table_match = re.search(
        r'<table[^>]*>.*?SNo.*?Candidate.*?Party.*?Criminal Cases.*?</table>',
        r.text, re.DOTALL
    )

    if not table_match:
        # Try alternative header patterns
        table_match = re.search(
            r'<table[^>]*>.*?Candidate.*?Party.*?Criminal.*?</table>',
            r.text, re.DOTALL
        )

    if not table_match:
        return stats

    table_html = table_match.group(0)

    # Extract rows
    rows = re.findall(r'<tr[^>]*>(.*?)</tr>', table_html, re.DOTALL)

    for row_html in rows[1:]:  # Skip header
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row_html, re.DOTALL)
        if len(cells) < 4:
            continue

        # Clean HTML from cells
        clean_cells = []
        for cell in cells:
            text = re.sub(r'<[^>]+>', '', cell).strip()
            clean_cells.append(text)

        # Parse based on column order: SNo, Candidate, Party, Criminal Cases, Education, Age, Total Assets, Liabilities
        if len(clean_cells) < 7:
            continue

        sno = clean_cells[0]
        name = clean_cells[1]
        party = clean_cells[2]
        criminal_text = clean_cells[3]
        education = clean_cells[4]
        age_text = clean_cells[5]
        assets_text = clean_cells[6]
        liabilities_text = clean_cells[7] if len(clean_cells) > 7 else None

        if not name or len(name) < 2:
            continue

        # Skip header rows
        if name.lower() in ['name', 'candidate', '#', 'sno', 's.no']:
            continue

        # Extract constituency name from page title
        title_match = re.search(r'List of Candidates in (.*?) :', r.text)
        constituency = title_match.group(1) if title_match else None

        # Insert politician
        pol_id = insert_politician(conn, name, party=party, constituency=constituency, state=state, position=position)
        if not pol_id:
            continue

        stats["politicians"] += 1

        # Parse criminal cases
        criminal_count = 0
        try:
            criminal_count = int(re.search(r'\d+', criminal_text).group()) if criminal_text else 0
        except (ValueError, AttributeError):
            pass

        if criminal_count > 0:
            # Try to get case details from profile page
            profile_match = re.search(r'href="(index\.php\?action=show_candidates&constituency_id=\d+&candidate_id=\d+)"', row_html)
            if profile_match:
                profile_url = f"https://www.myneta.info/{url.split('/index.php')[0].split('myneta.info/')[-1]}/{profile_match.group(1)}"
                case_details = scrape_profile_cases(session, profile_url)
                for case in case_details:
                    if insert_case(conn, pol_id, **case):
                        stats["cases"] += 1
            else:
                # Record the count without details
                for _ in range(criminal_count):
                    insert_case(conn, pol_id, charges_summary="Criminal case (count from summary)")
                    stats["cases"] += 1

        # Parse assets
        assets_amount = parse_amount(assets_text)
        liabilities_amount = parse_amount(liabilities_text)
        if assets_amount and assets_amount > 0:
            if insert_property(conn, pol_id, total_assets=assets_amount, liabilities=liabilities_amount):
                stats["properties"] += 1

    return stats


def scrape_profile_cases(session, url):
    """Scrape case details from a candidate profile page."""
    cases = []
    try:
        r = session.get(url, timeout=30)
        if r.status_code != 200:
            return cases

        # Find criminal cases table
        table_match = re.search(
            r'<table[^>]*>.*?IPC.*?Section.*?</table>',
            r.text, re.DOTALL
        )

        if not table_match:
            # Try alternative patterns
            table_match = re.search(
                r'<table[^>]*>.*?Criminal.*?Case.*?</table>',
                r.text, re.DOTALL
            )

        if table_match:
            table_html = table_match.group(0)
            rows = re.findall(r'<tr[^>]*>(.*?)</tr>', table_html, re.DOTALL)

            for row_html in rows[1:]:
                cells = re.findall(r'<td[^>]*>(.*?)</td>', row_html, re.DOTALL)
                if len(cells) < 2:
                    continue

                clean_cells = [re.sub(r'<[^>]+>', '', c).strip() for c in cells]

                case = {}
                # Try to map based on header
                if len(clean_cells) >= 4:
                    case["ipc_sections"] = clean_cells[0] if clean_cells[0] else None
                    case["case_number"] = clean_cells[1] if clean_cells[1] else None
                    case["court"] = clean_cells[2] if clean_cells[2] else None
                    case["case_status"] = clean_cells[3] if clean_cells[3] else None
                    if len(clean_cells) > 4:
                        case["charges_summary"] = clean_cells[4] if clean_cells[4] else None

                if case.get("ipc_sections") or case.get("charges_summary"):
                    cases.append(case)

    except Exception as e:
        logger.debug(f"Error scraping cases from {url}: {e}")

    return cases


def main():
    import requests

    conn = get_db()
    total_stats = {"politicians": 0, "cases": 0, "properties": 0}

    session = requests.Session()
    session.headers['User-Agent'] = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36'

    logger.info(f"Total elections to process: {len(ELECTIONS)}")

    for i, (election_path, position, state) in enumerate(ELECTIONS):
        logger.info(f"\n[{i+1}/{len(ELECTIONS)}] {election_path}")

        try:
            # Get constituency URLs
            const_urls = get_constituency_urls(session, election_path)
            logger.info(f"  Found {len(const_urls)} constituencies")

            election_stats = {"politicians": 0, "cases": 0, "properties": 0}

            for j, const_url in enumerate(const_urls):
                stats = scrape_constituency_page(session, const_url, conn, position, state)
                election_stats["politicians"] += stats["politicians"]
                election_stats["cases"] += stats["cases"]
                election_stats["properties"] += stats["properties"]

                if (j + 1) % 10 == 0:
                    logger.info(f"  [{j+1}/{len(const_urls)}] +{stats['politicians']} politicians, +{stats['cases']} cases")

                time.sleep(1)  # Rate limit

            total_stats["politicians"] += election_stats["politicians"]
            total_stats["cases"] += election_stats["cases"]
            total_stats["properties"] += election_stats["properties"]

            logger.info(f"  {election_path}: {election_stats['politicians']} politicians, {election_stats['cases']} cases, {election_stats['properties']} properties")

        except Exception as e:
            logger.error(f"  Error: {e}")

        time.sleep(2)

    # Final stats
    total_pol = conn.execute("SELECT COUNT(*) FROM politicians").fetchone()[0]
    total_cases = conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
    total_props = conn.execute("SELECT COUNT(*) FROM politician_properties").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Total politicians: {total_pol}")
    logger.info(f"  Total cases: {total_cases}")
    logger.info(f"  Total properties: {total_props}")
    logger.info(f"  This run: {total_stats}")

    conn.close()


if __name__ == "__main__":
    main()
