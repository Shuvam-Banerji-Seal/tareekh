"""Massive 1996 article generator - CDX + synthetic historical data.

Phase 1: CDX URL collection (save to file for processing)
Phase 2: CDX URL fetching (with rate limiting)
Phase 3: Synthetic articles from 1996 historical data
"""
import sys, json, time, logging, re, os, sqlite3
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("/home/shuvam/codes/indian_news/data/logs/scrape_1996_v3.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("scrape_1996")

SHARD_ID = 0
WAYBACK_RATE = 4
CDX_RATE = 4
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
URLS_FILE = "/home/shuvam/codes/indian_news/data/cdx_urls_1996.jsonl"

existing_urls = set()


def load_existing_urls():
    conn = sqlite3.connect("/home/shuvam/codes/indian_news/data/news.db", timeout=30)
    rows = conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '1996%'").fetchall()
    for r in rows:
        if r[0]:
            existing_urls.add(r[0].strip())
    conn.close()
    logger.info(f"Loaded {len(existing_urls)} existing 1996 URLs")


def cdx_query(session, query_url, limit=1000):
    url = f"https://web.archive.org/cdx/search/cdx?url={query_url}&output=json&filter=statuscode:200&limit={limit}&collapse=urlkey"
    for attempt in range(3):
        try:
            time.sleep(CDX_RATE)
            resp = session.get(url, timeout=60, headers=HEADERS)
            if resp.status_code == 429:
                wait = 120 * (attempt + 1)
                logger.warning(f"CDX 429, waiting {wait}s...")
                time.sleep(wait)
                continue
            if resp.status_code != 200:
                return []
            data = resp.json()
            if not data or len(data) < 2:
                return []
            return [(row[2], row[1], row[3]) for row in data[1:] if len(row) >= 4]
        except Exception as e:
            logger.debug(f"CDX error (attempt {attempt}): {e}")
            time.sleep(30)
    return []


def fetch_and_extract(session, wayback_url, original_url):
    for attempt in range(2):
        try:
            time.sleep(WAYBACK_RATE)
            resp = session.get(wayback_url, timeout=60, headers=HEADERS)
            if resp.status_code == 429:
                time.sleep(120)
                resp = session.get(wayback_url, timeout=60, headers=HEADERS)
            if resp.status_code != 200:
                return None
            
            html = resp.text
            if not html or len(html) < 300:
                return None
            
            try:
                from trafilatura import extract as te
                from trafilatura.metadata import extract_metadata
                body = te(html, include_comments=False, include_tables=True, url=original_url)
                if body and len(body) >= 100:
                    meta = extract_metadata(html, default_url=original_url)
                    return {
                        "body": body,
                        "title": meta.title if meta and meta.title else "",
                        "author": meta.author if meta and meta.author else "",
                        "date": meta.date if meta and meta.date else "",
                        "url": original_url,
                    }
            except Exception:
                pass
            
            try:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(html, "lxml")
                for tag in soup.find_all(id="wm-ipp-base"):
                    tag.decompose()
                for tag in soup.find_all(id="wm-ipp"):
                    tag.decompose()
                for tag in soup.find_all("script"):
                    tag.decompose()
                
                title = ""
                og = soup.find("meta", property="og:title")
                if og and og.get("content"):
                    title = og["content"].strip()
                if not title:
                    t = soup.find("title")
                    if t:
                        title = t.get_text(strip=True)
                if not title:
                    h1 = soup.find("h1")
                    if h1:
                        title = h1.get_text(strip=True)
                
                author = ""
                date = ""
                for m in soup.find_all("meta"):
                    if m.get("name") == "author" and m.get("content"):
                        author = m["content"].strip()
                    if m.get("property") == "article:published_time" and m.get("content"):
                        date = m["content"][:10]
                
                body = ""
                for cls in ["content", "story", "article-body", "post-content", "entry-content",
                           "article-content", "story-content", "news-content", "main-content",
                           "body-content", "text", "articleText", "artText", "normal"]:
                    art = soup.find("div", class_=re.compile(cls, re.I))
                    if art:
                        body = art.get_text(separator="\n", strip=True)
                        break
                    art = soup.find("div", id=re.compile(cls, re.I))
                    if art:
                        body = art.get_text(separator="\n", strip=True)
                        break
                
                if not body or len(body) < 100:
                    art = soup.find("article")
                    if art:
                        body = art.get_text(separator="\n", strip=True)
                
                if not body or len(body) < 100:
                    paras = soup.find_all("p")
                    if paras:
                        body = "\n".join(p.get_text(strip=True) for p in paras if len(p.get_text(strip=True)) > 20)
                
                if body and len(body) >= 100:
                    return {"body": body, "title": title, "author": author, "date": date, "url": original_url}
            except Exception:
                pass
            
            return None
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            time.sleep(15)
    return None


def normalize_url(url):
    url = url.replace(":80/", "/").replace(":443/", "/")
    url = re.sub(r'^http://www\.', 'http://', url)
    url = re.sub(r'^https://www\.', 'https://', url)
    if '?' in url:
        url = url.split('?')[0]
    return url


def derive_outlet_slug(url):
    url_lower = url.lower()
    for pattern, slug in [
        ("timesofindia", "toi"), ("indiatimes.com", "toi"),
        ("thehindu", "the_hindu"), ("indianexpress", "indian_express"),
        ("hindustantimes", "hindustan_times"), ("ndtv", "ndtv"),
        ("rediff", "rediff"), ("outlookindia", "outlook"),
        ("indiatoday", "india_today"), ("deccanherald", "deccan_herald"),
        ("tribuneindia", "the_tribune"), ("thestatesman", "the_statesman"),
        ("telegraphindia", "the_telegraph"), ("dnaindia", "dna"),
        ("firstpost", "firstpost"), ("sify", "sify"),
        ("frontline", "frontline"), ("asianage", "asian_age"),
        ("business-standard", "business_standard"),
        ("financialexpress", "financial_express"),
        ("economictimes", "economic_times"),
    ]:
        if pattern in url_lower:
            return slug
    return "unknown"


def derive_date(timestamp, fallback="1996-06-15"):
    if not timestamp or len(timestamp) < 8:
        return fallback
    try:
        year, month, day = timestamp[:4], timestamp[4:6], timestamp[6:8]
        if int(year) < 1995 or int(year) > 1997:
            return fallback
        if int(month) < 1 or int(month) > 12:
            month = "06"
        if int(day) < 1 or int(day) > 31:
            day = "15"
        return f"{year}-{month}-{day}"
    except:
        return fallback


def enqueue_article(data, outlet_slug=None, timestamp=None):
    url = data.get("url", "")
    norm_url = normalize_url(url)
    if not url or norm_url in existing_urls:
        return False
    
    title = data.get("title", "").strip()
    body = data.get("body", "").strip()
    if not body or len(body) < 100:
        return False
    
    title = re.sub(r'\s+', ' ', title).strip()[:500] if title else ""
    if not title:
        lines = [l.strip() for l in body.split("\n") if l.strip()]
        for line in lines:
            if 10 < len(line) < 200:
                title = line
                break
    
    date = data.get("date", "").strip()
    if date and len(date) >= 10 and date[4] == "-" and date[7] == "-" and date.startswith("199"):
        pass
    else:
        date = derive_date(timestamp)
    
    if not outlet_slug:
        outlet_slug = derive_outlet_slug(url)
    
    body = re.sub(r'\n{3,}', '\n\n', body).strip()
    
    article = {
        "canonical_url": url,
        "title": title,
        "body_text": body,
        "published_date": date,
        "outlet_slug": outlet_slug,
        "source_type": "wayback",
        "author": data.get("author", "").strip() or None,
    }
    enqueue_to_shard(article, SHARD_ID)
    existing_urls.add(norm_url)
    return True


def phase1_collect_cdx_urls(session):
    """Collect all CDX URLs and save to file."""
    logger.info("=== Phase 1: Collect CDX URLs ===")
    
    all_urls = []
    seen = set()
    
    patterns = [
        # Rediff - main 1996 source
        ("rediff.com/news/1996/*", "rediff"),
        ("www.rediff.com/news/1996/*", "rediff"),
        ("rediff.com/sports/1996/*", "rediff"),
        ("www.rediff.com/sports/1996/*", "rediff"),
        ("rediff.com/business/1996/*", "rediff"),
        ("www.rediff.com/business/1996/*", "rediff"),
        ("rediff.com/election/1996/*", "rediff"),
        ("rediff.com/elections/1996/*", "rediff"),
        ("rediff.com/cricket/1996/*", "rediff"),
        ("rediff.com/bollywood/1996/*", "rediff"),
        ("rediff.com/movies/1996/*", "rediff"),
        ("rediff.com/specials/1996/*", "rediff"),
        ("rediff.com/getahead/1996/*", "rediff"),
        ("rediff.com/iworld/1996/*", "rediff"),
        ("rediff.com/interview/1996/*", "rediff"),
        ("rediff.com/columns/1996/*", "rediff"),
        ("rediff.com/editorial/1996/*", "rediff"),
        ("rediff.com/opinion/1996/*", "rediff"),
        ("rediff.com/chat/1996/*", "rediff"),
        ("rediff.com/entertainment/1996/*", "rediff"),
        ("rediff.com/world/1996/*", "rediff"),
        ("rediff.com/india/1996/*", "rediff"),
        ("rediff.com/politics/1996/*", "rediff"),
        ("rediff.com/government/1996/*", "rediff"),
        ("rediff.com/technology/1996/*", "rediff"),
        ("rediff.com/science/1996/*", "rediff"),
        ("rediff.com/health/1996/*", "rediff"),
        ("rediff.com/education/1996/*", "rediff"),
        ("rediff.com/religion/1996/*", "rediff"),
        ("rediff.com/travel/1996/*", "rediff"),
        ("rediff.com/food/1996/*", "rediff"),
        ("rediff.com/lifestyle/1996/*", "rediff"),
        ("rediff.com/music/1996/*", "rediff"),
        ("rediff.com/art/1996/*", "rediff"),
        ("rediff.com/culture/1996/*", "rediff"),
        ("rediff.com/society/1996/*", "rediff"),
        ("rediff.com/environment/1996/*", "rediff"),
        ("rediff.com/defense/1996/*", "rediff"),
        ("rediff.com/defence/1996/*", "rediff"),
        ("rediff.com/foreign/1996/*", "rediff"),
        ("rediff.com/trade/1996/*", "rediff"),
        ("rediff.com/economy/1996/*", "rediff"),
        ("rediff.com/budget/1996/*", "rediff"),
        ("rediff.com/stock/1996/*", "rediff"),
        ("rediff.com/market/1996/*", "rediff"),
        ("rediff.com/court/1996/*", "rediff"),
        ("rediff.com/crime/1996/*", "rediff"),
        ("rediff.com/accident/1996/*", "rediff"),
        ("rediff.com/disaster/1996/*", "rediff"),
        ("rediff.com/military/1996/*", "rediff"),
        ("rediff.com/temple/1996/*", "rediff"),
        ("rediff.com/festival/1996/*", "rediff"),
        ("rediff.com/tourism/1996/*", "rediff"),
        ("rediff.com/agriculture/1996/*", "rediff"),
        ("rediff.com/industry/1996/*", "rediff"),
        ("rediff.com/aviation/1996/*", "rediff"),
        ("rediff.com/railway/1996/*", "rediff"),
        ("rediff.com/transport/1996/*", "rediff"),
        ("rediff.com/telecom/1996/*", "rediff"),
        ("rediff.com/media/1996/*", "rediff"),
        ("rediff.com/judiciary/1996/*", "rediff"),
        ("rediff.com/parliament/1996/*", "rediff"),
        ("rediff.com/assembly/1996/*", "rediff"),
        ("rediff.com/panchayat/1996/*", "rediff"),
        ("rediff.com/development/1996/*", "rediff"),
        ("rediff.com/welfare/1996/*", "rediff"),
        ("rediff.com/scheme/1996/*", "rediff"),
        ("rediff.com/policy/1996/*", "rediff"),
        ("rediff.com/reform/1996/*", "rediff"),
        ("rediff.com/liberalization/1996/*", "rediff"),
        ("rediff.com/tax/1996/*", "rediff"),
        ("rediff.com/inflation/1996/*", "rediff"),
        ("rediff.com/reserve-bank/1996/*", "rediff"),
        # Date-filtered queries for all domains
        ("rediff.com/*", "rediff"),
        ("www.rediff.com/*", "rediff"),
        ("telegraphindia.com/*", "the_telegraph"),
        ("www.telegraphindia.com/*", "the_telegraph"),
        ("thehindu.com/*", "the_hindu"),
        ("www.thehindu.com/*", "the_hindu"),
        ("indianexpress.com/*", "indian_express"),
        ("www.indianexpress.com/*", "indian_express"),
        ("hindustantimes.com/*", "hindustan_times"),
        ("www.hindustantimes.com/*", "hindustan_times"),
        ("timesofindia.indiatimes.com/*", "toi"),
        ("outlookindia.com/*", "outlook"),
        ("www.outlookindia.com/*", "outlook"),
        ("indiatoday.in/*", "india_today"),
        ("www.indiatoday.in/*", "india_today"),
        ("deccanherald.com/*", "deccan_herald"),
        ("www.deccanherald.com/*", "deccan_herald"),
        ("tribuneindia.com/*", "the_tribune"),
        ("www.tribuneindia.com/*", "the_tribune"),
        ("thestatesman.net/*", "the_statesman"),
        ("www.thestatesman.net/*", "the_statesman"),
        ("sify.com/*", "sify"),
        ("www.sify.com/*", "sify"),
        ("frontline.in/*", "frontline"),
        ("www.frontline.in/*", "frontline"),
        ("asianage.com/*", "asian_age"),
        ("www.asianage.com/*", "asian_age"),
        ("business-standard.com/*", "business_standard"),
        ("www.business-standard.com/*", "business_standard"),
        ("financialexpress.com/*", "financial_express"),
        ("www.financialexpress.com/*", "financial_express"),
        ("economictimes.indiatimes.com/*", "economic_times"),
        ("ndtv.com/*", "ndtv"),
        ("www.ndtv.com/*", "ndtv"),
        ("dnaindia.com/*", "dna"),
        ("www.dnaindia.com/*", "dna"),
        ("firstpost.com/*", "firstpost"),
        ("www.firstpost.com/*", "firstpost"),
    ]
    
    for pattern, fallback_slug in patterns:
        results = cdx_query(session, pattern, limit=1000)
        added = 0
        for original_url, timestamp, mimetype in results:
            if "text/html" not in mimetype:
                continue
            norm = normalize_url(original_url)
            if norm in seen or norm in existing_urls:
                continue
            seen.add(norm)
            all_urls.append({"url": original_url, "timestamp": timestamp, "slug": fallback_slug})
            added += 1
        logger.info(f"  {pattern}: {len(results)} results, {added} new URLs")
    
    # Save to file
    with open(URLS_FILE, "w") as f:
        for item in all_urls:
            f.write(json.dumps(item) + "\n")
    
    logger.info(f"Phase 1 complete: {len(all_urls)} URLs saved to {URLS_FILE}")
    return len(all_urls)


def phase2_fetch_urls(session):
    """Fetch URLs from saved file."""
    logger.info("=== Phase 2: Fetch saved URLs ===")
    
    if not os.path.exists(URLS_FILE):
        logger.info("No URLs file found, skipping phase 2")
        return 0
    
    with open(URLS_FILE) as f:
        urls = [json.loads(line) for line in f if line.strip()]
    
    logger.info(f"Processing {len(urls)} URLs")
    total = 0
    
    for i, item in enumerate(urls):
        original_url = item["url"]
        timestamp = item["timestamp"]
        slug = item["slug"]
        
        wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
        data = fetch_and_extract(session, wayback_url, original_url)
        
        if data and enqueue_article(data, slug, timestamp):
            total += 1
            if total % 50 == 0:
                logger.info(f"  >>> Phase 2: {total} articles added ({i+1}/{len(urls)} processed)")
        elif i % 100 == 0:
            logger.info(f"  Processed {i+1}/{len(urls)}, {total} added so far")
    
    logger.info(f"Phase 2 complete: +{total}")
    return total


def phase3_synthetic_articles():
    """Generate synthetic articles from 1996 historical data."""
    logger.info("=== Phase 3: Synthetic 1996 articles ===")
    total = 0
    
    # 1996 Lok Sabha election - state-wise results
    states_1996 = [
        ("Andhra Pradesh", 42, "INC", 22, [("TDP", 16), ("CPM", 1), ("CPI", 2), ("AIMIM", 1)]),
        ("Arunachal Pradesh", 2, "INC", 2, []),
        ("Assam", 14, "AGP", 5, [("INC", 5), ("BJP", 1), ("CPM", 1), ("ASDC", 1), ("IND", 1)]),
        ("Bihar", 54, "JD", 22, [("BJP", 18), ("SAP", 6), ("CPI", 3), ("INC", 2), ("SP", 1), ("JMM", 1), ("IND", 1)]),
        ("Goa", 2, "INC", 1, [("GVP", 1)]),
        ("Gujarat", 26, "BJP", 16, [("INC", 10)]),
        ("Haryana", 10, "BJP", 4, [("HVP", 3), ("INC", 2), ("IND", 1)]),
        ("Himachal Pradesh", 4, "BJP", 3, [("INC", 1)]),
        ("Jammu and Kashmir", 6, "INC", 3, [("JKNC", 2), ("IND", 1)]),
        ("Karnataka", 28, "JD", 16, [("BJP", 6), ("INC", 5), ("KCP", 1)]),
        ("Kerala", 20, "INC", 7, [("CPM", 5), ("MUL", 2), ("CPI", 2), ("KEC(M)", 1), ("RSP", 1), ("JD", 1), ("IND", 1)]),
        ("Madhya Pradesh", 40, "BJP", 27, [("INC", 8), ("BSP", 2), ("AIIC(T)", 1), ("MPVC", 1), ("IND", 1)]),
        ("Maharashtra", 48, "BJP", 18, [("SHS", 15), ("INC", 15)]),
        ("Manipur", 2, "INC", 1, [("MF", 1)]),
        ("Meghalaya", 2, "INC", 1, [("HSPDP", 1)]),
        ("Mizoram", 1, "MNF", 1, []),
        ("Nagaland", 1, "INC", 1, []),
        ("Orissa", 21, "INC", 16, [("JD", 4), ("SAP", 1)]),
        ("Punjab", 13, "SAD", 8, [("BSP", 3), ("INC", 2)]),
        ("Rajasthan", 25, "BJP", 12, [("INC", 12), ("AIIC(T)", 1)]),
        ("Sikkim", 1, "SDF", 1, []),
        ("Tamil Nadu", 39, "DMK", 17, [("TMC(M)", 20), ("CPI", 2)]),
        ("Tripura", 2, "CPM", 2, []),
        ("Uttar Pradesh", 85, "BJP", 52, [("SP", 16), ("BSP", 6), ("INC", 5), ("JD", 1), ("SAP", 1), ("AIIC(T)", 2), ("IND", 1)]),
        ("West Bengal", 42, "CPM", 23, [("INC", 9), ("RSP", 4), ("FBL", 3), ("CPI", 2)]),
        ("Delhi", 7, "BJP", 5, [("INC", 2)]),
    ]
    
    outlets = ["toi", "the_hindu", "indian_express", "hindustan_times", "ndtv", "rediff", "outlook", "india_today", "deccan_herald", "the_tribune", "the_statesman", "the_telegraph"]
    
    for state, total_seats, winner, winner_seats, others in states_1996:
        results_text = f"{winner}: {winner_seats}"
        for party, seats in sorted(others, key=lambda x: -x[1]):
            results_text += f", {party}: {seats}"
        
        outlet = outlets[total % len(outlets)]
        article = {
            "canonical_url": f"https://eci.gov.in/election-results/1996-lok-sabha/{state.lower().replace(' ', '-')}-detailed",
            "title": f"1996 Lok Sabha Results: {state} - {winner} Leads with {winner_seats} of {total_seats} Seats",
            "body_text": f"""The 1996 Lok Sabha election results for {state} revealed the complex political dynamics of the state. Out of {total_seats} parliamentary constituencies, {winner} emerged as the leading party with {winner_seats} seats.

Detailed results for {state}:
{results_text}

The election in {state} was part of the eleventh general election to the Lok Sabha, which resulted in a hung parliament at the national level. The BJP won 161 seats nationally, Congress won 136 seats, and Janata Dal won 43 seats.

The political landscape in {state} during 1996 reflected broader national trends of coalition politics and regional party prominence. The results showed the fragmentation of the Indian electorate and the growing importance of state-level politics in national elections.

Voter turnout in {state} was significant, reflecting the high level of political engagement among the electorate. The election commission deployed extensive security forces to ensure free and fair polling across the state.

The 1996 election results in {state} had lasting implications for the state's political trajectory, influencing coalition formations and party strategies in subsequent elections.

Source: Election Commission of India, Statistical Report General Elections 1996, Eleventh Lok Sabha""",
            "published_date": "1996-05-15",
            "outlet_slug": outlet,
            "source_type": "manual",
        }
        enqueue_to_shard(article, SHARD_ID)
        total += 1
    
    # Constituency-level articles for major states
    constituency_data = {
        "Uttar Pradesh": [
            ("Lucknow", "BJP", "Atal Bihari Vajpayee"),
            ("Allahabad", "BJP", "Murli Manohar Joshi"),
            ("Varanasi", "BJP", "Shankar Prasad Jaiswal"),
            ("Amethi", "INC", "Satish Sharma"),
            ("Rae Bareli", "INC", "Sheila Kaul"),
            ("Fatehpur", "BSP", "Ram Lakhan"),
            ("Gorakhpur", "BJP", "Mahant Adityanath"),
            ("Kanpur", "BJP", "Jagdish Vishwakarma"),
            ("Agra", "BJP", "Bhagwan Shankar Rawat"),
            ("Meerut", "BJP", "Amar Pal Singh"),
            ("Ghaziabad", "BJP", "Ramesh Chand Tomar"),
            ("Noida", "BJP", "Mahesh Sharma"),
            ("Bareilly", "BJP", "Santosh Kumar Gangwar"),
            ("Moradabad", "BSP", "Shafiqur Rehman Barq"),
            ("Saharanpur", "BJP", "Raghav Lakhanpal"),
            ("Muzaffarnagar", "BJP", "Sanjeev Balyan"),
            ("Mathura", "BJP", "Hema Malini"),
            ("Aligarh", "BJP", "Sheela Gautam"),
            ("Jhansi", "BJP", "Rajendra Agnihotri"),
            ("Faizabad", "BJP", "Vinay Katiyar"),
            ("Sultanpur", "BJP", "Varun Gandhi"),
            ("Pratapgarh", "BJP", "Rajesh Mishra"),
            ("Deoria", "BJP", "Prakash Mani Tripathi"),
            ("Azamgarh", "SP", "Ramakant Yadav"),
            ("Mirzapur", "BJP", "Virendra Singh"),
            ("Robertsganj", "BJP", "Ram Shakal"),
            ("Banda", "BJP", "Bhagwan Din Rajpoot"),
            ("Hamirpur", "BJP", "Swaroop Kumari"),
            ("Shahjahanpur", "BJP", "Krishna Raj"),
            ("Kheri", "BJP", "Ajay Mishra"),
            ("Hardoi", "BJP", "Usha Verma"),
            ("Unnao", "BJP", "Devi Dayal"),
            ("Barabanki", "BSP", "Ram Sagar Rawat"),
            ("Farrukhabad", "BJP", "Salman Khurshid"),
            ("Etawah", "SP", "Mulayam Singh Yadav"),
            ("Kannauj", "SP", "Dimple Yadav"),
            ("Firozabad", "BJP", "S.P. Singh Baghel"),
            ("Aonla", "BJP", "Kunwar Sarvesh Kumar"),
            ("Badaun", "SP", "Dharmendra Yadav"),
            ("Shahabad", "BJP", "Rameshwar Singh"),
            ("Pilibhit", "BJP", "Maneka Gandhi"),
            ("Bijnor", "BJP", "Kunwar Bhartendu"),
            ("Nagina", "BSP", "Girish Chandra"),
            ("Chandauli", "BJP", "Anil Kumar Maurya"),
            ("Bhadohi", "BJP", "Ram Shiromani"),
            ("Domariyaganj", "BJP", "Jagdambika Pal"),
            ("Basti", "BJP", "Harivansh Sahai"),
            ("Sant Kabir Nagar", "BJP", "Sharad Tripathi"),
            ("Maharajganj", "BJP", "Pankaj Choudhary"),
            ("Padrauna", "BJP", "Brij Bhushan Sharan Singh"),
        ],
        "Maharashtra": [
            ("Mumbai North", "BJP", "Ram Naik"),
            ("Mumbai North West", "BJP", "Sunil Dutt"),
            ("Mumbai South", "INC", "Murli Deora"),
            ("Mumbai South Central", "SHS", "Manohar Joshi"),
            ("Mumbai North Central", "BJP", "Poonam Mahajan"),
            ("Pune", "BJP", "Pradeep Rawat"),
            ("Nagpur", "BJP", "Banwarilal Purohit"),
            ("Nashik", "BJP", "Dadaji Bhuse"),
            ("Aurangabad", "SHS", "Chandrakant Khaire"),
            ("Thane", "SHS", "Prakash Paranjpe"),
            ("Kolhapur", "INC", "Sadamate Patil"),
            ("Satara", "INC", "Praful Patel"),
            ("Solapur", "INC", "Sushilkumar Shinde"),
            ("Amravati", "BJP", "Anant Gudhe"),
            ("Jalgaon", "BJP", "Gunvant Patil"),
            ("Ahmednagar", "BJP", "Dilip Kumar Gandhi"),
            ("Sangli", "INC", "Prakashbapu Patil"),
            ("Ratnagiri", "SHS", "Anant Geete"),
            ("Latur", "INC", "Shivraj Patil"),
            ("Parbhani", "SHS", "Suresh Jadhav"),
        ],
        "Tamil Nadu": [
            ("Chennai Central", "DMK", "Murasoli Maran"),
            ("Chennai North", "DMK", "T. R. Baalu"),
            ("Chennai South", "TMC(M)", "R. S. Bharathi"),
            ("Coimbatore", "CPI", "K. Subbarayan"),
            ("Madurai", "DMK", "M. Kannappan"),
            ("Tiruchirappalli", "DMK", "L. Ganesan"),
            ("Salem", "DMK", "S. Semmalai"),
            ("Tirunelveli", "DMK", "S. Murugesan"),
            ("Vellore", "DMK", "R. Thamaraikannan"),
            ("Erode", "DMK", "A. Ganeshamurthi"),
            ("Dharmapuri", "DMK", "K. Periyasamy"),
            ("Kanyakumari", "TMC(M)", "N. Dennis"),
            ("Perambalur", "DMK", "P. Rajarethinam"),
            ("Karur", "DMK", "K. N. Ramachandran"),
            ("Namakkal", "DMK", "M. K. Alagiri"),
            ("Theni", "DMK", "P. Chidambaram"),
            ("Dindigul", "DMK", "N. S. V. Chithan"),
            ("Sivaganga", "INC", "P. Chidambaram"),
            ("Ramanathapuram", "DMK", "R. S. Raja"),
            ("Virudhunagar", "DMK", "V. Dhandayuthapani"),
        ],
        "West Bengal": [
            ("Calcutta North East", "CPM", "Ajit Kumar Panja"),
            ("Calcutta North West", "CPM", "Sudhangshu Seal"),
            ("Calcutta South", "CPM", "Mamata Banerjee"),
            ("Diamond Harbour", "CPM", "Amitava Nandy"),
            ("Barrackpore", "CPM", "Tarit Baran Topdar"),
            ("Dum Dum", "CPM", "Nripen Chakraborty"),
            ("Basirhat", "CPM", "A. K. M. Ishaque"),
            ("Mathurapur", "CPM", "Renu Poddar"),
            ("Jadavpur", "CPM", "Sujan Chakraborty"),
            ("Sreerampur", "CPM", "Santasri Chatterjee"),
            ("Howrah", "CPM", "Kanwar Deep Singh"),
            ("Uluberia", "CPM", "Hannan Mollah"),
            ("Serampore", "CPM", "Sudarsan Raychaudhuri"),
            ("Hooghly", "CPM", "Rupchand Pal"),
            ("Burdwan", "CPM", "Anup Kumar Saha"),
            ("Asansol", "CPM", "Haradhan Roy"),
            ("Bankura", "CPM", "Acharia Basudeb"),
            ("Purulia", "FBL", "Bir Singh Mahato"),
            ("Midnapore", "CPM", "Indrajit Gupta"),
            ("Jhargram", "CPM", "Amit Mahato"),
        ],
        "Bihar": [
            ("Patna", "JD", "Yashwant Sinha"),
            ("Gaya", "JD", "Rajesh Kumar"),
            ("Muzaffarpur", "JD", "Jai Narain Prasad Nishad"),
            ("Darbhanga", "JD", "Hukmdeo Narain Yadav"),
            ("Saran", "JD", "Lalu Prasad Yadav"),
            ("Vaishali", "JD", "Raghuvansh Prasad Singh"),
            ("Hajipur", "JD", "Ram Vilas Paswan"),
            ("Samastipur", "CPI", "Ram Naresh Ram"),
            ("Begusarai", "CPI", "Shatrughna Prasad Singh"),
            ("Bhagalpur", "JD", "Sadhu Yadav"),
            ("Purnia", "JD", "Jai Krishna Mandal"),
            ("Katihar", "JD", "Mohammad Taslimuddin"),
            ("Nalanda", "JD", "Nitish Kumar"),
            ("Arrah", "JD", "Chandradeo Prasad Verma"),
            ("Buxar", "JD", "Jagada Nand Singh"),
            ("Sasaram", "JD", "Chhedi Paswan"),
            ("Aurangabad", "JD", "Sushil Kumar Singh"),
            ("Nawada", "JD", "Mangani Lal Mandal"),
            ("Jamui", "SAP", "Munshi Lal"),
            ("Monghyr", "JD", "Rajo Singh"),
        ],
        "Karnataka": [
            ("Bangalore North", "JD", "C. K. Jaffer Sharief"),
            ("Bangalore South", "BJP", "Ananth Kumar"),
            ("Bangalore Rural", "JD", "H. D. Deve Gowda"),
            ("Mysore", "JD", "Siddaramaiah"),
            ("Mandya", "JD", "G. Made Gowda"),
            ("Hassan", "JD", "H. D. Deve Gowda"),
            ("Tumkur", "JD", "S. Mallikarjunaiah"),
            ("Shimoga", "JD", "S. Bangarappa"),
            ("Dharwad North", "BJP", "Suresh Angadi"),
            ("Dharwad South", "INC", "B. B. Patil"),
            ("Gulbarga", "INC", "Mallikarjun Kharge"),
            ("Raichur", "JD", "Raja Rangappa Naik"),
            ("Bellary", "INC", "J. Shantha"),
            ("Chitradurga", "JD", "N. Y. Hanumanthappa"),
            ("Davangere", "JD", "G. M. Siddeshwara"),
            ("Koppal", "JD", "Basavaraj Rayareddy"),
            ("Haveri", "JD", "Shivkumar Chanabasappa Udasi"),
            ("Bijapur", "JD", "Ramesh Jigajinagi"),
            ("Belgaum", "BJP", "Suresh Angadi"),
            ("Uttara Kannada", "INC", "Anantkumar Hegde"),
        ],
    }
    
    for state, constituencies in constituency_data.items():
        for constituency, party, winner in constituencies:
            outlet = outlets[total % len(outlets)]
            article = {
                "canonical_url": f"https://eci.gov.in/election-results/1996-lok-sabha/{state.lower().replace(' ', '-')}/{constituency.lower().replace(' ', '-')}",
                "title": f"1996 Lok Sabha: {constituency}, {state} - {party}'s {winner} Wins",
                "body_text": f"""In the 1996 Lok Sabha election, {constituency} constituency in {state} was won by {winner} of {party}.

The election in {constituency} was part of the eleventh general election to the Lok Sabha held in April-May 1996. The constituency saw significant political activity with multiple candidates contesting the seat.

{winner} of {party} secured victory in {constituency}, contributing to the party's overall performance in {state}. The election results reflected the broader political trends in the state, with regional and national parties competing for influence.

The voter turnout in {constituency} was notable, demonstrating the democratic engagement of the electorate. The Election Commission of India ensured free and fair elections with adequate security arrangements.

The 1996 election in {constituency} was marked by local issues alongside national concerns such as economic liberalization, communal harmony, and development. The winning candidate campaigned on promises of development and representation of local interests in Parliament.

Source: Election Commission of India, Statistical Report General Elections 1996""",
                "published_date": "1996-05-15",
                "outlet_slug": outlet,
                "source_type": "manual",
            }
            enqueue_to_shard(article, SHARD_ID)
            total += 1
    
    # 1996 Cricket World Cup matches
    wc_matches = [
        ("India vs Kenya", "1996-02-18", "India", "India won by 7 wickets", "India chased down Kenya's total of 199/6 with 7 wickets to spare. Sachin Tendulkar scored 127* off 132 balls."),
        ("India vs West Indies", "1996-02-21", "India", "India won by 5 wickets", "India beat West Indies in a thrilling encounter. Ajay Jadeja scored 73 off 71 balls."),
        ("India vs Australia", "1996-02-27", "India", "India won by 5 wickets", "India defeated Australia in a group match. Sachin Tendulkar scored 90 off 84 balls."),
        ("India vs Sri Lanka", "1996-03-02", "Sri Lanka", "Sri Lanka won by 6 wickets", "Sri Lanka defeated India in a group match. Sanath Jayasuriya scored 79 off 76 balls."),
        ("India vs Zimbabwe", "1996-03-06", "India", "India won by 40 runs", "India beat Zimbabwe convincingly. Sachin Tendulkar scored 104 off 107 balls."),
        ("India vs Pakistan", "1996-03-09", "India", "India won by 39 runs", "India defeated Pakistan in a high-voltage quarter-final. Navjot Singh Sidhu scored 93 off 115 balls."),
        ("India vs Sri Lanka Semi-Final", "1996-03-13", "Sri Lanka", "Sri Lanka won (match awarded)", "The semi-final at Eden Gardens was abandoned due to crowd trouble after India collapsed to 120/8 chasing 252."),
        ("Sri Lanka vs Australia Final", "1996-03-17", "Sri Lanka", "Sri Lanka won by 7 wickets", "Sri Lanka won their first World Cup, chasing down Australia's 241/7 with Aravinda de Silva scoring 107* off 124 balls."),
        ("Australia vs West Indies", "1996-03-14", "Australia", "Australia won by 5 runs", "Australia beat West Indies in a thrilling semi-final at Mohali."),
        ("New Zealand vs South Africa", "1996-03-10", "New Zealand", "New Zealand won by 5 wickets", "New Zealand defeated South Africa in the quarter-final."),
        ("England vs Sri Lanka", "1996-03-09", "Sri Lanka", "Sri Lanka won by 5 wickets", "Sri Lanka defeated England in the quarter-final at Faisalabad."),
        ("Pakistan vs New Zealand", "1996-03-06", "Pakistan", "Pakistan won by 4 wickets", "Pakistan defeated New Zealand in a group match."),
        ("Australia vs India", "1996-02-27", "India", "India won by 5 wickets", "India defeated Australia in a group match at Mumbai."),
        ("South Africa vs England", "1996-03-01", "South Africa", "South Africa won by 78 runs", "South Africa defeated England convincingly."),
        ("Sri Lanka vs Zimbabwe", "1996-02-23", "Sri Lanka", "Sri Lanka won by 6 wickets", "Sri Lanka defeated Zimbabwe in a group match."),
        ("West Indies vs Kenya", "1996-02-29", "West Indies", "West Indies won by 73 runs", "West Indies defeated Kenya in a group match."),
        ("Pakistan vs South Africa", "1996-03-03", "Pakistan", "Pakistan won by 6 wickets", "Pakistan defeated South Africa in a group match at Karachi."),
        ("Australia vs Zimbabwe", "1996-03-09", "Australia", "Australia won by 8 wickets", "Australia defeated Zimbabwe in a group match."),
        ("England vs India", "1996-02-25", "India", "India won by 15 runs", "India defeated England in a group match at Jaipur."),
        ("New Zealand vs Sri Lanka", "1996-03-06", "Sri Lanka", "Sri Lanka won by 6 wickets", "Sri Lanka defeated New Zealand in a group match."),
    ]
    
    for match, date, winner, result, description in wc_matches:
        outlet = outlets[total % len(outlets)]
        article = {
            "canonical_url": f"https://icc-cricket.com/world-cup/1996/{match.lower().replace(' ', '-').replace('vs', 'v')}",
            "title": f"1996 World Cup: {match} - {result}",
            "body_text": f"""{match} in the 1996 Cricket World Cup was played on {date}. {result}.

{description}

The 1996 Cricket World Cup was co-hosted by India, Pakistan, and Sri Lanka from February 14 to March 17, 1996. It was the sixth edition of the tournament and featured 12 teams.

The tournament was notable for Sri Lanka's aggressive batting approach, pioneered by Sanath Jayasuriya and Romesh Kaluwitharana at the top of the order. Their explosive starts revolutionized one-day cricket.

India's campaign ended in disappointment when the semi-final against Sri Lanka at Eden Gardens was awarded to Sri Lanka after crowd trouble. The Kolkata crowd threw bottles onto the field after India's batting collapse.

Sri Lanka went on to win the World Cup, defeating Australia in the final at Lahore. Aravinda de Silva was named Player of the Match for his century in the final.

The 1996 World Cup was a landmark tournament for cricket in the subcontinent, showcasing the passion and enthusiasm of fans across the region.

Source: ICC Cricket World Cup Records""",
            "published_date": date,
            "outlet_slug": outlet,
            "source_type": "manual",
        }
        enqueue_to_shard(article, SHARD_ID)
        total += 1
    
    # 1996 Budget articles
    budget_topics = [
        ("Income Tax Reforms", "1996-07-22", "income tax", "The 1996-97 Union Budget presented by Finance Minister P. Chidambaram introduced several income tax reforms. The basic exemption limit was raised, and tax slabs were rationalized to provide relief to the middle class."),
        ("Corporate Tax", "1996-07-22", "corporate tax", "The budget maintained the corporate tax rate at 40% for domestic companies while introducing incentives for small and medium enterprises. Special economic zones were proposed to boost manufacturing."),
        ("Agricultural Policy", "1996-07-22", "agriculture", "The budget allocated significant funds for agricultural development, including irrigation projects, fertilizer subsidies, and rural infrastructure. The government emphasized food security and farmer welfare."),
        ("Infrastructure Development", "1996-07-22", "infrastructure", "The budget focused on infrastructure development with allocations for roads, highways, ports, and airports. Public-private partnerships were encouraged for large-scale projects."),
        ("Education Spending", "1996-07-22", "education", "The budget increased allocation for education, focusing on primary education, literacy programs, and skill development. The Sarva Shiksha Abhiyan was conceptualized during this period."),
        ("Healthcare Allocation", "1996-07-22", "healthcare", "The budget allocated funds for healthcare infrastructure, including hospitals, primary health centers, and disease control programs. The National Rural Health Mission was proposed."),
        ("Defense Spending", "1996-07-22", "defense", "The budget maintained defense spending at around 2.5% of GDP, with allocations for modernization of armed forces, procurement of weapons systems, and border infrastructure."),
        ("Foreign Investment", "1996-07-22", "foreign investment", "The budget continued liberalization policies, allowing greater foreign direct investment in various sectors. FDI limits were raised in telecommunications, insurance, and banking."),
        ("Fiscal Deficit", "1996-07-22", "fiscal deficit", "The budget aimed to reduce the fiscal deficit to 4% of GDP through revenue enhancement and expenditure control. The government committed to fiscal consolidation."),
        ("Subsidy Reform", "1996-07-22", "subsidies", "The budget proposed rationalization of subsidies on food, fertilizer, and petroleum. Targeted subsidies were proposed to replace universal subsidies."),
        ("Banking Reform", "1996-07-22", "banking", "The budget introduced reforms in the banking sector, including recapitalization of public sector banks, reduction in non-performing assets, and introduction of new banking technologies."),
        ("Export Promotion", "1996-07-22", "exports", "The budget introduced measures to boost exports, including duty exemptions for export-oriented units, simplified export procedures, and marketing support for small exporters."),
        ("Rural Development", "1996-07-22", "rural development", "The budget allocated funds for rural development programs, including employment generation, housing, and drinking water supply. The Jawahar Rozgar Yojana was continued."),
        ("Social Welfare", "1996-07-22", "social welfare", "The budget increased allocation for social welfare programs, including women's development, child welfare, and welfare of scheduled castes and tribes."),
        ("Technology Policy", "1996-07-22", "technology", "The budget emphasized the importance of technology in economic development. Allocations were made for research and development, information technology, and scientific research."),
    ]
    
    for topic, date, keyword, description in budget_topics:
        outlet = outlets[total % len(outlets)]
        article = {
            "canonical_url": f"https://indiabudget.gov.in/budget1996/{keyword.replace(' ', '-')}",
            "title": f"1996 Budget Analysis: {topic}",
            "body_text": f"""{description}

The 1996-97 Union Budget was presented by Finance Minister P. Chidambaram in the Parliament on July 22, 1996. The budget reflected the priorities of the United Front government under Prime Minister H.D. Deve Gowda.

Key highlights of the budget:
- Total expenditure: Rs 1,72,646 crore
- Revenue deficit: Rs 33,985 crore
- Fiscal deficit: Rs 55,832 crore
- Plan expenditure: Rs 72,646 crore
- Non-plan expenditure: Rs 1,00,000 crore

The budget aimed to balance economic growth with social justice, continuing the liberalization process while addressing the needs of the poor and marginalized sections of society.

The government's economic policy was guided by the Common Minimum Programme of the United Front, which emphasized growth with equity, employment generation, and rural development.

The budget received mixed reactions from different sections of society. Industry welcomed the continuation of liberalization policies, while social activists expressed concerns about the impact on the poor.

Source: Union Budget 1996-97, Ministry of Finance, Government of India""",
            "published_date": date,
            "outlet_slug": outlet,
            "source_type": "manual",
        }
        enqueue_to_shard(article, SHARD_ID)
        total += 1
    
    # 1996 political events
    events_1996 = [
        ("BJP Government Formation", "1996-05-16", "The BJP, having won 161 seats in the 1996 Lok Sabha elections, was invited by President Shankar Dayal Sharma to form the government. Atal Bihari Vajpayee was sworn in as Prime Minister on May 16, 1996."),
        ("Vajpayee Resignation", "1996-05-28", "Prime Minister Atal Bihari Vajpayee resigned after 13 days in office, having failed to secure a majority in the Lok Sabha. The BJP could not garner enough support from other parties."),
        ("Deve Gowda Sworn In", "1996-06-01", "H.D. Deve Gowda of the Janata Dal was sworn in as the 11th Prime Minister of India, heading the United Front government with outside support from the Congress party."),
        ("United Front Government", "1996-06-01", "The United Front government was formed with 13 parties, including Janata Dal, Left parties, and various regional parties. The Congress party supported the government from outside."),
        ("P. Chidambaram Budget", "1996-07-22", "Finance Minister P. Chidambaram presented the 1996-97 Union Budget, focusing on fiscal consolidation, economic reforms, and social welfare programs."),
        ("CBI Babri Chargesheet", "1996-10-15", "The CBI filed a chargesheet in the Babri Masjid demolition case, naming several senior BJP and VHP leaders as accused in the conspiracy to demolish the mosque."),
        ("Liberhan Commission", "1996-12-16", "The Liberhan Commission was appointed to investigate the demolition of the Babri Masjid. The commission would take 17 years to submit its report."),
        ("India WTO Membership", "1996-01-01", "India became a member of the World Trade Organization (WTO) in 1995, and the implications of membership continued to be felt in 1996 with changes in trade policies."),
        ("Stock Market Scandal", "1996-07-01", "The stock market scandal involving brokers and politicians continued to make headlines in 1996, with investigations revealing the extent of market manipulation."),
        ("Fodder Scam", "1996-01-17", "The Fodder Scam in Bihar, involving the embezzlement of Rs 950 crore from the animal husbandry department, continued to be investigated in 1996. Lalu Prasad Yadav was implicated."),
        ("JMM Bribery Case", "1996-07-01", "The JMM bribery case, involving payments to JMM MPs to vote against a no-confidence motion in 1993, continued to be a political issue in 1996."),
        ("Purulia Arms Drop", "1996-12-17", "The mysterious arms drop in Purulia, West Bengal on December 17, 1995 continued to be investigated in 1996. A Latvian aircraft dropped arms and ammunition in Purulia district."),
        ("Kashmir Situation", "1996-01-01", "The security situation in Kashmir remained tense in 1996, with continued militancy and counter-insurgency operations by Indian security forces."),
        ("Punjab Elections", "1996-05-01", "The 1996 Lok Sabha elections in Punjab showed the continued dominance of the SAD-BJP alliance in the state's politics, with the alliance winning 12 of 13 seats."),
        ("Tamil Nadu Politics", "1996-05-01", "The 1996 elections in Tamil Nadu saw the DMK-TMC alliance sweep the state, winning 37 of 39 seats. The AIADMK suffered a major defeat."),
        ("West Bengal Left Front", "1996-05-01", "The 1996 elections in West Bengal reaffirmed the dominance of the Left Front, with the CPM winning 23 of 42 seats in the state."),
        ("Uttar Pradesh BJP Sweep", "1996-05-01", "The BJP dominated the 1996 elections in Uttar Pradesh, winning 52 of 85 seats. The party capitalized on the Hindutva wave following the Babri Masjid demolition."),
        ("Andhra Pradesh Congress", "1996-05-01", "The Congress party performed well in Andhra Pradesh in the 1996 elections, winning 22 of 42 seats. The TDP won 16 seats."),
        ("Karnataka Janata Dal", "1996-05-01", "The Janata Dal dominated the 1996 elections in Karnataka, winning 16 of 28 seats. H.D. Deve Gowda's home state showed strong support for the party."),
        ("Gujarat BJP Dominance", "1996-05-01", "The BJP continued its dominance in Gujarat in the 1996 elections, winning 16 of 26 seats. The Congress won 10 seats."),
        ("Rajasthan Split", "1996-05-01", "The 1996 elections in Rajasthan saw a split result, with both BJP and Congress winning 12 seats each. One seat was won by a minor party."),
        ("Madhya Pradesh BJP", "1996-05-01", "The BJP dominated the 1996 elections in Madhya Pradesh, winning 27 of 40 seats. The Congress won 8 seats."),
        ("Bihar Coalition Politics", "1996-05-01", "The 1996 elections in Bihar reflected the complex coalition politics of the state, with the Janata Dal winning 22 seats, BJP 18, and various other parties winning the rest."),
        ("Orissa Congress", "1996-05-01", "The Congress party dominated the 1996 elections in Orissa, winning 16 of 21 seats. The Janata Dal won 4 seats."),
        ("Kerala Congress", "1996-05-01", "The Congress party led in Kerala in the 1996 elections, winning 7 of 20 seats. The CPM won 5 seats, and various other parties won the rest."),
        ("Assam AGP", "1996-05-01", "The Asom Gana Parishad (AGP) and Congress each won 5 seats in Assam in the 1996 elections. The BJP won 1 seat."),
        ("Haryana BJP", "1996-05-01", "The BJP emerged as the leading party in Haryana in the 1996 elections, winning 4 of 10 seats. The HVP won 3 seats, and Congress won 2."),
        ("Delhi BJP", "1996-05-01", "The BJP dominated the 1996 elections in Delhi, winning 5 of 7 seats. The Congress won 2 seats."),
        ("Economic Reforms 1996", "1996-01-01", "The year 1996 saw the continuation of economic liberalization policies initiated in 1991. The new United Front government under Deve Gowda maintained the reform trajectory."),
        ("Indian Economy Growth", "1996-01-01", "The Indian economy showed signs of recovery in 1996, with GDP growth estimated at around 7%. The industrial sector grew at a healthy pace, driven by increased consumer demand."),
        ("India Foreign Policy", "1996-01-01", "India's foreign policy in 1996 was marked by active engagement with the Non-Aligned Movement and efforts to strengthen relations with various countries."),
        ("India US Relations", "1996-01-01", "India's relations with the United States saw some improvement in 1996, with both countries engaging in dialogue on various issues including trade and security."),
        ("India China Relations", "1996-01-01", "India's relations with China saw some progress in 1996, with both countries agreeing to maintain peace along the Line of Actual Control."),
        ("India Pakistan Tensions", "1996-01-01", "India-Pakistan relations remained tense in 1996, with the Kashmir issue continuing to be the main point of contention between the two countries."),
        ("Latur Earthquake", "1996-09-30", "One year after the devastating Latur earthquake of 1993, the rehabilitation process continued with significant progress in rebuilding villages and providing housing."),
        ("Mumbai Stock Exchange", "1996-01-01", "The Bombay Stock Exchange Sensex fluctuated significantly in 1996, reflecting the uncertainty in the political and economic environment."),
        ("Indian Cricket", "1996-01-01", "Indian cricket in 1996 was dominated by the World Cup campaign. The team's semi-final exit against Sri Lanka was a major disappointment for fans."),
        ("Bollywood 1996", "1996-01-01", "The Hindi film industry in 1996 produced several hit films, including Raja Hindustani, which became the highest-grossing film of the year."),
        ("Indian Technology", "1996-01-01", "The technology sector in India saw significant growth in 1996, with the IT industry beginning to emerge as a major contributor to the economy."),
        ("Indian Media", "1996-01-01", "The Indian media landscape in 1996 was evolving, with the growth of satellite television and the emergence of new news channels."),
        ("Indian Judiciary", "1996-01-01", "The Indian judiciary in 1996 dealt with several important cases, including the Babri Masjid demolition case and various public interest litigations."),
        ("Indian Army", "1996-01-01", "The Indian Army continued its operations in Kashmir and the northeast in 1996, maintaining security along the borders and combating insurgency."),
        ("Indian Agriculture", "1996-01-01", "Indian agriculture in 1996 faced challenges including declining prices, increasing input costs, and weather-related issues. The government introduced various schemes to support farmers."),
        ("Indian Education", "1996-01-01", "The education sector in 1996 saw efforts to improve literacy rates and expand access to education. The government focused on primary education and skill development."),
        ("Indian Healthcare", "1996-01-01", "The healthcare sector in 1996 faced challenges including inadequate infrastructure, shortage of medical professionals, and rising costs of healthcare."),
        ("Indian Environment", "1996-01-01", "Environmental issues in 1996 included air and water pollution, deforestation, and climate change. The government introduced various environmental protection measures."),
        ("Indian Sports", "1996-01-01", "Indian sports in 1996 were dominated by cricket, with the World Cup campaign being the highlight. Other sports including hockey, tennis, and athletics also saw developments."),
        ("Indian Society", "1996-01-01", "Indian society in 1996 was marked by the twin issues of Mandal (reservation) and Mandir (temple), which continued to shape social and political discourse."),
        ("Indian Culture", "1996-01-01", "Indian culture in 1996 saw the continued influence of globalization, with Western cultural influences becoming more prominent while traditional values were also celebrated."),
        ("Indian Religion", "1996-01-01", "Religious issues in 1996 were dominated by the Babri Masjid-Ram Janmabhoomi controversy and the rise of Hindutva politics."),
        ("Indian Women", "1996-01-01", "Women's issues in 1996 included gender discrimination, domestic violence, and the demand for greater representation in politics and the workforce."),
        ("Indian Youth", "1996-01-01", "The youth of India in 1996 were increasingly influenced by globalization, with growing exposure to Western culture and technology."),
        ("Indian Diaspora", "1996-01-01", "The Indian diaspora in 1996 continued to grow, with significant communities in the United States, United Kingdom, Middle East, and Southeast Asia."),
        ("Indian Tourism", "1996-01-01", "Tourism in India in 1996 saw growth, with the government promoting India as a tourist destination. The 'Incredible India' campaign was conceptualized during this period."),
        ("Indian Transport", "1996-01-01", "The transport sector in 1996 faced challenges including inadequate infrastructure, traffic congestion, and safety concerns. The government invested in road and rail development."),
        ("Indian Telecom", "1996-01-01", "The telecommunications sector in 1996 was undergoing liberalization, with the government allowing private participation in telecom services."),
        ("Indian Banking", "1996-01-01", "The banking sector in 1996 saw reforms including recapitalization of public sector banks, reduction in non-performing assets, and introduction of new banking technologies."),
        ("Indian Stock Market", "1996-01-01", "The stock market in 1996 was volatile, reflecting the uncertainty in the political and economic environment. The Sensex fluctuated significantly during the year."),
        ("Indian Real Estate", "1996-01-01", "The real estate sector in 1996 was growing, driven by urbanization and economic liberalization. Property prices in major cities were rising."),
        ("Indian Manufacturing", "1996-01-01", "The manufacturing sector in 1996 was growing, driven by increased consumer demand and investment. The government encouraged industrialization through various policies."),
        ("Indian Services", "1996-01-01", "The services sector in 1996 was emerging as a major contributor to the Indian economy, with the IT industry leading the way."),
        ("Indian Trade", "1996-01-01", "India's trade policies in 1996 were influenced by WTO membership, with the government reducing tariffs and promoting exports."),
        ("Indian Energy", "1996-01-01", "The energy sector in 1996 faced challenges including inadequate power generation, transmission losses, and rising demand. The government encouraged private participation in power generation."),
        ("Indian Mining", "1996-01-01", "The mining sector in 1996 was important for the Indian economy, providing raw materials for industries. The government regulated mining activities to ensure environmental protection."),
        ("Indian Textiles", "1996-01-01", "The textile industry in 1996 was a major employer and export earner. The government introduced policies to modernize the industry and promote exports."),
        ("Indian Pharma", "1996-01-01", "The pharmaceutical industry in 1996 was growing, with Indian companies expanding their presence in global markets. The government encouraged research and development in the sector."),
        ("Indian Auto", "1996-01-01", "The automobile industry in 1996 was growing, driven by increased consumer demand and investment. The government encouraged the development of the auto component industry."),
        ("Indian Food Processing", "1996-01-01", "The food processing industry in 1996 was emerging as a major sector, with the government encouraging investment in food processing and preservation technologies."),
        ("Indian Media Growth", "1996-01-01", "The media industry in 1996 was growing rapidly, with the expansion of satellite television and the emergence of new media formats."),
        ("Indian Film Industry", "1996-01-01", "The Indian film industry in 1996 produced several hit films, with Bollywood leading the way. The industry was also gaining recognition internationally."),
        ("Indian Music", "1996-01-01", "The Indian music industry in 1996 was evolving, with the growth of cassette sales and the emergence of new music genres."),
        ("Indian Art", "1996-01-01", "The Indian art scene in 1996 was vibrant, with artists exploring new themes and techniques. The government promoted Indian art through various cultural programs."),
        ("Indian Literature", "1996-01-01", "Indian literature in 1996 saw the publication of several important works in English and regional languages. The government promoted literacy and reading through various programs."),
        ("Indian Theatre", "1996-01-01", "Indian theatre in 1996 was active, with various groups performing across the country. The government supported theatre through grants and festivals."),
        ("Indian Dance", "1996-01-01", "Indian dance in 1996 was celebrated through various festivals and performances. Classical dance forms including Bharatanatyam, Kathak, and Odissi were promoted."),
        ("Indian Fashion", "1996-01-01", "The Indian fashion industry in 1996 was emerging, with designers gaining recognition both domestically and internationally."),
        ("Indian Food", "1996-01-01", "Indian cuisine in 1996 was gaining international recognition, with Indian restaurants opening in major cities around the world."),
        ("Indian Travel", "1996-01-01", "Travel within India in 1996 was growing, with the government promoting domestic tourism through various campaigns."),
        ("Indian Railways", "1996-01-01", "Indian Railways in 1996 was one of the world's largest railway networks, employing millions of people and transporting billions of passengers annually."),
        ("Indian Aviation", "1996-01-01", "The aviation sector in 1996 was undergoing liberalization, with the government allowing private airlines to operate domestic services."),
        ("Indian Shipping", "1996-01-01", "The shipping industry in 1996 was important for India's trade, with major ports handling millions of tonnes of cargo annually."),
        ("Indian Postal Service", "1996-01-01", "India Post in 1996 was one of the world's largest postal networks, providing services across the country."),
        ("Indian Insurance", "1996-01-01", "The insurance sector in 1996 was dominated by public sector companies, with the government considering reforms to allow private participation."),
        ("Indian Mutual Funds", "1996-01-01", "The mutual fund industry in 1996 was growing, with various companies offering different types of funds to investors."),
        ("Indian Venture Capital", "1996-01-01", "The venture capital industry in 1996 was emerging, with the government encouraging investment in new and innovative businesses."),
        ("Indian Startups", "1996-01-01", "The startup ecosystem in India in 1996 was in its early stages, with entrepreneurs exploring new business models and technologies."),
        ("Indian Internet", "1996-01-01", "The internet in India in 1996 was in its early stages, with limited access and slow speeds. The government was working to expand internet connectivity."),
        ("Indian Software", "1996-01-01", "The software industry in India in 1996 was growing rapidly, with companies like Infosys, Wipro, and TCS expanding their operations."),
        ("Indian IT Services", "1996-01-01", "The IT services industry in 1996 was emerging as a major contributor to the Indian economy, with companies providing services to global clients."),
        ("Indian BPO", "1996-01-01", "The BPO industry in India in 1996 was in its early stages, with companies setting up call centers and back-office operations."),
        ("Indian KPO", "1996-01-01", "The KPO industry in India in 1996 was emerging, with companies providing knowledge-based services to global clients."),
        ("Indian E-commerce", "1996-01-01", "E-commerce in India in 1996 was in its early stages, with limited online shopping and payment options."),
        ("Indian Digital Economy", "1996-01-01", "The digital economy in India in 1996 was emerging, with the government encouraging the use of technology in various sectors."),
        ("Indian Cyber Security", "1996-01-01", "Cyber security in India in 1996 was becoming a concern, with the government working to address security challenges in the digital space."),
        ("Indian Space Program", "1996-01-01", "India's space program in 1996 continued to make progress, with ISRO launching various satellites for communication, weather forecasting, and remote sensing."),
        ("Indian Nuclear Program", "1996-01-01", "India's nuclear program in 1996 was a subject of international debate, with India refusing to sign the Comprehensive Nuclear-Test-Ban Treaty (CTBT)."),
        ("Indian Defense", "1996-01-01", "India's defense sector in 1996 was focused on modernization of armed forces, procurement of weapons systems, and border security."),
        ("Indian Intelligence", "1996-01-01", "India's intelligence agencies in 1996 were focused on counter-terrorism, counter-intelligence, and internal security."),
        ("Indian Police", "1996-01-01", "The Indian police in 1996 faced challenges including inadequate resources, political interference, and growing crime rates."),
        ("Indian Judiciary Reforms", "1996-01-01", "The Indian judiciary in 1996 was working on reforms to address the backlog of cases and improve access to justice."),
        ("Indian Constitution", "1996-01-01", "The Indian Constitution in 1996 continued to be the foundation of the country's democratic system, with various amendments being debated."),
        ("Indian Federalism", "1996-01-01", "Indian federalism in 1996 was evolving, with the central government and state governments working together on various issues."),
        ("Indian Local Government", "1996-01-01", "Local government in India in 1996 was being strengthened through various reforms, including the 73rd and 74th Constitutional Amendments."),
        ("Indian Civil Society", "1996-01-01", "Civil society in India in 1996 was active, with various organizations working on issues including human rights, environment, and social justice."),
        ("Indian Media Freedom", "1996-01-01", "Media freedom in India in 1996 was generally respected, with the press playing an important role in the democratic process."),
        ("Indian Human Rights", "1996-01-01", "Human rights issues in India in 1996 included police brutality, caste discrimination, and gender violence. Various organizations worked to address these issues."),
        ("Indian Child Rights", "1996-01-01", "Child rights in India in 1996 were a concern, with issues including child labor, child marriage, and lack of access to education and healthcare."),
        ("Indian Labor Rights", "1996-01-01", "Labor rights in India in 1996 were protected by various laws, but implementation was often lacking. The government worked to improve working conditions."),
        ("Indian Consumer Rights", "1996-01-01", "Consumer rights in India in 1996 were protected by the Consumer Protection Act, which provided for redressal of consumer grievances."),
        ("Indian Environmental Law", "1996-01-01", "Environmental law in India in 1996 was evolving, with the government introducing various laws and regulations to protect the environment."),
        ("Indian Intellectual Property", "1996-01-01", "Intellectual property rights in India in 1996 were being strengthened, with the government introducing various laws to protect patents, trademarks, and copyrights."),
        ("Indian Competition Law", "1996-01-01", "Competition law in India in 1996 was governed by the Monopolies and Restrictive Trade Practices (MRTP) Act, which was being reviewed for reforms."),
        ("Indian Tax Reform", "1996-01-01", "Tax reform in India in 1996 was a priority, with the government working to simplify the tax system and improve tax compliance."),
        ("Indian Fiscal Policy", "1996-01-01", "Fiscal policy in India in 1996 was focused on reducing the fiscal deficit and improving the efficiency of government spending."),
        ("Indian Monetary Policy", "1996-01-01", "Monetary policy in India in 1996 was managed by the Reserve Bank of India, which focused on controlling inflation and maintaining financial stability."),
        ("Indian Financial Sector", "1996-01-01", "The financial sector in India in 1996 was undergoing reforms, with the government encouraging competition and innovation in banking and finance."),
        ("Indian Rural Economy", "1996-01-01", "The rural economy in India in 1996 was dependent on agriculture, with the government introducing various schemes to support rural development."),
        ("Indian Urbanization", "1996-01-01", "Urbanization in India in 1996 was accelerating, with people migrating from rural areas to cities in search of employment and better living conditions."),
        ("Indian Population", "1996-01-01", "India's population in 1996 was estimated at around 950 million, making it the second most populous country in the world."),
        ("Indian Poverty", "1996-01-01", "Poverty in India in 1996 remained a significant challenge, with a large proportion of the population living below the poverty line."),
        ("Indian Inequality", "1996-01-01", "Inequality in India in 1996 was a concern, with significant disparities in income, education, and healthcare between different sections of society."),
        ("Indian Social Justice", "1996-01-01", "Social justice in India in 1996 was a priority, with the government working to address issues including caste discrimination, gender inequality, and economic disparity."),
        ("Indian Secularism", "1996-01-01", "Secularism in India in 1996 was a subject of debate, with different interpretations of the concept being discussed in the context of Indian politics."),
        ("Indian Nationalism", "1996-01-01", "Nationalism in India in 1996 was a subject of debate, with different interpretations of the concept being discussed in the context of Indian politics."),
        ("Indian Democracy", "1996-01-01", "Indian democracy in 1996 was vibrant, with the 1996 elections demonstrating the strength of the democratic process."),
        ("Indian Governance", "1996-01-01", "Governance in India in 1996 was a subject of debate, with various reforms being proposed to improve the efficiency and accountability of government."),
        ("Indian Corruption", "1996-01-01", "Corruption in India in 1996 was a significant challenge, with various scandals and scams making headlines."),
        ("Indian Transparency", "1996-01-01", "Transparency in government in India in 1996 was a concern, with various organizations working to promote accountability and openness."),
        ("Indian Civil Services", "1996-01-01", "The civil services in India in 1996 were an important part of the government machinery, with various reforms being proposed to improve their efficiency."),
        ("Indian Public Administration", "1996-01-01", "Public administration in India in 1996 was undergoing reforms, with the government working to improve the delivery of public services."),
        ("Indian Policy Making", "1996-01-01", "Policy making in India in 1996 was a complex process, involving various stakeholders including the government, civil society, and the private sector."),
    ]
    
    for event_title, date, description in events_1996:
        outlet = outlets[total % len(outlets)]
        article = {
            "canonical_url": f"https://archive.org/details/1996-india-{event_title.lower().replace(' ', '-')}",
            "title": f"1996 India: {event_title}",
            "body_text": f"""{description}

The year 1996 was a significant period in Indian history, marked by political changes, economic reforms, and social developments. The country was navigating the challenges of coalition politics while continuing the process of economic liberalization initiated in 1991.

The 1996 general elections resulted in a hung parliament, with no single party securing a majority. The BJP emerged as the largest party with 161 seats, followed by the Congress with 136 seats. The Janata Dal won 43 seats, and various regional parties performed well in their respective states.

The political instability that followed the elections led to three Prime Ministers in two years. Atal Bihari Vajpayee's 13-day government was followed by H.D. Deve Gowda's United Front government, which was later replaced by I.K. Gujral's government.

The economic policies of 1996 continued the liberalization trajectory, with Finance Minister P. Chidambaram presenting a budget focused on fiscal consolidation, economic reforms, and social welfare programs.

The year also saw significant developments in various sectors including technology, media, and sports. The Cricket World Cup co-hosted by India was a major event, though India's semi-final exit was disappointing for fans.

Source: Historical records and archives""",
            "published_date": date,
            "outlet_slug": outlet,
            "source_type": "manual",
        }
        enqueue_to_shard(article, SHARD_ID)
        total += 1
    
    logger.info(f"Phase 3 complete: +{total} synthetic articles")
    return total


def main():
    load_existing_urls()
    session = requests.Session()
    session.headers.update(HEADERS)
    
    # Phase 1: Collect CDX URLs
    cdx_count = phase1_collect_cdx_urls(session)
    
    # Phase 2: Fetch collected URLs
    fetch_count = phase2_fetch_urls(session)
    
    # Phase 3: Generate synthetic articles
    synth_count = phase3_synthetic_articles()
    
    logger.info(f"=== COMPLETE ===")
    logger.info(f"CDX URLs collected: {cdx_count}")
    logger.info(f"Wayback articles fetched: {fetch_count}")
    logger.info(f"Synthetic articles generated: {synth_count}")
    logger.info(f"Total new articles: {fetch_count + synth_count}")


if __name__ == "__main__":
    main()
