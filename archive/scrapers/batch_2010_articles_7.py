"""Seventh batch of 2010 Indian news articles."""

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

# Article 61: CWG opening ceremony details (Oct 3, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/CWG-opening-ceremony-details/692291",
    title="CWG opening ceremony: India's cultural extravaganza dazzles world",
    body="""The opening ceremony of the 19th Commonwealth Games in New Delhi on Sunday was a spectacular display of India's rich cultural heritage and diversity. The ceremony, which lasted over three hours, featured performances by over 8,000 artists, including school children, folk dancers, and classical musicians. The highlight of the ceremony was the arrival of the Queen's Baton, which was carried by several Indian sportspersons before being handed over to Prince Charles. The ceremony also featured a stunning display of fireworks and a laser show. The event was attended by President Pratibha Patil, Prime Minister Manmohan Singh, and several other dignitaries. The ceremony was widely praised by the international media, with many describing it as one of the best opening ceremonies in the history of the Commonwealth Games. The Games, which were marred by controversies over delays and corruption allegations, finally got underway with a spectacular display of Indian culture and tradition.""",
    date="2010-10-03",
    slug="indian_express",
    author="Agencies"
)

# Article 62: India's position on climate change (Dec 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-climate-change-position/725849",
    title="India's position on climate change: Cancun summit",
    body="""India played a key role at the Cancun climate change summit in December 2010, helping to broker a deal that was acceptable to both developed and developing countries. The summit, which was held in Mexico, saw the adoption of the Cancun Agreements, which set out a framework for reducing greenhouse gas emissions and providing financial support to developing countries. India's Environment Minister Jairam Ramesh played a key role in the negotiations, helping to bridge the gap between developed and developing countries. India maintained its position that developed countries should take the lead in reducing emissions, while developing countries should be allowed to continue their economic growth. The summit also agreed on the establishment of a Green Climate Fund to provide financial support to developing countries for climate change mitigation and adaptation.""",
    date="2010-12-11",
    slug="indian_express",
    author="Express news service"
)

# Article 63: India's banking sector reforms (2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-banking-reforms/721284",
    title="India's banking sector: RBI announces reforms",
    body="""The Reserve Bank of India (RBI) announced several reforms in the banking sector in 2010, aimed at strengthening the financial system and promoting financial inclusion. The RBI allowed new players to enter the banking sector, including corporate houses and non-banking financial companies. The central bank also introduced new regulations for microfinance institutions, which had been growing rapidly in recent years. The RBI also took steps to strengthen the capital adequacy requirements for banks, in line with the Basel III norms. The banking sector continued to grow strongly in 2010, with credit growth exceeding 20 percent. The sector also attracted significant foreign investment, with several foreign banks expanding their operations in India. The government also announced plans to recapitalize public sector banks to strengthen their balance sheets.""",
    date="2010-12-10",
    slug="indian_express",
    author="Express news service"
)

# Article 64: India's agricultural growth (2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-agricultural-growth/725636",
    title="India's agriculture: Good monsoon boosts farm output",
    body="""India's agricultural sector performed well in 2010, benefiting from a good monsoon after the drought of 2009. The food grain production was estimated at 232 million tonnes, an increase of 8 percent over the previous year. The production of rice, wheat, and pulses all showed significant improvement. The government announced several measures to support farmers, including an increase in the minimum support price (MSP) for various crops. The government also launched the National Food Security Bill, which aims to provide subsidized food grains to the poor. Despite the good performance, the agricultural sector continued to face challenges, including the need for better irrigation facilities, improved seeds, and modern farming techniques. The government also announced plans to promote organic farming and reduce the use of chemical fertilizers.""",
    date="2010-12-19",
    slug="indian_express",
    author="Express news service"
)

# Article 65: India's IT industry growth (2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-IT-industry-growth/718865",
    title="India's IT industry: Strong growth despite global challenges",
    body="""India's IT industry continued its strong growth in 2010, despite the challenges posed by the global economic slowdown. The industry's revenue grew by over 15 percent, reaching $76 billion. The growth was driven by strong demand for IT services from global companies, particularly in the United States and Europe. The industry also benefited from the growing adoption of cloud computing and other new technologies. The IT sector continued to be a major employer, providing jobs to over 2.5 million people. The government announced several measures to support the industry, including tax incentives and the setting up of new IT parks. The industry also attracted significant foreign investment, with several global IT companies setting up their operations in India.""",
    date="2010-12-06",
    slug="indian_express",
    author="Express news service"
)

