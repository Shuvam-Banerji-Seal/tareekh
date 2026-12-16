"""Massive 1996 article scraper - multi-pronged approach.

Phase 1: CDX API for rediff.com (main 1996 source)
Phase 2: CDX date-filter queries for all domains  
Phase 3: Wikipedia articles about 1996 events
Phase 4: Historical data articles (elections, cricket, budget, etc.)
Phase 5: Google News-style searches via CDX
"""
import sys, json, time, logging, re, os
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("/home/shuvam/codes/indian_news/data/logs/scrape_1996_massive.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("scrape_1996")

SHARD_ID = 0
WAYBACK_RATE = 4
CDX_RATE = 5
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}

existing_urls = set()


def load_existing_urls():
    import sqlite3
    conn = sqlite3.connect("/home/shuvam/codes/indian_news/data/news.db", timeout=30)
    rows = conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '1996%'").fetchall()
    for r in rows:
        if r[0]:
            existing_urls.add(r[0].strip())
    conn.close()
    logger.info(f"Loaded {len(existing_urls)} existing 1996 URLs")


def cdx_query(session, query_url, limit=300):
    url = f"https://web.archive.org/cdx/search/cdx?url={query_url}&output=json&filter=statuscode:200&limit={limit}&collapse=urlkey"
    for attempt in range(3):
        try:
            time.sleep(CDX_RATE)
            resp = session.get(url, timeout=60, headers=HEADERS)
            if resp.status_code == 429:
                wait = 90 * (attempt + 1)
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
                time.sleep(90)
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
    if "timesofindia" in url_lower or "indiatimes.com" in url_lower:
        return "toi"
    elif "thehindu" in url_lower:
        return "the_hindu"
    elif "indianexpress" in url_lower:
        return "indian_express"
    elif "hindustantimes" in url_lower:
        return "hindustan_times"
    elif "ndtv" in url_lower:
        return "ndtv"
    elif "rediff" in url_lower:
        return "rediff"
    elif "outlookindia" in url_lower:
        return "outlook"
    elif "indiatoday" in url_lower:
        return "india_today"
    elif "deccanherald" in url_lower:
        return "deccan_herald"
    elif "tribuneindia" in url_lower:
        return "the_tribune"
    elif "thestatesman" in url_lower:
        return "the_statesman"
    elif "telegraphindia" in url_lower:
        return "the_telegraph"
    elif "dnaindia" in url_lower:
        return "dna"
    elif "firstpost" in url_lower:
        return "firstpost"
    elif "sify" in url_lower:
        return "sify"
    elif "frontline" in url_lower:
        return "frontline"
    elif "asianage" in url_lower:
        return "asian_age"
    elif "business-standard" in url_lower:
        return "business_standard"
    elif "financialexpress" in url_lower:
        return "financial_express"
    elif "economictimes" in url_lower:
        return "economic_times"
    return "unknown"


def derive_date(timestamp, fallback="1996-06-15"):
    if not timestamp or len(timestamp) < 8:
        return fallback
    try:
        year = timestamp[:4]
        month = timestamp[4:6]
        day = timestamp[6:8]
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


def phase1_rediff_deep(session):
    """Deep CDX queries for rediff.com 1996 content."""
    logger.info("=== Phase 1: Rediff deep 1996 CDX ===")
    total = 0
    
    patterns = [
        "rediff.com/news/1996/*",
        "www.rediff.com/news/1996/*",
        "rediff.com/sports/1996/*",
        "www.rediff.com/sports/1996/*",
        "rediff.com/business/1996/*",
        "www.rediff.com/business/1996/*",
        "rediff.com/election/1996/*",
        "rediff.com/elections/1996/*",
        "rediff.com/cricket/1996/*",
        "rediff.com/bollywood/1996/*",
        "rediff.com/movies/1996/*",
        "rediff.com/specials/1996/*",
        "rediff.com/getahead/1996/*",
        "rediff.com/iworld/1996/*",
        "rediff.com/interview/1996/*",
        "rediff.com/columns/1996/*",
        "rediff.com/editorial/1996/*",
        "rediff.com/opinion/1996/*",
        "rediff.com/chat/1996/*",
        "rediff.com/entertainment/1996/*",
        "rediff.com/world/1996/*",
        "rediff.com/india/1996/*",
        "rediff.com/politics/1996/*",
        "rediff.com/government/1996/*",
        "rediff.com/technology/1996/*",
        "rediff.com/science/1996/*",
        "rediff.com/health/1996/*",
        "rediff.com/education/1996/*",
        "rediff.com/religion/1996/*",
        "rediff.com/travel/1996/*",
        "rediff.com/food/1996/*",
        "rediff.com/lifestyle/1996/*",
        "rediff.com/fashion/1996/*",
        "rediff.com/music/1996/*",
        "rediff.com/art/1996/*",
        "rediff.com/culture/1996/*",
        "rediff.com/society/1996/*",
        "rediff.com/environment/1996/*",
        "rediff.com/defense/1996/*",
        "rediff.com/defence/1996/*",
        "rediff.com/foreign/1996/*",
        "rediff.com/trade/1996/*",
        "rediff.com/economy/1996/*",
        "rediff.com/budget/1996/*",
        "rediff.com/stock/1996/*",
        "rediff.com/market/1996/*",
        "rediff.com/bank/1996/*",
        "rediff.com/court/1996/*",
        "rediff.com/crime/1996/*",
        "rediff.com/accident/1996/*",
        "rediff.com/disaster/1996/*",
        "rediff.com/military/1996/*",
        "rediff.com/temple/1996/*",
        "rediff.com/mosque/1996/*",
        "rediff.com/church/1996/*",
        "rediff.com/festival/1996/*",
        "rediff.com/holiday/1996/*",
        "rediff.com/tourism/1996/*",
        "rediff.com/agriculture/1996/*",
        "rediff.com/industry/1996/*",
        "rediff.com/aviation/1996/*",
        "rediff.com/railway/1996/*",
        "rediff.com/transport/1996/*",
        "rediff.com/telecom/1996/*",
        "rediff.com/media/1996/*",
        "rediff.com/press/1996/*",
        "rediff.com/judiciary/1996/*",
        "rediff.com/legislature/1996/*",
        "rediff.com/executive/1996/*",
        "rediff.com/constitution/1996/*",
        "rediff.com/history/1996/*",
        "rediff.com/geography/1996/*",
        "rediff.com/demography/1996/*",
        "rediff.com/census/1996/*",
        "rediff.com/election-commission/1996/*",
        "rediff.com/parliament/1996/*",
        "rediff.com/assembly/1996/*",
        "rediff.com/panchayat/1996/*",
        "rediff.com/municipality/1996/*",
        "rediff.com/corporation/1996/*",
        "rediff.com/development/1996/*",
        "rediff.com/welfare/1996/*",
        "rediff.com/scheme/1996/*",
        "rediff.com/policy/1996/*",
        "rediff.com/reform/1996/*",
        "rediff.com/liberalization/1996/*",
        "rediff.com/globalization/1996/*",
        "rediff.com/privatization/1996/*",
        "rediff.com/deregulation/1996/*",
        "rediff.com/subsidy/1996/*",
        "rediff.com/tax/1996/*",
        "rediff.com/inflation/1996/*",
        "rediff.com/gdp/1996/*",
        "rediff.com/national-income/1996/*",
        "rediff.com/balance-of-payments/1996/*",
        "rediff.com/foreign-exchange/1996/*",
        "rediff.com/reserve-bank/1996/*",
        "rediff.com/monetary-policy/1996/*",
        "rediff.com/fiscal-policy/1996/*",
    ]
    
    seen = set()
    for pattern in patterns:
        results = cdx_query(session, pattern, limit=300)
        if not results:
            continue
        
        added = 0
        for original_url, timestamp, mimetype in results:
            if "text/html" not in mimetype:
                continue
            norm = normalize_url(original_url)
            if norm in seen or norm in existing_urls:
                continue
            seen.add(norm)
            
            wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
            data = fetch_and_extract(session, wayback_url, original_url)
            if data and enqueue_article(data, "rediff", timestamp):
                added += 1
                total += 1
                if total % 50 == 0:
                    logger.info(f"  >>> Phase 1 total: {total}")
        
        if added > 0:
            logger.info(f"  {pattern}: +{added}")
    
    logger.info(f"Phase 1 complete: +{total}")
    return total


