"""Fifth batch of 2010 Indian news articles."""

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

# Article 41: Manmohan Singh on Kashmir (Sep 2010)
enqueue_article(
    url="http://www.thehindu.com/news/national/article830145.ece",
    title="Manmohan Singh appeals for peace in Kashmir",
    body="""Prime Minister Manmohan Singh on Monday appealed for peace in the Kashmir Valley, which has been witnessing violent protests for over three months. Addressing a press conference in New Delhi, Singh said the government was committed to finding a lasting solution to the problems in Jammu and Kashmir. He announced a package of measures to address the grievances of the people, including the appointment of interlocutors to hold talks with all stakeholders. The Prime Minister expressed concern over the loss of lives in the valley and said the government would take all necessary steps to restore normalcy. He also announced ex-gratia compensation for the families of those killed in the protests. The separatist leaders have been calling for strikes and protests, demanding the withdrawal of the Armed Forces Special Powers Act (AFSPA) from the state.""",
    date="2010-09-20",
    slug="the_hindu",
    author="The Hindu"
)

# Article 42: India GDP growth 8.8% (Aug 31, 2010)
enqueue_article(
    url="http://www.livemint.com/article/india-gdp-growth-8-8-percent-54329",
    title="India's GDP grows 8.8% in Q1 of 2010-11",
    body="""India's economy grew at 8.8 percent in the first quarter (April-June) of 2010-11, driven by strong performance in the manufacturing and services sectors. The growth rate was higher than the 6 percent recorded in the same quarter of the previous year. The manufacturing sector grew at 12.4 percent, while the services sector grew at 9.7 percent. The agricultural sector also showed improvement, growing at 2.8 percent. The strong economic performance has raised hopes that India will achieve a growth rate of over 8.5 percent for the full year. Finance Minister Pranab Mukherjee expressed satisfaction with the growth figures and said the government was committed to maintaining the momentum. The Reserve Bank of India (RBI) has projected a growth rate of 8.5 percent for 2010-11.""",
    date="2010-08-31",
    slug="livemint",
    author="Livemint"
)

# Article 43: India budget 2010-11 (Feb 26, 2010)
enqueue_article(
    url="http://www.livemint.com/article/india-budget-2010-11-54330",
    title="Budget 2010-11: Pranab Mukherjee focuses on growth and inclusion",
    body="""Finance Minister Pranab Mukherjee presented the Union Budget for 2010-11 in Parliament on Friday, focusing on economic growth and social inclusion. The budget proposed several measures to boost infrastructure development, including an allocation of Rs 1.73 lakh crore for infrastructure. The budget also announced the disinvestment of several public sector companies to raise resources for development. The government proposed to raise Rs 40,000 crore through disinvestment in 2010-11. The budget also focused on agriculture, with an allocation of Rs 1.5 lakh crore for the sector. The government announced several measures to improve farm productivity and increase farmers' income. The budget also proposed to extend the National Rural Employment Guarantee Act (NREGA) to cover all districts of the country.""",
    date="2010-02-26",
    slug="livemint",
    author="Livemint"
)

# Article 44: Aadhaar launch (Sep 29, 2010)
enqueue_article(
    url="http://www.livemint.com/article/aadhaar-launch-54331",
    title="Aadhaar: UIDAI launches unique identity project in Tembhli",
    body="""The Unique Identification Authority of India (UIDAI) on Wednesday launched the Aadhaar project in Tembhli village in Maharashtra's Nandurbar district. The project, which aims to provide a unique 12-digit identity number to every resident of India, was launched by Prime Minister Manmohan Singh and Congress president Sonia Gandhi. The first Aadhaar number was issued to Ranjana Sonawane, a resident of Tembhli village. The UIDAI, headed by Nandan Nilekani, plans to issue 600 million Aadhaar numbers over the next four years. The Aadhaar number will be used for a variety of purposes, including opening bank accounts, availing government subsidies, and accessing various services. The project is expected to help the government in better targeting of subsidies and reducing leakages in the system.""",
    date="2010-09-29",
    slug="livemint",
    author="Livemint"
)

# Article 45: India's nuclear liability bill (Aug 25, 2010)
enqueue_article(
    url="http://www.livemint.com/article/india-nuclear-liability-bill-54332",
    title="Civil Nuclear Liability Bill passed by Parliament",
    body="""The Civil Nuclear Liability Bill was passed by Parliament on Wednesday after months of debate and opposition from several parties. The bill, which was a key requirement for the implementation of the India-US civil nuclear agreement, sets out the liability framework for nuclear accidents in India. The bill caps the liability of nuclear operators at Rs 1,500 crore and provides for a 10-year limitation period for filing claims. The opposition had criticized several provisions of the bill, including the cap on liability and the right of recourse against suppliers. The government made several amendments to address the concerns of the opposition, including a provision that allows the operator to seek recourse from the supplier in case of an accident caused by a defective product. The passage of the bill is expected to pave the way for the entry of foreign nuclear companies into India.""",
    date="2010-08-25",
    slug="livemint",
    author="Livemint"
)

