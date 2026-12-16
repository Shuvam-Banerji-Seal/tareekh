"""Phase 2: Search for unmatched politicians via MyNeta search + by-constituency matching."""
import sqlite3, re, json, os, time, sys, logging
from datetime import datetime
from difflib import SequenceMatcher
from urllib.parse import quote
from collections import defaultdict
import requests
from bs4 import BeautifulSoup

DB_PATH = "data/news.db"
PROGRESS_PATH = "data/myneta_deep_progress.json"
LOG_PATH = "data/logs/myneta_fill_gaps.log"
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
DELAY = 0.25

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, mode='a'), logging.StreamHandler(sys.stdout)])
logger = logging.getLogger(__name__)

STATE_IDS = {1:"ANDHRA PRADESH",2:"ARUNACHAL PRADESH",3:"ASSAM",4:"BIHAR",
    5:"CHANDIGARH",6:"CHHATTISGARH",7:"DADRA AND NAGAR HAVELI",
    8:"DAMAN AND DIU",9:"DELHI",10:"GOA",11:"GUJARAT",12:"HARYANA",
    13:"HIMACHAL PRADESH",14:"JAMMU AND KASHMIR",15:"JHARKHAND",
    16:"KARNATAKA",17:"KERALA",18:"LADAKH",19:"LAKSHADWEEP",
    20:"MADHYA PRADESH",21:"MAHARASHTRA",22:"MANIPUR",23:"MEGHALAYA",
    24:"MIZORAM",25:"NAGALAND",26:"ODISHA",27:"PUDUCHERRY",28:"PUNJAB",
    29:"RAJASTHAN",30:"SIKKIM",31:"TAMIL NADU",32:"TELANGANA",
    33:"TRIPURA",34:"UTTAR PRADESH",35:"UTTARAKHAND",36:"WEST BENGAL"}

DB_STATE_TO_MYNETA = {
    "Andhra Pradesh":"ANDHRA PRADESH","Arunachal Pradesh":"ARUNACHAL PRADESH",
    "Assam":"ASSAM","Bihar":"BIHAR","Chattisgarh":"CHHATTISGARH","Chhattisgarh":"CHHATTISGARH",
    "Delhi":"DELHI","Goa":"GOA","Gujarat":"GUJARAT","Haryana":"HARYANA",
    "Himachal Pradesh":"HIMACHAL PRADESH","Jammu and Kashmir":"JAMMU AND KASHMIR",
    "Jharkhand":"JHARKHAND","Karnataka":"KARNATAKA","Kerala":"KERALA",
    "Madhya Pradesh":"MADHYA PRADESH","Maharashtra":"MAHARASHTRA","Manipur":"MANIPUR",
    "Meghalaya":"MEGHALAYA","Mizoram":"MIZORAM","Nagaland":"NAGALAND",
    "NCT":"DELHI","National Capital Territory Of Delhi":"DELHI",
    "Odisha":"ODISHA","Orissa":"ODISHA","Puducherry":"PUDUCHERRY",
    "Punjab":"PUNJAB","Rajasthan":"RAJASTHAN","Sikkim":"SIKKIM",
    "Tamil Nadu":"TAMIL NADU","Telangana":"TELANGANA","Tripura":"TRIPURA",
    "Uttar Pradesh":"UTTAR PRADESH","Uttarakhand":"UTTARAKHAND","Uttaranchal":"UTTARAKHAND",
    "West Bengal":"WEST BENGAL",
}

ELECTIONS = [
    ("LokSabha2024", True, None), ("LokSabha2019", True, None), ("LokSabha2014", True, None),
    ("ls2009", True, None), ("loksabha2004", True, None),
    ("UttarPradesh2022",False,"Uttar Pradesh"),("UttarPradesh2017",False,"Uttar Pradesh"),
    ("Maharashtra2024",False,"Maharashtra"),("Maharashtra2019",False,"Maharashtra"),
    ("Bihar2020",False,"Bihar"),("Bihar2015",False,"Bihar"),
    ("WestBengal2021",False,"West Bengal"),("WestBengal2016",False,"West Bengal"),
    ("TamilNadu2021",False,"Tamil Nadu"),("TamilNadu2016",False,"Tamil Nadu"),
    ("Karnataka2023",False,"Karnataka"),("Karnataka2018",False,"Karnataka"),
    ("Gujarat2022",False,"Gujarat"),("Gujarat2017",False,"Gujarat"),
    ("Rajasthan2023",False,"Rajasthan"),("Rajasthan2018",False,"Rajasthan"),
    ("MadhyaPradesh2023",False,"Madhya Pradesh"),("MadhyaPradesh2018",False,"Madhya Pradesh"),
    ("Telangana2023",False,"Telangana"),("Telangana2018",False,"Telangana"),
    ("Kerala2021",False,"Kerala"),("Kerala2016",False,"Kerala"),
    ("AndhraPradesh2024",False,"Andhra Pradesh"),("AndhraPradesh2019",False,"Andhra Pradesh"),
    ("Odisha2024",False,"Odisha"),("Odisha2019",False,"Odisha"),
    ("Punjab2022",False,"Punjab"),("Punjab2017",False,"Punjab"),
    ("Haryana2024",False,"Haryana"),("Haryana2019",False,"Haryana"),
    ("Jharkhand2024",False,"Jharkhand"),("Jharkhand2019",False,"Jharkhand"),
    ("Chhattisgarh2023",False,"Chhattisgarh"),("Chhattisgarh2018",False,"Chhattisgarh"),
    ("Assam2021",False,"Assam"),("Assam2016",False,"Assam"),
    ("Delhi2020",False,"Delhi"),("Delhi2015",False,"Delhi"),
]

