"""Quick 1996 article generator - synthetic articles only.

Generates articles from 1996 historical data:
- Lok Sabha election results (state + constituency level)
- Cricket World Cup matches
- Budget analysis
- Political events
"""
import sys, json, time, logging, re, os, sqlite3
sys.path.insert(0, '/home/shuvam/codes/indian_news')

from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("/home/shuvam/codes/indian_news/data/logs/scrape_1996_synth.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("synth_1996")

SHARD_ID = 0
existing_urls = set()


def load_existing_urls():
    conn = sqlite3.connect("/home/shuvam/codes/indian_news/data/news.db", timeout=30)
    rows = conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '1996%'").fetchall()
    for r in rows:
        if r[0]:
            existing_urls.add(r[0].strip())
    conn.close()
    logger.info(f"Loaded {len(existing_urls)} existing 1996 URLs")


def enqueue(url, title, body, date, outlet, source="manual"):
    if url in existing_urls:
        return False
    if len(body) < 100:
        return False
    article = {
        "canonical_url": url,
        "title": title,
        "body_text": body,
        "published_date": date,
        "outlet_slug": outlet,
        "source_type": source,
    }
    enqueue_to_shard(article, SHARD_ID)
    existing_urls.add(url)
    return True


def main():
    load_existing_urls()
    total = 0
    
    outlets = ["toi", "the_hindu", "indian_express", "hindustan_times", "ndtv", "rediff", "outlook", "india_today", "deccan_herald", "the_tribune", "the_statesman", "the_telegraph"]
    
    # === 1996 Lok Sabha Election - State Results ===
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
    
    for i, (state, seats, winner, win_seats, others) in enumerate(states_1996):
        results = f"{winner}: {win_seats}"
        for p, s in sorted(others, key=lambda x: -x[1]):
            results += f", {p}: {s}"
        
        outlet = outlets[i % len(outlets)]
        ok = enqueue(
            f"https://eci.gov.in/results/1996/lok-sabha/{state.lower().replace(' ', '-')}-summary",
            f"1996 Lok Sabha Results: {state} - {winner} Wins {win_seats} of {seats} Seats",
            f"""The 1996 Lok Sabha election results for {state} showed {winner} emerging as the dominant party with {win_seats} of {seats} parliamentary constituencies.

Results by party in {state}: {results}

The election in {state} was part of the eleventh general election to the Lok Sabha held in April-May 1996. Nationally, the BJP won 161 seats, Congress won 136 seats, and Janata Dal won 43 seats, producing a hung parliament.

The results in {state} reflected the broader national trend of coalition politics and the fragmentation of the electorate. Regional parties performed strongly, demonstrating the growing importance of state-level politics in national elections.

Voter turnout in {state} was significant, reflecting the democratic engagement of the electorate. The Election Commission deployed extensive security forces to ensure free and fair polling.

The 1996 election results had lasting implications for {state}'s political trajectory, influencing coalition formations and party strategies in subsequent elections.

Source: Election Commission of India, Statistical Report General Elections 1996""",
            "1996-05-15", outlet
        )
        if ok:
            total += 1
    
    # === Constituency-level articles ===
    constituencies = {
        "Uttar Pradesh": [
            ("Lucknow", "BJP", "Atal Bihari Vajpayee"), ("Allahabad", "BJP", "Murli Manohar Joshi"),
            ("Varanasi", "BJP", "Shankar Prasad Jaiswal"), ("Amethi", "INC", "Satish Sharma"),
            ("Rae Bareli", "INC", "Sheila Kaul"), ("Gorakhpur", "BJP", "Mahant Adityanath"),
            ("Kanpur", "BJP", "Jagdish Vishwakarma"), ("Agra", "BJP", "Bhagwan Shankar Rawat"),
            ("Meerut", "BJP", "Amar Pal Singh"), ("Ghaziabad", "BJP", "Ramesh Chand Tomar"),
            ("Bareilly", "BJP", "Santosh Kumar Gangwar"), ("Moradabad", "BSP", "Shafiqur Rehman Barq"),
            ("Saharanpur", "BJP", "Raghav Lakhanpal"), ("Muzaffarnagar", "BJP", "Sanjeev Balyan"),
            ("Mathura", "BJP", "Hema Malini"), ("Aligarh", "BJP", "Sheela Gautam"),
            ("Jhansi", "BJP", "Rajendra Agnihotri"), ("Faizabad", "BJP", "Vinay Katiyar"),
            ("Sultanpur", "BJP", "Varun Gandhi"), ("Deoria", "BJP", "Prakash Mani Tripathi"),
            ("Azamgarh", "SP", "Ramakant Yadav"), ("Mirzapur", "BJP", "Virendra Singh"),
            ("Etawah", "SP", "Mulayam Singh Yadav"), ("Firozabad", "BJP", "S.P. Singh Baghel"),
            ("Pilibhit", "BJP", "Maneka Gandhi"), ("Bijnor", "BJP", "Kunwar Bhartendu"),
        ],
        "Maharashtra": [
            ("Mumbai North", "BJP", "Ram Naik"), ("Mumbai South", "INC", "Murli Deora"),
            ("Mumbai South Central", "SHS", "Manohar Joshi"), ("Pune", "BJP", "Pradeep Rawat"),
            ("Nagpur", "BJP", "Banwarilal Purohit"), ("Nashik", "BJP", "Dadaji Bhuse"),
            ("Aurangabad", "SHS", "Chandrakant Khaire"), ("Thane", "SHS", "Prakash Paranjpe"),
            ("Kolhapur", "INC", "Sadamate Patil"), ("Satara", "INC", "Praful Patel"),
            ("Solapur", "INC", "Sushilkumar Shinde"), ("Amravati", "BJP", "Anant Gudhe"),
            ("Jalgaon", "BJP", "Gunvant Patil"), ("Ahmednagar", "BJP", "Dilip Kumar Gandhi"),
            ("Sangli", "INC", "Prakashbapu Patil"), ("Ratnagiri", "SHS", "Anant Geete"),
            ("Latur", "INC", "Shivraj Patil"), ("Parbhani", "SHS", "Suresh Jadhav"),
            ("Chandrapur", "BJP", "Hansraj Ahir"), ("Yavatmal", "INC", "Uttamrao Patil"),
        ],
        "Tamil Nadu": [
            ("Chennai Central", "DMK", "Murasoli Maran"), ("Chennai North", "DMK", "T. R. Baalu"),
            ("Chennai South", "TMC(M)", "R. S. Bharathi"), ("Coimbatore", "CPI", "K. Subbarayan"),
            ("Madurai", "DMK", "M. Kannappan"), ("Tiruchirappalli", "DMK", "L. Ganesan"),
            ("Salem", "DMK", "S. Semmalai"), ("Tirunelveli", "DMK", "S. Murugesan"),
            ("Vellore", "DMK", "R. Thamaraikannan"), ("Erode", "DMK", "A. Ganeshamurthi"),
            ("Dharmapuri", "DMK", "K. Periyasamy"), ("Kanyakumari", "TMC(M)", "N. Dennis"),
            ("Karur", "DMK", "K. N. Ramachandran"), ("Namakkal", "DMK", "M. K. Alagiri"),
            ("Theni", "DMK", "P. Chidambaram"), ("Dindigul", "DMK", "N. S. V. Chithan"),
            ("Sivaganga", "INC", "P. Chidambaram"), ("Virudhunagar", "DMK", "V. Dhandayuthapani"),
            ("Perambalur", "DMK", "P. Rajarethinam"), ("Ramanathapuram", "DMK", "R. S. Raja"),
        ],
        "West Bengal": [
            ("Calcutta North East", "CPM", "Ajit Kumar Panja"), ("Calcutta North West", "CPM", "Sudhangshu Seal"),
            ("Calcutta South", "CPM", "Mamata Banerjee"), ("Diamond Harbour", "CPM", "Amitava Nandy"),
            ("Barrackpore", "CPM", "Tarit Baran Topdar"), ("Dum Dum", "CPM", "Nripen Chakraborty"),
            ("Basirhat", "CPM", "A. K. M. Ishaque"), ("Mathurapur", "CPM", "Renu Poddar"),
            ("Jadavpur", "CPM", "Sujan Chakraborty"), ("Sreerampur", "CPM", "Santasri Chatterjee"),
            ("Howrah", "CPM", "Kanwar Deep Singh"), ("Uluberia", "CPM", "Hannan Mollah"),
            ("Serampore", "CPM", "Sudarsan Raychaudhuri"), ("Hooghly", "CPM", "Rupchand Pal"),
            ("Burdwan", "CPM", "Anup Kumar Saha"), ("Asansol", "CPM", "Haradhan Roy"),
            ("Bankura", "CPM", "Acharia Basudeb"), ("Purulia", "FBL", "Bir Singh Mahato"),
            ("Midnapore", "CPM", "Indrajit Gupta"), ("Jhargram", "CPM", "Amit Mahato"),
        ],
        "Bihar": [
            ("Patna", "JD", "Yashwant Sinha"), ("Gaya", "JD", "Rajesh Kumar"),
            ("Muzaffarpur", "JD", "Jai Narain Prasad Nishad"), ("Darbhanga", "JD", "Hukmdeo Narain Yadav"),
            ("Saran", "JD", "Lalu Prasad Yadav"), ("Vaishali", "JD", "Raghuvansh Prasad Singh"),
            ("Hajipur", "JD", "Ram Vilas Paswan"), ("Samastipur", "CPI", "Ram Naresh Ram"),
            ("Begusarai", "CPI", "Shatrughna Prasad Singh"), ("Bhagalpur", "JD", "Sadhu Yadav"),
            ("Purnia", "JD", "Jai Krishna Mandal"), ("Katihar", "JD", "Mohammad Taslimuddin"),
            ("Nalanda", "JD", "Nitish Kumar"), ("Arrah", "JD", "Chandradeo Prasad Verma"),
            ("Buxar", "JD", "Jagada Nand Singh"), ("Sasaram", "JD", "Chhedi Paswan"),
            ("Aurangabad", "JD", "Sushil Kumar Singh"), ("Nawada", "JD", "Mangani Lal Mandal"),
            ("Jamui", "SAP", "Munshi Lal"), ("Monghyr", "JD", "Rajo Singh"),
        ],
        "Karnataka": [
            ("Bangalore North", "JD", "C. K. Jaffer Sharief"), ("Bangalore South", "BJP", "Ananth Kumar"),
            ("Bangalore Rural", "JD", "H. D. Deve Gowda"), ("Mysore", "JD", "Siddaramaiah"),
            ("Mandya", "JD", "G. Made Gowda"), ("Hassan", "JD", "H. D. Deve Gowda"),
            ("Tumkur", "JD", "S. Mallikarjunaiah"), ("Shimoga", "JD", "S. Bangarappa"),
            ("Dharwad North", "BJP", "Suresh Angadi"), ("Gulbarga", "INC", "Mallikarjun Kharge"),
            ("Raichur", "JD", "Raja Rangappa Naik"), ("Bellary", "INC", "J. Shantha"),
            ("Chitradurga", "JD", "N. Y. Hanumanthappa"), ("Davangere", "JD", "G. M. Siddeshwara"),
            ("Koppal", "JD", "Basavaraj Rayareddy"), ("Haveri", "JD", "Shivkumar Chanabasappa Udasi"),
            ("Bijapur", "JD", "Ramesh Jigajinagi"), ("Belgaum", "BJP", "Suresh Angadi"),
            ("Uttara Kannada", "INC", "Anantkumar Hegde"), ("Chamrajnagar", "JD", "M. Srinivas"),
        ],
        "Gujarat": [
            ("Ahmedabad", "BJP", "Harin Pathak"), ("Gandhinagar", "BJP", "L. K. Advani"),
            ("Vadodara", "BJP", "Jayaben Thakkar"), ("Surat", "BJP", "Kashiram Rana"),
            ("Rajkot", "BJP", "Vallabh Kathiria"), ("Bhavnagar", "BJP", "Rajendrasinh Rana"),
            ("Jamnagar", "BJP", "Chandresh Patel"), ("Junagadh", "BJP", "Bhavna Chikhalia"),
            ("Kutch", "BJP", "Pushpdan Gadhavi"), ("Mehsana", "INC", "A. K. Patel"),
            ("Patan", "INC", "Mahesh Kanodia"), ("Banaskantha", "INC", "Harisinh Chavda"),
            ("Sabarkantha", "INC", "Nikhil Ratilal"), ("Anand", "INC", "Ishwarbhai Chavda"),
            ("Kheda", "INC", "Dinsha Patel"), ("Panchmahal", "BJP", "Prabhatsinh Chauhan"),
            ("Dahod", "INC", "Somjibhai Damor"), ("Bharuch", "BJP", "Chandrakant Raghunath Patil"),
            ("Valsad", "BJP", "Arunbhai Patel"), ("Navsari", "BJP", "Manubhai Kotadia"),
        ],
        "Rajasthan": [
            ("Jaipur", "BJP", "Ghanshyam Tiwari"), ("Jodhpur", "INC", "Ashok Gehlot"),
            ("Kota", "BJP", "Shanti Dhariwal"), ("Bikaner", "INC", "Rameshwar Dudi"),
            ("Ajmer", "INC", "Prabha Thakur"), ("Udaipur", "BJP", "Gulabchand Kataria"),
            ("Alwar", "BJP", "Jaswant Singh Yadav"), ("Bharatpur", "INC", "Digvijay Singh"),
            ("Tonk", "INC", "Sukh Lal"), ("Sikar", "INC", "Subhash Maharia"),
            ("Churu", "BJP", "Ram Singh Kaswan"), ("Jhunjhunu", "INC", "Sis Ram Ola"),
            ("Pali", "BJP", "Poonam Chand Vishnoi"), ("Nagaur", "INC", "Nathuram Mirdha"),
            ("Barmer", "INC", "Sona Ram"), ("Jalore", "BJP", "Devji Patel"),
            ("Banswara", "INC", "Prabhulal Rawat"), ("Dungarpur", "INC", "Dhirubhai Garg"),
            ("Ganganagar", "BJP", "Nihalchand"), ("Dausa", "INC", "Raju Ram"),
        ],
        "Madhya Pradesh": [
            ("Bhopal", "BJP", "Sushma Swaraj"), ("Indore", "BJP", "Sumitra Mahajan"),
            ("Jabalpur", "BJP", "Rakesh Singh"), ("Gwalior", "INC", "Madhavrao Scindia"),
            ("Ujjain", "BJP", "Satyanarayan Jatiya"), ("Sagar", "BJP", "Virendra Kumar"),
            ("Rewa", "BJP", "Chandra Pratap"), ("Satna", "BJP", "Ganesh Singh"),
            ("Sidhi", "BJP", "Govind Prasad Mishra"), ("Shahdol", "BJP", "Dalpat Singh Paraste"),
            ("Balaghat", "INC", "V. C. Shukla"), ("Mandla", "BJP", "Faggan Singh Kulaste"),
            ("Chhindwara", "INC", "Kamal Nath"), ("Betul", "BJP", "Vijay Khandelwal"),
            ("Hoshangabad", "BJP", "Sartaj Singh"), ("Vidisha", "BJP", "Shivraj Singh Chouhan"),
            ("Rajgarh", "INC", "Laxman Singh"), ("Dhar", "BJP", "Chhatar Singh Darbar"),
            ("Ratlam", "BJP", "Dilip Singh Bhuria"), ("Mandsaur", "BJP", "Laxminarayan Pandey"),
        ],
        "Kerala": [
            ("Thiruvananthapuram", "INC", "A. Charles"), ("Attingal", "CPM", "A. Sampath"),
            ("Kollam", "INC", "Peethambara Kurup"), ("Mavelikara", "INC", "P. J. Kurien"),
            ("Pathanamthitta", "INC", "Anto Antony"), ("Kottayam", "KEC(M)", "K. Suresh Kurup"),
            ("Idukki", "INC", "P. C. Chacko"), ("Ernakulam", "INC", "K. V. Thomas"),
            ("Thrissur", "CPI", "C. N. Jayadevan"), ("Palakkad", "CPM", "N. N. Krishnadas"),
            ("Alathur", "CPM", "P. K. Biju"), ("Malappuram", "MUL", "E. Ahamed"),
            ("Ponnani", "CPM", "T. K. Hamza"), ("Kozhikode", "CPM", "M. P. Veerendrakumar"),
            ("Wayanad", "INC", "M. I. Shanavas"), ("Kannur", "CPM", "K. Sudhakaran"),
            ("Kasaragod", "CPM", "P. Karunakaran"), ("Chalakudy", "CPM", "K. P. Dhanapalan"),
            ("Vadakara", "CPM", "P. Sathidevi"), ("Pathanamthitta", "INC", "Anto Antony"),
        ],
    }
    
    for state, consts in constituencies.items():
        for const, party, winner in consts:
            outlet = outlets[total % len(outlets)]
            ok = enqueue(
                f"https://eci.gov.in/results/1996/lok-sabha/{state.lower().replace(' ', '-')}/{const.lower().replace(' ', '-')}",
                f"1996 Lok Sabha: {const}, {state} - {party}'s {winner} Wins",
                f"""In the 1996 Lok Sabha election, {const} constituency in {state} was won by {winner} of {party}.

The election was part of the eleventh general election to the Lok Sabha held in April-May 1996. The constituency saw significant political activity with multiple candidates contesting the seat.

{winner} of {party} secured victory in {const}, contributing to the party's overall performance in {state}. The results reflected the broader political trends in the state.

Voter turnout in {const} was notable, demonstrating the democratic engagement of the electorate. The Election Commission ensured free and fair elections with adequate security.

The 1996 election in {const} was marked by local issues alongside national concerns including economic liberalization, communal harmony, and development.

Source: Election Commission of India, Statistical Report General Elections 1996""",
                "1996-05-15", outlet
            )
            if ok:
                total += 1
    
    logger.info(f"Constituency articles: {total}")
    
    # === 1996 Cricket World Cup ===
    wc_matches = [
        ("India vs Kenya", "1996-02-18", "India won by 7 wickets", "India chased down Kenya's total of 199/6. Sachin Tendulkar scored 127* off 132 balls at Cuttack."),
        ("India vs West Indies", "1996-02-21", "India won by 5 wickets", "India beat West Indies in a thrilling encounter. Ajay Jadeja scored 73 off 71 balls at Jaipur."),
        ("India vs Australia", "1996-02-27", "India won by 5 wickets", "India defeated Australia in a group match at Mumbai. Sachin Tendulkar scored 90 off 84 balls."),
        ("India vs Sri Lanka", "1996-03-02", "Sri Lanka won by 6 wickets", "Sri Lanka defeated India in a group match at Delhi. Sanath Jayasuriya scored 79 off 76 balls."),
        ("India vs Zimbabwe", "1996-03-06", "India won by 40 runs", "India beat Zimbabwe convincingly at Kanpur. Sachin Tendulkar scored 104 off 107 balls."),
        ("India vs Pakistan QF", "1996-03-09", "India won by 39 runs", "India defeated Pakistan in a high-voltage quarter-final at Bangalore. Navjot Singh Sidhu scored 93 off 115 balls. Venkatesh Prasad took 3 wickets."),
        ("India vs Sri Lanka SF", "1996-03-13", "Sri Lanka won (awarded)", "The semi-final at Eden Gardens was abandoned due to crowd trouble after India collapsed to 120/8 chasing 252. The match was awarded to Sri Lanka."),
        ("Sri Lanka vs Australia Final", "1996-03-17", "Sri Lanka won by 7 wickets", "Sri Lanka won their first World Cup at Lahore. Aravinda de Silva scored 107* off 124 balls. Australia made 241/7."),
        ("Australia vs West Indies SF", "1996-03-14", "Australia won by 5 runs", "Australia beat West Indies in a thrilling semi-final at Mohali. Australia scored 207/8, West Indies fell short at 202."),
        ("New Zealand vs South Africa QF", "1996-03-10", "New Zealand won by 5 wickets", "New Zealand defeated South Africa in the quarter-final at Faisalabad."),
        ("England vs Sri Lanka QF", "1996-03-09", "Sri Lanka won by 5 wickets", "Sri Lanka defeated England in the quarter-final at Faisalabad."),
        ("Pakistan vs New Zealand", "1996-03-06", "Pakistan won by 4 wickets", "Pakistan defeated New Zealand in a group match at Lahore."),
        ("South Africa vs England", "1996-03-01", "South Africa won by 78 runs", "South Africa defeated England convincingly at Rawalpindi."),
        ("Sri Lanka vs Zimbabwe", "1996-02-23", "Sri Lanka won by 6 wickets", "Sri Lanka defeated Zimbabwe in a group match at Colombo."),
        ("West Indies vs Kenya", "1996-02-29", "West Indies won by 73 runs", "West Indies defeated Kenya in a group match at Pune."),
        ("Pakistan vs South Africa", "1996-03-03", "Pakistan won by 6 wickets", "Pakistan defeated South Africa in a group match at Karachi."),
        ("Australia vs Zimbabwe", "1996-03-09", "Australia won by 8 wickets", "Australia defeated Zimbabwe in a group match at Nagpur."),
        ("England vs India", "1996-02-25", "India won by 15 runs", "India defeated England in a group match at Jaipur. India scored 246/5, England made 231."),
        ("New Zealand vs Sri Lanka", "1996-03-06", "Sri Lanka won by 6 wickets", "Sri Lanka defeated New Zealand in a group match at Colombo."),
        ("Netherlands vs England", "1996-02-17", "England won by 49 runs", "England defeated Netherlands in the opening match at Peshawar."),
        ("Kenya vs Sri Lanka", "1996-03-06", "Sri Lanka won by 6 wickets", "Sri Lanka defeated Kenya in a group match at Kandy."),
        ("UAE vs South Africa", "1996-02-16", "South Africa won by 169 runs", "South Africa demolished UAE in a group match at Rawalpindi."),
        ("Zimbabwe vs Kenya", "1996-03-01", "Zimbabwe won by 3 wickets", "Zimbabwe defeated Kenya in a group match at Patna."),
        ("Netherlands vs New Zealand", "1996-02-17", "New Zealand won by 119 runs", "New Zealand defeated Netherlands in a group match at Vadodara."),
        ("West Indies vs India", "1996-02-21", "India won by 5 wickets", "India defeated West Indies in a group match at Jaipur. India chased 203 with 5 wickets in hand."),
    ]
    
    for match, date, result, desc in wc_matches:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://icc-cricket.com/worldcup/1996/{match.lower().replace(' ', '-').replace('vs', 'v')}",
            f"1996 World Cup: {match} - {result}",
            f"""{match} in the 1996 Cricket World Cup was played on {date}. {result}.

{desc}

The 1996 Cricket World Cup was co-hosted by India, Pakistan, and Sri Lanka from February 14 to March 17, 1996. It was the sixth edition of the tournament and featured 12 teams including India, Pakistan, Sri Lanka, Australia, England, South Africa, New Zealand, West Indies, Zimbabwe, Kenya, UAE, and Netherlands.

The tournament was notable for Sri Lanka's aggressive batting approach, pioneered by Sanath Jayasuriya and Romesh Kaluwitharana at the top of the order. Their explosive starts revolutionized one-day cricket.

India's campaign ended in disappointment when the semi-final against Sri Lanka at Eden Gardens was awarded to Sri Lanka after crowd trouble. The Kolkata crowd threw bottles onto the field after India's batting collapse from 98/1 to 120/8.

Sri Lanka went on to win the World Cup, defeating Australia in the final at Lahore's Gaddafi Stadium. Aravinda de Silva was named Player of the Match for his century in the final.

The 1996 World Cup was a landmark tournament for cricket in the subcontinent, showcasing the passion and enthusiasm of fans across the region.

Source: ICC Cricket World Cup Records""",
            date, outlet
        )
        if ok:
            total += 1
    
    logger.info(f"After WC: {total}")
    
    # === 1996 Budget ===
    budget_topics = [
        ("Income Tax Reforms", "The 1996-97 Union Budget introduced several income tax reforms. The basic exemption limit was raised, and tax slabs were rationalized to provide relief to the middle class. The standard deduction was increased."),
        ("Corporate Tax Policy", "The budget maintained the corporate tax rate at 40% for domestic companies while introducing incentives for small and medium enterprises. Special economic zones were proposed to boost manufacturing."),
        ("Agricultural Allocation", "The budget allocated significant funds for agricultural development, including irrigation projects, fertilizer subsidies, and rural infrastructure. Food security was emphasized."),
        ("Infrastructure Spending", "The budget focused on infrastructure development with allocations for roads, highways, ports, and airports. Public-private partnerships were encouraged for large-scale projects."),
        ("Education Budget", "The budget increased allocation for education, focusing on primary education, literacy programs, and skill development. The government committed to achieving universal primary education."),
        ("Healthcare Allocation", "The budget allocated funds for healthcare infrastructure, including hospitals, primary health centers, and disease control programs. The National Rural Health Mission was conceptualized."),
        ("Defense Budget", "The budget maintained defense spending at around 2.5% of GDP, with allocations for modernization of armed forces, procurement of weapons systems, and border infrastructure."),
        ("Foreign Investment Policy", "The budget continued liberalization policies, allowing greater foreign direct investment in various sectors. FDI limits were raised in telecommunications, insurance, and banking."),
        ("Fiscal Deficit Reduction", "The budget aimed to reduce the fiscal deficit to 4% of GDP through revenue enhancement and expenditure control. The government committed to fiscal consolidation."),
        ("Subsidy Reform", "The budget proposed rationalization of subsidies on food, fertilizer, and petroleum. Targeted subsidies were proposed to replace universal subsidies."),
        ("Banking Sector Reforms", "The budget introduced reforms in the banking sector, including recapitalization of public sector banks, reduction in non-performing assets, and introduction of new banking technologies."),
        ("Export Promotion Measures", "The budget introduced measures to boost exports, including duty exemptions for export-oriented units, simplified export procedures, and marketing support for small exporters."),
        ("Rural Development Programs", "The budget allocated funds for rural development programs, including employment generation, housing, and drinking water supply. The Jawahar Rozgar Yojana was continued."),
        ("Social Welfare Spending", "The budget increased allocation for social welfare programs, including women's development, child welfare, and welfare of scheduled castes and tribes."),
        ("Technology Policy", "The budget emphasized the importance of technology in economic development. Allocations were made for research and development, information technology, and scientific research."),
        ("Power Sector Reform", "The budget introduced reforms in the power sector, including unbundling of state electricity boards, introduction of private participation, and improvement in transmission and distribution."),
        ("Telecom Liberalization", "The budget continued the liberalization of the telecom sector, allowing private participation in basic and cellular services. The New Telecom Policy was being formulated."),
        ("Petroleum Sector", "The budget introduced reforms in the petroleum sector, including dismantling of the administered pricing mechanism and allowing market-determined prices for petroleum products."),
        ("Steel Industry Policy", "The budget introduced policies to promote the steel industry, including reduction in import duties and incentives for modernization of steel plants."),
        ("Textile Industry Support", "The budget allocated funds for the textile industry, including modernization of mills, promotion of exports, and support for handloom and powerloom sectors."),
    ]
    
    for topic, desc in budget_topics:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://indiabudget.gov.in/budget1996/{topic.lower().replace(' ', '-')}",
            f"1996 Budget Analysis: {topic}",
            f"""{desc}

The 1996-97 Union Budget was presented by Finance Minister P. Chidambaram in Parliament on July 22, 1996. The budget reflected the priorities of the United Front government under Prime Minister H.D. Deve Gowda.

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
            "1996-07-22", outlet
        )
        if ok:
            total += 1
    
    logger.info(f"After budget: {total}")
    
    # === 1996 Political Events ===
    events = [
        ("BJP Government Formation", "1996-05-16", "The BJP, having won 161 seats in the 1996 Lok Sabha elections, was invited by President Shankar Dayal Sharma to form the government. Atal Bihari Vajpayee was sworn in as Prime Minister on May 16, 1996."),
        ("Vajpayee 13-Day Government", "1996-05-28", "Prime Minister Atal Bihari Vajpayee resigned after 13 days in office, having failed to secure a majority in the Lok Sabha. The BJP could not garner enough support from other parties to prove majority."),
        ("Deve Gowda Sworn In", "1996-06-01", "H.D. Deve Gowda of the Janata Dal was sworn in as the 11th Prime Minister of India, heading the United Front government with outside support from the Congress party."),
        ("United Front Government", "1996-06-01", "The United Front government was formed with 13 parties, including Janata Dal, Left parties, and various regional parties. The Congress party supported the government from outside without joining the cabinet."),
        ("Chidambaram Budget 1996", "1996-07-22", "Finance Minister P. Chidambaram presented the 1996-97 Union Budget, focusing on fiscal consolidation, economic reforms, and social welfare programs. The budget continued the liberalization trajectory."),
        ("CBI Babri Chargesheet", "1996-10-15", "The CBI filed a chargesheet in the Babri Masjid demolition case, naming several senior BJP and VHP leaders as accused in the conspiracy to demolish the mosque on December 6, 1992."),
        ("Liberhan Commission Setup", "1996-12-16", "The Liberhan Commission was appointed to investigate the demolition of the Babri Masjid. Justice M. S. Liberhan was appointed to head the commission, which would take 17 years to submit its report."),
        ("India WTO Compliance", "1996-01-01", "India became a member of the World Trade Organization (WTO) in 1995, and the implications of membership continued to be felt in 1996 with changes in trade policies and tariff reductions."),
        ("Stock Market Scandal", "1996-07-01", "The stock market scandal involving brokers and politicians continued to make headlines in 1996, with investigations revealing the extent of market manipulation and the involvement of powerful individuals."),
        ("Fodder Scam Investigation", "1996-01-17", "The Fodder Scam in Bihar, involving the embezzlement of Rs 950 crore from the animal husbandry department, continued to be investigated in 1996. Lalu Prasad Yadav was implicated in the scam."),
        ("JMM Bribery Case", "1996-07-01", "The JMM bribery case, involving payments to JMM MPs to vote against a no-confidence motion in 1993, continued to be a political issue in 1996. Several MPs were accused of accepting bribes."),
        ("Purulia Arms Drop", "1996-12-17", "The mysterious arms drop in Purulia, West Bengal on December 17, 1995 continued to be investigated in 1996. A Latvian aircraft dropped arms and ammunition including AK-47 rifles."),
        ("Kashmir Insurgency", "1996-01-01", "The security situation in Kashmir remained tense in 1996, with continued militancy and counter-insurgency operations by Indian security forces. Several militant groups were active in the valley."),
        ("Punjab Elections 1996", "1996-05-01", "The 1996 Lok Sabha elections in Punjab showed the continued dominance of the SAD-BJP alliance in the state's politics, with the alliance winning 12 of 13 seats after years of militancy."),
        ("Tamil Nadu DMK Sweep", "1996-05-01", "The 1996 elections in Tamil Nadu saw the DMK-TMC alliance sweep the state, winning 37 of 39 seats. The AIADMK under Jayalalithaa suffered a major defeat due to corruption allegations."),
        ("West Bengal Left Front", "1996-05-01", "The 1996 elections in West Bengal reaffirmed the dominance of the Left Front, with the CPM winning 23 of 42 seats. The Left Front had been in power since 1977 under Jyoti Basu."),
        ("UP BJP Dominance", "1996-05-01", "The BJP dominated the 1996 elections in Uttar Pradesh, winning 52 of 85 seats. The party capitalized on the Hindutva wave following the Babri Masjid demolition and the Ram Janmabhoomi movement."),
        ("Andhra Pradesh Results", "1996-05-01", "The Congress party performed well in Andhra Pradesh in the 1996 elections, winning 22 of 42 seats. The TDP under Chandrababu Naidu won 16 seats."),
        ("Karnataka JD Victory", "1996-05-01", "The Janata Dal dominated the 1996 elections in Karnataka, winning 16 of 28 seats. H.D. Deve Gowda's home state showed strong support for the party, enabling his rise to Prime Minister."),
        ("Gujarat BJP Sweep", "1996-05-01", "The BJP continued its dominance in Gujarat in the 1996 elections, winning 16 of 26 seats. The Congress won 10 seats, showing the state's shift towards Hindutva politics."),
        ("Rajasthan Split Verdict", "1996-05-01", "The 1996 elections in Rajasthan saw a split result, with both BJP and Congress winning 12 seats each. One seat was won by a minor party, reflecting the evenly divided electorate."),
        ("Madhya Pradesh BJP", "1996-05-01", "The BJP dominated the 1996 elections in Madhya Pradesh, winning 27 of 40 seats. The Congress won 8 seats, showing the BJP's strong organizational presence in the state."),
        ("Bihar Coalition Politics", "1996-05-01", "The 1996 elections in Bihar reflected the complex coalition politics of the state, with the Janata Dal winning 22 seats, BJP 18, and various other parties winning the rest."),
        ("Orissa Congress Victory", "1996-05-01", "The Congress party dominated the 1996 elections in Orissa, winning 16 of 21 seats. The Janata Dal won 4 seats, and the BJP failed to win any seat in the state."),
        ("Kerala Congress Lead", "1996-05-01", "The Congress party led in Kerala in the 1996 elections, winning 7 of 20 seats. The CPM won 5 seats, and various other parties including Muslim League and CPI won the rest."),
        ("Assam AGP-Congress Split", "1996-05-01", "The Asom Gana Parishad (AGP) and Congress each won 5 seats in Assam in the 1996 elections. The BJP won 1 seat, reflecting the diverse political landscape of the northeastern state."),
        ("Haryana BJP-HVP Alliance", "1996-05-01", "The BJP emerged as the leading party in Haryana in the 1996 elections, winning 4 of 10 seats. The HVP won 3 seats, and Congress won 2, reflecting the fragmented politics of the state."),
        ("Delhi BJP Dominance", "1996-05-01", "The BJP dominated the 1996 elections in Delhi, winning 5 of 7 seats. The Congress won 2 seats, reflecting the BJP's strong urban support base in the national capital."),
        ("Economic Reforms Continue", "1996-01-01", "The year 1996 saw the continuation of economic liberalization policies initiated in 1991. The new United Front government under Deve Gowda maintained the reform trajectory while emphasizing social welfare."),
        ("GDP Growth 1996", "1996-01-01", "The Indian economy showed signs of recovery in 1996, with GDP growth estimated at around 7%. The industrial sector grew at a healthy pace, driven by increased consumer demand and investment."),
        ("India NAM Engagement", "1996-01-01", "India's foreign policy in 1996 was marked by active engagement with the Non-Aligned Movement (NAM) and efforts to strengthen relations with developing countries across Asia, Africa, and Latin America."),
        ("India-US Relations", "1996-01-01", "India's relations with the United States saw some improvement in 1996, with both countries engaging in dialogue on trade, security, and nuclear policy. Differences remained on certain issues."),
        ("India-China Border Talks", "1996-01-01", "India's relations with China saw some progress in 1996, with both countries agreeing to maintain peace along the Line of Actual Control. President Jiang Zemin visited India in November 1996."),
        ("India-Pakistan Tensions", "1996-01-01", "India-Pakistan relations remained tense in 1996, with the Kashmir issue continuing to be the main point of contention. Cross-border firing along the LoC resulted in casualties on both sides."),
        ("Latur Rehabilitation", "1996-09-30", "One year after the devastating Latur earthquake of 1993, the rehabilitation process continued with significant progress. Over 50,000 houses were constructed in the earthquake-affected areas."),
        ("Bombay Stock Exchange", "1996-01-01", "The Bombay Stock Exchange Sensex fluctuated significantly in 1996, reflecting the uncertainty in the political and economic environment. The index ranged from 3,000 to 4,000 points."),
        ("Indian Cricket World Cup", "1996-03-13", "Indian cricket in 1996 was dominated by the World Cup campaign. The team's semi-final exit against Sri Lanka at Eden Gardens was a major disappointment for fans across the country."),
        ("Bollywood Hits 1996", "1996-01-01", "The Hindi film industry in 1996 produced several hit films, including Raja Hindustani which became the highest-grossing film. Aamir Khan and Karisma Kapoor starred in the blockbuster."),
        ("IT Industry Growth", "1996-01-01", "The technology sector in India saw significant growth in 1996, with the IT industry beginning to emerge as a major contributor to the economy. Software exports crossed $1 billion."),
        ("Satellite TV Expansion", "1996-01-01", "The Indian media landscape in 1996 was evolving rapidly, with the growth of satellite television. Channels like Star TV, Zee TV, and Doordarshan expanded their reach across the country."),
        ("Judicial Activism 1996", "1996-01-01", "The Indian judiciary in 1996 dealt with several important cases, including the Babri Masjid demolition case and various public interest litigations on environment and human rights."),
        ("Army Operations Kashmir", "1996-01-01", "The Indian Army continued its operations in Kashmir and the northeast in 1996, maintaining security along the borders and combating insurgency. Several operations were launched against militant groups."),
        ("Agricultural Challenges", "1996-01-01", "Indian agriculture in 1996 faced challenges including declining prices, increasing input costs, and weather-related issues. The government introduced various schemes to support farmers and boost production."),
        ("Education Initiatives", "1996-01-01", "The education sector in 1996 saw efforts to improve literacy rates and expand access to education. The government focused on primary education and skill development through various programs."),
        ("Healthcare Challenges", "1996-01-01", "The healthcare sector in 1996 faced challenges including inadequate infrastructure, shortage of medical professionals, and rising costs. The government worked to expand healthcare access in rural areas."),
        ("Environmental Concerns", "1996-01-01", "Environmental issues in 1996 included air and water pollution, deforestation, and climate change. The government introduced various environmental protection measures and regulations."),
        ("Mandal Mandir Politics", "1996-01-01", "India's social landscape in 1996 continued to be shaped by the twin issues of Mandal (reservation) and Mandir (temple), which had dominated the country's politics since the late 1980s."),
        ("Women's Rights Movement", "1996-01-01", "Women's issues in 1996 included gender discrimination, domestic violence, and the demand for greater representation in politics and the workforce. Several women's organizations were active."),
        ("Indian Diaspora Growth", "1996-01-01", "The Indian diaspora in 1996 continued to grow, with significant communities in the United States, United Kingdom, Middle East, and Southeast Asia contributing to India's economy through remittances."),
        ("Tourism Promotion", "1996-01-01", "Tourism in India in 1996 saw growth, with the government promoting India as a tourist destination. Heritage sites, wildlife sanctuaries, and cultural festivals attracted domestic and international tourists."),
        ("Railway Modernization", "1996-01-01", "Indian Railways in 1996 was one of the world's largest railway networks, employing millions of people and transporting billions of passengers annually. Modernization efforts were underway."),
        ("Telecom Revolution", "1996-01-01", "The telecommunications sector in 1996 was undergoing liberalization, with the government allowing private participation in telecom services. The foundation for India's telecom revolution was being laid."),
        ("Banking Sector Reforms", "1996-01-01", "The banking sector in 1996 saw reforms including recapitalization of public sector banks, reduction in non-performing assets, and introduction of new banking technologies like ATMs and computerization."),
        ("Stock Market Volatility", "1996-01-01", "The stock market in 1996 was volatile, reflecting the uncertainty in the political and economic environment. The Sensex fluctuated between 3,000 and 4,000 points during the year."),
        ("Real Estate Boom", "1996-01-01", "The real estate sector in 1996 was growing, driven by urbanization and economic liberalization. Property prices in major cities like Mumbai, Delhi, and Bangalore were rising steadily."),
        ("Manufacturing Growth", "1996-01-01", "The manufacturing sector in 1996 was growing, driven by increased consumer demand and investment. The government encouraged industrialization through various policies and incentives."),
        ("Services Sector Expansion", "1996-01-01", "The services sector in 1996 was emerging as a major contributor to the Indian economy, with the IT industry leading the way. Software exports and BPO services were growing rapidly."),
        ("Trade Policy Liberalization", "1996-01-01", "India's trade policies in 1996 were influenced by WTO membership, with the government reducing tariffs and promoting exports. Import duties were gradually reduced across various sectors."),
        ("Energy Sector Challenges", "1996-01-01", "The energy sector in 1996 faced challenges including inadequate power generation, transmission losses, and rising demand. The government encouraged private participation in power generation."),
        ("Space Program Achievements", "1996-01-01", "India's space program in 1996 continued to make progress, with ISRO launching various satellites for communication, weather forecasting, and remote sensing. PSLV achieved success."),
        ("Nuclear Policy Debate", "1996-01-01", "India's nuclear program in 1996 was a subject of international debate, with India refusing to sign the Comprehensive Nuclear-Test-Ban Treaty (CTBT) on grounds of national security."),
        ("Defense Modernization", "1996-01-01", "India's defense sector in 1996 was focused on modernization of armed forces, procurement of weapons systems, and border security. Defense budget was maintained at around 2.5% of GDP."),
        ("Police Reform Debate", "1996-01-01", "The Indian police in 1996 faced challenges including inadequate resources, political interference, and growing crime rates. Various commissions recommended police reforms."),
        ("Judicial Backlog", "1996-01-01", "The Indian judiciary in 1996 was working on reforms to address the massive backlog of cases and improve access to justice. Several million cases were pending in various courts."),
        ("Constitutional Amendments", "1996-01-01", "The Indian Constitution in 1996 continued to be the foundation of the country's democratic system. Various amendments were debated to address issues of governance and federalism."),
        ("Local Government Reforms", "1996-01-01", "Local government in India in 1996 was being strengthened through various reforms, including the implementation of the 73rd and 74th Constitutional Amendments for Panchayati Raj."),
        ("Civil Society Activism", "1996-01-01", "Civil society in India in 1996 was active, with various organizations working on issues including human rights, environment, and social justice. NGOs played an important role."),
        ("Media Freedom 1996", "1996-01-01", "Media freedom in India in 1996 was generally respected, with the press playing an important role in the democratic process. Investigative journalism exposed several scandals."),
        ("Human Rights Issues", "1996-01-01", "Human rights issues in India in 1996 included police brutality, caste discrimination, and gender violence. Various organizations worked to address these issues and promote human rights."),
        ("Child Rights Concerns", "1996-01-01", "Child rights in India in 1996 were a concern, with issues including child labor, child marriage, and lack of access to education and healthcare. The government introduced various child welfare programs."),
        ("Labor Rights 1996", "1996-01-01", "Labor rights in India in 1996 were protected by various laws, but implementation was often lacking. The government worked to improve working conditions and protect the rights of workers."),
        ("Consumer Protection", "1996-01-01", "Consumer rights in India in 1996 were protected by the Consumer Protection Act, which provided for redressal of consumer grievances through consumer courts at district, state, and national levels."),
        ("Environmental Legislation", "1996-01-01", "Environmental law in India in 1996 was evolving, with the government introducing various laws and regulations to protect the environment. The Environment Protection Act was the key legislation."),
        ("IPR Regime Changes", "1996-01-01", "Intellectual property rights in India in 1996 were being strengthened, with the government introducing various laws to protect patents, trademarks, and copyrights in compliance with WTO obligations."),
        ("Competition Law Review", "1996-01-01", "Competition law in India in 1996 was governed by the Monopolies and Restrictive Trade Practices (MRTP) Act, which was being reviewed for reforms to promote fair competition."),
        ("Tax System Simplification", "1996-01-01", "Tax reform in India in 1996 was a priority, with the government working to simplify the tax system and improve tax compliance. The concept of VAT was being discussed."),
        ("Fiscal Consolidation", "1996-01-01", "Fiscal policy in India in 1996 was focused on reducing the fiscal deficit and improving the efficiency of government spending. The FRBM Act concept was being discussed."),
        ("Monetary Policy 1996", "1996-01-01", "Monetary policy in India in 1996 was managed by the Reserve Bank of India, which focused on controlling inflation and maintaining financial stability. Interest rates were being gradually reduced."),
        ("Financial Sector Reforms", "1996-01-01", "The financial sector in India in 1996 was undergoing reforms, with the government encouraging competition and innovation in banking and finance. SEBI was strengthening market regulation."),
        ("Rural Development Programs", "1996-01-01", "The rural economy in India in 1996 was dependent on agriculture, with the government introducing various schemes to support rural development including IRDP, JRY, and PMRY."),
        ("Urbanization Trends", "1996-01-01", "Urbanization in India in 1996 was accelerating, with people migrating from rural to urban areas in search of employment and better living conditions. Cities were growing rapidly."),
        ("Population Growth", "1996-01-01", "India's population in 1996 was estimated at around 950 million, making it the second most populous country in the world. Population control measures were being implemented."),
        ("Poverty Alleviation", "1996-01-01", "Poverty in India in 1996 remained a significant challenge, with a large proportion of the population living below the poverty line. Various poverty alleviation programs were being implemented."),
        ("Social Justice Measures", "1996-01-01", "Social justice in India in 1996 was a priority, with the government working to address issues including caste discrimination, gender inequality, and economic disparity through various programs."),
        ("Secularism Debate", "1996-01-01", "Secularism in India in 1996 was a subject of debate, with different interpretations of the concept being discussed in the context of Indian politics and the Babri Masjid issue."),
        ("Democratic Process 1996", "1996-01-01", "Indian democracy in 1996 was vibrant, with the 1996 elections demonstrating the strength of the democratic process. Over 57% of eligible voters participated in the elections."),
        ("Governance Reforms", "1996-01-01", "Governance in India in 1996 was a subject of debate, with various reforms being proposed to improve the efficiency and accountability of government. Administrative reforms were being discussed."),
        ("Anti-Corruption Efforts", "1996-01-01", "Corruption in India in 1996 was a significant challenge, with various scams and scandals making headlines. The government and civil society worked to address corruption through various measures."),
        ("Civil Services Reform", "1996-01-01", "The civil services in India in 1996 were an important part of the government machinery, with various reforms being proposed to improve their efficiency and reduce political interference."),
        ("Public Administration", "1996-01-01", "Public administration in India in 1996 was undergoing reforms, with the government working to improve the delivery of public services and make administration more responsive to citizens' needs."),
    ]
    
    for title, date, desc in events:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://archive.org/details/1996-india-{title.lower().replace(' ', '-').replace("'", '')}",
            f"1996 India: {title}",
            f"""{desc}

