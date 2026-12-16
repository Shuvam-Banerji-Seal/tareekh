"""Scrape MyNeta.info for politician data and criminal cases using Playwright."""

import sqlite3
import re
import time
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
MYNETA_BASE = "https://www.myneta.info"

ELECTIONS = [
    # Lok Sabha
    ("LokSabha2024", "MP", None),
    ("LokSabha2019", "MP", None),
    ("LokSabha2014", "MP", None),
    ("LokSabha2009", "MP", None),
    ("LokSabha2004", "MP", None),
    ("LokSabha1999", "MP", None),
    # State assemblies
    ("Uttar_Pradesh/2022", "MLA", "Uttar Pradesh"),
    ("Uttar_Pradesh/2017", "MLA", "Uttar Pradesh"),
    ("Maharashtra/2024", "MLA", "Maharashtra"),
    ("Maharashtra/2019", "MLA", "Maharashtra"),
    ("Bihar/2020", "MLA", "Bihar"),
    ("Bihar/2015", "MLA", "Bihar"),
    ("West_Bengal/2021", "MLA", "West Bengal"),
    ("West_Bengal/2016", "MLA", "West Bengal"),
    ("Tamil_Nadu/2021", "MLA", "Tamil Nadu"),
    ("Tamil_Nadu/2016", "MLA", "Tamil Nadu"),
    ("Karnataka/2023", "MLA", "Karnataka"),
    ("Karnataka/2018", "MLA", "Karnataka"),
    ("Gujarat/2022", "MLA", "Gujarat"),
    ("Gujarat/2017", "MLA", "Gujarat"),
    ("Rajasthan/2023", "MLA", "Rajasthan"),
    ("Rajasthan/2018", "MLA", "Rajasthan"),
    ("Madhya_Pradesh/2023", "MLA", "Madhya Pradesh"),
    ("Madhya_Pradesh/2018", "MLA", "Madhya Pradesh"),
    ("Telangana/2023", "MLA", "Telangana"),
    ("Telangana/2018", "MLA", "Telangana"),
    ("Kerala/2021", "MLA", "Kerala"),
    ("Kerala/2016", "MLA", "Kerala"),
    ("Andhra_Pradesh/2024", "MLA", "Andhra Pradesh"),
    ("Andhra_Pradesh/2019", "MLA", "Andhra Pradesh"),
    ("Odisha/2024", "MLA", "Odisha"),
    ("Odisha/2019", "MLA", "Odisha"),
    ("Punjab/2022", "MLA", "Punjab"),
    ("Punjab/2017", "MLA", "Punjab"),
    ("Haryana/2024", "MLA", "Haryana"),
    ("Haryana/2019", "MLA", "Haryana"),
    ("Jharkhand/2024", "MLA", "Jharkhand"),
    ("Jharkhand/2019", "MLA", "Jharkhand"),
    ("Chhattisgarh/2023", "MLA", "Chhattisgarh"),
    ("Chhattisgarh/2018", "MLA", "Chhattisgarh"),
    ("Assam/2021", "MLA", "Assam"),
    ("Assam/2016", "MLA", "Assam"),
    ("Delhi/2020", "MLA", "Delhi"),
    ("Delhi/2015", "MLA", "Delhi"),
    ("Goa/2022", "MLA", "Goa"),
    ("Goa/2017", "MLA", "Goa"),
    ("Himachal_Pradesh/2022", "MLA", "Himachal Pradesh"),
    ("Himachal_Pradesh/2017", "MLA", "Himachal Pradesh"),
    ("Uttarakhand/2022", "MLA", "Uttarakhand"),
    ("Uttarakhand/2017", "MLA", "Uttarakhand"),
]


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def insert_politician(conn, name, party=None, constituency=None, state=None, position=None):
    if not name or len(name) < 2:
        return None
    name = re.sub(r"\s+", " ", name).strip()
    name = re.sub(r"\s*Winner\s*$", "", name, flags=re.IGNORECASE).strip()

    row = conn.execute("SELECT politician_id FROM politicians WHERE name = ?", (name,)).fetchone()
    if row:
        conn.execute(
            "UPDATE politicians SET party=COALESCE(party,?), constituency=COALESCE(constituency,?), state=COALESCE(state,?), position=COALESCE(position,?) WHERE politician_id=?",
            (party, constituency, state, position, row[0])
        )
        conn.commit()
        return row[0]
    try:
        cur = conn.execute(
            "INSERT INTO politicians (name, party, constituency, state, position) VALUES (?, ?, ?, ?, ?)",
            (name, party, constituency, state, position)
        )
        conn.commit()
        return cur.lastrowid
    except Exception as e:
        logger.debug(f"Insert politician error: {e}")
        return None


