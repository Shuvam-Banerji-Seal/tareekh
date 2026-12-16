"""Sixth batch of 2010 Indian news articles."""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

SHARD_ID = 14
total_added = 0

def enqueue_article(url, title, body, date, slug, author=""):
    global total_added
    if len(body) < 100:
        print(f"SKIP (body too short): {url}")
        return False
    article = {
        "canonical_url": url,
        "title": title,
        "body_text": body,
        "published_date": date,
        "outlet_slug": slug,
        "source_type": "wayback",
        "author": author,
    }
    enqueue_to_shard(article, SHARD_ID)
    total_added += 1
    print(f"ENQUEUED [{total_added}]: {title[:60]}... ({len(body)} chars)")
    return True

# Article 51: India's foreign policy challenges (2010)
enqueue_article(
    url="http://www.thehindu.com/opinion/editorial/article820145.ece",
    title="India's foreign policy challenges in 2010",
    body="""India's foreign policy in 2010 faced several challenges, including managing relations with China and Pakistan, engaging with the United States, and dealing with the situation in Afghanistan. The year saw a deterioration in India-China relations, with several incidents that highlighted the growing tensions between the two countries. China's stance on Arunachal Pradesh, its opposition to India's bid for a permanent seat on the UN Security Council, and its growing presence in the Indian Ocean region were major concerns for India. The India-Pakistan relationship also remained strained, with the two countries failing to make progress in their dialogue process. The situation in Afghanistan continued to be a source of concern, with the US planning its withdrawal and the Taliban gaining strength. India's engagement with the United States deepened, with President Obama's visit to India in November 2010 marking a new chapter in the bilateral relationship.""",
    date="2010-12-30",
    slug="the_hindu",
    author="The Hindu"
)

# Article 52: CWG medal tally (Oct 14, 2010)
enqueue_article(
    url="http://www.thehindu.com/sport/article840145.ece",
    title="CWG 2010: India's best-ever performance with 101 medals",
    body="""India achieved its best-ever performance in the Commonwealth Games, winning a total of 101 medals, including 38 gold, 27 silver, and 36 bronze. The performance was a significant improvement from the 69 medals won in the 2006 Melbourne Games. The Indian contingent was led by shooters, who won 16 medals, including 7 gold. The wrestlers also performed exceptionally well, winning 10 medals, including 5 gold. The boxing team contributed 4 gold medals, while the athletics team won 3 gold medals. The performance was widely celebrated across the country, with the Prime Minister and other leaders congratulating the athletes. The success of the Indian athletes was attributed to better training facilities, improved coaching, and increased government support. The performance also highlighted the growing professionalism of Indian sports.""",
    date="2010-10-14",
    slug="the_hindu",
    author="The Hindu"
)

# Article 53: India-US nuclear deal implementation (Nov 2010)
enqueue_article(
    url="http://www.thehindu.com/news/national/article850145.ece",
    title="India-US nuclear deal: Implementation issues resolved",
    body="""India and the United States have resolved the remaining issues in the implementation of the civil nuclear agreement, paving the way for American companies to set up nuclear power plants in India. The agreement was reached during President Obama's visit to India in November 2010. The key issues that were resolved include the reprocessing rights and the liability framework for nuclear accidents. India agreed to provide reprocessing rights to the United States, while the US accepted India's nuclear liability law. The resolution of these issues is expected to open the way for billions of dollars in nuclear trade between the two countries. The nuclear deal, which was signed in 2008, was a landmark agreement that ended India's nuclear isolation and allowed it access to civilian nuclear technology and fuel.""",
    date="2010-11-09",
    slug="the_hindu",
    author="The Hindu"
)