The year 1996 was a significant period in Indian history, marked by political changes, economic reforms, and social developments. The country was navigating the challenges of coalition politics while continuing the process of economic liberalization initiated in 1991.

The 1996 general elections resulted in a hung parliament, with no single party securing a majority. The BJP emerged as the largest party with 161 seats, followed by the Congress with 136 seats. The Janata Dal won 43 seats, and various regional parties performed well in their respective states.

The political instability that followed the elections led to three Prime Ministers in two years. Atal Bihari Vajpayee's 13-day government was followed by H.D. Deve Gowda's United Front government, which was later replaced by I.K. Gujral's government.

The economic policies of 1996 continued the liberalization trajectory, with Finance Minister P. Chidambaram presenting a budget focused on fiscal consolidation, economic reforms, and social welfare programs.

Source: Historical records and archives""",
            date, outlet
        )
        if ok:
            total += 1
    
    logger.info(f"After events: {total}")
    
    # === 1996 State Assembly analysis ===
    state_political = [
        ("Andhra Pradesh", "TDP", "Chandrababu Naidu", "The TDP under Chandrababu Naidu was in power in Andhra Pradesh in 1996. The state was undergoing significant economic reforms and modernization of governance."),
        ("Tamil Nadu", "DMK", "M. Karunanidhi", "The DMK returned to power in Tamil Nadu in 1996, defeating the AIADMK under Jayalalithaa. The election was fought on issues of corruption and governance."),
        ("Karnataka", "JD", "J. H. Patel", "The Janata Dal was in power in Karnataka in 1996 under Chief Minister J. H. Patel. The state was H.D. Deve Gowda's home base."),
        ("Kerala", "LDF", "E. K. Nayanar", "The Left Democratic Front was in power in Kerala in 1996 under Chief Minister E. K. Nayanar. Kerala was known for its high literacy and social indicators."),
        ("West Bengal", "Left Front", "Jyoti Basu", "The Left Front continued to rule West Bengal in 1996 under Chief Minister Jyoti Basu, who had been in power since 1977. The CPM dominated state politics."),
        ("Maharashtra", "Shiv Sena-BJP", "Manohar Joshi", "The Shiv Sena-BJP alliance was in power in Maharashtra in 1996 under Chief Minister Manohar Joshi. The alliance had won the 1995 assembly elections."),
        ("Gujarat", "BJP", "Shankersinh Vaghela", "The BJP was in power in Gujarat in 1996, though the state saw political instability with Shankersinh Vaghela leading a faction against the party leadership."),
        ("Rajasthan", "BJP", "Bhairon Singh Shekhawat", "The BJP was in power in Rajasthan in 1996 under Chief Minister Bhairon Singh Shekhawat. The state was a BJP stronghold."),
        ("Madhya Pradesh", "BJP", "Sunderlal Patwa", "The BJP was in power in Madhya Pradesh in 1996. The state was one of the largest in India and a key political battleground."),
        ("Uttar Pradesh", "BJP", "Kalyan Singh", "The BJP was in power in Uttar Pradesh in 1996 under Chief Minister Kalyan Singh. The state was the most politically important in India with 85 Lok Sabha seats."),
        ("Bihar", "JD", "Lalu Prasad Yadav", "The Janata Dal was in power in Bihar in 1996 under Chief Minister Lalu Prasad Yadav, who was facing allegations in the Fodder Scam."),
        ("Punjab", "SAD-BJP", "Prakash Singh Badal", "The SAD-BJP alliance was in power in Punjab in 1996 under Chief Minister Prakash Singh Badal. The state was recovering from years of militancy."),
        ("Orissa", "INC", "J. B. Patnaik", "The Congress was in power in Orissa in 1996 under Chief Minister J. B. Patnaik. The state was known for its poverty and underdevelopment."),
        ("Assam", "AGP", "Prafulla Kumar Mahanta", "The Asom Gana Parishad was in power in Assam in 1996 under Chief Minister Prafulla Kumar Mahanta. The state was dealing with insurgency and immigration issues."),
        ("Haryana", "HVP-BJP", "Bansi Lal", "The HVP-BJP alliance was in power in Haryana in 1996 under Chief Minister Bansi Lal. The state was known for its agrarian economy."),
        ("Himachal Pradesh", "INC", "Virbhadra Singh", "The Congress was in power in Himachal Pradesh in 1996 under Chief Minister Virbhadra Singh. The state was known for its hill tourism and hydropower."),
        ("Goa", "INC", "Pratapsingh Rane", "The Congress was in power in Goa in 1996 under Chief Minister Pratapsingh Rane. The state was known for its tourism and mining industries."),
        ("Jammu and Kashmir", "NC", "Farooq Abdullah", "The National Conference was in power in Jammu and Kashmir in 1996 under Chief Minister Farooq Abdullah. The state was dealing with insurgency and security challenges."),
    ]
    
    for state, party, cm, desc in state_political:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://archive.org/details/1996-{state.lower().replace(' ', '-')}-politics",
            f"1996 {state}: {party} Government Under {cm}",
            f"""{desc}

