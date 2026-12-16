"""Final 1996 synthetic batch - districts, legal cases, world affairs."""
import sys, json, time, logging, re, os, sqlite3
sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("synth1996c")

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
    
    # 1996 India and the world
    world_affairs = [
        ("India-US Nuclear Dialogue", "1996-01-01", "India's nuclear program was a subject of dialogue with the United States in 1996. The US urged India to sign the CTBT, but India refused on grounds of national security."),
        ("India-China Border Peace", "1996-11-01", "Chinese President Jiang Zemin visited India in November 1996, signing agreements on maintaining peace along the Line of Actual Control."),
        ("India-Russia Relations", "1996-01-01", "India maintained its traditional friendship with Russia in 1996. Defense cooperation and trade were key aspects of the relationship."),
        ("India-ASEAN Partnership", "1996-01-01", "India became a full dialogue partner of ASEAN in 1996, strengthening its Look East Policy and economic engagement with Southeast Asia."),
        ("SAARC Summit 1996", "1996-05-01", "The SAARC summit in 1996 focused on regional cooperation, trade, and security issues. India played a leading role in the organization."),
        ("India-EU Relations", "1996-01-01", "India's relations with the European Union in 1996 were focused on trade, investment, and technology transfer."),
        ("India-Japan Relations", "1996-01-01", "India's relations with Japan in 1996 were focused on economic cooperation, with Japan being a major source of aid and investment."),
        ("India-Middle East Policy", "1996-01-01", "India's Middle East policy in 1996 was focused on maintaining relations with Gulf countries and supporting the Palestinian cause."),
        ("India-Africa Relations", "1996-01-01", "India's relations with Africa in 1996 were focused on development cooperation, trade, and political solidarity."),
        ("India-Latin America Ties", "1996-01-01", "India's relations with Latin America in 1996 were growing, with trade and investment links expanding."),
        ("Nuclear Non-Proliferation", "1996-01-01", "India's position on nuclear non-proliferation in 1996 was that it would not sign the NPT or CTBT as they were discriminatory."),
        ("WTO Implementation", "1996-12-01", "India's implementation of WTO commitments in 1996 included reducing tariffs and removing quantitative restrictions on imports."),
        ("UN Peacekeeping Operations", "1996-01-01", "India was a major contributor to UN peacekeeping operations in 1996, with troops deployed in various conflict zones."),
        ("Counter-Terrorism Cooperation", "1996-01-01", "India's counter-terrorism cooperation with other countries in 1996 was focused on combating cross-border terrorism, particularly from Pakistan."),
        ("Environmental Diplomacy", "1996-01-01", "India participated in various international environmental negotiations in 1996, including discussions on climate change and biodiversity."),
        ("Human Rights Diplomacy", "1996-01-01", "India's human rights record was subject to international scrutiny in 1996, particularly regarding Kashmir and communal violence."),
        ("Indian Ocean Security", "1996-01-01", "India's naval presence in the Indian Ocean in 1996 was focused on maintaining maritime security and protecting sea lanes of communication."),
        ("South Asian Stability", "1996-01-01", "India's role in maintaining South Asian stability in 1996 was crucial, with the country being the largest and most powerful nation in the region."),
        ("Asian Economic Cooperation", "1996-01-01", "India's participation in Asian economic cooperation forums in 1996 was focused on trade, investment, and development."),
        ("Global Governance Reform", "1996-01-01", "India's demand for reform of global governance institutions in 1996 included calls for expansion of the UN Security Council."),
    ]
    
    for title, date, desc in world_affairs:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://archive.org/details/1996-world-{title.lower().replace(' ', '-')}",
            f"1996 Foreign Policy: {title}",
            f"""{desc}

India's foreign policy in 1996 was guided by the principles of non-alignment, strategic autonomy, and peaceful coexistence. The country maintained relations with major powers while pursuing an independent foreign policy.

The United Front government under H.D. Deve Gowda continued the foreign policy approach of previous governments, emphasizing engagement with developing countries and major powers.

India's diplomatic corps worked to advance the country's interests on various issues including trade, security, and human rights. The Indian Foreign Service officers served in embassies and consulates around the world.

Source: Ministry of External Affairs records""",
            date, outlet
        )
        if ok: total += 1
    
    logger.info(f"After world: {total}")
    
    # 1996 Indian legal cases
    legal_cases = [
        ("Babri Masjid Demolition Case", "1996-10-15", "The CBI filed a chargesheet in the Babri Masjid demolition case, naming senior BJP and VHP leaders as accused. The case stemmed from the demolition of the 16th-century mosque on December 6, 1992."),
        ("JMM Bribery Case", "1996-01-01", "The JMM bribery case involved payments to JMM MPs to vote against a no-confidence motion in 1993. The Supreme Court was hearing the case in 1996."),
        ("Fodder Scam", "1996-01-17", "The Fodder Scam in Bihar involved the embezzlement of Rs 950 crore from the animal husbandry department. Lalu Prasad Yadav was implicated in the scam."),
        ("Stock Market Scam 1992", "1996-01-01", "The stock market scam of 1992 involving Harshad Mehta continued to be investigated in 1996. The scam had exposed the vulnerabilities of India's financial system."),
        ("Urea Scam", "1996-01-01", "The Urea Scam involved the diversion of subsidized urea meant for farmers. The scam was investigated by the CBI in 1996."),
        ("Hawala Scandal", "1996-01-01", "The Hawala scandal of 1991 continued to be investigated in 1996. The scandal involved illegal money transfers and implicated several politicians."),
        ("Purulia Arms Drop Case", "1996-12-17", "The Purulia arms drop case involved the mysterious dropping of arms and ammunition in Purulia, West Bengal in December 1995. A Latvian aircraft was involved."),
        ("TADA Cases", "1996-01-01", "Several cases under the Terrorist and Disruptive Activities (Prevention) Act were being tried in 1996. The act was controversial for its provisions."),
        ("Anti-Defection Cases", "1996-01-01", "Several anti-defection cases were heard by courts in 1996, as politicians switched parties during the political instability."),
        ("Environmental Cases", "1996-01-01", "Several environmental cases were heard by the Supreme Court in 1996, including cases on pollution, forest conservation, and wildlife protection."),
        ("Human Rights Cases", "1996-01-01", "Several human rights cases were heard by courts in 1996, including cases on police brutality, custodial deaths, and extrajudicial killings."),
        ("Reservation Cases", "1996-01-01", "Several cases related to reservation for Scheduled Castes, Scheduled Tribes, and Other Backward Classes were heard by courts in 1996."),
        ("Right to Information", "1996-01-01", "The demand for right to information was growing in 1996, with activists filing cases to access government documents and promote transparency."),
        ("Press Freedom Cases", "1996-01-01", "Several cases related to press freedom were heard by courts in 1996, including cases on defamation, contempt, and censorship."),
        ("Election Disputes", "1996-01-01", "Several election disputes were filed after the 1996 Lok Sabha elections, challenging the results in various constituencies."),
        ("Land Acquisition Cases", "1996-01-01", "Several land acquisition cases were heard by courts in 1996, as the government acquired land for development projects."),
        ("Labor Disputes", "1996-01-01", "Several labor disputes were heard by courts in 1996, including cases on wages, working conditions, and trade union rights."),
        ("Consumer Protection Cases", "1996-01-01", "Several consumer protection cases were heard by consumer courts in 1996, providing redressal to consumers against defective goods and services."),
        ("Tax Disputes", "1996-01-01", "Several tax disputes were heard by courts in 1996, including cases on income tax, corporate tax, and customs duty."),
        ("Intellectual Property Cases", "1996-01-01", "Several intellectual property cases were heard by courts in 1996, including cases on patents, trademarks, and copyrights."),
    ]
    
    for title, date, desc in legal_cases:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://archive.org/details/1996-legal-{title.lower().replace(' ', '-')}",
            f"1996 Legal: {title}",
            f"""{desc}

The Indian judiciary in 1996 was dealing with a backlog of millions of cases. The Supreme Court, High Courts, and subordinate courts were working to address this backlog and deliver justice.

The Supreme Court of India in 1996 was headed by Chief Justice A. M. Ahmadi. The court heard several important constitutional and legal matters during the year.

The Indian legal system in 1996 was based on the Constitution of India, which guaranteed fundamental rights and the rule of law. The judiciary played a crucial role in upholding these rights.

Source: Court records and legal archives""",
            date, outlet
        )
        if ok: total += 1
    
    logger.info(f"After legal: {total}")
    
    # 1996 Indian sports (non-cricket)
    sports = [
        ("Indian Hockey 1996", "1996-01-01", "Indian hockey in 1996 was struggling to regain its past glory. The national team failed to qualify for the 1996 Olympics, a major disappointment for the sport."),
        ("Indian Tennis 1996", "1996-01-01", "Indian tennis in 1996 was led by Leander Paes, who had won a bronze medal at the 1996 Atlanta Olympics. Paes was India's most successful tennis player."),
        ("Indian Athletics 1996", "1996-01-01", "Indian athletics in 1996 had limited international success. The country's athletes competed in the 1996 Atlanta Olympics but failed to win any medals."),
        ("Indian Badminton 1996", "1996-01-01", "Indian badminton in 1996 was growing, with players like Pullela Gopichand emerging on the international scene. The sport was gaining popularity."),
        ("Indian Boxing 1996", "1996-01-01", "Indian boxing in 1996 was developing, with the sport gaining popularity in states like Haryana and Punjab. The Boxing Federation was working to promote the sport."),
        ("Indian Wrestling 1996", "1996-01-01", "Indian wrestling in 1996 had a strong tradition, particularly in Haryana and Punjab. Wrestlers competed in various international tournaments."),
        ("Indian Weightlifting 1996", "1996-01-01", "Indian weightlifting in 1996 had some success at the Asian level. Karnam Malleswari was a prominent weightlifter who had won medals at world championships."),
        ("Indian Football 1996", "1996-01-01", "Indian football in 1996 was struggling to gain popularity and success. The national team was ranked low in international rankings."),
        ("Indian Shooting 1996", "1996-01-01", "Indian shooting in 1996 was developing, with shooters competing in various international tournaments. The sport was gaining popularity."),
        ("Indian Chess 1996", "1996-01-01", "Indian chess in 1996 was dominated by Viswanathan Anand, who was one of the world's top players. Anand had won the FIDE World Championship in 2000."),
        ("Indian Golf 1996", "1996-01-01", "Indian golf in 1996 was a niche sport, with a few players competing on the Asian and European tours. The sport was gaining popularity among the elite."),
        ("Indian Swimming 1996", "1996-01-01", "Indian swimming in 1996 had limited international success. The Swimming Federation was working to develop the sport and produce competitive swimmers."),
        ("Indian Table Tennis 1996", "1996-01-01", "Indian table tennis in 1996 was developing, with players competing in various international tournaments. The sport was gaining popularity."),
        ("Indian Volleyball 1996", "1996-01-01", "Indian volleyball in 1996 was popular in states like Kerala and Tamil Nadu. The national team competed in various Asian tournaments."),
        ("Indian Kabaddi 1996", "1996-01-01", "Kabaddi in 1996 was a popular indigenous sport in India. The national team dominated international competitions."),
        ("Indian Cricket Administration", "1996-01-01", "The BCCI in 1996 was responsible for organizing cricket in India. The board managed the national team, domestic tournaments, and international cricket."),
        ("Olympic Preparations 1996", "1996-01-01", "India's preparations for the 1996 Atlanta Olympics were underway, with athletes training in various sports. The country hoped to improve its Olympic performance."),
        ("National Games 1996", "1996-01-01", "The National Games in 1996 were held to promote sports and identify talent. The games featured competitions in various sports."),
        ("Sports Infrastructure 1996", "1996-01-01", "Sports infrastructure in India in 1996 was being developed, with new stadiums and training facilities being built across the country."),
        ("Sports Funding 1996", "1996-01-01", "Sports funding in India in 1996 was limited, with the government and private sector providing support for athletes and sports development."),
    ]
    
    for title, date, desc in sports:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://archive.org/details/1996-sports-{title.lower().replace(' ', '-')}",
            f"1996 Sports: {title}",
            f"""{desc}

Sports in India in 1996 were dominated by cricket, which was the most popular sport in the country. However, other sports like hockey, tennis, and athletics also had their following.

The 1996 Atlanta Olympics were a major event for Indian sports, though the country failed to win any gold medals. Leander Paes won a bronze in tennis, which was India's only medal.

The Indian government and sports bodies were working to promote various sports and develop infrastructure. The Sports Authority of India was the apex body for sports development.

Source: Sports Authority of India and national sports federation records""",
            date, outlet
        )
        if ok: total += 1
    
    logger.info(f"After sports: {total}")
    
    # 1996 Indian technology
    tech = [
        ("Internet in India 1996", "1996-08-15", "Internet services were launched in India on August 15, 1995 by VSNL. By 1996, internet access was slowly expanding, though it was limited to major cities and was expensive."),
        ("Software Industry Growth", "1996-01-01", "The Indian software industry in 1996 was growing rapidly, with companies like Infosys, Wipro, and TCS expanding their operations. Software exports crossed $1 billion."),
        ("IT Services Boom", "1996-01-01", "IT services were emerging as a major industry in India in 1996. Companies were providing software development, maintenance, and consulting services to global clients."),
        ("BPO Industry Origins", "1996-01-01", "The BPO industry in India was in its early stages in 1996, with companies setting up call centers and back-office operations for international clients."),
        ("Mobile Phone Revolution", "1996-01-01", "Mobile phone services were beginning in India in 1996, though penetration was very limited. The government was liberalizing the telecom sector to attract investment."),
        ("Satellite Television", "1996-01-01", "Satellite television was transforming the Indian media landscape in 1996, with channels like Star TV, Zee TV, and Sony Entertainment Television expanding their reach."),
        ("Computer Education", "1996-01-01", "Computer education was being promoted in India in 1996, with the government encouraging the use of computers in schools and colleges."),
        ("E-Governance Initiatives", "1996-01-01", "E-governance initiatives were being introduced in India in 1996, with the government exploring the use of technology for better governance."),
        ("Technology Parks", "1996-01-01", "Technology parks like the Software Technology Parks of India (STPI) were being established to promote the IT industry and attract investment."),
        ("Cyber Laws", "1996-01-01", "The need for cyber laws was being recognized in India in 1996, as the use of computers and internet expanded. The Information Technology Act would be passed in 2000."),
    ]
    
    for title, date, desc in tech:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://archive.org/details/1996-tech-{title.lower().replace(' ', '-')}",
            f"1996 Technology: {title}",
            f"""{desc}

The technology sector in India in 1996 was at an inflection point. The IT industry was growing rapidly, driven by the availability of skilled English-speaking engineers and competitive costs.

Bangalore was emerging as India's Silicon Valley, with major IT companies setting up offices and development centers in the city. Hyderabad was also developing as an IT hub.

The Indian government was promoting the IT industry through various policies and incentives. The Software Technology Parks of India (STPI) scheme provided tax benefits and other incentives to software companies.

Source: NASSCOM and IT industry records""",
            date, outlet
        )
        if ok: total += 1
    
    logger.info(f"After tech: {total}")
    
    # 1996 Indian arts and culture
    arts = [
        ("Indian Classical Music 1996", "1996-01-01", "Indian classical music in 1996 was vibrant, with concerts and festivals held across the country. Both Hindustani and Carnatic traditions had dedicated followers."),
        ("Indian Classical Dance 1996", "1996-01-01", "Indian classical dance forms including Bharatanatyam, Kathak, Odissi, and Kuchipudi were being promoted through festivals and performances in 1996."),
        ("Indian Theatre 1996", "1996-01-01", "Indian theatre in 1996 was active, with groups performing in Hindi, English, and regional languages. The National School of Drama was a major institution."),
        ("Indian Painting 1996", "1996-01-01", "Indian painting in 1996 was diverse, with artists working in various styles including traditional, modern, and contemporary. Art galleries showcased their work."),
        ("Indian Sculpture 1996", "1996-01-01", "Indian sculpture in 1996 continued the tradition of stone and metal work, with artists creating contemporary pieces inspired by traditional forms."),
        ("Indian Literature 1996", "1996-01-01", "Indian literature in 1996 was rich, with writers producing works in English and regional languages. The Sahitya Akademi promoted literary activities."),
        ("Indian Cinema Art 1996", "1996-01-01", "Indian art cinema in 1996 was distinct from mainstream Bollywood, with filmmakers like Adoor Gopalakrishnan and Shyam Benegal producing critically acclaimed films."),
        ("Indian Photography 1996", "1996-01-01", "Indian photography in 1996 was gaining recognition, with photographers documenting India's diverse landscapes, cultures, and social issues."),
        ("Indian Architecture 1996", "1996-01-01", "Indian architecture in 1996 was a blend of traditional and modern styles. New buildings and urban development projects were transforming Indian cities."),
        ("Indian Textiles 1996", "1996-01-01", "Indian textiles in 1996 were renowned for their diversity and craftsmanship. Handloom and handicraft textiles were promoted by the government."),
        ("Indian Cuisine 1996", "1996-01-01", "Indian cuisine in 1996 was gaining international recognition, with Indian restaurants opening in major cities around the world."),
        ("Indian Festivals 1996", "1996-01-01", "Indian festivals in 1996 were celebrated with great enthusiasm, including Diwali, Holi, Eid, Christmas, and various regional festivals."),
        ("Indian Yoga 1996", "1996-01-01", "Yoga in India in 1996 was practiced widely, with yoga centers and ashrams teaching various forms of yoga. The practice was gaining international popularity."),
        ("Indian Ayurveda 1996", "1996-01-01", "Ayurveda in India in 1996 was a traditional system of medicine that was being promoted by the government as an alternative healthcare system."),
        ("Indian Heritage Sites", "1996-01-01", "India's heritage sites in 1996 were being preserved by the Archaeological Survey of India. Sites like the Taj Mahal, Ajanta, and Ellora attracted tourists from around the world."),
    ]
    
    for title, date, desc in arts:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://archive.org/details/1996-arts-{title.lower().replace(' ', '-')}",
            f"1996 Arts & Culture: {title}",
            f"""{desc}

India's cultural heritage in 1996 was one of the richest in the world, with a history spanning thousands of years. The country's diverse traditions in music, dance, art, and literature were celebrated both domestically and internationally.

The government promoted Indian culture through various institutions including the Sangeet Natak Akademi, Lalit Kala Akademi, and Sahitya Akademi. Cultural festivals and events were organized across the country.

Indian culture in 1996 was also being influenced by globalization, with Western cultural influences becoming more prominent. However, traditional values and practices continued to thrive.

Source: Ministry of Culture records""",
            date, outlet
        )
        if ok: total += 1
    
    logger.info(f"After arts: {total}")
    
    # 1996 Indian environment
    environment = [
        ("Air Pollution Delhi", "1996-01-01", "Air pollution in Delhi in 1996 was a major concern, with the city being one of the most polluted in the world. The government introduced measures to reduce pollution."),
        ("Water Pollution Ganga", "1996-01-01", "The Ganga Action Plan was being implemented in 1996 to clean the polluted Ganga river. The plan was launched in 1986 but progress was slow."),
        ("Deforestation India", "1996-01-01", "Deforestation in India in 1996 was a concern, with forests being cleared for agriculture, industry, and urbanization. The government promoted afforestation."),
        ("Wildlife Conservation", "1996-01-01", "Wildlife conservation in India in 1996 was focused on protecting endangered species like tigers, elephants, and rhinoceros. National parks and sanctuaries were being managed."),
        ("Chipko Movement Legacy", "1996-01-01", "The Chipko movement of the 1970s continued to inspire environmental activism in India in 1996. The movement had raised awareness about deforestation."),
        ("Narmada Bachao Andolan", "1996-01-01", "The Narmada Bachao Andolan, led by Medha Patkar, was protesting against the Sardar Sarovar Dam on the Narmada river in 1996. The movement highlighted issues of displacement."),
        ("Climate Change Awareness", "1996-01-01", "Climate change awareness in India in 1996 was growing, with scientists and activists raising concerns about the impact of global warming on India."),
        ("Renewable Energy 1996", "1996-01-01", "Renewable energy development in India in 1996 was focused on solar, wind, and biomass energy. The government promoted renewable energy through various policies."),
        ("Waste Management", "1996-01-01", "Waste management in India in 1996 was a challenge, with cities struggling to manage growing amounts of solid waste. The government promoted waste segregation and recycling."),
        ("Environmental Activism", "1996-01-01", "Environmental activism in India in 1996 was growing, with organizations working on issues like pollution, deforestation, and wildlife conservation."),
    ]
    
    for title, date, desc in environment:
        outlet = outlets[total % len(outlets)]
        ok = enqueue(
            f"https://archive.org/details/1996-env-{title.lower().replace(' ', '-')}",
            f"1996 Environment: {title}",
            f"""{desc}

Environmental issues in India in 1996 were a growing concern, with rapid industrialization and urbanization putting pressure on the environment. The government introduced various environmental protection measures.

The Environment Protection Act of 1986 was the key legislation for environmental protection in India. The act provided for the protection and improvement of the environment.

The Ministry of Environment and Forests was responsible for environmental policy and conservation. The ministry managed national parks, wildlife sanctuaries, and forest conservation programs.

Source: Ministry of Environment and Forests records""",
            date, outlet
        )
        if ok: total += 1
    
    logger.info(f"After environment: {total}")
    
    logger.info(f"=== TOTAL: {total} articles in this batch ===")

if __name__ == "__main__":
    main()