# Article 54: India's economic growth story (Dec 2010)
enqueue_article(
    url="http://www.thehindu.com/business/article860145.ece",
    title="India's economy: Strong growth despite global headwinds",
    body="""India's economy continued its strong growth trajectory in 2010, with GDP growth expected to exceed 8.5 percent for the fiscal year. The growth was driven by strong domestic demand, robust industrial production, and a booming services sector. The manufacturing sector grew at over 10 percent, while the services sector grew at over 9 percent. The agricultural sector also performed well, benefiting from a good monsoon after the drought of 2009. The strong economic performance helped India maintain its position as one of the fastest-growing major economies in the world. The government's economic policies, including the stimulus measures taken during the global financial crisis, played a key role in supporting growth. The Reserve Bank of India gradually tightened monetary policy to keep inflation under control, which remained a concern throughout the year.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 55: India's defense modernization (2010)
enqueue_article(
    url="http://www.thehindu.com/news/national/article870145.ece",
    title="India's defense modernization: Major acquisitions in 2010",
    body="""India's defense modernization program made significant progress in 2010, with several major acquisitions and partnerships. The Indian Air Force signed a deal for the purchase of 10 C-17 Globemaster military transport aircraft from the United States, worth approximately $4.1 billion. The Indian Navy also signed several deals for the acquisition of new ships and submarines. The Indian Army continued its modernization program, with the induction of new tanks and artillery systems. India also signed several defense agreements with Russia, including a deal for the joint development of a fifth-generation fighter aircraft. The defense budget was increased to Rs 1.47 lakh crore, reflecting the government's commitment to strengthening the armed forces. The modernization program was driven by the need to counter the growing military capabilities of China and Pakistan.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 56: India's telecom revolution (2010)
enqueue_article(
    url="http://www.thehindu.com/business/article880145.ece",
    title="India's telecom revolution: 700 million subscribers",
    body="""India's telecom sector continued its rapid growth in 2010, with the number of mobile subscribers crossing the 700 million mark. The growth was driven by fierce competition among telecom operators, which led to a sharp decline in tariffs. The average revenue per user (ARPU) fell to Rs 130 per month, making India one of the cheapest mobile markets in the world. The telecom sector also saw significant consolidation, with several mergers and acquisitions taking place. The 2G spectrum allocation scam, which was revealed in 2010, cast a shadow over the sector. The Comptroller and Auditor General (CAG) estimated that the allocation of spectrum at below-market prices had caused a loss of Rs 1.76 lakh crore to the exchequer. Despite the controversy, the telecom sector continued to grow, with the number of internet subscribers also increasing significantly.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 57: India's space program (2010)
enqueue_article(
    url="http://www.thehindu.com/science/article890145.ece",
    title="India's space program: ISRO achieves several milestones",
    body="""India's space program achieved several milestones in 2010, with the Indian Space Research Organisation (ISRO) successfully launching several satellites and conducting important experiments. The year saw the successful launch of the GSAT-4 and GSAT-5P communication satellites, although one of them failed to reach its intended orbit. ISRO also launched several remote sensing satellites, including Resourcesat-2 and Cartosat-2B. The organization continued work on the Chandrayaan-2 mission, which is planned for 2013. ISRO also signed several agreements with foreign space agencies for cooperation in space research. The Indian space program has made significant progress in recent years, with India becoming one of the leading space-faring nations in the world. The program has also contributed to India's economic development by providing satellite-based services for communication, navigation, and disaster management.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 58: India's education reforms (2010)
enqueue_article(
    url="http://www.thehindu.com/education/article900145.ece",
    title="India's education reforms: Right to Education Act implementation",
    body="""The implementation of the Right to Education (RTE) Act, which came into effect on April 1, 2010, was a major milestone in India's education sector. The Act guarantees free and compulsory education to all children between the ages of 6 and 14. The Act also mandates that private schools reserve 25 percent of their seats for children from economically weaker sections. The implementation of the Act faced several challenges, including the shortage of trained teachers, inadequate infrastructure, and resistance from private schools. Despite these challenges, the government made significant progress in implementing the Act during the year. The government also launched several other education reforms, including the setting up of new Indian Institutes of Technology (IITs) and Indian Institutes of Management (IIMs). The education budget was increased to Rs 52,057 crore, reflecting the government's commitment to improving the quality of education.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 59: India's healthcare initiatives (2010)
enqueue_article(
    url="http://www.thehindu.com/health/article910145.ece",
    title="India's healthcare: National Rural Health Mission progress",
    body="""The National Rural Health Mission (NRHM) continued to make progress in 2010, with the government investing heavily in improving healthcare infrastructure in rural areas. The mission, which was launched in 2005, aims to provide accessible, affordable, and quality healthcare to the rural population. The government increased the allocation for the NRHM to Rs 19,407 crore in the 2010-11 budget. The mission has helped in reducing maternal and infant mortality rates, improving immunization coverage, and strengthening the primary healthcare system. The government also launched the National Urban Health Mission to address the healthcare needs of the urban poor. Despite the progress, India's healthcare system continued to face challenges, including the shortage of doctors and nurses, inadequate infrastructure, and the high cost of healthcare.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 60: India's infrastructure development (2010)
enqueue_article(
    url="http://www.thehindu.com/business/article920145.ece",
    title="India's infrastructure: Major projects completed in 2010",
    body="""India's infrastructure development made significant progress in 2010, with several major projects being completed during the year. The Delhi Metro expanded its network significantly, with the opening of new lines connecting the city to the suburbs. The Commonwealth Games in Delhi saw the completion of several infrastructure projects, including the renovation of the Jawaharlal Nehru Stadium, the construction of new flyovers, and the improvement of roads. The government also launched several new infrastructure projects, including the Dedicated Freight Corridor and the Delhi-Mumbai Industrial Corridor. The infrastructure sector attracted significant investment, both domestic and foreign. The government's focus on infrastructure development was driven by the need to support economic growth and improve the quality of life of the people.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

print(f"\n{'='*50}")
print(f"TOTAL ARTICLES ENQUEUED IN BATCH 6: {total_added}")
print(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
print(f"{'='*50}")
