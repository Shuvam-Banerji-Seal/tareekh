"""Final targeted pass for remaining truly unfilled politicians."""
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
HEADERS = {"User-Agent": "Mozilla/5.0"}
DELAY = 0.3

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

DB_STATE_TO_MYNETA = {"Andhra Pradesh":"ANDHRA PRADESH","Arunachal Pradesh":"ARUNACHAL PRADESH",
    "Assam":"ASSAM","Bihar":"BIHAR","Chattisgarh":"CHHATTISGARH","Chhattisgarh":"CHHATTISGARH",
    "Delhi":"DELHI","Goa":"GOA","Gujarat":"GUJARAT","Haryana":"HARYANA","Himachal Pradesh":"HIMACHAL PRADESH",
    "Jammu and Kashmir":"JAMMU AND KASHMIR","Jharkhand":"JHARKHAND","Karnataka":"KARNATAKA",
    "Kerala":"KERALA","Madhya Pradesh":"MADHYA PRADESH","Maharashtra":"MAHARASHTRA","Manipur":"MANIPUR",
    "Meghalaya":"MEGHALAYA","Mizoram":"MIZORAM","Nagaland":"NAGALAND","Odisha":"ODISHA",
    "Orissa":"ODISHA","Punjab":"PUNJAB","Rajasthan":"RAJASTHAN","Sikkim":"SIKKIM",
    "Tamil Nadu":"TAMIL NADU","Telangana":"TELANGANA","Tripura":"TRIPURA",
    "Uttar Pradesh":"UTTAR PRADESH","Uttarakhand":"UTTARAKHAND","West Bengal":"WEST BENGAL"}