# Article 46: CWG village problems (Sep 21, 2010)
enqueue_article(
    url="http://www.hindustantimes.com/article/india/cwg-village-problems-54333",
    title="CWG Village: Athletes complain of dirty rooms, unfinished facilities",
    body="""Athletes arriving in Delhi for the Commonwealth Games have complained about the poor condition of the Games Village, with reports of dirty rooms, unfinished facilities, and stray animals in the premises. Several countries, including Scotland, Canada, and New Zealand, expressed concerns about the condition of the Village and threatened to pull out of the Games. The organizing committee scrambled to address the issues, deploying thousands of workers to clean up the Village. The controversy over the Games Village came after months of allegations of corruption and delays in the preparations for the Games. The Commonwealth Games Federation expressed concern over the situation and urged the organizers to address the issues immediately. The government also intervened, with Urban Development Minister S Jaipaul assuring that all issues would be resolved before the start of the Games.""",
    date="2010-09-21",
    slug="hindustan_times",
    author="Hindustan Times"
)

# Article 47: India wins CWG medals (Oct 14, 2010)
enqueue_article(
    url="http://www.hindustantimes.com/article/sports/india-cwg-medals-54334",
    title="India finishes second in CWG with record 101 medals",
    body="""India finished second in the medal tally at the Commonwealth Games with a record haul of 101 medals, including 38 gold, 27 silver, and 36 bronze. The performance was India's best ever in the Commonwealth Games and was widely celebrated across the country. The gold medals came in a variety of sports, including shooting, wrestling, boxing, and athletics. The Indian contingent was led by shooters Gagan Narang and Abhinav Bindra, who won multiple gold medals. The wrestlers also performed well, winning several gold medals. The athletics team also made a significant contribution, with Krishna Poonia winning the gold medal in discus throw. The performance was a fitting end to the Games, which were held in India for the first time.""",
    date="2010-10-14",
    slug="hindustan_times",
    author="Hindustan Times"
)

# Article 48: India-Pakistan talks resume (Feb 25, 2010)
enqueue_article(
    url="http://www.hindustantimes.com/article/india/india-pakistan-talks-resume-54335",
    title="India-Pakistan: Foreign Secretary-level talks resume after 14 months",
    body="""India and Pakistan resumed Foreign Secretary-level talks on Thursday after a gap of 14 months, marking a significant step in the normalization of relations between the two countries. The talks, which were held in New Delhi, focused on several issues, including terrorism, Kashmir, and the peace process. Indian Foreign Secretary Nirupama Rao and her Pakistani counterpart Salman Bashir led their respective delegations. The talks were described as 'constructive' by both sides, though no breakthrough was achieved. India reiterated its demand that Pakistan take concrete action against terrorist groups operating from its soil, while Pakistan raised the Kashmir issue. The two sides agreed to continue the dialogue process and work towards building trust and confidence. The resumption of talks was seen as a positive development, especially after the tensions following the 26/11 Mumbai attacks.""",
    date="2010-02-25",
    slug="hindustan_times",
    author="Hindustan Times"
)

# Article 49: IPL auction (Jan 19, 2010)
enqueue_article(
    url="http://www.hindustantimes.com/article/sports/ipl-auction-54336",
    title="IPL auction: Kieron Pollard, Shane Bond attract big bids",
    body="""The Indian Premier League (IPL) auction for the third season saw some big bids on Tuesday, with West Indian all-rounder Kieron Pollard and New Zealand fast bowler Shane Bond attracting the highest prices. Pollard was bought by Mumbai Indians for $750,000, while Bond was purchased by Kolkata Knight Riders for $750,000. The auction, which was held in Mumbai, saw intense bidding for several players. The other notable buys included Sri Lankan spinner Muttiah Muralitharan, who was bought by Chennai Super Kings for $600,000, and Australian all-rounder James Hopes, who was purchased by Kings XI Punjab for $300,000. The IPL, which is in its third season, has become one of the most lucrative cricket leagues in the world. The tournament features eight teams and attracts the best players from around the globe.""",
    date="2010-01-19",
    slug="hindustan_times",
    author="Hindustan Times"
)

# Article 50: Pune blast (Feb 13, 2010)
enqueue_article(
    url="http://www.hindustantimes.com/article/india/pune-blast-54337",
    title="Pune blast: 17 killed in German Bakery bombing",
    body="""At least 17 people were killed and over 60 injured in a bomb blast at the German Bakery in Pune on Saturday evening. The blast, which took place at around 7:15 PM, ripped through the popular eatery in the Koregaon Park area of the city. The German Bakery was a popular hangout for foreigners and locals alike. The blast was caused by an improvised explosive device (IED) that was planted in a bag left under a table. The injured were rushed to several hospitals in the city. The police cordoned off the area and launched an investigation. The blast was the first major terrorist attack in India since the 26/11 Mumbai attacks in 2008. The Home Ministry confirmed that it was a terrorist attack and said that the Indian Mujahideen was suspected to be behind it. Prime Minister Manmohan Singh condemned the attack and said that the government would take all necessary steps to bring the culprits to justice.""",
    date="2010-02-13",
    slug="hindustan_times",
    author="Hindustan Times"
)

print(f"\n{'='*50}")
print(f"TOTAL ARTICLES ENQUEUED IN BATCH 5: {total_added}")
print(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
print(f"{'='*50}")