def insert_case(conn, pol_id, ipc_sections=None, case_number=None, court=None, status=None, description=None):
    try:
        conn.execute(
            "INSERT INTO politician_cases (politician_id, case_number, court, ipc_sections, status, verdict) VALUES (?, ?, ?, ?, ?, ?)",
            (pol_id, case_number, court, ipc_sections, status, description)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert case error: {e}")
        return False


def insert_property(conn, pol_id, total_assets=None):
    try:
        conn.execute(
            "INSERT INTO politician_properties (politician_id, year, asset_type, description, value) VALUES (?, ?, ?, ?, ?)",
            (pol_id, 2024, "total_assets", "Election affidavit", total_assets)
        )
        conn.commit()
        return True
    except Exception as e:
        return False


def parse_amount(value):
    if not value:
        return None
    crore_match = re.search(r"([\d.]+)\s*Crore", value, re.IGNORECASE)
    lacs_match = re.search(r"([\d.]+)\s*Lacs?", value, re.IGNORECASE)
    if crore_match:
        try:
            return float(crore_match.group(1)) * 10000000
        except:
            pass
    if lacs_match:
        try:
            return float(lacs_match.group(1)) * 100000
        except:
            pass
    cleaned = re.sub(r"[Rs\$\s,]", "", str(value))
    cleaned = re.sub(r"[^\d.]", "", cleaned)
    try:
        return float(cleaned) if cleaned else None
    except:
        return None


def scrape_candidate_profile(page, url, pol_id, conn):
    """Scrape case details from a candidate profile page."""
    try:
        page.goto(url, wait_until="networkidle", timeout=20000)
        time.sleep(1)

        case_count = 0

        # Find tables with case details
        tables = page.query_selector_all("table")
        for table in tables:
            headers_row = table.query_selector("tr")
            if not headers_row:
                continue
            headers = [h.inner_text().strip().lower() for h in headers_row.query_selector_all("th, td")]

            # Match MyNeta's actual headers: "FIR No.", "Case No.", "Court", "IPC Sections Applicable"
            if not any("ipc" in h or "fir" in h for h in headers):
                continue

            rows = table.query_selector_all("tr")
            for row in rows[1:]:
                cells = row.query_selector_all("td")
                if len(cells) < 2:
                    continue
                texts = [c.inner_text().strip() for c in cells]

                if any("no cases" in t.lower() for t in texts):
                    continue

                case = {}
                for i, header in enumerate(headers):
                    if i >= len(texts):
                        break
                    val = texts[i]
                    if not val:
                        continue
                    if "ipc" in header:
                        case["ipc_sections"] = val
                    elif "fir" in header:
                        case["case_number"] = val
                    elif "case no" in header:
                        case["case_number"] = val
                    elif "court" in header:
                        case["court"] = val
                    elif "other" in header or "act" in header:
                        case["description"] = val
                    elif "status" in header or "charges" in header:
                        case["status"] = val

                if case.get("ipc_sections") or case.get("description"):
                    if insert_case(conn, pol_id, **case):
                        case_count += 1

        return case_count
    except Exception as e:
        logger.debug(f"Profile scrape error: {e}")
        return 0


def scrape_election(page, election_path, position, state, conn):
    """Scrape all candidates from an election page."""
    stats = {"found": 0, "new": 0, "cases": 0, "properties": 0}

    url = f"{MYNETA_BASE}/{election_path}/"
    try:
        page.goto(url, wait_until="networkidle", timeout=30000)
        time.sleep(3)
    except Exception as e:
        logger.warning(f"Failed to load {url}: {e}")
        return stats

    # Get constituency links
    links = page.query_selector_all("a[href*='show_candidates']")
    const_urls = []
    for link in links:
        href = link.get_attribute("href")
        if href and "show_candidates" in href:
            if href.startswith("http"):
                full = href
            elif href.startswith("index.php"):
                # Construct URL using election path
                full = f"{MYNETA_BASE}/{election_path}/{href}"
            else:
                full = f"{MYNETA_BASE}/{href}"
            if full not in const_urls:
                const_urls.append(full)

    logger.info(f"  Found {len(const_urls)} constituencies")

    processed = 0
    for const_url in const_urls:
        try:
            page.goto(const_url, wait_until="networkidle", timeout=20000)
            time.sleep(1)

            # Find the candidate table
            tables = page.query_selector_all("table")
            for table in tables:
                header_row = table.query_selector("tr")
                if not header_row:
                    continue
                headers = [h.inner_text().strip().lower() for h in header_row.query_selector_all("th, td")]
                if "candidate" not in " ".join(headers):
                    continue

                rows = table.query_selector_all("tr")
                for row in rows[1:]:
                    cells = row.query_selector_all("td")
                    if len(cells) < 4:
                        continue
                    texts = [c.inner_text().strip() for c in cells]

                    name_idx = party_idx = cases_idx = assets_idx = None
                    for i, h in enumerate(headers):
                        if "candidate" in h:
                            name_idx = i
                        elif "party" in h:
                            party_idx = i
                        elif "criminal" in h:
                            cases_idx = i
                        elif "asset" in h:
                            assets_idx = i

                    if name_idx is None or name_idx >= len(texts):
                        continue

                    name = texts[name_idx]
                    if not name or len(name) < 3 or name.lower() in ["candidate", "sno", ""]:
                        continue

                    party = texts[party_idx] if party_idx is not None and party_idx < len(texts) else None
                    criminal_cases = texts[cases_idx] if cases_idx is not None and cases_idx < len(texts) else "0"
                    total_assets = texts[assets_idx] if assets_idx is not None and assets_idx < len(texts) else None

                    pol_id = insert_politician(conn, name, party=party, state=state, position=position)
                    if not pol_id:
                        continue

                    stats["new"] += 1

                    # Parse criminal cases count
                    try:
                        num_cases = int(re.search(r"\d+", str(criminal_cases)).group()) if criminal_cases else 0
                    except (ValueError, AttributeError):
                        num_cases = 0

                    # If criminal cases > 0, get profile details
                    if num_cases > 0:
                        profile_link = None
                        for a in row.query_selector_all("a"):
                            href = a.get_attribute("href")
                            if href and "candidate" in href.lower():
                                profile_link = href
                                break

                        if profile_link:
                            if profile_link.startswith("http"):
                                case_url = profile_link
                            else:
                                # Profile links are relative to the election directory
                                case_url = f"{MYNETA_BASE}/{election_path}/{profile_link}"

                            cases_inserted = scrape_candidate_profile(page, case_url, pol_id, conn)
                            stats["cases"] += cases_inserted
                        else:
                            for _ in range(num_cases):
                                insert_case(conn, pol_id, description="Criminal case declared in election affidavit")
                                stats["cases"] += 1

                    # Parse assets
                    if total_assets:
                        amount = parse_amount(total_assets)
                        if amount and amount > 0:
                            if insert_property(conn, pol_id, total_assets=amount):
                                stats["properties"] += 1

                break  # Only process first matching table

        except Exception as e:
            logger.debug(f"Error on {const_url}: {e}")

        processed += 1
        if processed % 20 == 0:
            logger.info(f"  Processed {processed}/{len(const_urls)} constituencies, {stats['new']} politicians, {stats['cases']} cases")

    return stats


def main():
    conn = get_db()

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(30000)

        total_stats = {"politicians": 0, "cases": 0, "properties": 0}

        for election_path, position, state in ELECTIONS:
            logger.info(f"\n=== {election_path} ===")

            try:
                stats = scrape_election(page, election_path, position, state, conn)
                total_stats["politicians"] += stats["new"]
                total_stats["cases"] += stats["cases"]
                total_stats["properties"] += stats["properties"]
                logger.info(f"{election_path}: {stats['new']} politicians, {stats['cases']} cases, {stats['properties']} properties")
            except Exception as e:
                logger.error(f"{election_path} failed: {e}")

            time.sleep(2)

        browser.close()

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