def normalize_name(name):
    if not name: return ""
    name = re.sub(r'\s+', ' ', name.strip())
    for p in [r'\bAdv\b\.?\s*',r'\bProf\b\.?\s*',r'\bDr\b\.?\s*',r'\bShri\b\.?\s*',
              r'\bSmt\b\.?\s*',r'\bMr\.\s*',r'\bSri\b\.?\s*']:
        name = re.sub(f'^{p}', '', name, flags=re.IGNORECASE)
    name = re.sub(r'\s+(Alias|Urf|S/O|W/O|D/O)\s+.*', '', name, flags=re.IGNORECASE)
    return name.strip().upper()

def name_sim(n1, n2):
    a, b = normalize_name(n1).lower(), normalize_name(n2).lower()
    if a == b: return 1.0
    if a in b or b in a: return 0.95
    return SequenceMatcher(None, a, b).ratio()

class Phase2Scraper:
    def __init__(self):
        os.makedirs("data/logs", exist_ok=True)
        self.conn = sqlite3.connect(DB_PATH, timeout=60)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=30000")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.progress = self._load()
        self.cache = {} # (election, state_id|const_id) -> [(cid, name)]
        self.stats = {"searched":0,"matched":0,"scraped":0,"inserted":0}

    def _load(self):
        if os.path.exists(PROGRESS_PATH):
            with open(PROGRESS_PATH) as f:
                return json.load(f)
        return {"state_index": {}}

    def _save(self):
        with open(PROGRESS_PATH, "w") as f:
            json.dump(self.progress, f, indent=2)

    def fetch(self, url):
        for a in range(3):
            try:
                r = self.session.get(url, timeout=25)
                if r.status_code == 200 and len(r.text) > 100:
                    return r.text
                time.sleep(1.5*a)
            except: time.sleep(1.5*a)
        return None

    def scrape_candidate(self, election, cid):
        url = f"https://myneta.info/{election}/candidate.php?candidate_id={cid}"
        html = self.fetch(url)
        if not html: return []
        cases = []
        soup = BeautifulSoup(html, 'html.parser')
        for table in soup.find_all('table'):
            text = table.get_text()
            if 'IPC' not in text and 'FIR' not in text and 'Punishment' not in text:
                continue
            rows = table.find_all('tr')
            if len(rows) < 2: continue
            is_conv = 'punishment' in text.lower()
            headers = [th.get_text(strip=True).lower() for th in rows[0].find_all(['th','td'])]
            def ci(kw):
                for i,h in enumerate(headers):
                    if any(k in h for k in kw): return i
                return -1
            fi=ci(['fir','crime no']); cai=ci(['case no.','case no','case number'])
            coi=ci(['court']); ii=ci(['ipc']); oi=ci(['other']); pi=ci(['punishment'])
            for row in rows[1:]:
                cells = [c.get_text(' ',strip=True) for c in row.find_all('td')]
                if not any(cells): continue
                case = {"source_url":url,"case_status":"convicted" if is_conv else "pending","case_type":"criminal",
                        "fir_number":"","case_number":"","court":"","ipc_sections":"","other_sections":"",
                        "charges_summary":"","police_station":"","verdict":"","sentence":""}
                if fi>=0 and fi<len(cells): case["fir_number"]=cells[fi]; case["charges_summary"]=cells[fi]
                if cai>=0 and cai<len(cells): case["case_number"]=cells[cai]
                if not case["case_number"] and is_conv and len(cells)>0:
                    c0=cells[0]
                    if c0 and not c0.isdigit() and len(c0)>3: case["case_number"]=c0
                if not case["case_number"]: case["case_number"]=case.get("fir_number","")
                if coi>=0 and coi<len(cells): case["court"]=cells[coi]
                if ii>=0 and ii<len(cells): case["ipc_sections"]=cells[ii]
                if oi>=0 and oi<len(cells): case["other_sections"]=cells[oi]
                if is_conv and pi>=0 and pi<len(cells):
                    case["verdict"]="convicted"; case["sentence"]=cells[pi]
                cases.append(case)
        return cases

    def update_db(self, pid, cases):
        self.conn.execute("DELETE FROM politician_cases WHERE politician_id=? AND (case_number LIKE 'MYNETA-%' OR ipc_sections IS NULL OR ipc_sections = '')", (pid,))
        inserted = 0
        for case in cases:
            cn = case.get("case_number","") or case.get("fir_number","") or f"MYNETA-CASE-{pid}-{int(time.time())}"
            try:
                self.conn.execute("""
                    INSERT OR IGNORE INTO politician_cases
                    (politician_id,case_number,court,case_type,case_status,ipc_sections,other_sections,fir_number,police_station,charges_summary,verdict,sentence,source,source_url)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (pid,cn,case.get("court",""),case.get("case_type","criminal"),case.get("case_status","pending"),
                      case.get("ipc_sections",""),case.get("other_sections",""),case.get("fir_number",""),
                      case.get("police_station",""),case.get("charges_summary",""),case.get("verdict",""),
                      case.get("sentence",""),"myneta.info",case.get("source_url","")))
                inserted += 1
            except: pass
        self.conn.commit()
        return inserted

    def search_myneta(self, name):
        url = f"https://www.myneta.info/search_myneta.php?q={quote(name)}"
        html = self.fetch(url)
        if not html: return []
        results = []
        soup = BeautifulSoup(html, 'html.parser')
        for a in soup.find_all('a', href=re.compile(r'candidate\.php\?candidate_id=(\d+)')):
            href = a['href']; text = a.get_text(strip=True)
            m = re.search(r'/([^/]+)/candidate\.php\?candidate_id=(\d+)', href)
            if m and text and len(text)>2:
                results.append((m.group(1), int(m.group(2)), text))
        return results

    def find_best_match(self, db_name, results, thresh=0.6):
        norm_db = normalize_name(db_name); best_score=thresh; best=None
        for election,cid,cname in results:
            score = name_sim(norm_db, cname)
            spaced = re.sub(r'(?<=[a-z])(?=[A-Z])',' ',cname)
            spaced = re.sub(r'(?<=[A-Z])(?=[A-Z][a-z])',' ',spaced)
            score = max(score, name_sim(norm_db, spaced))
            if score > best_score: best_score=score; best=(election,cid,cname)
        return best, best_score

    # --- By-constituency matching (Method B) ---
    def get_ls_candidates(self, election, state_id):
        key = ("ls", election, state_id)
        if key in self.cache: return self.cache[key]
        candidates = []
        page = 1
        while page <= 30:
            url = f"https://myneta.info/{election}/index.php?action=show_constituencies&state_id={state_id}&page={page}"
            html = self.fetch(url)
            if not html: break
            soup = BeautifulSoup(html, 'html.parser')
            found = 0
            for a in soup.find_all('a', href=True):
                m = re.search(r'candidate\.php\?candidate_id=(\d+)', a['href'])
                if m:
                    cid, cn = int(m.group(1)), a.get_text(strip=True)
                    if cn and len(cn) > 2 and not any(p == cid for p, _ in candidates):
                        candidates.append((cid, cn))
                        found += 1
            if found == 0: break
            page += 1
            time.sleep(DELAY)
        self.cache[key] = candidates
        return candidates

    def get_sa_constituency_candidates(self, election, const_id):
        key = ("sa", election, const_id)
        if key in self.cache: return self.cache[key]
        url = f"https://myneta.info/{election}/index.php?action=show_candidates&constituency_id={const_id}"
        html = self.fetch(url)
        if not html: return []
        candidates = []
        soup = BeautifulSoup(html, 'html.parser')
        for a in soup.find_all('a', href=True):
            m = re.search(r'candidate\.php\?candidate_id=(\d+)', a['href'])
            if m:
                cid, cn = int(m.group(1)), a.get_text(strip=True)
                if cn and len(cn) > 2: candidates.append((cid, cn))
        self.cache[key] = candidates
        return candidates

    def get_sa_constituency_map(self, election):
        url = f"https://myneta.info/{election}/"
        html = self.fetch(url)
        if not html: return {}
        cons = {}
        for m in re.finditer(r'constituency_id=(\d+)[^>]*>([^<]+)</a>', html):
            cons[int(m.group(1))] = m.group(2).strip().upper()
        return cons

    def find_constituency_match(self, db_const, myneta_cons):
        dbc = (db_const or "").upper().strip()
        if not dbc: return None
        dbc_clean = re.sub(r'\s*\([^)]*\)\s*', '', dbc).strip()
        best_score = 0.6; best_id = None
        for cid, cname in myneta_cons.items():
            cname_clean = re.sub(r'\s*\([^)]*\)\s*', '', cname).strip()
            if dbc == cname or dbc_clean == cname_clean: return cid
            if dbc in cname or cname in dbc: return cid
            score = SequenceMatcher(None, dbc_clean, cname_clean).ratio()
            if score > best_score: best_score=score; best_id=cid
        return best_id

    def process_unmatched(self):
        """Process all politicians still with only placeholder cases."""
        # Get candidates needing fill (only MYNETA-like placeholders)
        rows = self.conn.execute("""
            SELECT pc.politician_id, p.name, p.constituency, p.state, p.position, p.party
            FROM politician_cases pc
            JOIN politicians p ON pc.politician_id=p.politician_id
            WHERE pc.politician_id NOT IN (
                SELECT DISTINCT politician_id FROM politician_cases 
                WHERE ipc_sections IS NOT NULL AND ipc_sections != ''
            )
            GROUP BY pc.politician_id
            ORDER BY pc.politician_id
        """).fetchall()
        
        logger.info(f"\n=== Processing {len(rows)} politicians with ONLY placeholder cases ===")
        
        # Filter to ones not already processed successfully
        todo = []
        for pid, name, const, state, pos, party in rows:
            key = f"pid:{pid}"
            if key in self.progress:
                v = self.progress[key]
                if v.get("matched") and v.get("done") and v.get("cases", 0) > 0:
                    continue  # already done
                if v.get("matched") and v.get("done") and v.get("cases", 0) == 0:
                    todo.append((pid, name, const, state, pos, party, "retry"))
                    continue
                if v.get("matched") and not v.get("done"):
                    todo.append((pid, name, const, state, pos, party, "matched_untouched"))
                    continue
                if not v.get("matched"):
                    todo.append((pid, name, const, state, pos, party, "unmatched"))
                    continue
            else:
                todo.append((pid, name, const, state, pos, party, "new"))
        
        logger.info(f"  To process: {len(todo)}")
        by_type = defaultdict(int)
        for _,_,_,_,_,_,t in todo: by_type[t] += 1
        for t, c in sorted(by_type.items()):
            logger.info(f"    {t}: {c}")
        
        return todo

    def handle_politician(self, pid, name, const, state, pos, party, category):
        """Try to find and scrape a politician's MyNeta page."""
        # Method 1: Already in progress with match info
        key = f"pid:{pid}"
        if key in self.progress:
            v = self.progress[key]
            if v.get("matched") and "candidate_id" in v and "election" in v:
                # Already matched, just scrape
                cases = self.scrape_candidate(v["election"], v["candidate_id"])
                if cases:
                    inserted = self.update_db(pid, cases)
                    self.stats["scraped"] += len(cases)
                    self.stats["inserted"] += inserted
                    self.progress[key].update({"done": True, "cases": len(cases), "inserted": inserted})
                    return len(cases)
                else:
                    self.progress[key].update({"done": True, "cases": 0, "inserted": 0})
                    return 0

        # Method 2: Try search
        self.stats["searched"] += 1
        results = self.search_myneta(name)
        if results:
            best, score = self.find_best_match(name, results)
            if best:
                election, cid, cname = best
                self.stats["matched"] += 1
                self.progress[key] = {"matched": True, "election": election, "candidate_id": cid,
                                      "candidate_name": cname, "score": round(score, 3)}
                cases = self.scrape_candidate(election, cid)
                if cases:
                    inserted = self.update_db(pid, cases)
                    self.stats["scraped"] += len(cases)
                    self.stats["inserted"] += inserted
                    self.progress[key].update({"done": True, "cases": len(cases), "inserted": inserted})
                    return len(cases)
                else:
                    self.progress[key].update({"done": True, "cases": 0, "inserted": 0})
                    return 0

        # Method 3: Try by-constituency matching for unmatched ones
        if state and pos and const:
            myneta_state = DB_STATE_TO_MYNETA.get(state, state.upper() if state else None)
            is_mp = "MP" in (pos or "")
            
            for election, is_ls, mla_state in ELECTIONS:
                if is_mp != is_ls: continue
                
                if is_ls:
                    if not myneta_state or myneta_state not in STATE_IDS.values(): continue
                    sid_list = [s for s,n in STATE_IDS.items() if n==myneta_state]
                    if not sid_list: continue
                    sid = sid_list[0]
                    candidates = self.get_ls_candidates(election, sid)
                    if not candidates: continue
                    best=None; best_score=0.7
                    for cid, cn in candidates:
                        sc = name_sim(name, cn)
                        if sc > best_score: best_score=sc; best=(cid,cn)
                    if best:
                        cid, cn = best
                        self.stats["matched"] += 1
                        self.progress[key] = {"matched":True,"election":election,"candidate_id":cid,
                                              "candidate_name":cn,"score":round(best_score,3)}
                        cases = self.scrape_candidate(election, cid)
                        if cases:
                            inserted = self.update_db(pid, cases)
                            self.stats["scraped"]+=len(cases); self.stats["inserted"]+=inserted
                            self.progress[key].update({"done":True,"cases":len(cases),"inserted":inserted})
                            return len(cases)
                        else:
                            self.progress[key].update({"done":True,"cases":0,"inserted":0})
                            return 0
                else:
                    if mla_state.upper() != myneta_state: continue
                    cons_map = self.get_sa_constituency_map(election)
                    cid_match = self.find_constituency_match(const, cons_map)
                    if not cid_match: continue
                    candidates = self.get_sa_constituency_candidates(election, cid_match)
                    if not candidates: continue
                    best=None; best_score=0.7
                    for cid, cn in candidates:
                        sc = name_sim(name, cn)
                        if sc > best_score: best_score=sc; best=(cid,cn)
                    if best:
                        cid, cn = best
                        self.stats["matched"] += 1
                        self.progress[key] = {"matched":True,"election":election,"candidate_id":cid,
                                              "candidate_name":cn,"score":round(best_score,3)}
                        cases = self.scrape_candidate(election, cid)
                        if cases:
                            inserted = self.update_db(pid, cases)
                            self.stats["scraped"]+=len(cases); self.stats["inserted"]+=inserted
                            self.progress[key].update({"done":True,"cases":len(cases),"inserted":inserted})
                            return len(cases)
                        else:
                            self.progress[key].update({"done":True,"cases":0,"inserted":0})
                            return 0

        # Nothing worked
        self.progress[key] = {"matched": False, "searched": True}
        return 0

    def run(self):
        logger.info(f"\n{'='*60}\nPhase 2 started at {datetime.now()}\n{'='*60}")
        todo = self.process_unmatched()
        
        count = 0
        total_with_cases = 0
        total_matched = 0
        
        for pid, name, const, state, pos, party, category in todo:
            cases_found = self.handle_politician(pid, name, const, state, pos, party, category)
            if cases_found > 0:
                total_with_cases += 1
                total_matched += 1
            if category in ("unmatched", "new") and cases_found > 0:
                total_matched += 1
            
            count += 1
            if count % 30 == 0:
                logger.info(f"  [{count}/{len(todo)}] matched={self.stats['matched']} inserted={self.stats['inserted']}")
                self._save()
            time.sleep(DELAY)
        
        self._save()
        
        # Report
        logger.info(f"\nPhase 2 complete: {count} politicians")
        logger.info(f"  Searches: {self.stats['searched']}")
        logger.info(f"  New matches: {self.stats['matched']}")
        logger.info(f"  Cases scraped: {self.stats['scraped']}")
        logger.info(f"  Cases inserted: {self.stats['inserted']}")
        
        # Final DB stats
        tc = self.conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
        ipc = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE ipc_sections!=''").fetchone()[0]
        conv = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE case_status='convicted'").fetchone()[0]
        pend = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE case_status='pending'").fetchone()[0]
        acqu = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE case_status='acquitted'").fetchone()[0]
        wd = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE case_status='withdrawn'").fetchone()[0]
        ph = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE ipc_sections IS NULL OR ipc_sections=''").fetchone()[0]
        
        logger.info(f"\n{'='*60}\nFINAL DB STATE\n{'='*60}")
        logger.info(f"Cases: {tc} | IPC: {ipc} ({ipc*100/tc:.1f}%) | Placeholders: {ph}")
        logger.info(f"Convicted: {conv} | Pending: {pend} | Acquitted: {acqu} | Withdrawn: {wd}")
        
        return {"tc":tc,"ipc":ipc,"ph":ph,"conv":conv,"pend":pend}

    def close(self):
        self.conn.close(); self.session.close()

if __name__=="__main__":
    s = Phase2Scraper()
    try:
        s.run()
    finally:
        s.close()