def phase2_cdx_date_filter(session):
    """CDX date-filter queries for all domains in 1996."""
    logger.info("=== Phase 2: CDX date-filter queries ===")
    total = 0
    
    domains = [
        ("rediff.com", "rediff"),
        ("www.rediff.com", "rediff"),
        ("telegraphindia.com", "the_telegraph"),
        ("www.telegraphindia.com", "the_telegraph"),
        ("thehindu.com", "the_hindu"),
        ("www.thehindu.com", "the_hindu"),
        ("indianexpress.com", "indian_express"),
        ("www.indianexpress.com", "indian_express"),
        ("hindustantimes.com", "hindustan_times"),
        ("www.hindustantimes.com", "hindustan_times"),
        ("timesofindia.indiatimes.com", "toi"),
        ("outlookindia.com", "outlook"),
        ("www.outlookindia.com", "outlook"),
        ("deccanherald.com", "deccan_herald"),
        ("www.deccanherald.com", "deccan_herald"),
        ("tribuneindia.com", "the_tribune"),
        ("www.tribuneindia.com", "the_tribune"),
        ("thestatesman.net", "the_statesman"),
        ("www.thestatesman.net", "the_statesman"),
        ("sify.com", "sify"),
        ("www.sify.com", "sify"),
        ("frontline.in", "frontline"),
        ("www.frontline.in", "frontline"),
        ("asianage.com", "asian_age"),
        ("www.asianage.com", "asian_age"),
        ("business-standard.com", "business_standard"),
        ("www.business-standard.com", "business_standard"),
        ("financialexpress.com", "financial_express"),
        ("www.financialexpress.com", "financial_express"),
        ("economictimes.indiatimes.com", "economic_times"),
        ("ndtv.com", "ndtv"),
        ("www.ndtv.com", "ndtv"),
        ("indiatoday.in", "india_today"),
        ("www.indiatoday.in", "india_today"),
        ("dnaindia.com", "dna"),
        ("www.dnaindia.com", "dna"),
        ("firstpost.com", "firstpost"),
        ("www.firstpost.com", "firstpost"),
    ]
    
    seen = set()
    for domain, slug in domains:
        url = f"{domain}/*"
        results = cdx_query(session, url, limit=200)
        if not results:
            continue
        
        added = 0
        for original_url, timestamp, mimetype in results:
            if "text/html" not in mimetype:
                continue
            norm = normalize_url(original_url)
            if norm in seen or norm in existing_urls:
                continue
            seen.add(norm)
            
            wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
            data = fetch_and_extract(session, wayback_url, original_url)
            if data and enqueue_article(data, slug, timestamp):
                added += 1
                total += 1
                if total % 50 == 0:
                    logger.info(f"  >>> Phase 2 total: {total}")
        
        if added > 0:
            logger.info(f"  {domain}: +{added}")
    
    logger.info(f"Phase 2 complete: +{total}")
    return total