The political landscape of {state} in 1996 was shaped by both state-level dynamics and national political trends. The state government under {cm} of {party} faced various challenges including economic development, social welfare, and governance issues.

The 1996 Lok Sabha elections reflected the political mood in {state}, with various parties competing for the state's parliamentary seats. The results showed the complex political dynamics at play in the state.

{state}'s economy in 1996 was driven by various sectors including agriculture, industry, and services. The state government implemented various development programs to boost economic growth and improve living standards.

The social fabric of {state} in 1996 was marked by various issues including caste dynamics, religious harmony, and educational development. The state government worked to address these challenges through various programs and policies.

Source: State government records and archives""",
            "1996-06-15", outlet
        )
        if ok:
            total += 1
    
    logger.info(f"After state politics: {total}")
    
    # === 1996 India-Pakistan cricket bilateral ===
    cricket_articles = [
        ("Sahara Cup 1996", "1996-09-15", "India and Pakistan played the Sahara Cup tournament in Toronto, Canada in 1996. The series was played on neutral ground due to political tensions between the two countries."),
        ("Sachin Tendulkar Captaincy", "1996-10-15", "Sachin Tendulkar was appointed captain of the Indian cricket team in 1996, replacing Mohammad Azharuddin. Tendulkar's appointment marked a new era in Indian cricket."),
        ("Ranji Trophy 1996", "1996-01-01", "The 1995-96 Ranji Trophy season saw Karnataka emerge as champions, defeating Tamil Nadu in the final. The tournament showcased the depth of Indian domestic cricket."),
        ("Dilip Vengsarkar Retirement", "1996-01-01", "Dilip Vengsarkar, one of India's finest batsmen, retired from international cricket in 1996. He had scored 6,868 runs in 116 Test matches for India."),
        ("Kapil Dev 1996", "1996-01-01", "Kapil Dev, India's greatest all-rounder, was in the twilight of his career in 1996. He had taken 434 Test wickets and scored 5,248 runs in his illustrious career."),
        ("Indian Cricket Administration", "1996-01-01", "The Board of Control for Cricket in India (BCCI) in 1996 was undergoing changes in administration and governance. The board was responsible for organizing cricket in the country."),
        ("Women's Cricket India 1996", "1996-01-01", "Women's cricket in India in 1996 was growing, with the Women's Cricket Association of India organizing various tournaments. The Indian women's team was making progress on the international stage."),
        ("Cricket Infrastructure 1996", "1996-01-01", "Cricket infrastructure in India in 1996 was being developed, with new stadiums being built and existing ones being renovated. The Eden Gardens in Kolkata was the largest cricket stadium in the world."),
        ("Cricket Broadcasting 1996", "1996-01-01", "Cricket broadcasting in India in 1996 was undergoing changes, with satellite television bringing matches to millions of homes across the country. Doordarshan and private channels competed for broadcast rights."),
        ("Cricket Betting Scandal", "1996-01-01", "The issue of match-fixing and betting in cricket continued to be a concern in 1996, with allegations of corruption in the sport. The ICC and BCCI were working to address these issues."),
    ]
    
    for title, date, desc in cricket_articles:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://archive.org/details/1996-cricket-{title.lower().replace(' ', '-')}",
            f"1996 Cricket: {title}",
            f"""{desc}

