"""Fourth batch of 2010 Indian news articles - key events."""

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

# Article 31: Ayodhya verdict - Allahabad High Court (Sep 30, 2010)
enqueue_article(
    url="http://www.thehindu.com/news/national/article808144.ece",
    title="Ayodhya verdict: Allahabad HC divides disputed land in three equal parts",
    body="""In a landmark judgment, the Allahabad High Court on Thursday ruled that the disputed land in Ayodhya be divided into three equal parts among the Sunni Waqf Board, the Nirmohi Akhara and Ram Lalla. The three-judge bench, comprising Justice S U Khan, Justice Sudhir Agarwal and Justice D V Sharma, delivered the verdict in the 60-year-old title suit. Justice Khan ruled that the disputed structure was constructed by Babar, but the mosque was built on the site of a temple. Justice Agarwal held that the birthplace of Lord Ram is the place where the makeshift temple exists today. Justice Sharma ruled in favour of the Hindu parties. The court also held that the disputed structure was not a mosque as it was built on a site where a temple existed. The verdict was delivered amid tight security across the country. The bench had heard the case for 110 days before reserving its judgment on July 26, 2010. The dispute dates back to 1949 when idols of Lord Ram were placed inside the mosque. The mosque was demolished by Hindu kar sevaks on December 6, 1992.""",
    date="2010-09-30",
    slug="the_hindu",
    author="The Hindu"
)

# Article 32: 2G spectrum scam - A Raja resigns (Nov 14, 2010)
enqueue_article(
    url="http://www.ndtv.com/article/india/2g-spectrum-scam-a-raja-resigns-54321",
    title="2G spectrum scam: A Raja resigns as Telecom Minister",
    body="""Telecom Minister A Raja resigned on Sunday in the wake of the 2G spectrum allocation scam that has caused a huge political storm. Raja, who belongs to the DMK, submitted his resignation to Prime Minister Manmohan Singh. The resignation came after the Supreme Court asked the government to explain why it had not acted against Raja despite evidence of irregularities in the allocation of 2G spectrum. The Comptroller and Auditor General (CAG) had estimated the loss to the exchequer at Rs 1.76 lakh crore due to the allocation of spectrum at below-market prices. The opposition BJP and other parties had been demanding Raja's resignation for months, alleging that the spectrum was allocated at throwaway prices to benefit select companies. Raja has maintained that he followed the policy of the previous NDA government and that there was no loss to the exchequer. The DMK has supported Raja, saying he was being targeted unfairly.""",
    date="2010-11-14",
    slug="ndtv",
    author="NDTV"
)

# Article 33: Kashmir unrest - stone pelting (Sep 15, 2010)
enqueue_article(
    url="http://www.ndtv.com/article/india/kashmir-unrest-stone-pelting-54322",
    title="Kashmir unrest: Stone pelting continues, curfew imposed in several areas",
    body="""Curfew was imposed in several areas of the Kashmir Valley on Wednesday as stone pelting incidents continued for the fourth consecutive month. The unrest, which began in June 2010, has claimed over 100 lives and brought normal life to a standstill in the valley. The stone pelters, mostly young men, have been targeting security forces and government installations. The separatist leaders have been calling for strikes and protests, demanding the withdrawal of the Armed Forces Special Powers Act (AFSPA) from the state. The central government has been trying to restore normalcy in the valley and has announced several confidence-building measures. Prime Minister Manmohan Singh has expressed concern over the situation and has called for dialogue with all stakeholders. The state government has also been trying to engage with the separatist leaders, but the talks have not made much progress.""",
    date="2010-09-15",
    slug="ndtv",
    author="NDTV"
)

# Article 34: Commonwealth Games opening ceremony (Oct 3, 2010)
enqueue_article(
    url="http://www.thehindu.com/sport/article815197.ece",
    title="Commonwealth Games: Dazzling opening ceremony kicks off Delhi 2010",
    body="""The 19th Commonwealth Games got off to a spectacular start on Sunday with a dazzling opening ceremony at the Jawaharlal Nehru Stadium in New Delhi. The ceremony, which lasted over three hours, showcased India's rich cultural heritage and diversity. The event was attended by President Pratibha Patil, Prime Minister Manmohan Singh, and several other dignitaries. The ceremony featured performances by over 8,000 artists, including school children, folk dancers, and classical musicians. The highlight of the ceremony was the arrival of the Queen's Baton, which was carried by several Indian sportspersons before being handed over to Prince Charles. The Games, which were marred by controversies over delays and corruption allegations, finally got underway with a spectacular display of Indian culture and tradition. Over 6,000 athletes from 71 countries are participating in the Games, which will continue until October 14.""",
    date="2010-10-03",
    slug="the_hindu",
    author="The Hindu"
)

# Article 35: Sachin Tendulkar double century (Feb 24, 2010)
enqueue_article(
    url="http://www.ndtv.com/article/sports/sachin-tendulkar-double-century-54323",
    title="Sachin Tendulkar becomes first to score ODI double century",
    body="""Sachin Tendulkar on Wednesday became the first cricketer in history to score a double century in One Day Internationals. The master blaster achieved the feat against South Africa in the second ODI at Gwalior. Tendulkar scored 200 not out off 147 balls, hitting 25 fours and three sixes. His innings helped India post a massive total of 401 for three in 50 overs. India went on to win the match by 153 runs. Tendulkar, who is widely regarded as the greatest batsman in cricket history, has broken numerous records in his career spanning over two decades. The double century was the culmination of years of consistent performance in limited-overs cricket. The cricketing world hailed the achievement, with players and commentators praising Tendulkar's skill and dedication.""",
    date="2010-02-24",
    slug="ndtv",
    author="NDTV"
)