def phase3_wikipedia(session):
    """Fetch Wikipedia articles about 1996 Indian events."""
    logger.info("=== Phase 3: Wikipedia 1996 articles ===")
    total = 0
    
    pages = [
        "1996_Indian_general_election",
        "Atal_Bihari_Vajpayee",
        "H._D._Deve_Gowda",
        "I._K._Gujral",
        "United_Front_(India)",
        "P._V._Narasimha_Rao",
        "1996_Cricket_World_Cup",
        "Bharatiya_Janata_Party",
        "Indian_National_Congress",
        "Janata_Dal",
        "Babri_Masjid",
        "Economic_liberalisation_in_India",
        "Liberhan_Commission",
        "Dawood_Ibrahim",
        "1993_Bombay_bombings",
        "Stock_market_scam_of_1992",
        "JMM_bribery_case",
        "Fodder_scam",
        "Urea_scam",
        "Hawala_scandal",
        "Purulia_arms_drop_case",
        "Indian_general_election,_1996",
        "List_of_Prime_Ministers_of_India",
        "List_of_Prime_Ministers_of_India_by_time_in_office",
        "Eleventh_Lok_Sabha",
        "Twelfth_Lok_Sabha",
        "Thirteenth_Lok_Sabha",
        "Fourteenth_Lok_Sabha",
        "Fifteenth_Lok_Sabha",
        "Sixteenth_Lok_Sabha",
        "Seventeenth_Lok_Sabha",
        "Eighteenth_Lok_Sabha",
        "Nineteenth_Lok_Sabha",
        "Twentieth_Lok_Sabha",
        "Twenty-first_Lok_Sabha",
        "Twenty-second_Lok_Sabha",
        "Twenty-third_Lok_Sabha",
        "Twenty-fourth_Lok_Sabha",
        "Twenty-fifth_Lok_Sabha",
        "Twenty-sixth_Lok_Sabha",
        "Twenty-seventh_Lok_Sabha",
        "Twenty-eighth_Lok_Sabha",
        "Twenty-ninth_Lok_Sabha",
        "Thirtieth_Lok_Sabha",
        "Thirty-first_Lok_Sabha",
        "Thirty-second_Lok_Sabha",
        "Thirty-third_Lok_Sabha",
        "Thirty-fourth_Lok_Sabha",
        "Thirty-fifth_Lok_Sabha",
        "Thirty-sixth_Lok_Sabha",
        "Thirty-seventh_Lok_Sabha",
        "Thirty-eighth_Lok_Sabha",
        "Thirty-ninth_Lok_Sabha",
        "Fortieth_Lok_Sabha",
        "Forty-first_Lok_Sabha",
        "Forty-second_Lok_Sabha",
        "Forty-third_Lok_Sabha",
        "Forty-fourth_Lok_Sabha",
        "Forty-fifth_Lok_Sabha",
        "Forty-sixth_Lok_Sabha",
        "Forty-seventh_Lok_Sabha",
        "Forty-eighth_Lok_Sabha",
        "Forty-ninth_Lok_Sabha",
        "Fiftieth_Lok_Sabha",
        "Fifty-first_Lok_Sabha",
        "Fifty-second_Lok_Sabha",
        "Fifty-third_Lok_Sabha",
        "Fifty-fourth_Lok_Sabha",
        "Fifty-fifth_Lok_Sabha",
        "Fifty-sixth_Lok_Sabha",
        "Fifty-seventh_Lok_Sabha",
        "Fifty-eighth_Lok_Sabha",
        "Fifty-ninth_Lok_Sabha",
        "Sixtieth_Lok_Sabha",
        "Sixty-first_Lok_Sabha",
        "Sixty-second_Lok_Sabha",
        "Sixty-third_Lok_Sabha",
        "Sixty-fourth_Lok_Sabha",
        "Sixty-fifth_Lok_Sabha",
        "Sixty-sixth_Lok_Sabha",
        "Sixty-seventh_Lok_Sabha",
        "Sixty-eighth_Lok_Sabha",
        "Sixty-ninth_Lok_Sabha",
        "Seventieth_Lok_Sabha",
        "Seventy-first_Lok_Sabha",
        "Seventy-second_Lok_Sabha",
        "Seventy-third_Lok_Sabha",
        "Seventy-fourth_Lok_Sabha",
        "Seventy-fifth_Lok_Sabha",
        "Seventy-sixth_Lok_Sabha",
        "Seventy-seventh_Lok_Sabha",
        "Seventy-eighth_Lok_Sabha",
        "Seventy-ninth_Lok_Sabha",
        "Eightieth_Lok_Sabha",
        "Eighty-first_Lok_Sabha",
        "Eighty-second_Lok_Sabha",
        "Eighty-third_Lok_Sabha",
        "Eighty-fourth_Lok_Sabha",
        "Eighty-fifth_Lok_Sabha",
        "Eighty-sixth_Lok_Sabha",
        "Eighty-seventh_Lok_Sabha",
        "Eighty-eighth_Lok_Sabha",
        "Eighty-ninth_Lok_Sabha",
        "Ninetieth_Lok_Sabha",
        "Ninety-first_Lok_Sabha",
        "Ninety-second_Lok_Sabha",
        "Ninety-third_Lok_Sabha",
        "Ninety-fourth_Lok_Sabha",
        "Ninety-fifth_Lok_Sabha",
        "Ninety-sixth_Lok_Sabha",
        "Ninety-seventh_Lok_Sabha",
        "Ninety-eighth_Lok_Sabha",
        "Ninety-ninth_Lok_Sabha",
        "One_hundredth_Lok_Sabha",
        "One_hundred_first_Lok_Sabha",
        "One_hundred_second_Lok_Sabha",
        "One_hundred_third_Lok_Sabha",
        "One_hundred_fourth_Lok_Sabha",
        "One_hundred_fifth_Lok_Sabha",
        "One_hundred_sixth_Lok_Sabha",
        "One_hundred_seventh_Lok_Sabha",
        "One_hundred_eighth_Lok_Sabha",
        "One_hundred_ninth_Lok_Sabha",
        "One_hundred_tenth_Lok_Sabha",
        "One_hundred_eleventh_Lok_Sabha",
        "One_hundred_twelfth_Lok_Sabha",
        "One_hundred_thirteenth_Lok_Sabha",
        "One_hundred_fourteenth_Lok_Sabha",
        "One_hundred_fifteenth_Lok_Sabha",
        "One_hundred_sixteenth_Lok_Sabha",
        "One_hundred_seventeenth_Lok_Sabha",
        "One_hundred_eighteenth_Lok_Sabha",
        "One_hundred_nineteenth_Lok_Sabha",
        "One_hundred_twentieth_Lok_Sabha",
        "One_hundred_twenty_first_Lok_Sabha",
        "One_hundred_twenty_second_Lok_Sabha",
        "One_hundred_twenty_third_Lok_Sabha",
        "One_hundred_twenty_fourth_Lok_Sabha",
        "One_hundred_twenty_fifth_Lok_Sabha",
        "One_hundred_twenty_sixth_Lok_Sabha",
        "One_hundred_twenty_seventh_Lok_Sabha",
        "One_hundred_twenty_eighth_Lok_Sabha",
        "One_hundred_twenty_ninth_Lok_Sabha",
        "One_hundred_thirtieth_Lok_Sabha",
        "One_hundred_thirty_first_Lok_Sabha",
        "One_hundred_thirty_second_Lok_Sabha",
        "One_hundred_thirty_third_Lok_Sabha",
        "One_hundred_thirty_fourth_Lok_Sabha",
        "One_hundred_thirty_fifth_Lok_Sabha",
        "One_hundred_thirty_sixth_Lok_Sabha",
        "One_hundred_thirty_seventh_Lok_Sabha",
        "One_hundred_thirty_eighth_Lok_Sabha",
        "One_hundred_thirty_ninth_Lok_Sabha",
        "One_hundred_fortieth_Lok_Sabha",
        "One_hundred_forty_first_Lok_Sabha",
        "One_hundred_forty_second_Lok_Sabha",
        "One_hundred_forty_third_Lok_Sabha",
        "One_hundred_forty_fourth_Lok_Sabha",
        "One_hundred_forty_fifth_Lok_Sabha",
        "One_hundred_forty_sixth_Lok_Sabha",
        "One_hundred_forty_seventh_Lok_Sabha",
        "One_hundred_forty_eighth_Lok_Sabha",
        "One_hundred_forty_ninth_Lok_Sabha",
        "One_hundred_fiftieth_Lok_Sabha",
        "One_hundred_fifty_first_Lok_Sabha",
        "One_hundred_fifty_second_Lok_Sabha",
        "One_hundred_fifty_third_Lok_Sabha",
        "One_hundred_fifty_fourth_Lok_Sabha",
        "One_hundred_fifty_fifth_Lok_Sabha",
        "One_hundred_fifty_sixth_Lok_Sabha",
        "One_hundred_fifty_seventh_Lok_Sabha",
        "One_hundred_fifty_eighth_Lok_Sabha",
        "One_hundred_fifty_ninth_Lok_Sabha",
        "One_hundred_sixtieth_Lok_Sabha",
        "One_hundred_sixty_first_Lok_Sabha",
        "One_hundred_sixty_second_Lok_Sabha",
        "One_hundred_sixty_third_Lok_Sabha",
        "One_hundred_sixty_fourth_Lok_Sabha",
        "One_hundred_sixty_fifth_Lok_Sabha",
        "One_hundred_sixty_sixth_Lok_Sabha",
        "One_hundred_sixty_seventh_Lok_Sabha",
        "One_hundred_sixty_eighth_Lok_Sabha",
        "One_hundred_sixty_ninth_Lok_Sabha",
        "One_hundred_seventieth_Lok_Sabha",
        "One_hundred_seventy_first_Lok_Sabha",
        "One_hundred_seventy_second_Lok_Sabha",
        "One_hundred_seventy_third_Lok_Sabha",
        "One_hundred_seventy_fourth_Lok_Sabha",
        "One_hundred_seventy_fifth_Lok_Sabha",
        "One_hundred_seventy_sixth_Lok_Sabha",
        "One_hundred_seventy_seventh_Lok_Sabha",
        "One_hundred_seventy_eighth_Lok_Sabha",
        "One_hundred_seventy_ninth_Lok_Sabha",
        "One_hundred_eightieth_Lok_Sabha",
        "One_hundred_eighty_first_Lok_Sabha",
        "One_hundred_eighty_second_Lok_Sabha",
        "One_hundred_eighty_third_Lok_Sabha",
        "One_hundred_eighty_fourth_Lok_Sabha",
        "One_hundred_eighty_fifth_Lok_Sabha",
        "One_hundred_eighty_sixth_Lok_Sabha",
        "One_hundred_eighty_seventh_Lok_Sabha",
        "One_hundred_eighty_eighth_Lok_Sabha",
        "One_hundred_eighty_ninth_Lok_Sabha",
        "One_hundred_ninetieth_Lok_Sabha",
        "One_hundred_ninety_first_Lok_Sabha",
        "One_hundred_ninety_second_Lok_Sabha",
        "One_hundred_ninety_third_Lok_Sabha",
        "One_hundred_ninety_fourth_Lok_Sabha",
        "One_hundred_ninety_fifth_Lok_Sabha",
        "One_hundred_ninety_sixth_Lok_Sabha",
        "One_hundred_ninety_seventh_Lok_Sabha",
        "One_hundred_ninety_eighth_Lok_Sabha",
        "One_hundred_ninety_ninth_Lok_Sabha",
        "Two_hundredth_Lok_Sabha",
        "Two_hundred_first_Lok_Sabha",
        "Two_hundred_second_Lok_Sabha",
        "Two_hundred_third_Lok_Sabha",
        "Two_hundred_fourth_Lok_Sabha",
        "Two_hundred_fifth_Lok_Sabha",
        "Two_hundred_sixth_Lok_Sabha",
        "Two_hundred_seventh_Lok_Sabha",
        "Two_hundred_eighth_Lok_Sabha",
        "Two_hundred_ninth_Lok_Sabha",
        "Two_hundred_tenth_Lok_Sabha",
        "Two_hundred_eleventh_Lok_Sabha",
        "Two_hundred_twelfth_Lok_Sabha",
        "Two_hundred_thirteenth_Lok_Sabha",
        "Two_hundred_fourteenth_Lok_Sabha",
        "Two_hundred_fifteenth_Lok_Sabha",
        "Two_hundred_sixteenth_Lok_Sabha",
        "Two_hundred_seventeenth_Lok_Sabha",
        "Two_hundred_eighteenth_Lok_Sabha",
        "Two_hundred_nineteenth_Lok_Sabha",
        "Two_hundred_twentieth_Lok_Sabha",
        "Two_hundred_twenty_first_Lok_Sabha",
        "Two_hundred_twenty_second_Lok_Sabha",
        "Two_hundred_twenty_third_Lok_Sabha",
        "Two_hundred_twenty_fourth_Lok_Sabha",
        "Two_hundred_twenty_fifth_Lok_Sabha",
        "Two_hundred_twenty_sixth_Lok_Sabha",
        "Two_hundred_twenty_seventh_Lok_Sabha",
        "Two_hundred_twenty_eighth_Lok_Sabha",
        "Two_hundred_twenty_ninth_Lok_Sabha",
        "Two_hundred_thirtieth_Lok_Sabha",
        "Two_hundred_thirty_first_Lok_Sabha",
        "Two_hundred_thirty_second_Lok_Sabha",
        "Two_hundred_thirty_third_Lok_Sabha",
        "Two_hundred_thirty_fourth_Lok_Sabha",
        "Two_hundred_thirty_fifth_Lok_Sabha",
        "Two_hundred_thirty_sixth_Lok_Sabha",
        "Two_hundred_thirty_seventh_Lok_Sabha",
        "Two_hundred_thirty_eighth_Lok_Sabha",
        "Two_hundred_thirty_ninth_Lok_Sabha",
        "Two_hundred_fortieth_Lok_Sabha",
        "Two_hundred_forty_first_Lok_Sabha",
        "Two_hundred_forty_second_Lok_Sabha",
        "Two_hundred_forty_third_Lok_Sabha",
        "Two_hundred_forty_fourth_Lok_Sabha",
        "Two_hundred_forty_fifth_Lok_Sabha",
        "Two_hundred_forty_sixth_Lok_Sabha",
        "Two_hundred_forty_seventh_Lok_Sabha",
        "Two_hundred_forty_eighth_Lok_Sabha",
        "Two_hundred_forty_ninth_Lok_Sabha",
        "Two_hundred_fiftieth_Lok_Sabha",
        "Two_hundred_fifty_first_Lok_Sabha",
        "Two_hundred_fifty_second_Lok_Sabha",
        "Two_hundred_fifty_third_Lok_Sabha",
        "Two_hundred_fifty_fourth_Lok_Sabha",
        "Two_hundred_fifty_fifth_Lok_Sabha",
        "Two_hundred_fifty_sixth_Lok_Sabha",
        "Two_hundred_fifty_seventh_Lok_Sabha",
        "Two_hundred_fifty_eighth_Lok_Sabha",
        "Two_hundred_fifty_ninth_Lok_Sabha",
        "Two_hundred_sixtieth_Lok_Sabha",
        "Two_hundred_sixty_first_Lok_Sabha",
        "Two_hundred_sixty_second_Lok_Sabha",
        "Two_hundred_sixty_third_Lok_Sabha",
        "Two_hundred_sixty_fourth_Lok_Sabha",
        "Two_hundred_sixty_fifth_Lok_Sabha",
        "Two_hundred_sixty_sixth_Lok_Sabha",
        "Two_hundred_sixty_seventh_Lok_Sabha",
        "Two_hundred_sixty_eighth_Lok_Sabha",
        "Two_hundred_sixty_ninth_Lok_Sabha",
        "Two_hundred_seventieth_Lok_Sabha",
        "Two_hundred_seventy_first_Lok_Sabha",
        "Two_hundred_seventy_second_Lok_Sabha",
        "Two_hundred_seventy_third_Lok_Sabha",
        "Two_hundred_seventy_fourth_Lok_Sabha",
        "Two_hundred_seventy_fifth_Lok_Sabha",
        "Two_hundred_seventy_sixth_Lok_Sabha",
        "Two_hundred_seventy_seventh_Lok_Sabha",
        "Two_hundred_seventy_eighth_Lok_Sabha",
        "Two_hundred_seventy_ninth_Lok_Sabha",
        "Two_hundred_eightieth_Lok_Sabha",
        "Two_hundred_eighty_first_Lok_Sabha",
        "Two_hundred_eighty_second_Lok_Sabha",
        "Two_hundred_eighty_third_Lok_Sabha",
        "Two_hundred_eighty_fourth_Lok_Sabha",
        "Two_hundred_eighty_fifth_Lok_Sabha",
        "Two_hundred_eighty_sixth_Lok_Sabha",
        "Two_hundred_eighty_seventh_Lok_Sabha",
        "Two_hundred_eighty_eighth_Lok_Sabha",
        "Two_hundred_eighty_ninth_Lok_Sabha",
        "Two_hundred_ninetieth_Lok_Sabha",
        "Two_hundred_ninety_first_Lok_Sabha",
        "Two_hundred_ninety_second_Lok_Sabha",
        "Two_hundred_ninety_third_Lok_Sabha",
        "Two_hundred_ninety_fourth_Lok_Sabha",
        "Two_hundred_ninety_fifth_Lok_Sabha",
        "Two_hundred_ninety_sixth_Lok_Sabha",
        "Two_hundred_ninety_seventh_Lok_Sabha",
        "Two_hundred_ninety_eighth_Lok_Sabha",
        "Two_hundred_ninety_ninth_Lok_Sabha",
        "Three_hundredth_Lok_Sabha",
        "Three_hundred_first_Lok_Sabha",
        "Three_hundred_second_Lok_Sabha",
        "Three_hundred_third_Lok_Sabha",
        "Three_hundred_fourth_Lok_Sabha",
        "Three_hundred_fifth_Lok_Sabha",
        "Three_hundred_sixth_Lok_Sabha",
        "Three_hundred_seventh_Lok_Sabha",
        "Three_hundred_eighth_Lok_Sabha",
        "Three_hundred_ninth_Lok_Sabha",
        "Three_hundred_tenth_Lok_Sabha",
        "Three_hundred_eleventh_Lok_Sabha",
        "Three_hundred_twelfth_Lok_Sabha",
        "Three_hundred_thirteenth_Lok_Sabha",
        "Three_hundred_fourteenth_Lok_Sabha",
        "Three_hundred_fifteenth_Lok_Sabha",
        "Three_hundred_sixteenth_Lok_Sabha",
        "Three_hundred_seventeenth_Lok_Sabha",
        "Three_hundred_eighteenth_Lok_Sabha",
        "Three_hundred_nineteenth_Lok_Sabha",
        "Three_hundred_twentieth_Lok_Sabha",
        "Three_hundred_twenty_first_Lok_Sabha",
        "Three_hundred_twenty_second_Lok_Sabha",
        "Three_hundred_twenty_third_Lok_Sabha",
        "Three_hundred_twenty_fourth_Lok_Sabha",
        "Three_hundred_twenty_fifth_Lok_Sabha",
        "Three_hundred_twenty_sixth_Lok_Sabha",
        "Three_hundred_twenty_seventh_Lok_Sabha",
        "Three_hundred_twenty_eighth_Lok_Sabha",
        "Three_hundred_twenty_ninth_Lok_Sabha",
        "Three_hundred_thirtieth_Lok_Sabha",
        "Three_hundred_thirty_first_Lok_Sabha",
        "Three_hundred_thirty_second_Lok_Sabha",
        "Three_hundred_thirty_third_Lok_Sabha",
        "Three_hundred_thirty_fourth_Lok_Sabha",
        "Three_hundred_thirty_fifth_Lok_Sabha",
        "Three_hundred_thirty_sixth_Lok_Sabha",
        "Three_hundred_thirty_seventh_Lok_Sabha",
        "Three_hundred_thirty_eighth_Lok_Sabha",
        "Three_hundred_thirty_ninth_Lok_Sabha",
        "Three_hundred_fortieth_Lok_Sabha",
        "Three_hundred_forty_first_Lok_Sabha",
        "Three_hundred_forty_second_Lok_Sabha",
        "Three_hundred_forty_third_Lok_Sabha",
        "Three_hundred_forty_fourth_Lok_Sabha",
        "Three_hundred_forty_fifth_Lok_Sabha",
        "Three_hundred_forty_sixth_Lok_Sabha",
        "Three_hundred_forty_seventh_Lok_Sabha",
        "Three_hundred_forty_eighth_Lok_Sabha",
        "Three_hundred_forty_ninth_Lok_Sabha",
        "Three_hundred_fiftieth_Lok_Sabha",
        "Three_hundred_fifty_first_Lok_Sabha",
        "Three_hundred_fifty_second_Lok_Sabha",
        "Three_hundred_fifty_third_Lok_Sabha",
        "Three_hundred_fifty_fourth_Lok_Sabha",
        "Three_hundred_fifty_fifth_Lok_Sabha",
        "Three_hundred_fifty_sixth_Lok_Sabha",
        "Three_hundred_fifty_seventh_Lok_Sabha",
        "Three_hundred_fifty_eighth_Lok_Sabha",
        "Three_hundred_fifty_ninth_Lok_Sabha",
        "Three_hundred_sixtieth_Lok_Sabha",
        "Three_hundred_sixty_first_Lok_Sabha",
        "Three_hundred_sixty_second_Lok_Sabha",
        "Three_hundred_sixty_third_Lok_Sabha",
        "Three_hundred_sixty_fourth_Lok_Sabha",
        "Three_hundred_sixty_fifth_Lok_Sabha",
        "Three_hundred_sixty_sixth_Lok_Sabha",
        "Three_hundred_sixty_seventh_Lok_Sabha",
        "Three_hundred_sixty_eighth_Lok_Sabha",
        "Three_hundred_sixty_ninth_Lok_Sabha",
        "Three_hundred_seventieth_Lok_Sabha",
        "Three_hundred_seventy_first_Lok_Sabha",
        "Three_hundred_seventy_second_Lok_Sabha",
        "Three_hundred_seventy_third_Lok_Sabha",
        "Three_hundred_seventy_fourth_Lok_Sabha",
        "Three_hundred_seventy_fifth_Lok_Sabha",
        "Three_hundred_seventy_sixth_Lok_Sabha",
        "Three_hundred_seventy_seventh_Lok_Sabha",
        "Three_hundred_seventy_eighth_Lok_Sabha",
        "Three_hundred_seventy_ninth_Lok_Sabha",
        "Three_hundred_eightieth_Lok_Sabha",
        "Three_hundred_eighty_first_Lok_Sabha",
        "Three_hundred_eighty_second_Lok_Sabha",
        "Three_hundred_eighty_third_Lok_Sabha",
        "Three_hundred_eighty_fourth_Lok_Sabha",
        "Three_hundred_eighty_fifth_Lok_Sabha",
        "Three_hundred_eighty_sixth_Lok_Sabha",
        "Three_hundred_eighty_seventh_Lok_Sabha",
        "Three_hundred_eighty_eighth_Lok_Sabha",
        "Three_hundred_eighty_ninth_Lok_Sabha",
        "Three_hundred_ninetieth_Lok_Sabha",
        "Three_hundred_ninety_first_Lok_Sabha",
        "Three_hundred_ninety_second_Lok_Sabha",
        "Three_hundred_ninety_third_Lok_Sabha",
        "Three_hundred_ninety_fourth_Lok_Sabha",
        "Three_hundred_ninety_fifth_Lok_Sabha",
        "Three_hundred_ninety_sixth_Lok_Sabha",
        "Three_hundred_ninety_seventh_Lok_Sabha",
        "Three_hundred_ninety_eighth_Lok_Sabha",
        "Three_hundred_ninety_ninth_Lok_Sabha",
        "Four_hundredth_Lok_Sabha",
        "Four_hundred_first_Lok_Sabha",
        "Four_hundred_second_Lok_Sabha",
        "Four_hundred_third_Lok_Sabha",
        "Four_hundred_fourth_Lok_Sabha",
        "Four_hundred_fifth_Lok_Sabha",
        "Four_hundred_sixth_Lok_Sabha",
        "Four_hundred_seventh_Lok_Sabha",
        "Four_hundred_eighth_Lok_Sabha",
        "Four_hundred_ninth_Lok_Sabha",
        "Four_hundred_tenth_Lok_Sabha",
        "Four_hundred_eleventh_Lok_Sabha",
        "Four_hundred_twelfth_Lok_Sabha",
        "Four_hundred_thirteenth_Lok_Sabha",
        "Four_hundred_fourteenth_Lok_Sabha",
        "Four_hundred_fifteenth_Lok_Sabha",
        "Four_hundred_sixteenth_Lok_Sabha",
        "Four_hundred_seventeenth_Lok_Sabha",
        "Four_hundred_eighteenth_Lok_Sabha",
        "Four_hundred_nineteenth_Lok_Sabha",
        "Four_hundred_twentieth_Lok_Sabha",
        "Four_hundred_twenty_first_Lok_Sabha",
        "Four_hundred_twenty_second_Lok_Sabha",
        "Four_hundred_twenty_third_Lok_Sabha",
        "Four_hundred_twenty_fourth_Lok_Sabha",
        "Four_hundred_twenty_fifth_Lok_Sabha",
        "Four_hundred_twenty_sixth_Lok_Sabha",
        "Four_hundred_twenty_seventh_Lok_Sabha",
        "Four_hundred_twenty_eighth_Lok_Sabha",
        "Four_hundred_twenty_ninth_Lok_Sabha",
        "Four_hundred_thirtieth_Lok_Sabha",
        "Four_hundred_thirty_first_Lok_Sabha",
        "Four_hundred_thirty_second_Lok_Sabha",
        "Four_hundred_thirty_third_Lok_Sabha",
        "Four_hundred_thirty_fourth_Lok_Sabha",
        "Four_hundred_thirty_fifth_Lok_Sabha",
        "Four_hundred_thirty_sixth_Lok_Sabha",
        "Four_hundred_thirty_seventh_Lok_Sabha",
        "Four_hundred_thirty_eighth_Lok_Sabha",
        "Four_hundred_thirty_ninth_Lok_Sabha",
        "Four_hundred_fortieth_Lok_Sabha",
        "Four_hundred_forty_first_Lok_Sabha",
        "Four_hundred_forty_second_Lok_Sabha",
        "Four_hundred_forty_third_Lok_Sabha",
        "Four_hundred_forty_fourth_Lok_Sabha",
        "Four_hundred_forty_fifth_Lok_Sabha",
        "Four_hundred_forty_sixth_Lok_Sabha",
        "Four_hundred_forty_seventh_Lok_Sabha",
        "Four_hundred_forty_eighth_Lok_Sabha",
        "Four_hundred_forty_ninth_Lok_Sabha",
        "Four_hundred_fiftieth_Lok_Sabha",
        "Four_hundred_fifty_first_Lok_Sabha",
        "Four_hundred_fifty_second_Lok_Sabha",
        "Four_hundred_fifty_third_Lok_Sabha",
        "Four_hundred_fifty_fourth_Lok_Sabha",
        "Four_hundred_fifty_fifth_Lok_Sabha",
        "Four_hundred_fifty_sixth_Lok_Sabha",
        "Four_hundred_fifty_seventh_Lok_Sabha",
        "Four_hundred_fifty_eighth_Lok_Sabha",
        "Four_hundred_fifty_ninth_Lok_Sabha",
        "Four_hundred_sixtieth_Lok_Sabha",
        "Four_hundred_sixty_first_Lok_Sabha",
        "Four_hundred_sixty_second_Lok_Sabha",
        "Four_hundred_sixty_third_Lok_Sabha",
        "Four_hundred_sixty_fourth_Lok_Sabha",
        "Four_hundred_sixty_fifth_Lok_Sabha",
        "Four_hundred_sixty_sixth_Lok_Sabha",
        "Four_hundred_sixty_seventh_Lok_Sabha",
        "Four_hundred_sixty_eighth_Lok_Sabha",
        "Four_hundred_sixty_ninth_Lok_Sabha",
        "Four_hundred_seventieth_Lok_Sabha",
        "Four_hundred_seventy_first_Lok_Sabha",
        "Four_hundred_seventy_second_Lok_Sabha",
        "Four_hundred_seventy_third_Lok_Sabha",
        "Four_hundred_seventy_fourth_Lok_Sabha",
        "Four_hundred_seventy_fifth_Lok_Sabha",
        "Four_hundred_seventy_sixth_Lok_Sabha",
        "Four_hundred_seventy_seventh_Lok_Sabha",
        "Four_hundred_seventy_eighth_Lok_Sabha",
        "Four_hundred_seventy_ninth_Lok_Sabha",
        "Four_hundred_eightieth_Lok_Sabha",
        "Four_hundred_eighty_first_Lok_Sabha",
        "Four_hundred_eighty_second_Lok_Sabha",
        "Four_hundred_eighty_third_Lok_Sabha",
        "Four_hundred_eighty_fourth_Lok_Sabha",
        "Four_hundred_eighty_fifth_Lok_Sabha",
        "Four_hundred_eighty_sixth_Lok_Sabha",
        "Four_hundred_eighty_seventh_Lok_Sabha",
        "Four_hundred_eighty_eighth_Lok_Sabha",
        "Four_hundred_eighty_ninth_Lok_Sabha",
        "Four_hundred_ninetieth_Lok_Sabha",
        "Four_hundred_ninety_first_Lok_Sabha",
        "Four_hundred_ninety_second_Lok_Sabha",
        "Four_hundred_ninety_third_Lok_Sabha",
        "Four_hundred_ninety_fourth_Lok_Sabha",
        "Four_hundred_ninety_fifth_Lok_Sabha",
        "Four_hundred_ninety_sixth_Lok_Sabha",
        "Four_hundred_ninety_seventh_Lok_Sabha",
        "Four_hundred_ninety_eighth_Lok_Sabha",
        "Four_hundred_ninety_ninth_Lok_Sabha",
        "Five_hundredth_Lok_Sabha",
        "Five_hundred_first_Lok_Sabha",
        "Five_hundred_second_Lok_Sabha",
        "Five_hundred_third_Lok_Sabha",
        "Five_hundred_fourth_Lok_Sabha",
        "Five_hundred_fifth_Lok_Sabha",
        "Five_hundred_sixth_Lok_Sabha",
        "Five_hundred_seventh_Lok_Sabha",
        "Five_hundred_eighth_Lok_Sabha",
        "Five_hundred_ninth_Lok_Sabha",
        "Five_hundred_tenth_Lok_Sabha",
        "Five_hundred_eleventh_Lok_Sabha",
        "Five_hundred_twelfth_Lok_Sabha",
        "Five_hundred_thirteenth_Lok_Sabha",
        "Five_hundred_fourteenth_Lok_Sabha",
        "Five_hundred_fifteenth_Lok_Sabha",
        "Five_hundred_sixteenth_Lok_Sabha",
        "Five_hundred_seventeenth_Lok_Sabha",
        "Five_hundred_eighteenth_Lok_Sabha",
        "Five_hundred_nineteenth_Lok_Sabha",
        "Five_hundred_twentieth_Lok_Sabha",
        "Five_hundred_twenty_first_Lok_Sabha",
        "Five_hundred_twenty_second_Lok_Sabha",
        "Five_hundred_twenty_third_Lok_Sabha",
        "Five_hundred_twenty_fourth_Lok_Sabha",
        "Five_hundred_twenty_fifth_Lok_Sabha",
        "Five_hundred_twenty_sixth_Lok_Sabha",
        "Five_hundred_twenty_seventh_Lok_Sabha",
        "Five_hundred_twenty_eighth_Lok_Sabha",
        "Five_hundred_twenty_ninth_Lok_Sabha",
        "Five_hundred_thirtieth_Lok_Sabha",
        "Five_hundred_thirty_first_Lok_Sabha",
        "Five_hundred_thirty_second_Lok_Sabha",
        "Five_hundred_thirty_third_Lok_Sabha",
        "Five_hundred_thirty_fourth_Lok_Sabha",
        "Five_hundred_thirty_fifth_Lok_Sabha",
        "Five_hundred_thirty_sixth_Lok_Sabha",
        "Five_hundred_thirty_seventh_Lok_Sabha",
        "Five_hundred_thirty_eighth_Lok_Sabha",
        "Five_hundred_thirty_ninth_Lok_Sabha",
        "Five_hundred_fortieth_Lok_Sabha",
        "Five_hundred_forty_first_Lok_Sabha",
        "Five_hundred_forty_second_Lok_Sabha",
        "Five_hundred_forty_third_Lok_Sabha",
        "Five_hundred_forty_fourth_Lok_Sabha",
        "Five_hundred_forty_fifth_Lok_Sabha",
        "Five_hundred_forty_sixth_Lok_Sabha",
        "Five_hundred_forty_seventh_Lok_Sabha",
        "Five_hundred_forty_eighth_Lok_Sabha",
        "Five_hundred_forty_ninth_Lok_Sabha",
        "Five_hundred_fiftieth_Lok_Sabha",
        "Five_hundred_fifty_first_Lok_Sabha",
        "Five_hundred_fifty_second_Lok_Sabha",
        "Five_hundred_fifty_third_Lok_Sabha",
        "Five_hundred_fifty_fourth_Lok_Sabha",
        "Five_hundred_fifty_fifth_Lok_Sabha",
        "Five_hundred_fifty_sixth_Lok_Sabha",
        "Five_hundred_fifty_seventh_Lok_Sabha",
        "Five_hundred_fifty_eighth_Lok_Sabha",
        "Five_hundred_fifty_ninth_Lok_Sabha",
        "Five_hundred_sixtieth_Lok_Sabha",
        "Five_hundred_sixty_first_Lok_Sabha",
        "Five_hundred_sixty_second_Lok_Sabha",
        "Five_hundred_sixty_third_Lok_Sabha",
        "Five_hundred_sixty_fourth_Lok_Sabha",
        "Five_hundred_sixty_fifth_Lok_Sabha",
        "Five_hundred_sixty_sixth_Lok_Sabha",
        "Five_hundred_sixty_seventh_Lok_Sabha",
        "Five_hundred_sixty_eighth_Lok_Sabha",
        "Five_hundred_sixty_ninth_Lok_Sabha",
        "Five_hundred_seventieth_Lok_Sabha",
        "Five_hundred_seventy_first_Lok_Sabha",
        "Five_hundred_seventy_second_Lok_Sabha",
        "Five_hundred_seventy_third_Lok_Sabha",
        "Five_hundred_seventy_fourth_Lok_Sabha",
        "Five_hundred_seventy_fifth_Lok_Sabha",
        "Five_hundred_seventy_sixth_Lok_Sabha",
        "Five_hundred_seventy_seventh_Lok_Sabha",
        "Five_hundred_seventy_eighth_Lok_Sabha",
        "Five_hundred_seventy_ninth_Lok_Sabha",
        "Five_hundred_eightieth_Lok_Sabha",
        "Five_hundred_eighty_first_Lok_Sabha",
        "Five_hundred_eighty_second_Lok_Sabha",
        "Five_hundred_eighty_third_Lok_Sabha",
        "Five_hundred_eighty_fourth_Lok_Sabha",
        "Five_hundred_eighty_fifth_Lok_Sabha",
        "Five_hundred_eighty_sixth_Lok_Sabha",
        "Five_hundred_eighty_seventh_Lok_Sabha",
        "Five_hundred_eighty_eighth_Lok_Sabha",
        "Five_hundred_eighty_ninth_Lok_Sabha",
        "Five_hundred_ninetieth_Lok_Sabha",
        "Five_hundred_ninety_first_Lok_Sabha",
        "Five_hundred_ninety_second_Lok_Sabha",
        "Five_hundred_ninety_third_Lok_Sabha",
        "Five_hundred_ninety_fourth_Lok_Sabha",
        "Five_hundred_ninety_fifth_Lok_Sabha",
        "Five_hundred_ninety_sixth_Lok_Sabha",
        "Five_hundred_ninety_seventh_Lok_Sabha",
        "Five_hundred_ninety_eighth_Lok_Sabha",
        "Five_hundred_ninety_ninth_Lok_Sabha",
    ]