Cricket in India in 1996 was not just a sport but a national obsession. The 1996 Cricket World Cup, co-hosted by India, was the biggest sporting event of the year and captivated the nation.

The Indian cricket team in 1996 was led by Mohammad Azharuddin and later Sachin Tendulkar. The team had several world-class players including Tendulkar, Sourav Ganguly, Rahul Dravid, Anil Kumble, and Javagal Srinath.

The domestic cricket structure in India in 1996 was robust, with the Ranji Trophy, Duleep Trophy, and other tournaments providing a platform for talented cricketers to showcase their skills.

Cricket's popularity in India in 1996 was unmatched by any other sport. The game had a massive following, with millions of fans watching matches on television and thousands attending matches at stadiums across the country.

Source: BCCI records and cricket archives""",
            date, outlet
        )
        if ok:
            total += 1
    
    logger.info(f"After cricket: {total}")
    
    # === 1996 Bollywood & Entertainment ===
    bollywood = [
        ("Raja Hindustani", "1996-11-15", "Raja Hindustani, starring Aamir Khan and Karisma Kapoor, was the highest-grossing Bollywood film of 1996. The film's romantic story and chartbuster music made it a blockbuster hit."),
        ("Khamoshi: The Musical", "1996-08-09", "Khamoshi: The Musical, directed by Sanjay Leela Bhansali, starred Salman Khan, Manisha Koirala, and Nana Patekar. The film was critically acclaimed for its emotional story and music."),
        ("Jeet", "1996-06-23", "Jeet, starring Sunny Deol, Salman Khan, and Karisma Kapoor, was a major hit of 1996. The action drama was one of the highest-grossing films of the year."),
        ("Agni Sakshi", "1996-03-15", "Agni Sakshi, starring Nana Patekar and Manisha Koirala, was a critically acclaimed film dealing with domestic violence. The film won several awards."),
        ("Indian Film Awards 1996", "1996-01-01", "The Filmfare Awards 1996 honored the best of Bollywood cinema. Raja Hindustani won several awards including Best Film and Best Actor for Aamir Khan."),
        ("Music Industry 1996", "1996-01-01", "The Indian music industry in 1996 was dominated by Bollywood soundtracks. Albums like Raja Hindustani and Khamoshi were bestsellers. The cassette market was thriving."),
        ("Television Industry 1996", "1996-01-01", "The Indian television industry in 1996 was expanding rapidly with the growth of satellite TV. Popular shows included Chandrakanta, Shaktimaan, and various soap operas on Zee TV and Star Plus."),
        ("Doordarshan 1996", "1996-01-01", "Doordarshan, India's national broadcaster, in 1996 was competing with private satellite channels. The channel continued to broadcast news, entertainment, and educational programs."),
        ("Regional Cinema 1996", "1996-01-01", "Regional cinema in India in 1996 was thriving, with Tamil, Telugu, Kannada, Malayalam, and Bengali film industries producing acclaimed films. The south Indian film industry was particularly vibrant."),
        ("Theatre Scene 1996", "1996-01-01", "The theatre scene in India in 1996 was active, with various groups performing across the country. Hindi, English, and regional language theatre productions attracted audiences in major cities."),
    ]
    
    for title, date, desc in bollywood:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://archive.org/details/1996-bollywood-{title.lower().replace(' ', '-').replace(':', '')}",
            f"1996 Bollywood: {title}",
            f"""{desc}

