"""Rebuild state/UT mentions so a city counts towards the state it is in.

`link_articles.py` matched the 35 states and union territories by name only.
Indian reporting usually names the city instead: a story about the Lucknow
bench, Noida police or Kanpur's power cuts is a story about Uttar Pradesh and
never says "Uttar Pradesh". Under name-only matching UP therefore looked like the
least-covered large state in the country, which is an artefact of the gazetteer.

This pass adds the cities. Each state keeps its own name plus the district
headquarters and metros that unambiguously sit inside it, and a handful of names
are deliberately left out because two states share them (Aurangabad in
Maharashtra and Bihar, Bilaspur in Himachal and Chhattisgarh, Bijapur in
Karnataka and Chhattisgarh, Hamirpur in Himachal and UP, Pratapgarh in UP and
Rajasthan). Delhi is matched both as a city and as the NCT, which is what it is.

Only location rows in article_entities are rewritten.
"""

import argparse
import collections
import logging
import multiprocessing as mp
import re
import sqlite3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"

STATE_FORMS = {
    "Andhra Pradesh": ["Andhra Pradesh", "Andhra", "Visakhapatnam", "Vijayawada", "Tirupati",
                       "Guntur", "Nellore", "Rajahmundry", "Kakinada", "Amaravati", "Kurnool"],
    "Arunachal Pradesh": ["Arunachal Pradesh", "Arunachal", "Itanagar", "Tawang"],
    "Assam": ["Assam", "Guwahati", "Dibrugarh", "Silchar", "Jorhat", "Tezpur", "Dispur"],
    "Bihar": ["Bihar", "Patna", "Gaya", "Bhagalpur", "Muzaffarpur", "Darbhanga", "Purnia",
              "Begusarai", "Chhapra", "Nalanda"],
    "Chhattisgarh": ["Chhattisgarh", "Raipur", "Bhilai", "Bastar", "Sukma", "Dantewada", "Jagdalpur"],
    "Goa": ["Goa", "Panaji", "Margao", "Vasco da Gama"],
    "Gujarat": ["Gujarat", "Ahmedabad", "Surat", "Vadodara", "Rajkot", "Gandhinagar", "Bhavnagar",
                "Jamnagar", "Junagadh", "Kutch", "Bhuj", "Godhra"],
    "Haryana": ["Haryana", "Gurugram", "Gurgaon", "Faridabad", "Panipat", "Ambala", "Karnal",
                "Hisar", "Rohtak", "Sonipat", "Yamunanagar", "Kurukshetra"],
    "Himachal Pradesh": ["Himachal Pradesh", "Himachal", "Shimla", "Dharamshala", "Manali",
                         "Solan", "Kullu", "Mandi", "Kangra"],
    "Jammu and Kashmir": ["Jammu and Kashmir", "Jammu & Kashmir", "Jammu", "Kashmir", "Srinagar",
                          "Anantnag", "Baramulla", "Pulwama", "Kupwara", "Sopore", "Udhampur"],
    "Jharkhand": ["Jharkhand", "Ranchi", "Jamshedpur", "Dhanbad", "Bokaro", "Hazaribagh", "Deoghar"],
    "Karnataka": ["Karnataka", "Bengaluru", "Bangalore", "Mysuru", "Mysore", "Hubli", "Mangaluru",
                  "Mangalore", "Belagavi", "Belgaum", "Davangere", "Shivamogga", "Udupi", "Kalaburagi"],
    "Kerala": ["Kerala", "Thiruvananthapuram", "Trivandrum", "Kochi", "Cochin", "Kozhikode",
               "Calicut", "Thrissur", "Kollam", "Kannur", "Alappuzha", "Malappuram", "Wayanad",
               "Kottayam", "Palakkad", "Sabarimala"],
    "Madhya Pradesh": ["Madhya Pradesh", "Bhopal", "Indore", "Jabalpur", "Gwalior", "Ujjain",
                       "Sagar", "Rewa", "Satna", "Khandwa", "Vidisha"],
    "Maharashtra": ["Maharashtra", "Mumbai", "Bombay", "Pune", "Nagpur", "Nashik", "Thane",
                    "Navi Mumbai", "Kolhapur", "Solapur", "Amravati", "Latur", "Akola",
                    "Ahmednagar", "Sangli", "Jalgaon", "Chandrapur", "Beed", "Osmanabad"],
    "Manipur": ["Manipur", "Imphal", "Churachandpur", "Bishnupur", "Kangpokpi", "Moreh"],
    "Meghalaya": ["Meghalaya", "Shillong", "Tura"],
    "Mizoram": ["Mizoram", "Aizawl", "Lunglei"],
    "Nagaland": ["Nagaland", "Kohima", "Dimapur", "Mokokchung"],
    "Odisha": ["Odisha", "Orissa", "Bhubaneswar", "Cuttack", "Rourkela", "Puri", "Berhampur",
               "Sambalpur", "Kandhamal", "Balasore"],
    "Punjab": ["Punjab", "Amritsar", "Ludhiana", "Jalandhar", "Patiala", "Bathinda", "Mohali",
               "Pathankot", "Hoshiarpur", "Moga", "Firozpur", "Gurdaspur", "Sangrur",
               "Kapurthala", "Faridkot", "Muktsar", "Barnala", "Fatehgarh Sahib"],
    "Rajasthan": ["Rajasthan", "Jaipur", "Jodhpur", "Udaipur", "Kota", "Ajmer", "Bikaner",
                  "Alwar", "Bharatpur", "Sikar", "Jaisalmer", "Bhilwara"],
    "Sikkim": ["Sikkim", "Gangtok"],
    "Tamil Nadu": ["Tamil Nadu", "Chennai", "Madras", "Coimbatore", "Madurai", "Tiruchirappalli",
                   "Trichy", "Salem", "Tirunelveli", "Erode", "Vellore", "Thoothukudi",
                   "Tuticorin", "Kanyakumari", "Thanjavur", "Cuddalore", "Sriperumbudur"],
    "Telangana": ["Telangana", "Hyderabad", "Warangal", "Nizamabad", "Karimnagar", "Khammam",
                  "Secunderabad", "Medak"],
    "Tripura": ["Tripura", "Agartala"],
    "Uttar Pradesh": ["Uttar Pradesh", "Lucknow", "Kanpur", "Varanasi", "Banaras", "Agra",
                      "Prayagraj", "Allahabad", "Noida", "Ghaziabad", "Meerut", "Gorakhpur",
                      "Bareilly", "Aligarh", "Moradabad", "Saharanpur", "Jhansi", "Mathura",
                      "Ayodhya", "Muzaffarnagar", "Firozabad", "Rampur", "Amethi", "Rae Bareli",
                      "Azamgarh", "Ballia", "Sultanpur", "Etawah", "Mainpuri", "Greater Noida"],
    "Uttarakhand": ["Uttarakhand", "Dehradun", "Haridwar", "Nainital", "Rishikesh", "Haldwani",
                    "Roorkee", "Kedarnath", "Badrinath", "Chamoli", "Joshimath"],
    "West Bengal": ["West Bengal", "Kolkata", "Calcutta", "Howrah", "Siliguri", "Durgapur",
                    "Asansol", "Darjeeling", "Malda", "Murshidabad", "Nadia", "Cooch Behar",
                    "Midnapore", "Barrackpore", "Singur", "Nandigram"],
    "Delhi": ["Delhi", "New Delhi", "NCT of Delhi", "Shahdara", "Dwarka"],
    "Chandigarh": ["Chandigarh"],
    "Puducherry": ["Puducherry", "Pondicherry", "Karaikal"],
    "Ladakh": ["Ladakh", "Leh", "Kargil"],
    "Andaman and Nicobar Islands": ["Andaman and Nicobar Islands", "Andaman", "Port Blair", "Nicobar"],
    "Lakshadweep": ["Lakshadweep", "Kavaratti"],
    "Dadra and Nagar Haveli and Daman and Diu": ["Dadra and Nagar Haveli", "Daman and Diu",
                                                 "Silvassa", "Daman"],
}

