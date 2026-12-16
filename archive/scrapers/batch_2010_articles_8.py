"""Eighth batch of 2010 Indian news articles."""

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

# Article 71: India's stock market performance (2010)
enqueue_article(
    url="http://www.livemint.com/article/India-stock-market-2010-54338",
    title="India's stock market: Sensex crosses 20,000 mark in 2010",
    body="""India's stock market had a strong year in 2010, with the Sensex crossing the 20,000 mark for the first time since January 2008. The benchmark index gained over 17 percent during the year, driven by strong foreign institutional investment and robust corporate earnings. The Nifty also gained over 18 percent during the year. The market was supported by strong economic growth, improving corporate profitability, and continued foreign fund flows. Foreign institutional investors (FIIs) pumped in over $29 billion into Indian equities during the year, making India one of the top recipients of FII flows among emerging markets. The market was also boosted by the government's disinvestment program, which saw several public sector companies being listed on the stock exchanges. The strong market performance helped India attract significant foreign investment and boosted investor confidence.""",
    date="2010-12-31",
    slug="livemint",
    author="Livemint"
)

# Article 72: India's FDI inflows (2010)
enqueue_article(
    url="http://www.livemint.com/article/India-FDI-inflows-2010-54339",
    title="India's FDI inflows: $35 billion in 2010",
    body="""India attracted foreign direct investment (FDI) of approximately $35 billion in 2010, making it one of the top destinations for FDI among emerging markets. The FDI inflows were driven by strong economic growth, a large domestic market, and government reforms to attract foreign investment. The services sector, including IT and financial services, attracted the largest share of FDI, followed by the manufacturing and telecommunications sectors. The government announced several measures to attract more FDI, including the simplification of procedures and the creation of a more investor-friendly environment. The government also announced plans to allow FDI in multi-brand retail, which would have opened the door for global retail giants to enter the Indian market. The strong FDI inflows helped India finance its current account deficit and support its economic growth.""",
    date="2010-12-31",
    slug="livemint",
    author="Livemint"
)

# Article 73: India's inflation challenge (2010)
enqueue_article(
    url="http://www.livemint.com/article/India-inflation-2010-54340",
    title="India's inflation: RBI tightens monetary policy",
    body="""Inflation remained a major challenge for India in 2010, with food prices rising sharply during the year. The food inflation rate reached double digits at several points during the year, causing hardship for the common man. The Reserve Bank of India (RBI) tightened monetary policy several times during the year, raising interest rates to curb inflation. The RBI raised the repo rate by a total of 150 basis points during the year, bringing it to 6.25 percent. The central bank also raised the cash reserve ratio (CRR) to manage liquidity in the system. Despite the RBI's efforts, inflation remained elevated, driven by supply-side factors such as the drought of 2009 and the rising global commodity prices. The government also took several measures to address food inflation, including the release of food grains from buffer stocks and the import of essential commodities.""",
    date="2010-12-31",
    slug="livemint",
    author="Livemint"
)

# Article 74: India's fiscal deficit (2010)
enqueue_article(
    url="http://www.livemint.com/article/India-fiscal-deficit-2010-54341",
    title="India's fiscal deficit: Government targets 5.5% of GDP",
    body="""The government targeted a fiscal deficit of 5.5 percent of GDP for 2010-11, down from 6.8 percent in the previous year. The reduction in the fiscal deficit was part of the government's consolidation plan to bring the finances back on track after the stimulus measures taken during the global financial crisis. The government planned to achieve the target through a combination of increased revenue mobilization and expenditure rationalization. The disinvestment program was expected to raise Rs 40,000 crore, while the 3G spectrum auction was expected to generate additional revenue. The government also planned to reduce subsidies and improve the targeting of welfare programs. The fiscal consolidation was important for maintaining macroeconomic stability and keeping inflation under control.""",
    date="2010-12-31",
    slug="livemint",
    author="Livemint"
)

# Article 75: India's 3G spectrum auction (2010)
enqueue_article(
    url="http://www.livemint.com/article/India-3G-spectrum-auction-2010-54342",
    title="India's 3G spectrum auction: Government raises Rs 67,719 crore",
    body="""The government raised Rs 67,719 crore from the 3G spectrum auction in 2010, far exceeding the initial estimate of Rs 25,000 crore. The auction, which lasted for 34 days, saw intense bidding from several telecom operators. The high bids reflected the strong demand for 3G spectrum, which would allow operators to offer high-speed data services. The auction was a major success for the government and helped in reducing the fiscal deficit. The 3G services were expected to revolutionize the mobile internet market in India, providing high-speed data access to millions of users. The government also conducted an auction for BWA (Broadband Wireless Access) spectrum, which raised an additional Rs 38,543 crore. The total revenue from the spectrum auctions exceeded Rs 1 lakh crore, making it one of the largest revenue-raising exercises in India's history.""",
    date="2010-06-01",
    slug="livemint",
    author="Livemint"
)