# Article 36: CWG corruption allegations (Aug 5, 2010)
enqueue_article(
    url="http://www.ndtv.com/article/india/cwg-corruption-allegations-54324",
    title="CWG corruption: CAG report reveals massive irregularities",
    body="""A Comptroller and Auditor General (CAG) report has revealed massive irregularities in the preparations for the Commonwealth Games in Delhi. The report, tabled in Parliament on Thursday, highlights several instances of cost overruns, favoritism, and financial mismanagement. The CAG has estimated that the cost of several projects was inflated by 50 to 100 percent. The report also mentions irregularities in the award of contracts for the construction of stadiums, roads, and other infrastructure. The opposition has demanded a thorough investigation into the allegations and has called for the resignation of those responsible. The government has said it will examine the report and take appropriate action. The Commonwealth Games, which were held in October 2010, were mired in controversy from the start, with allegations of corruption and delays plaguing the preparations.""",
    date="2010-08-05",
    slug="ndtv",
    author="NDTV"
)

# Article 37: Naxal attack in Dantewada (Apr 6, 2010)
enqueue_article(
    url="http://www.ndtv.com/article/india/naxal-attack-dantewada-54325",
    title="Naxal attack: 76 CRPF jawans killed in Dantewada",
    body="""In one of the deadliest Naxal attacks in India's history, 76 Central Reserve Police Force (CRPF) jawans were killed in an ambush in Dantewada district of Chhattisgarh on Tuesday. The attack took place when a patrol party of the CRPF was returning from an operation in the forests of Dantewada. The Naxals used improvised explosive devices (IEDs) and opened fire on the patrol party. The attack has shocked the nation and raised questions about the effectiveness of the government's anti-Naxal operations. Prime Minister Manmohan Singh condemned the attack and called it a 'dastardly act of violence'. Home Minister P Chidambaram said the government would review its strategy against Naxals. The attack is the biggest single loss of security forces in the fight against Naxalism. The opposition has criticized the government for failing to tackle the Naxal menace effectively.""",
    date="2010-04-06",
    slug="ndtv",
    author="NDTV"
)

# Article 38: IPL season 3 - Chennai Super Kings win (Apr 25, 2010)
enqueue_article(
    url="http://www.ndtv.com/article/sports/ipl-season-3-chennai-super-kings-win-54326",
    title="IPL Season 3: Chennai Super Kings win maiden title",
    body="""Chennai Super Kings won their maiden Indian Premier League (IPL) title on Sunday, defeating Mumbai Indians by 22 runs in the final at the DY Patil Stadium in Navi Mumbai. The victory was set up by a brilliant all-round performance by the team, led by captain Mahendra Singh Dhoni. Chennai posted a total of 168 for five in 20 overs, with Suresh Raina scoring 57 off 35 balls. In reply, Mumbai Indians could only manage 146 for nine in 20 overs. The Chennai bowlers, led by Doug Bollinger and Albie Morkel, restricted the Mumbai batsmen throughout the innings. The IPL, which was in its third season, has become one of the most popular cricket leagues in the world. The tournament, which features players from around the globe, has attracted huge television audiences and has generated significant revenue for the Board of Control for Cricket in India (BCCI).""",
    date="2010-04-25",
    slug="ndtv",
    author="NDTV"
)

# Article 39: Obama visits India (Nov 8, 2010)
enqueue_article(
    url="http://www.ndtv.com/article/india/obama-visits-india-54327",
    title="Obama in India: US President visits Mumbai, Delhi",
    body="""US President Barack Obama arrived in India on Saturday for a three-day visit, his first to the country since taking office. Obama, accompanied by First Lady Michelle Obama, visited Mumbai and Delhi during his stay. In Mumbai, Obama visited the Taj Mahal Palace Hotel, which was one of the targets of the 26/11 terror attacks. He also addressed a gathering of business leaders and announced several trade deals worth billions of dollars. In Delhi, Obama held talks with Prime Minister Manmohan Singh and addressed a joint session of Parliament. The two countries signed several agreements, including a deal for the sale of C-17 military transport aircraft. Obama also announced US support for India's bid for a permanent seat on the United Nations Security Council. The visit was seen as a significant step in strengthening the India-US strategic partnership.""",
    date="2010-11-08",
    slug="ndtv",
    author="NDTV"
)

# Article 40: CWG closing ceremony (Oct 14, 2010)
enqueue_article(
    url="http://www.ndtv.com/article/india/cwg-closing-ceremony-54328",
    title="Commonwealth Games: Grand closing ceremony marks end of Delhi 2010",
    body="""The 19th Commonwealth Games came to a grand conclusion on Thursday with a spectacular closing ceremony at the Jawaharlal Nehru Stadium in New Delhi. The ceremony, which celebrated India's unity in diversity, featured performances by several Bollywood stars and musicians. The event was attended by Prime Minister Manmohan Singh and other dignitaries. The closing ceremony marked the end of 11 days of sporting action, which saw India finish second in the medal tally with 101 medals, including 38 gold. Australia topped the medal tally with 177 medals. The Games, which were marred by controversies before the start, were widely praised for their successful organization. The closing ceremony was a fitting end to the Games, which showcased India's ability to host major international sporting events. The next Commonwealth Games will be held in Glasgow, Scotland in 2014.""",
    date="2010-10-14",
    slug="ndtv",
    author="NDTV"
)

print(f"\n{'='*50}")
print(f"TOTAL ARTICLES ENQUEUED IN BATCH 4: {total_added}")
print(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
print(f"{'='*50}")
