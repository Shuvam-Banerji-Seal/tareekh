"""Quick test: scrape one politician's case details end-to-end."""
import sqlite3
import re
import json
import time
import os
import requests
from bs4 import BeautifulSoup
from difflib import SequenceMatcher

DB_PATH = "data/news.db"
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

def normalize(name):
    name = re.sub(r'\s+', ' ', name.strip())
    for p in [r'\bAdv\b\.?\s*', r'\bProf\b\.?\s*', r'\bDr\b\.?\s*', r'\bShri\b\.?\s*', r'\bSmt\b\.?\s*']:
        name = re.sub(f'^{p}', '', name, flags=re.IGNORECASE)
    return name.strip()

def similarity(n1, n2):
    a, b = normalize(n1).lower(), normalize(n2).lower()
    if a == b: return 1.0
    if a in b or b in a: return 0.9
    parts1 = re.sub(r'\s+S/O\s+.*$', '', a)
    parts2 = re.sub(r'\s+S/O\s+.*$', '', b)
    return SequenceMatcher(None, parts1, parts2).ratio()

def scrape_cases(election_path, candidate_id):
    url = f"https://myneta.info/{election_path}/candidate.php?candidate_id={candidate_id}"
    r = requests.get(url, headers=HEADERS, timeout=20)
    if r.status_code != 200:
        return []
    
    cases = []
    soup = BeautifulSoup(r.text, 'html.parser')
    
    for table in soup.find_all('table'):
        text = table.get_text()
        if 'IPC' not in text and 'FIR' not in text and 'Punishment' not in text:
            continue
        
        rows = table.find_all('tr')
        if len(rows) < 2:
            continue
        
        is_convicted = 'punishment' in text.lower()
        
        headers = [th.get_text(strip=True).lower() for th in rows[0].find_all(['th', 'td'])]
        
        def idx(keywords):
            for i, h in enumerate(headers):
                if any(k in h for k in keywords):
                    return i
            return -1
        
        fir_i, case_i, court_i, ipc_i, other_i = idx(['fir']), idx(['case no']), idx(['court']), idx(['ipc']), idx(['other'])
        punish_i, conv_date_i = idx(['punishment']), idx(['convicted'])
        
        for row in rows[1:]:
            cells = [c.get_text(' ', strip=True) for c in row.find_all('td')]
            if not any(cells): continue
            
            case = {
                "source_url": url,
                "case_status": "convicted" if is_convicted else "pending",
                "case_type": "criminal",
            }
            
            if fir_i >= 0 and fir_i < len(cells):
                case["fir_number"] = cells[fir_i]
                ps = re.search(r'(.+?)\s*Police\s*Station', cells[fir_i], re.IGNORECASE)
                if ps: case["police_station"] = ps.group(0).strip()
                case["charges_summary"] = cells[fir_i]
            
            if case_i >= 0 and case_i < len(cells):
                case["case_number"] = cells[case_i]
            elif is_convicted and len(cells) > 0:
                case["case_number"] = cells[0]
            
            if court_i >= 0 and court_i < len(cells): case["court"] = cells[court_i]
            if ipc_i >= 0 and ipc_i < len(cells): case["ipc_sections"] = cells[ipc_i]
            if other_i >= 0 and other_i < len(cells): case["other_sections"] = cells[other_i]
            
            if punish_i >= 0 and punish_i < len(cells):
                case["verdict"] = "convicted"
                case["sentence"] = cells[punish_i]
            
            if conv_date_i >= 0 and conv_date_i < len(cells):
                case["date_of_conviction"] = cells[conv_date_i]
            
            cases.append(case)
    
    return cases

# Connect to DB
conn = sqlite3.connect(DB_PATH)
conn.execute("PRAGMA journal_mode=WAL")

# Get top 5 politicians with most cases
top5 = conn.execute("""
    SELECT p.politician_id, p.name, p.party, p.constituency, p.state, p.position,
           COUNT(pc.case_id) as cnt
    FROM politicians p
    JOIN politician_cases pc ON p.politician_id = pc.politician_id
    GROUP BY p.politician_id
    ORDER BY cnt DESC
    LIMIT 5
""").fetchall()