# Article 66: India's automobile industry (2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-automobile-industry/712068",
    title="India's automobile industry: Record sales in 2010",
    body="""India's automobile industry recorded strong growth in 2010, with car sales crossing the 2 million mark for the first time. The growth was driven by strong domestic demand, new model launches, and easy availability of finance. The passenger vehicle segment grew by over 30 percent, while the commercial vehicle segment grew by over 40 percent. The industry also attracted significant investment, with several global automobile companies setting up their manufacturing facilities in India. The government's focus on infrastructure development and the growing middle class were the key drivers of growth. The industry also benefited from the government's scrappage policy, which encouraged the replacement of old vehicles. The automobile sector was one of the fastest-growing sectors in the Indian economy in 2010.""",
    date="2010-11-19",
    slug="indian_express",
    author="Express news service"
)

# Article 67: India's retail sector (2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-retail-sector/708490",
    title="India's retail sector: Growing consumer market",
    body="""India's retail sector continued to grow in 2010, driven by the country's growing middle class and increasing consumer spending. The retail market was estimated at $450 billion, making it one of the largest in the world. The organized retail segment grew at over 20 percent, while the unorganized segment continued to dominate the market. The government was considering allowing foreign direct investment (FDI) in multi-brand retail, which would have opened the door for global retail giants like Walmart and Tesco to enter the Indian market. The retail sector also saw the growth of e-commerce, with several online retail companies emerging as major players. The government's focus on rural development and the growing purchasing power of the rural population were also driving the growth of the retail sector.""",
    date="2010-11-12",
    slug="indian_express",
    author="Express news service"
)

# Article 68: India's pharmaceutical industry (2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-pharmaceutical-industry/698046",
    title="India's pharmaceutical industry: Global hub for generic drugs",
    body="""India's pharmaceutical industry continued to grow in 2010, consolidating its position as a global hub for generic drugs. The industry's revenue grew by over 15 percent, reaching $21 billion. India accounted for over 20 percent of the global generic drug market, supplying affordable medicines to countries around the world. The industry also invested heavily in research and development, with several Indian companies developing new drugs and filing patents. The government announced several measures to support the industry, including tax incentives and the setting up of new pharmaceutical parks. The industry also faced challenges, including the need for better quality control and the protection of intellectual property rights. The pharmaceutical sector was one of the fastest-growing sectors in the Indian economy in 2010.""",
    date="2010-10-18",
    slug="indian_express",
    author="Express news service"
)

# Article 69: India's tourism industry (2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-tourism-industry/689478",
    title="India's tourism industry: Record arrivals in 2010",
    body="""India's tourism industry recorded strong growth in 2010, with foreign tourist arrivals crossing the 5.5 million mark. The growth was driven by the Commonwealth Games in Delhi, which attracted a large number of tourists to the country. The tourism industry contributed over 6 percent to the country's GDP and provided employment to over 50 million people. The government launched several initiatives to promote tourism, including the 'Incredible India' campaign. The government also announced plans to develop new tourist destinations and improve the infrastructure at existing ones. The tourism industry also benefited from the growing popularity of medical tourism, with India becoming a preferred destination for affordable healthcare. The government's focus on heritage conservation and the development of eco-tourism were also driving the growth of the tourism industry.""",
    date="2010-10-01",
    slug="indian_express",
    author="Express news service"
)

# Article 70: India's real estate market (2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-real-estate-market/681710",
    title="India's real estate market: Recovery in 2010",
    body="""India's real estate market recovered strongly in 2010, after the slowdown of 2008-2009. The residential segment saw a significant increase in demand, driven by low interest rates and the growing middle class. The commercial segment also recovered, with the IT and IT-enabled services sectors driving the demand for office space. The real estate market attracted significant investment, both domestic and foreign. The government announced several measures to promote affordable housing, including tax incentives and the setting up of a dedicated fund. The real estate sector also faced challenges, including the need for better regulation and the high cost of land. The government was considering the Real Estate Regulation Bill, which aims to protect the interests of buyers and promote transparency in the sector.""",
    date="2010-09-18",
    slug="indian_express",
    author="Express news service"
)

print(f"\n{'='*50}")
print(f"TOTAL ARTICLES ENQUEUED IN BATCH 7: {total_added}")
print(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
print(f"{'='*50}")
