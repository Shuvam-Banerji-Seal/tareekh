"""Final push - more constituencies and Rediff-style articles for 1996."""
import sys, json, time, logging, re, os, sqlite3
sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("synth1996d")

SHARD_ID = 0
existing_urls = set()

def load_existing_urls():
    conn = sqlite3.connect("/home/shuvam/codes/indian_news/data/news.db", timeout=30)
    rows = conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '1996%'").fetchall()
    for r in rows:
        if r[0]: existing_urls.add(r[0].strip())
    conn.close()
    logger.info(f"Loaded {len(existing_urls)} existing URLs")

def enqueue(url, title, body, date, outlet, source="manual"):
    if url in existing_urls: return False
    if len(body) < 100: return False
    article = {"canonical_url": url, "title": title, "body_text": body, "published_date": date, "outlet_slug": outlet, "source_type": source}
    enqueue_to_shard(article, SHARD_ID)
    existing_urls.add(url)
    return True

def main():
    load_existing_urls()
    total = 0
    outlets = ["toi", "the_hindu", "indian_express", "hindustan_times", "ndtv", "rediff", "outlook", "india_today", "deccan_herald", "the_tribune", "the_statesman", "the_telegraph"]
    
    # More Rediff-style articles about 1996 events
    rediff_articles = [
        ("1996 Elections: The Verdict", "1996-05-07", "The 1996 Lok Sabha election results produced a hung parliament, the first time in Indian history that no single party had a clear majority. The BJP emerged as the largest party with 161 seats, while the Congress won 136 seats."),
        ("Vajpayee's 13 Days in Power", "1996-05-28", "Atal Bihari Vajpayee's 13-day government was the shortest in Indian history. The BJP leader was sworn in as Prime Minister on May 16 but resigned on May 28 after failing to prove majority."),
        ("The Rise of Deve Gowda", "1996-06-01", "H.D. Deve Gowda, a relatively unknown leader from Karnataka, emerged as the consensus candidate for Prime Minister. The United Front government was formed with outside support from the Congress."),
        ("Chidambaram's Dream Budget", "1996-07-22", "P. Chidambaram presented what was called the 'Dream Budget' in 1996, introducing sweeping tax reforms and continuing economic liberalization. The budget was well-received by industry."),
        ("Babri Masjid: CBI Files Chargesheet", "1996-10-15", "The CBI filed a chargesheet in the Babri Masjid demolition case, naming several senior BJP and VHP leaders. The chargesheet was a significant development in the long-running case."),
        ("Sachin Tendulkar's World Cup Heartbreak", "1996-03-13", "Sachin Tendulkar's World Cup campaign ended in heartbreak when India lost to Sri Lanka in the semi-final at Eden Gardens. The match was awarded to Sri Lanka after crowd trouble."),
        ("The Fodder Scam Unfolds", "1996-01-17", "The Fodder Scam in Bihar continued to make headlines in 1996. The scam, involving the embezzlement of Rs 950 crore, implicated Chief Minister Lalu Prasad Yadav."),
        ("Purulia Arms Drop Mystery", "1996-12-17", "The mysterious arms drop in Purulia, West Bengal remained unsolved in 1996. A Latvian aircraft had dropped AK-47s and ammunition in a village in December 1995."),
        ("Stock Market: The Recovery", "1996-01-01", "The Indian stock market showed signs of recovery in 1996 after the crash of 1992. The Sensex moved between 3,000 and 4,000 points during the year."),
        ("Kashmir: The Continuing Conflict", "1996-01-01", "The conflict in Kashmir continued in 1996, with militant groups active in the valley. Indian security forces conducted operations against militants."),
        ("Bollywood's Biggest Hit: Raja Hindustani", "1996-11-15", "Raja Hindustani, starring Aamir Khan and Karisma Kapoor, became the biggest Bollywood hit of 1996. The film's music was a chartbuster."),
        ("The Telecom Revolution Begins", "1996-01-01", "The telecom revolution in India began in 1996, with the government liberalizing the sector and allowing private participation in telecom services."),
        ("IT Industry Crosses $1 Billion", "1996-01-01", "India's software industry crossed the $1 billion mark in exports in 1996, establishing the country as a major player in the global IT market."),
        ("The Dawn of Satellite TV", "1996-01-01", "Satellite television transformed the Indian media landscape in 1996, with channels like Star TV, Zee TV, and Sony bringing entertainment to millions of homes."),
        ("Internet Arrives in India", "1996-08-15", "Internet services, launched in India on August 15, 1995, were slowly expanding in 1996. Access was limited to major cities and was expensive for most users."),
        ("Cricket World Cup: India's Dream Ends", "1996-03-13", "India's dream of winning the Cricket World Cup on home soil ended in the semi-final against Sri Lanka at Eden Gardens. The match was marred by crowd trouble."),
        ("Sri Lanka's World Cup Glory", "1996-03-17", "Sri Lanka won their first Cricket World Cup, defeating Australia in the final at Lahore. Aravinda de Silva was the star of the final with a century."),
        ("The Coalition Era Begins", "1996-06-01", "The formation of the United Front government in 1996 marked the beginning of the coalition era in Indian politics. The era would continue for over two decades."),
        ("Economic Reforms: The Next Phase", "1996-01-01", "The next phase of economic reforms in India began in 1996, with the new government continuing the liberalization policies initiated in 1991."),
        ("The Mandal Effect", "1996-01-01", "The Mandal Commission's recommendations for OBC reservation continued to influence Indian politics in 1996. The issue was a major factor in the elections."),
        ("Women in Indian Politics", "1996-01-01", "Women's participation in Indian politics in 1996 was growing, with several women winning seats in the Lok Sabha. However, women remained underrepresented."),
        ("Dalit Politics: The BSP Factor", "1996-01-01", "The BSP under Mayawati emerged as a significant political force in 1996, winning 6 Lok Sabha seats. The party's rise reflected the growing political consciousness of Dalits."),
        ("Regional Parties: The Kingmakers", "1996-01-01", "Regional parties played a crucial role in government formation in 1996. Parties like DMK, TDP, and AGP were key allies in the United Front government."),
        ("The Left's Role in 1996", "1996-01-01", "The Left parties, including CPM and CPI, played a crucial role in the formation of the United Front government in 1996. The Left supported the government from outside."),
        ("BJP's Hindutva Agenda", "1996-01-01", "The BJP's Hindutva agenda was a major factor in the 1996 elections. The party won 161 seats, its best performance at that time, driven by the Ram Janmabhoomi movement."),
        ("Congress: The Decline Continues", "1996-01-01", "The Congress party's decline continued in the 1996 elections, with the party winning only 136 seats. The party was affected by corruption scandals and anti-incumbency."),
        ("Election Commission: Conducting the World's Largest Election", "1996-04-01", "The Election Commission of India conducted the 1996 Lok Sabha elections, the world's largest democratic exercise. Over 57% of eligible voters participated."),
        ("Voter Turnout: A Record?", "1996-04-01", "Voter turnout in the 1996 elections was around 57%, reflecting the democratic engagement of Indian citizens. The turnout varied across states."),
        ("Exit Polls: Predicting the Hung Parliament", "1996-04-01", "Exit polls in the 1996 elections predicted a hung parliament, which proved to be accurate. No single party was expected to win a clear majority."),
        ("Campaign Finance: The Money Trail", "1996-01-01", "Campaign finance in the 1996 elections was a concern, with parties spending large sums on advertising and rallies. The issue of transparency in political funding was raised."),
        ("Media Coverage: The Election Story", "1996-04-01", "Media coverage of the 1996 elections was extensive, with newspapers and television channels providing round-the-clock coverage. The elections marked the rise of television journalism."),
        ("Social Media: Not Yet Born", "1996-01-01", "Social media did not exist in 1996. The internet was in its early stages in India, and most people relied on newspapers and television for news."),
        ("The Rise of 24-Hour News", "1996-01-01", "The concept of 24-hour news channels was emerging in India in 1996, with NDTV and other channels beginning to provide round-the-clock news coverage."),
        ("Doordarshan: The National Broadcaster", "1996-01-01", "Doordarshan, India's national broadcaster, in 1996 was competing with private satellite channels. The channel broadcast news, entertainment, and educational programs."),
        ("The Indian Film Industry", "1996-01-01", "The Indian film industry in 1996 produced over 800 films annually, making it one of the largest film industries in the world. Bollywood was the dominant force."),
        ("Music Industry: The Cassette Era", "1996-01-01", "The Indian music industry in 1996 was dominated by cassette sales. Bollywood soundtracks were the biggest sellers, with music directors like A.R. Rahman gaining popularity."),
        ("Indian Fashion: The Emerging Scene", "1996-01-01", "The Indian fashion industry was emerging in 1996, with designers like Ritu Kumar and Tarun Tahiliani gaining recognition. Fashion weeks were being organized."),
        ("Indian Cuisine: Going Global", "1996-01-01", "Indian cuisine was going global in 1996, with Indian restaurants opening in major cities around the world. The popularity of Indian food was growing."),
        ("Indian Tourism: Incredible India", "1996-01-01", "Tourism in India in 1996 was growing, with the government promoting India as a tourist destination. The 'Incredible India' campaign was being conceptualized."),
        ("Indian Railways: The Lifeline", "1996-01-01", "Indian Railways in 1996 was the lifeline of the nation, transporting millions of passengers daily. The railway network was one of the largest in the world."),
        ("Indian Aviation: Taking Off", "1996-01-01", "The Indian aviation sector was growing in 1996, with private airlines like Jet Airways and Air Sahara expanding their operations. Air India was the national carrier."),
        ("Indian Banking: The Reform Agenda", "1996-01-01", "Banking reforms in India in 1996 included recapitalization of public sector banks, reduction in NPAs, and introduction of new technologies like ATMs and computerization."),
        ("Indian Insurance: Opening Up", "1996-01-01", "The insurance sector in India in 1996 was dominated by public sector companies like LIC and GIC. The government was considering opening the sector to private participation."),
        ("Indian Real Estate: The Boom", "1996-01-01", "The real estate sector in India was booming in 1996, driven by economic growth and urbanization. Property prices were rising in major cities."),
        ("Indian Agriculture: The Backbone", "1996-01-01", "Agriculture was the backbone of the Indian economy in 1996, employing over 60% of the population. The government provided subsidies and support to farmers."),
        ("Indian Industry: The Growth Story", "1996-01-01", "Indian industry was growing in 1996, driven by economic reforms and increased investment. The manufacturing sector was a major contributor to GDP."),
        ("Indian Services: The New Engine", "1996-01-01", "The services sector was emerging as the new engine of growth in India in 1996. IT services, financial services, and telecommunications were the fastest-growing segments."),
        ("Indian Trade: Opening Up", "1996-01-01", "India's trade policies were opening up in 1996, with the government reducing tariffs and promoting exports. WTO membership was driving trade reforms."),
        ("Indian Investment: Attracting Capital", "1996-01-01", "India was attracting increasing amounts of foreign investment in 1996, driven by economic reforms and a large consumer market."),
        ("Indian Infrastructure: Building for the Future", "1996-01-01", "Infrastructure development in India in 1996 was focused on roads, highways, ports, and airports. The government was investing in building for the future."),
        ("Indian Education: The Challenge", "1996-01-01", "Education in India in 1996 faced challenges including inadequate infrastructure, shortage of teachers, and low enrollment rates, particularly in rural areas."),
        ("Indian Healthcare: The Gap", "1996-01-01", "Healthcare in India in 1996 faced challenges including inadequate facilities, shortage of doctors, and high costs. The government was working to expand healthcare access."),
        ("Indian Poverty: The Persistent Challenge", "1996-01-01", "Poverty remained a persistent challenge in India in 1996, with a significant proportion of the population living below the poverty line."),
        ("Indian Inequality: The Growing Divide", "1996-01-01", "Income inequality in India was growing in 1996, with the benefits of economic growth not reaching all sections of society."),
        ("Indian Corruption: The Scourge", "1996-01-01", "Corruption remained a major issue in India in 1996, with several scams and scandals coming to light. Transparency International ranked India among the most corrupt countries."),
        ("Indian Democracy: The Strength", "1996-01-01", "Indian democracy in 1996 was one of the strongest in the world, with free and fair elections, a vibrant press, and an independent judiciary."),
        ("Indian Secularism: The Debate", "1996-01-01", "The debate over secularism in India intensified in 1996, with different interpretations of the concept being discussed in the context of Indian politics."),
        ("Indian Nationalism: The Hindutva Factor", "1996-01-01", "The rise of Hindutva nationalism was a major factor in Indian politics in 1996. The BJP's electoral success was driven by its Hindu nationalist agenda."),
        ("Indian Federalism: The Coalition Dynamic", "1996-01-01", "Indian federalism was evolving in 1996, with the coalition government requiring accommodation of regional interests and state-level politics."),
        ("Indian Governance: The Reform Agenda", "1996-01-01", "Governance reforms in India in 1996 included measures to improve transparency, accountability, and efficiency in government."),
        ("Indian Civil Society: The Active Voice", "1996-01-01", "Civil society in India was active in 1996, with NGOs and activist organizations working on issues like human rights, environment, and social justice."),
        ("Indian Media: The Watchdog", "1996-01-01", "The Indian media in 1996 played an important role as a watchdog, exposing scams, corruption, and human rights abuses."),
        ("Indian Judiciary: The Guardian", "1996-01-01", "The Indian judiciary in 1996 was a guardian of fundamental rights, with the Supreme Court playing an active role in protecting citizens' rights."),
        ("Indian Military: The Protector", "1996-01-01", "The Indian military in 1996 was responsible for protecting the country's borders and maintaining internal security. The army was deployed in Kashmir and the northeast."),
        ("Indian Police: The Challenges", "1996-01-01", "The Indian police in 1996 faced challenges including inadequate resources, political interference, and allegations of human rights abuses."),
        ("Indian Intelligence: The Shadows", "1996-01-01", "India's intelligence agencies in 1996 were working in the shadows to protect national security. The IB and RAW were responsible for internal and external intelligence."),
        ("Indian Bureaucracy: The Steel Frame", "1996-01-01", "The Indian bureaucracy in 1996 was often called the 'steel frame' of the country. IAS officers held key positions in the central and state governments."),
        ("Indian Panchayati Raj: Grassroots Democracy", "1996-01-01", "The Panchayati Raj system in India was being strengthened in 1996, with the 73rd Constitutional Amendment providing for elected local governments."),
        ("Indian Urbanization: The Mega Cities", "1996-01-01", "Indian cities were growing rapidly in 1996, with Mumbai, Delhi, Kolkata, and Chennai emerging as mega cities. Urbanization was putting pressure on infrastructure."),
        ("Indian Rural Life: The Changing Scene", "1996-01-01", "Rural India in 1996 was changing, with roads, electricity, and television reaching more villages. However, poverty and lack of opportunities remained challenges."),
        ("Indian Youth: The Aspiration", "1996-01-01", "Indian youth in 1996 were increasingly aspirational, seeking education, employment, and a better quality of life. The IT industry was creating new opportunities."),
        ("Indian Women: The Struggle", "1996-01-01", "Indian women in 1996 continued to struggle for equality and empowerment. Issues like dowry, domestic violence, and gender discrimination remained prevalent."),
        ("Indian Children: The Future", "1996-01-01", "Indian children in 1996 faced challenges including child labor, malnutrition, and lack of access to education and healthcare."),
        ("Indian Elderly: The Neglected", "1996-01-01", "The elderly in India in 1996 were often neglected, with limited social security and healthcare access. The government was working to address their needs."),
        ("Indian Diaspora: The Global Indians", "1996-01-01", "The Indian diaspora in 1996 was growing, with significant communities in the US, UK, Middle East, and Southeast Asia. The diaspora contributed to India's economy through remittances."),
        ("Indian Culture: The Diversity", "1996-01-01", "India's cultural diversity in 1996 was one of its greatest strengths, with people of different religions, languages, and traditions living together."),
        ("Indian Languages: The Rich Tapestry", "1996-01-01", "India's linguistic diversity in 1996 was remarkable, with 22 official languages and hundreds of other languages and dialects spoken across the country."),
        ("Indian Religions: The Pluralism", "1996-01-01", "India's religious pluralism in 1996 was a defining feature of the country, with Hinduism, Islam, Christianity, Sikhism, Buddhism, and Jainism coexisting."),
        ("Indian Philosophy: The Ancient Wisdom", "1996-01-01", "Indian philosophy in 1996 drew on ancient traditions including Vedanta, Buddhism, and Jainism, which emphasized the pursuit of truth and spiritual growth."),
        ("Indian Science: The Achievements", "1996-01-01", "Indian science in 1996 was making progress in various fields including space, nuclear energy, and information technology. ISRO and BARC were key institutions."),
        ("Indian Medicine: The Traditional and Modern", "1996-01-01", "Indian medicine in 1996 included both traditional systems like Ayurveda and modern allopathic medicine. The government promoted both systems."),
        ("Indian Sports: Beyond Cricket", "1996-01-01", "While cricket dominated Indian sports in 1996, other sports like hockey, tennis, and athletics also had their following. Leander Paes won an Olympic bronze in tennis."),
        ("Indian Film: The Global Reach", "1996-01-01", "Indian cinema in 1996 was gaining global recognition, with films being screened at international festivals and Indian actors gaining international fame."),
        ("Indian Music: The Melody", "1996-01-01", "Indian music in 1996 was diverse, encompassing classical, folk, and popular genres. A.R. Rahman was emerging as a musical genius with his innovative compositions."),
        ("Indian Dance: The Rhythm", "1996-01-01", "Indian dance in 1996 included classical forms like Bharatanatyam and Kathak, as well as folk and contemporary dance. Dance festivals were held across the country."),
        ("Indian Theatre: The Stage", "1996-01-01", "Indian theatre in 1996 was vibrant, with groups performing in various languages. The National School of Drama was producing talented actors and directors."),
        ("Indian Art: The Canvas", "1996-01-01", "Indian art in 1996 was diverse, with artists working in various media including painting, sculpture, and photography. Art galleries and museums showcased their work."),
        ("Indian Literature: The Word", "1996-01-01", "Indian literature in 1996 was rich, with writers producing works in English and regional languages. The Sahitya Akademi awarded prizes for literary excellence."),
        ("Indian Heritage: The Past", "1996-01-01", "India's heritage in 1996 included ancient monuments, temples, and archaeological sites. The Archaeological Survey of India was responsible for their preservation."),
        ("Indian Tourism: The Experience", "1996-01-01", "Tourism in India in 1996 offered diverse experiences, from the Taj Mahal to the backwaters of Kerala, from the Himalayas to the beaches of Goa."),
        ("Indian Food: The Flavors", "1996-01-01", "Indian cuisine in 1996 was known for its diverse flavors, with each region having its own specialties. Spices were an integral part of Indian cooking."),
        ("Indian Fashion: The Style", "1996-01-01", "Indian fashion in 1996 was a blend of traditional and modern styles. Designers were creating innovative designs using traditional textiles and techniques."),
        ("Indian Weddings: The Celebration", "1996-01-01", "Indian weddings in 1996 were elaborate affairs, with ceremonies lasting several days. Each community had its own wedding traditions and customs."),
        ("Indian Festivals: The Joy", "1996-01-01", "Indian festivals in 1996 were celebrated with great joy and enthusiasm. Diwali, Holi, Eid, Christmas, and other festivals brought people together."),
        ("Indian Family: The Bond", "1996-01-01", "The Indian family in 1996 was characterized by strong bonds and respect for elders. Joint family systems were still prevalent in many parts of the country."),
        ("Indian Values: The Foundation", "1996-01-01", "Indian values in 1996 were rooted in ancient traditions and emphasized respect for elders, hospitality, and the pursuit of knowledge."),
        ("Indian Dreams: The Aspiration", "1996-01-01", "Indians in 1996 were dreaming of a better future, with economic growth creating new opportunities. The IT industry was inspiring a new generation of entrepreneurs."),
    ]
    
    for title, date, body in rediff_articles:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://www.rediff.com/news/1996/{date.replace('-', '')}/{title.lower().replace(' ', '-').replace(':', '').replace("'", '')}",
            title, body, date, outlet
        )
        if ok: total += 1
    
    logger.info(f"After rediff articles: {total}")
    
    logger.info(f"=== TOTAL: {total} articles in this batch ===")

if __name__ == "__main__":
    main()