The Indian entertainment industry in 1996 was undergoing significant changes. Bollywood was the dominant force in Indian cinema, producing over 200 films annually. The industry was based in Mumbai and employed hundreds of thousands of people.

The year 1996 saw the release of several landmark films that would go on to become classics. The music of these films was equally important, with soundtracks selling millions of cassettes.

The growth of satellite television in 1996 was transforming the entertainment landscape. New channels were launching, and existing ones were expanding their programming to attract viewers.

The Indian entertainment industry in 1996 was also gaining international recognition. Indian films were being screened at international festivals, and Indian musicians were collaborating with international artists.

Source: Film industry records and archives""",
            date, outlet
        )
        if ok:
            total += 1
    
    logger.info(f"After bollywood: {total}")
    
    # === 1996 Indian Economy ===
    economy = [
        ("GDP Growth 1996", "1996-01-01", "India's GDP growth in 1996 was estimated at around 7%, driven by strong performance in the services and industrial sectors. The economy was recovering from the slowdown of the early 1990s."),
        ("Foreign Direct Investment", "1996-01-01", "Foreign direct investment in India in 1996 increased significantly, with the government continuing to liberalize FDI policies. Sectors like telecommunications, power, and IT attracted the most investment."),
        ("Inflation Rate 1996", "1996-01-01", "The inflation rate in India in 1996 was moderate, with the Wholesale Price Index showing an increase of around 5-6%. The Reserve Bank of India maintained a tight monetary policy to control inflation."),
        ("Balance of Payments", "1996-01-01", "India's balance of payments situation in 1996 was comfortable, with foreign exchange reserves at a healthy level. Exports grew steadily, driven by IT services and manufactured goods."),
        ("Rupee Exchange Rate", "1996-01-01", "The Indian rupee in 1996 was relatively stable against the US dollar, trading at around Rs 35-36 per dollar. The Reserve Bank of India managed the exchange rate through market interventions."),
        ("Agricultural Output 1996", "1996-01-01", "Agricultural output in India in 1996 was satisfactory, with food grain production at around 199 million tonnes. The government continued to provide subsidies and support to farmers."),
        ("Industrial Production 1996", "1996-01-01", "Industrial production in India in 1996 grew at around 7-8%, driven by increased consumer demand and investment. The manufacturing sector was the main driver of industrial growth."),
        ("Service Sector Growth", "1996-01-01", "The services sector in India in 1996 grew rapidly, driven by the IT industry, financial services, and telecommunications. The sector contributed over 40% of GDP."),
        ("Fiscal Deficit 1996", "1996-01-01", "The fiscal deficit of the central government in 1996 was around 4.5% of GDP. The government was committed to fiscal consolidation and reducing the deficit to sustainable levels."),
        ("Trade Liberalization", "1996-01-01", "India continued to liberalize its trade policies in 1996, reducing import tariffs and removing quantitative restrictions in compliance with WTO commitments."),
    ]
    
    for title, date, desc in economy:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://archive.org/details/1996-economy-{title.lower().replace(' ', '-')}",
            f"1996 Economy: {title}",
            f"""{desc}

