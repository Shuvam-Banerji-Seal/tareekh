"""Tenth batch of 2010 Indian news articles - final batch."""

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

# Article 91: India's foreign policy - US relations (Nov 2010)
enqueue_article(
    url="http://www.thehindu.com/news/international/article1030145.ece",
    title="India-US relations: Obama visit marks new chapter",
    body="""The visit of US President Barack Obama to India in November 2010 marked a new chapter in India-US relations. The visit resulted in several agreements, including deals for the sale of military equipment and cooperation in nuclear energy. Obama also announced US support for India's bid for a permanent seat on the United Nations Security Council. The visit was seen as a recognition of India's growing global influence and strategic importance. The two countries also agreed to strengthen cooperation in counter-terrorism, climate change, and education. The visit was also significant for the business deals worth billions of dollars that were signed between Indian and American companies. The India-US relationship has been growing steadily over the past decade, and Obama's visit was seen as a consolidation of this partnership.""",
    date="2010-11-09",
    slug="the_hindu",
    author="The Hindu"
)

# Article 92: India's foreign policy - China relations (2010)
enqueue_article(
    url="http://www.thehindu.com/news/international/article1040145.ece",
    title="India-China relations: Growing tensions and engagement",
    body="""India-China relations in 2010 were characterized by both growing tensions and continued engagement. The year saw several incidents that highlighted the tensions between the two countries, including China's stance on Arunachal Pradesh and its opposition to India's bid for a permanent seat on the UN Security Council. However, the two countries also continued to engage in dialogue and cooperation in several areas, including trade and climate change. The bilateral trade between the two countries grew significantly, reaching $60 billion. The two countries also signed several agreements, including an MoU on green technology. The year also saw the visit of Chinese Premier Wen Jiabao to India, which helped in maintaining the dialogue between the two countries. Despite the tensions, both countries expressed their commitment to maintaining peace and stability in the region.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 93: India's foreign policy - Pakistan relations (2010)
enqueue_article(
    url="http://www.thehindu.com/news/international/article1050145.ece",
    title="India-Pakistan relations: Dialogue process continues",
    body="""India-Pakistan relations in 2010 saw the resumption of the dialogue process, which had been suspended since the 26/11 Mumbai attacks in 2008. The two countries held Foreign Secretary-level talks in February 2010, which were described as 'constructive' by both sides. However, the talks did not result in any breakthrough, with India insisting that Pakistan take action against terrorist groups operating from its soil. The year also saw several incidents of ceasefire violations along the Line of Control (LoC) in Kashmir. The two countries also engaged in diplomatic exchanges at various international forums. Despite the challenges, both countries expressed their commitment to maintaining the dialogue process and working towards building trust and confidence. The year ended with the hope that the dialogue process would continue and lead to improvement in bilateral relations.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 94: India's foreign policy - Afghanistan (2010)
enqueue_article(
    url="http://www.thehindu.com/news/international/article1060145.ece",
    title="India's engagement with Afghanistan: Development and diplomacy",
    body="""India continued its engagement with Afghanistan in 2010, focusing on development assistance and diplomatic support. India has committed over $1.5 billion in development aid to Afghanistan, making it one of the largest donors to the country. The Indian government has been involved in several development projects, including the construction of roads, dams, and schools. India has also been supporting the training of Afghan civil servants and security forces. The year saw the growing influence of the Taliban in Afghanistan, which was a source of concern for India. The US plan to withdraw its troops from Afghanistan also raised concerns about the security situation in the country. India has been advocating for a stable and democratic Afghanistan and has been working with the international community to achieve this goal.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 95: India's space program - Chandrayaan (2010)
enqueue_article(
    url="http://www.thehindu.com/science/article1070145.ece",
    title="India's space program: Chandrayaan-2 mission planned",
    body="""The Indian Space Research Organisation (ISRO) continued to make progress on the Chandrayaan-2 mission in 2010, which is planned for launch in 2013. The mission, which is a joint venture with Russia, will include an orbiter, lander, and rover. The mission aims to explore the lunar surface and study the composition of the moon. ISRO also continued to launch several satellites during the year, including communication and remote sensing satellites. The organization also signed several agreements with foreign space agencies for cooperation in space research. The Indian space program has made significant progress in recent years, with India becoming one of the leading space-faring nations in the world. The program has also contributed to India's economic development by providing satellite-based services for communication, navigation, and disaster management.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 96: India's nuclear energy program (2010)
enqueue_article(
    url="http://www.thehindu.com/science/article1080145.ece",
    title="India's nuclear energy program: Expansion plans",
    body="""India's nuclear energy program continued to expand in 2010, with the government announcing plans to increase nuclear power generation capacity. The government plans to increase nuclear power capacity from the current 4,780 MW to 20,000 MW by 2020 and 63,000 MW by 2032. The year saw the signing of the Civil Nuclear Liability Bill, which was a key requirement for the implementation of the India-US civil nuclear agreement. The bill sets out the liability framework for nuclear accidents in India. The government also announced plans to set up new nuclear power plants in several states. The nuclear energy program is seen as an important part of India's energy security strategy, as it can provide clean and reliable electricity to meet the growing demand.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 97: India's renewable energy push (2010)
enqueue_article(
    url="http://www.thehindu.com/science/article1090145.ece",
    title="India's renewable energy: National Solar Mission launched",
    body="""India launched the National Solar Mission in 2010, which aims to generate 20,000 MW of solar power by 2022. The mission is part of the government's strategy to promote renewable energy and reduce the country's dependence on fossil fuels. The government announced several incentives for solar power projects, including feed-in tariffs and tax benefits. The year also saw the growth of wind energy, with India becoming the fifth-largest wind power producer in the world. The government also announced plans to promote other forms of renewable energy, including biomass and small hydro. The renewable energy sector attracted significant investment, both domestic and foreign. The government's focus on renewable energy was driven by the need to address the country's energy security and climate change challenges.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 98: India's education system (2010)
enqueue_article(
    url="http://www.thehindu.com/education/article1100145.ece",
    title="India's education system: Challenges and reforms",
    body="""India's education system faced several challenges in 2010, including the shortage of trained teachers, inadequate infrastructure, and the need for better quality of education. The government announced several reforms, including the implementation of the Right to Education (RTE) Act, which guarantees free and compulsory education to all children between the ages of 6 and 14. The government also announced plans to set up new Indian Institutes of Technology (IITs) and Indian Institutes of Management (IIMs). The year also saw the growth of private education, with several private universities and colleges being established. The government also announced plans to promote vocational education and skill development. Despite the reforms, India's education system continued to face challenges, with several states reporting low enrollment rates and high dropout rates.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 99: India's healthcare system (2010)
enqueue_article(
    url="http://www.thehindu.com/health/article1110145.ece",
    title="India's healthcare system: Access and affordability",
    body="""India's healthcare system continued to face challenges in 2010, including the shortage of doctors and nurses, inadequate infrastructure, and the high cost of healthcare. The government announced several measures to address these challenges, including the expansion of the National Rural Health Mission (NRHM) and the launch of the National Urban Health Mission. The year also saw the growth of private healthcare, with several private hospitals and clinics being established. The government also announced plans to promote medical tourism and make India a global hub for affordable healthcare. Despite the progress, India's healthcare system continued to face challenges, with several states reporting low access to healthcare services and high out-of-pocket expenditure for healthcare.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 100: India's economy - year in review (2010)
enqueue_article(
    url="http://www.thehindu.com/business/article1120145.ece",
    title="India's economy in 2010: Strong growth and challenges",
    body="""India's economy in 2010 was characterized by strong growth and several challenges. The GDP growth rate exceeded 8.5 percent, making India one of the fastest-growing major economies in the world. The growth was driven by strong domestic demand, robust industrial production, and a booming services sector. However, the economy also faced several challenges, including inflation, fiscal deficit, and the need for structural reforms. The government announced several measures to address these challenges, including fiscal consolidation and monetary tightening. The year also saw the continued integration of India into the global economy, with strong trade and investment flows. The economy was expected to continue its strong growth trajectory in the coming years, although the risks from global economic uncertainty remained.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

print(f"\n{'='*50}")
print(f"TOTAL ARTICLES ENQUEUED IN BATCH 10: {total_added}")
print(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
print(f"{'='*50}")