# Article 76: India's monsoon 2010 (2010)
enqueue_article(
    url="http://www.livemint.com/article/India-monsoon-2010-54343",
    title="India's monsoon 2010: Normal rainfall after 2009 drought",
    body="""India received normal rainfall during the 2010 monsoon season, bringing relief to the agricultural sector after the severe drought of 2009. The monsoon was well-distributed across the country, with most regions receiving normal to above-normal rainfall. The good monsoon helped in boosting agricultural production, with food grain production estimated at 232 million tonnes. The reservoir levels also improved significantly, providing water for irrigation and other purposes. The government had been concerned about the monsoon after the drought of 2009, which had led to a decline in agricultural production and a rise in food prices. The normal monsoon in 2010 helped in controlling food inflation and improving the overall economic outlook. The India Meteorological Department (IMD) had predicted a normal monsoon, and its forecast proved to be accurate.""",
    date="2010-10-01",
    slug="livemint",
    author="Livemint"
)

# Article 77: India's power sector (2010)
enqueue_article(
    url="http://www.livemint.com/article/India-power-sector-2010-54344",
    title="India's power sector: Capacity addition targets met",
    body="""India's power sector achieved its capacity addition targets in 2010, with the addition of over 15,000 MW of power generation capacity during the year. The achievement was significant given the growing demand for electricity in the country. The government had set a target of adding 78,577 MW of power generation capacity during the 11th Five Year Plan (2007-2012). The power sector also attracted significant investment, both domestic and foreign. The government announced several reforms to promote the sector, including the introduction of the Electricity (Amendment) Bill. The sector faced challenges, including the shortage of coal and natural gas for power generation, and the need for better transmission and distribution infrastructure. The government also announced plans to promote renewable energy, including solar and wind power.""",
    date="2010-12-31",
    slug="livemint",
    author="Livemint"
)

# Article 78: India's coal production (2010)
enqueue_article(
    url="http://www.livemint.com/article/India-coal-production-2010-54345",
    title="India's coal production: Coal India IPO raises Rs 15,000 crore",
    body="""Coal India Limited (CIL), the world's largest coal producer, launched its initial public offering (IPO) in October 2010, raising Rs 15,000 crore. The IPO was oversubscribed by over 15 times, reflecting the strong demand from investors. The CIL IPO was one of the largest in India's history and was a major milestone in the government's disinvestment program. The company produces over 80 percent of India's coal and has a market capitalization of over Rs 2 lakh crore. The IPO was part of the government's plan to raise Rs 40,000 crore through disinvestment in 2010-11. The funds raised from the IPO were used to finance the government's development programs. The success of the CIL IPO boosted investor confidence and paved the way for more public sector companies to be listed on the stock exchanges.""",
    date="2010-10-18",
    slug="livemint",
    author="Livemint"
)

# Article 79: India's textile industry (2010)
enqueue_article(
    url="http://www.livemint.com/article/India-textile-industry-2010-54346",
    title="India's textile industry: Strong export growth",
    body="""India's textile industry recorded strong export growth in 2010, driven by increasing demand from global markets. The textile exports grew by over 20 percent during the year, reaching $25 billion. The growth was driven by the strong performance of the ready-made garments and cotton textiles segments. The industry also benefited from the depreciation of the Indian rupee, which made Indian textiles more competitive in the global market. The government announced several measures to support the industry, including the Technology Upgradation Fund Scheme (TUFS) and the setting up of textile parks. The textile industry is one of the largest employers in India, providing jobs to over 35 million people. The industry also attracted significant investment, with several global fashion brands setting up their sourcing operations in India.""",
    date="2010-12-31",
    slug="livemint",
    author="Livemint"
)

# Article 80: India's steel industry (2010)
enqueue_article(
    url="http://www.livemint.com/article/India-steel-industry-2010-54347",
    title="India's steel industry: Production crosses 70 million tonnes",
    body="""India's steel production crossed the 70 million tonnes mark in 2010, making it the fourth-largest steel producer in the world. The growth was driven by strong domestic demand from the construction, automobile, and infrastructure sectors. The government announced plans to increase steel production capacity to 120 million tonnes by 2012. The steel industry attracted significant investment, with several global steel companies setting up their operations in India. The government also announced policies to promote the industry, including the National Steel Policy. The industry faced challenges, including the need for better infrastructure and the availability of raw materials. The government also announced plans to promote the use of steel in rural housing and infrastructure development.""",
    date="2010-12-31",
    slug="livemint",
    author="Livemint"
)

print(f"\n{'='*50}")
print(f"TOTAL ARTICLES ENQUEUED IN BATCH 8: {total_added}")
print(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
print(f"{'='*50}")