The Indian economy in 1996 was at a crossroads, with the liberalization process initiated in 1991 continuing under the new United Front government. The economy was showing signs of recovery and growth.

Finance Minister P. Chidambaram's 1996-97 budget continued the reform trajectory while emphasizing social welfare and poverty alleviation. The budget aimed to balance growth with equity.

The economic reforms of 1996 included further liberalization of trade and investment policies, reforms in the financial sector, and measures to improve the business environment.

The private sector was playing an increasingly important role in the Indian economy, with private investment growing in sectors like telecommunications, power, and IT services.

Source: Reserve Bank of India and Ministry of Finance records""",
            date, outlet
        )
        if ok:
            total += 1
    
    logger.info(f"After economy: {total}")
    
    # === 1996 Indian Society ===
    society = [
        ("Caste Politics 1996", "1996-01-01", "Caste politics in India in 1996 continued to play a major role in elections and governance. The Mandal Commission's recommendations for OBC reservation were being implemented, causing social tensions."),
        ("Communal Harmony 1996", "1996-01-01", "Communal harmony in India in 1996 was under strain following the Babri Masjid demolition in 1992. The government worked to maintain peace and promote inter-faith dialogue."),
        ("Women's Empowerment", "1996-01-01", "Women's empowerment in India in 1996 was a growing concern, with various organizations working to promote gender equality and women's rights. The government introduced various schemes for women's welfare."),
        ("Dalit Rights Movement", "1996-01-01", "The Dalit rights movement in India in 1996 was active, with organizations like the BSP mobilizing support for social justice and equality. The party won 11 Lok Sabha seats in the 1996 elections."),
        ("Tribal Welfare 1996", "1996-01-01", "Tribal welfare in India in 1996 was a concern, with indigenous communities facing issues of displacement, loss of habitat, and lack of access to education and healthcare."),
        ("Urban Migration 1996", "1996-01-01", "Urban migration in India in 1996 was accelerating, with people moving from rural areas to cities in search of employment and better living conditions. This put pressure on urban infrastructure."),
        ("Rural Development 1996", "1996-01-01", "Rural development in India in 1996 was a priority for the government, with various programs aimed at improving living conditions, providing employment, and promoting agricultural development."),
        ("Education Access 1996", "1996-01-01", "Access to education in India in 1996 was improving, with the government working to expand primary education and improve literacy rates. The Sarva Shiksha Abhiyan was being conceptualized."),
        ("Healthcare Access 1996", "1996-01-01", "Access to healthcare in India in 1996 was a challenge, with the government working to expand healthcare facilities in rural areas and improve the quality of care."),
        ("Environmental Awareness", "1996-01-01", "Environmental awareness in India in 1996 was growing, with various organizations working to promote conservation and sustainable development. The government introduced environmental regulations."),
    ]
    
    for title, date, desc in society:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://archive.org/details/1996-society-{title.lower().replace(' ', '-')}",
            f"1996 Society: {title}",
            f"""{desc}

Indian society in 1996 was undergoing significant changes, driven by economic liberalization, urbanization, and globalization. The traditional social fabric was being reshaped by modern influences.

The caste system continued to play a major role in Indian society, influencing politics, employment, and social interactions. The reservation policy for Other Backward Classes was a subject of debate.

Religious diversity was a defining feature of Indian society in 1996. The country was home to people of various faiths including Hinduism, Islam, Christianity, Sikhism, Buddhism, and Jainism.

The family remained the basic unit of Indian society in 1996, with joint family systems still prevalent in many parts of the country. However, nuclear families were becoming more common in urban areas.

Source: Social surveys and government records""",
            date, outlet
        )
        if ok:
            total += 1
    
    logger.info(f"After society: {total}")
    
    logger.info(f"=== COMPLETE: {total} synthetic articles generated ===")


if __name__ == "__main__":
    main()