print("=== Top 5 Politicians with Cases ===")
for r in top5:
    print(f"  ID={r[0]}: {r[1]} ({r[2]}, {r[3]}, {r[4]}) - {r[6]} cases")

# Now find them on MyNeta LokSabha2024
print("\n=== Searching LokSabha2024 for candidates ===")

# First get all candidates from Kerala (state_id=17) in LokSabha2024
print("\nGetting Kerala candidates from LokSabha2024...")
all_candidates = []
for page in range(1, 11):
    url = f"https://myneta.info/LokSabha2024/index.php?action=show_constituencies&state_id=17&page={page}"
    r = requests.get(url, headers=HEADERS, timeout=20)
    if r.status_code != 200:
        break
    soup = BeautifulSoup(r.text, 'html.parser')
    found = 0
    for a in soup.find_all('a', href=True):
        m = re.search(r'candidate\.php\?candidate_id=(\d+)', a['href'])
        if m:
            cid = int(m.group(1))
            name = a.get_text(strip=True)
            if name and len(name) > 2:
                all_candidates.append((cid, name))
                found += 1
    print(f"  Page {page}: {found} candidates")
    if found < 10:
        break
    time.sleep(0.5)

print(f"\nTotal Kerala candidates: {len(all_candidates)}")

# Match top 5
print("\n=== Matching Politicians ===")
for pol in top5:
    pid, db_name, party, constituency, state, position, cnt = pol
    best_score = 0.4
    best_cid = None
    
    for cid, cname in all_candidates:
        score = similarity(db_name, cname)
        if score > best_score:
            best_score = score
            best_cid = cid
            best_cname = cname
    
    if best_cid:
        print(f"\n{db_name} -> {best_cname} (ID={best_cid}, score={best_score:.2f})")
        cases = scrape_cases("LokSabha2024", best_cid)
        print(f"  Scraped {len(cases)} cases")
        
        if cases:
            # Delete placeholders and insert real data
            conn.execute("DELETE FROM politician_cases WHERE politician_id = ? AND case_number LIKE 'MYNETA-%'", (pid,))
            for case in cases:
                conn.execute("""
                    INSERT OR IGNORE INTO politician_cases 
                    (politician_id, case_number, court, case_type, case_status, 
                     ipc_sections, other_sections, fir_number, police_station,
                     charges_summary, verdict, sentence, source, source_url)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    pid, case.get("case_number",""), case.get("court",""),
                    case.get("case_type","criminal"), case.get("case_status","pending"),
                    case.get("ipc_sections",""), case.get("other_sections",""),
                    case.get("fir_number",""), case.get("police_station",""),
                    case.get("charges_summary",""), case.get("verdict",""),
                    case.get("sentence",""), "myneta.info", case.get("source_url","")
                ))
            conn.commit()
            
            # Verify
            new_cnt = conn.execute("SELECT COUNT(*) FROM politician_cases WHERE politician_id = ?", (pid,)).fetchone()[0]
            ipc_cnt = conn.execute("SELECT COUNT(*) FROM politician_cases WHERE politician_id = ? AND ipc_sections IS NOT NULL AND ipc_sections != ''", (pid,)).fetchone()[0]
            print(f"  DB updated: {new_cnt} cases ({ipc_cnt} with IPC sections)")
    else:
        print(f"\n{db_name} - NO MATCH FOUND in Kerala")

# Summary
print("\n=== DB Summary ===")
total = conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
with_ipc = conn.execute("SELECT COUNT(*) FROM politician_cases WHERE ipc_sections IS NOT NULL AND ipc_sections != ''").fetchone()[0]
with_court = conn.execute("SELECT COUNT(*) FROM politician_cases WHERE court IS NOT NULL AND court != '' AND court != 'MyNeta.info'").fetchone()[0]
print(f"Total cases: {total}")
print(f"With IPC sections: {with_ipc}")
print(f"With real court: {with_court}")

conn.close()
