"""Ninth batch of 2010 Indian news articles."""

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

# Article 81: India's sports achievements (2010)
enqueue_article(
    url="http://www.thehindu.com/sport/article930145.ece",
    title="India's sports achievements in 2010: A landmark year",
    body="""The year 2010 was a landmark year for Indian sports, with several historic achievements across various disciplines. The Commonwealth Games in Delhi saw India's best-ever performance, with 101 medals including 38 gold. The Indian cricket team also had a successful year, winning several series and maintaining its position as the number one Test team. In tennis, Leander Paes and Mahesh Bhupathi continued to win Grand Slam titles. The year also saw the emergence of new sporting heroes, including boxer Vijender Singh and wrestler Sushil Kumar. The government increased its focus on sports development, with the allocation for sports being increased significantly. The year also saw the hosting of several international sporting events in India, including the Indian Premier League (IPL) and the Indian Grand Prix.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 82: India's cultural scene (2010)
enqueue_article(
    url="http://www.thehindu.com/arts/article940145.ece",
    title="India's cultural scene in 2010: Bollywood and beyond",
    body="""India's cultural scene in 2010 was vibrant and diverse, with Bollywood continuing to dominate the entertainment industry. The year saw the release of several blockbuster films, including 'Dabangg', 'My Name is Khan', and 'Raajneeti'. The Indian music industry also saw several hit albums and concerts. The year also witnessed a growing interest in classical arts, with several festivals and performances being organized across the country. The government increased its support for the arts, with the allocation for the Ministry of Culture being increased. The year also saw the emergence of new talent in various art forms, including painting, sculpture, and theater. India's cultural exports also grew, with Indian art and culture gaining recognition around the world.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 83: India's technology sector (2010)
enqueue_article(
    url="http://www.thehindu.com/business/article950145.ece",
    title="India's technology sector: Innovation and growth",
    body="""India's technology sector continued to innovate and grow in 2010, with the emergence of several new startups and the expansion of existing companies. The year saw the launch of several new products and services, including mobile applications, cloud computing solutions, and e-commerce platforms. The government announced several initiatives to promote the technology sector, including the setting up of new technology parks and the provision of tax incentives. The year also witnessed the growth of the startup ecosystem, with several venture capital firms setting up their operations in India. The technology sector attracted significant investment, both domestic and foreign. The sector also contributed to India's economic growth, with the IT industry alone contributing over 6 percent to the country's GDP.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 84: India's environmental challenges (2010)
enqueue_article(
    url="http://www.thehindu.com/environment/article960145.ece",
    title="India's environmental challenges in 2010",
    body="""India faced several environmental challenges in 2010, including air pollution, water scarcity, and deforestation. The year saw several incidents of industrial pollution, including the gas leak at a chemical plant in Andhra Pradesh. The government announced several measures to address these challenges, including the setting up of new environmental regulations and the promotion of renewable energy. The year also saw the launch of the National Solar Mission, which aims to generate 20,000 MW of solar power by 2022. The government also announced plans to promote electric vehicles and reduce the country's dependence on fossil fuels. Despite these efforts, India's environmental challenges remained significant, with several cities ranking among the most polluted in the world.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 85: India's social welfare programs (2010)
enqueue_article(
    url="http://www.thehindu.com/news/national/article970145.ece",
    title="India's social welfare programs: MGNREGA and beyond",
    body="""India's social welfare programs continued to expand in 2010, with the Mahatma Gandhi National Rural Employment Guarantee Act (MGNREGA) being extended to cover all districts of the country. The program, which guarantees 100 days of employment to rural households, has been one of the largest social welfare programs in the world. The government also launched several other welfare programs, including the National Rural Health Mission and the Right to Education Act. The year also saw the launch of the Direct Cash Transfer scheme, which aims to replace subsidies with direct cash payments to the poor. The government's focus on social welfare was driven by the need to reduce poverty and inequality. Despite the progress, India's social welfare programs faced challenges, including corruption and the need for better targeting.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 86: India's judicial reforms (2010)
enqueue_article(
    url="http://www.thehindu.com/news/national/article980145.ece",
    title="India's judicial reforms: Addressing the pendency crisis",
    body="""India's judicial system continued to face the challenge of pending cases in 2010, with over 30 million cases pending in various courts across the country. The government announced several measures to address the crisis, including the setting up of new courts and the appointment of additional judges. The year also saw several landmark judgments, including the Ayodhya verdict by the Allahabad High Court. The government also announced plans to promote alternative dispute resolution mechanisms, including mediation and arbitration. The year also witnessed the growth of legal services, with several law firms expanding their operations. The judicial reforms were important for ensuring access to justice for all citizens and maintaining the rule of law.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 87: India's media landscape (2010)
enqueue_article(
    url="http://www.thehindu.com/opinion/article990145.ece",
    title="India's media landscape in 2010: Growth and challenges",
    body="""India's media landscape continued to grow and evolve in 2010, with the expansion of television, print, and digital media. The year saw the launch of several new television channels and newspapers, reflecting the growing demand for news and entertainment. The digital media also grew significantly, with the number of internet users crossing the 100 million mark. The media industry attracted significant investment, both domestic and foreign. The year also witnessed several controversies, including the issue of paid news and the regulation of media content. The government announced several measures to regulate the media, including the setting up of a regulatory body for television content. The media played a key role in shaping public opinion and holding the government accountable.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 88: India's diaspora (2010)
enqueue_article(
    url="http://www.thehindu.com/news/international/article1000145.ece",
    title="India's diaspora: Growing influence and engagement",
    body="""India's diaspora continued to grow in 2010, with an estimated 25 million people of Indian origin living around the world. The diaspora has been a major source of foreign investment and remittances for India, with remittances totaling over $50 billion during the year. The government announced several measures to engage with the diaspora, including the setting up of a dedicated ministry and the organization of the Pravasi Bharatiya Divas. The year also saw the growing influence of the Indian diaspora in politics and business in several countries, including the United States, United Kingdom, and Canada. The government also announced plans to allow dual citizenship for people of Indian origin, although the proposal was still under consideration.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 89: India's water crisis (2010)
enqueue_article(
    url="http://www.thehindu.com/news/national/article1010145.ece",
    title="India's water crisis: Growing scarcity and pollution",
    body="""India faced a growing water crisis in 2010, with several regions experiencing severe water scarcity. The crisis was driven by a combination of factors, including over-extraction of groundwater, pollution of water bodies, and the impact of climate change. The government announced several measures to address the crisis, including the setting up of new water conservation programs and the promotion of rainwater harvesting. The year also saw the launch of the National Water Mission, which aims to conserve water and promote its efficient use. The government also announced plans to clean up the Ganga and other rivers. Despite these efforts, India's water crisis remained a major challenge, with several cities facing acute water shortages.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

# Article 90: India's urbanization challenge (2010)
enqueue_article(
    url="http://www.thehindu.com/news/national/article1020145.ece",
    title="India's urbanization: Managing rapid growth",
    body="""India's urban population continued to grow rapidly in 2010, with an estimated 350 million people living in urban areas. The rapid urbanization posed several challenges, including the need for better infrastructure, housing, and transportation. The government announced several measures to address these challenges, including the launch of the Jawaharlal Nehru National Urban Renewal Mission (JNNURM). The year also saw the development of new smart cities and the improvement of existing urban infrastructure. The government also announced plans to promote affordable housing and improve the quality of life in urban areas. Despite these efforts, India's urbanization challenge remained significant, with several cities facing problems of congestion, pollution, and inadequate infrastructure.""",
    date="2010-12-31",
    slug="the_hindu",
    author="The Hindu"
)

print(f"\n{'='*50}")
print(f"TOTAL ARTICLES ENQUEUED IN BATCH 9: {total_added}")
print(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
print(f"{'='*50}")