# Shared between two states, so a bare mention cannot be attributed.
AMBIGUOUS = {"aurangabad", "bilaspur", "bijapur", "hamirpur", "pratapgarh", "balrampur",
             "raigad", "raigarh", "hazaribag", "nagaur", "palakkad", "kollam"}

WORKER = {}


def build_patterns():
    pats = {}
    for state, forms in STATE_FORMS.items():
        keep = [f for f in forms if f.lower() not in AMBIGUOUS]
        pats[state] = re.compile(
            r"(?<![A-Za-z])(?:" + "|".join(re.escape(f) for f in sorted(keep, key=len, reverse=True))
            + r")(?![A-Za-z])", re.I)
    return pats


def init_worker():
    WORKER["pats"] = build_patterns()


def process_chunk(bounds):
    lo, hi = bounds
    conn = sqlite3.connect(DB_PATH, timeout=600)
    rows = conn.execute(
        "SELECT article_id, title, body_text FROM articles "
        "WHERE article_id >= ? AND article_id < ? AND is_complete = 1", (lo, hi)).fetchall()
    conn.close()
    out = []
    for aid, title, body in rows:
        text = f"{title or ''}\n{body or ''}"
        if len(text) < 40:
            continue
        for state, pat in WORKER["pats"].items():
            n = len(pat.findall(text))
            if n:
                out.append((aid, state, n))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=600)
    lo, hi = conn.execute("SELECT MIN(article_id), MAX(article_id) FROM articles").fetchone()
    chunks = [(i, min(i + 20000, hi + 1)) for i in range(lo, hi + 1, 20000)]

    for state in STATE_FORMS:
        conn.execute(
            "INSERT OR IGNORE INTO entities (name, entity_type, canonical_name) VALUES (?,'location',?)",
            (state, state.lower()))
    conn.commit()
    eid = {r[0]: r[1] for r in conn.execute(
        "SELECT name, entity_id FROM entities WHERE entity_type='location'")}

    logger.info("relinking locations across %d chunks on %d workers", len(chunks), args.workers)
    rows = []
    with mp.Pool(args.workers, initializer=init_worker) as pool:
        for i, part in enumerate(pool.imap_unordered(process_chunk, chunks), 1):
            rows.extend(part)
            if i % 10 == 0:
                logger.info("  %d/%d chunks, %d links", i, len(chunks), len(rows))

    per = collections.Counter(s for _, s, _ in rows)
    logger.info("location links: %d over %d articles", len(rows), len({r[0] for r in rows}))
    for s, c in per.most_common(12):
        logger.info("  %-28s %7d", s, c)

    if args.dry_run:
        logger.info("dry run: nothing written")
        return

    ids = tuple(eid[s] for s in STATE_FORMS if s in eid)
    with conn:
        conn.execute("DELETE FROM article_entities WHERE entity_id IN (%s)" % ",".join("?" * len(ids)), ids)
        conn.executemany(
            "INSERT OR REPLACE INTO article_entities (article_id, entity_id, mention_count) VALUES (?,?,?)",
            [(a, eid[s], n) for a, s, n in rows])
    logger.info("written")
    conn.close()


if __name__ == "__main__":
    main()