ELECTIONS = [
    ("LokSabha2024", True), ("LokSabha2019", True), ("LokSabha2014", True),
    ("ls2009", True), ("loksabha2004", True),
    ("UttarPradesh2022", False), ("UttarPradesh2017", False),
    ("Maharashtra2024", False), ("Maharashtra2019", False),
    ("Bihar2020", False), ("Bihar2015", False),
    ("WestBengal2021", False), ("WestBengal2016", False),
    ("TamilNadu2021", False), ("TamilNadu2016", False),
    ("Karnataka2023", False), ("Karnataka2018", False),
    ("Kerala2021", False), ("Kerala2016", False),
    ("AndhraPradesh2024", False), ("AndhraPradesh2019", False),
    ("Odisha2024", False), ("Odisha2019", False),
    ("Punjab2022", False), ("Punjab2017", False),
    ("Haryana2024", False), ("Haryana2019", False),
    ("Jharkhand2024", False), ("Jharkhand2019", False),
    ("Chhattisgarh2023", False), ("Chhattisgarh2018", False),
    ("Assam2021", False), ("Assam2016", False),
    ("Delhi2020", False), ("Delhi2015", False),
    ("Rajasthan2023", False), ("Rajasthan2018", False),
    ("MadhyaPradesh2023", False), ("MadhyaPradesh2018", False),
    ("Telangana2023", False), ("Telangana2018", False),
    ("Gujarat2022", False), ("Gujarat2017", False),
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

def clean_search_name(name):
    """Clean name for search: take first part, remove parentheticals."""
    n = normalize_name(name)
    n = re.sub(r'\([^)]*\)', '', n).strip()
    # Take first 3 parts
    parts = n.split()
    if len(parts) > 3:
        n = ' '.join(parts[:3])
    return n

class FinalPass:
    def __init__(self):
        os.makedirs("data/logs", exist_ok=True)
        self.conn = sqlite3.connect(DB_PATH, timeout=60)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=30000")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.progress = self._load()
        self.cache = {}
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
            if 'IPC' not in text and 'FIR' not in text and 'Punishment' not in text: continue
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

    def find_best(self, db_name, results, thresh=0.6):
        norm_db = normalize_name(db_name); best_score=thresh; best=None
        for election,cid,cname in results:
            score = name_sim(norm_db, cname)
            spaced = re.sub(r'(?<=[a-z])(?=[A-Z])',' ',cname)
            spaced = re.sub(r'(?<=[A-Z])(?=[A-Z][a-z])',' ',spaced)
            score = max(score, name_sim(norm_db, spaced))
            if score > best_score: best_score=score; best=(election,cid,cname)
        return best, best_score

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
            page += 1; time.sleep(DELAY)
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

    def find_constituency(self, db_const, myneta_cons):
        dbc = (db_const or "").upper().strip()
        if not dbc: return None
        dbc_clean = re.sub(r'\s*\([^)]*\)\s*', '', dbc).strip()
        best_score=0.6; best_id=None
        for cid, cname in myneta_cons.items():
            cname_clean = re.sub(r'\s*\([^)]*\)\s*', '', cname).strip()
            if dbc == cname or dbc_clean == cname_clean: return cid
            if dbc in cname or cname in dbc: return cid
            score = SequenceMatcher(None, dbc_clean, cname_clean).ratio()
            if score > best_score: best_score=score; best_id=cid
        return best_id

    def run(self):
        logger.info(f"\n{'='*60}\nFinal targeted pass at {datetime.now()}\n{'='*60}")

        # Get politicians with ONLY placeholder cases
        rows = self.conn.execute("""
            SELECT pc.politician_id, p.name, p.constituency, p.state, p.position, p.party
            FROM politician_cases pc JOIN politicians p ON pc.politician_id=p.politician_id
            WHERE pc.politician_id NOT IN (
                SELECT DISTINCT politician_id FROM politician_cases 
                WHERE ipc_sections IS NOT NULL AND ipc_sections != ''
            )
            GROUP BY pc.politician_id
            ORDER BY pc.politician_id
        """).fetchall()

        target = []
        for pid, name, const, state, pos, party in rows:
            key = f'pid:{pid}'
            if key not in self.progress:
                target.append((pid, name, const, state, pos, party))
            elif not self.progress[key].get('matched'):
                target.append((pid, name, const, state, pos, party))

        logger.info(f"Targeting {len(target)} still-unmatched politicians")

        count = 0
        for pid, name, const, state, pos, party in target:
            found = False
            
            # Method A: Search with cleaned name
            for search_name in [name, clean_search_name(name)]:
                results = self.search_myneta(search_name)
                self.stats["searched"] += 1
                if results:
                    best, score = self.find_best(name, results, thresh=0.5)
                    if best:
                        election, cid, cname = best
                        self.stats["matched"] += 1
                        self.progress[f"pid:{pid}"] = {"matched":True,"election":election,"candidate_id":cid,
                            "candidate_name":cname,"score":round(score,3)}
                        cases = self.scrape_candidate(election, cid)
                        if cases:
                            inserted = self.update_db(pid, cases)
                            self.stats["scraped"]+=len(cases); self.stats["inserted"]+=inserted
                            self.progress[f"pid:{pid}"].update({"done":True,"cases":len(cases),"inserted":inserted})
                            logger.info(f"  pid:{pid} ({name}) -> {election}#{cid}: {len(cases)} cases")
                        else:
                            self.progress[f"pid:{pid}"].update({"done":True,"cases":0,"inserted":0})
                        found = True
                        break
                if found: break
            
            if not found:
                # Method B: by-constituency
                myneta_state = DB_STATE_TO_MYNETA.get(state) if state else None
                is_mp = pos and "MP" in pos
                for election, is_ls in ELECTIONS:
                    if is_mp != is_ls: continue
                    if is_ls:
                        if not myneta_state or myneta_state not in STATE_IDS.values(): continue
                        sid_list = [s for s,n in STATE_IDS.items() if n==myneta_state]
                        if not sid_list: continue
                        candidates = self.get_ls_candidates(election, sid_list[0])
                        if not candidates: continue
                        best=None; best_score=0.6
                        for cid, cn in candidates:
                            sc = name_sim(name, cn)
                            if sc > best_score: best_score=sc; best=(cid,cn)
                        if best:
                            cid, cn = best; self.stats["matched"]+=1
                            self.progress[f"pid:{pid}"] = {"matched":True,"election":election,"candidate_id":cid,
                                "candidate_name":cn,"score":round(best_score,3)}
                            cases = self.scrape_candidate(election, cid)
                            if cases:
                                inserted = self.update_db(pid, cases)
                                self.stats["scraped"]+=len(cases); self.stats["inserted"]+=inserted
                                self.progress[f"pid:{pid}"].update({"done":True,"cases":len(cases),"inserted":inserted})
                                logger.info(f"  pid:{pid} ({name}) -> {election}#{cid} (const): {len(cases)} cases")
                            else:
                                self.progress[f"pid:{pid}"].update({"done":True,"cases":0,"inserted":0})
                            found = True; break
                    else:
                        if myneta_state and mla_state_override(election) and mla_state_override(election) != myneta_state: continue
                        cons_map = self.get_sa_constituency_map(election)
                        cid_match = self.find_constituency(const, cons_map)
                        if not cid_match: continue
                        candidates = self.get_sa_constituency_candidates(election, cid_match)
                        if not candidates: continue
                        best=None; best_score=0.6
                        for cid, cn in candidates:
                            sc = name_sim(name, cn)
                            if sc > best_score: best_score=sc; best=(cid,cn)
                        if best:
                            cid, cn = best; self.stats["matched"]+=1
                            self.progress[f"pid:{pid}"] = {"matched":True,"election":election,"candidate_id":cid,
                                "candidate_name":cn,"score":round(best_score,3)}
                            cases = self.scrape_candidate(election, cid)
                            if cases:
                                inserted = self.update_db(pid, cases)
                                self.stats["scraped"]+=len(cases); self.stats["inserted"]+=inserted
                                self.progress[f"pid:{pid}"].update({"done":True,"cases":len(cases),"inserted":inserted})
                            else:
                                self.progress[f"pid:{pid}"].update({"done":True,"cases":0,"inserted":0})
                            found = True; break
            
            if not found:
                self.progress[f"pid:{pid}"] = {"matched":False,"searched":True}
            
            count += 1
            if count % 20 == 0:
                logger.info(f"  [{count}/{len(target)}] +{self.stats['matched']} matches, +{self.stats['inserted']} cases")
                self._save()
            time.sleep(DELAY)

        self._save()
        logger.info(f"\nFinal pass complete: {self.stats['searched']} searches, {self.stats['matched']} matches, {self.stats['inserted']} cases")
        
        tc = self.conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
        ipc = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE ipc_sections!=''").fetchone()[0]
        conv = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE case_status='convicted'").fetchone()[0]
        pend = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE case_status='pending'").fetchone()[0]
        ph = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE ipc_sections IS NULL OR ipc_sections=''").fetchone()[0]
        logger.info(f"DB: {tc} cases, {ipc} IPC ({ipc*100/tc:.1f}%), {ph} placeholders")
        logger.info(f"Convicted: {conv}, Pending: {pend}")

    def close(self):
        self.conn.close(); self.session.close()

def mla_state_override(election):
    m = {"UttarPradesh":"UTTAR PRADESH","Maharashtra":"MAHARASHTRA","Bihar":"BIHAR",
         "WestBengal":"WEST BENGAL","TamilNadu":"TAMIL NADU","Karnataka":"KARNATAKA",
         "Kerala":"KERALA","AndhraPradesh":"ANDHRA PRADESH","Odisha":"ODISHA",
         "Punjab":"PUNJAB","Haryana":"HARYANA","Jharkhand":"JHARKHAND",
         "Chhattisgarh":"CHHATTISGARH","Assam":"ASSAM","Delhi":"DELHI",
         "Rajasthan":"RAJASTHAN","MadhyaPradesh":"MADHYA PRADESH",
         "Telangana":"TELANGANA","Gujarat":"GUJARAT"}
    for k,v in m.items():
        if k in election: return v
    return None

if __name__=="__main__":
    f = FinalPass()
    try:
        f.run()
    finally:
        f.close()
