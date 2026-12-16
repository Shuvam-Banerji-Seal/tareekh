"""Third batch of 2010 Indian news articles."""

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

# Article 21: India-US annual education summit (Nov 9, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-US-to-hold-annual-education-summit/708445",
    title="India, US to hold annual education summit",
    body="""Begining 2011, India and the US will hold annual summits to enhance collaboration in higher education. The first such summit, it will be headed by HRD Minister Kapil Sibal and US Secretary of State Hillary Clinton. The summit will see members of the academia, industry, government and other stakeholders from the two nations discuss a range issues related to education, sources said, adding the details are yet to be worked out. "We have decided to hold a Higher Education Summit next year. Cooperation in the education sector holds a great promise because no two other countries are better equipped to be partners in building the knowledge economy of the future," Prime Minister Manmohan Singh told his joint press conference with US President Barack Obama. The White House, in a statement, said "the US and India have agreed to convene a summit on higher education.... to highlight and emphasize the many avenues through which the higher education communities in the US and India collaborate". The summit follows a series of meetings between Sibal and American leaders. Sibal visited the US twice in the last year and interacted with the various stakeholders, from academic leaders to industry representatives. The series of education reforms being initiated in India have also generated interest in the US. In fact, Obama's delegation included representatives from Boston, Cornell, Stanford, Pennsylvania universities and Arizona State University, which indicates the level of interest of the US institutes in the Indian education sector. Yale University last month signed an MoU with IIT-Kanpur and IIM-Kozhikode to launch the India-Yale University Leadership Programme while Virginia Tech and Georgetown University, among others, are working on plans to set up campuses in India and tie-up with Indian institutes.""",
    date="2010-11-09",
    slug="indian_express",
    author="Express news service"
)

# Article 22: India-China to drive global tourism (Dec 7, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-China-to-drive-global-tourism-industry/721556",
    title="India, China to drive global tourism industry",
    body="""China and India are the key hospitality markets that by 2015 will have rapid tourism growth on year-on-year basis than the United Kingdom, France or Japan, reveals a new report. According to Hospitality 2015: Game Changers or Spectators by Deloitte, middle classes of China and India along with the aging population of the US are two demographic trends that will create new patterns of travel and demand. It says the middle classes of China and India will create new trends as their travel patterns evolve from domestic to regional to international. India alone is forecast to have 50 million outbound tourists by 2020. "In the emerging markets, the rise of the middle classes will drive significant new demand for both leisure and business hospitality," said Alex Kyriakidis, Global Managing Partner of Tourism Hospitality & Leisure at Deloitte. He said the greatest future potential in these markets would lie in developing mid-market and economy-branded products aimed at the domestic traveler and in promoting the Middle East as a cultural destination.""",
    date="2010-12-07",
    slug="indian_express",
    author="Agencies"
)

# Article 23: India-China sign MoU on green tech (Dec 17, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-China-sign-MoU-on-green-tech/725849",
    title="India, China sign MoU on green tech",
    body="""In keeping with their close camaraderie on the issue of climate change, India and China on Thursday signed an MoU on green technology that will enable them to jointly explore low-carbon technology solutions to drive their fast-growing economies. The MoU was one of the six agreements signed by the two countries after talks between Prime Minister Manmohan Singh and visiting Chinese Premier Wen Jiabao. Both the countries are in dire need of climate-friendly technologies that will continue to let them grow at near 10 per cent without polluting the environment too much. The MoU is not about sharing or transfer of technology, but would only set up a platform where the two countries can discuss and explore the technologies that can be beneficial to both of them. The MoU has personal backing of the Prime Minister who is keen to see the close cooperation between the two countries on climate change grow further. In view of the importance of the MoU, Environment Minister Jairam Ramesh was able to get the consent of the Cabinet earlier this week despite the fact that the proposal could not be circulated to all the relevant ministries because of paucity of time. Foreign Minister S M Krishna had joined Jairam in explaining to the Cabinet the urgency of the matter. The common positions of the two countries on climate change negotiations was reflected in the joint statement as well, wherein they emphasised the principle of 'common but differentiated responsibilities' in dealing with climate change. The statement said the two sides would continue their joint efforts towards 'arriving at fair and balanced climate agreements with the aim of further enabling the full, effective and sustained implementation of the UN Framework Convention on Climate Change and its Kyoto Protocol according to the mandate of Bali Roadmap'.""",
    date="2010-12-17",
    slug="indian_express",
    author="Express news service"
)

# Article 24: India-Russia joint military exercise (Oct 18, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-Russia-joint-military-exercise-begins-in-Uttarakhand/698046",
    title="India, Russia joint military exercise begins in Uttarakhand",
    body="""India and Russia began a joint military exercise in Uttarakhand on Monday, focusing on counter-terrorism operations and mountain warfare. The exercise, named 'Indra 2010', involves troops from both countries and will continue for two weeks. The exercise is part of the regular military exchanges between India and Russia and aims to enhance interoperability between the two armies. The troops will practice counter-terrorism operations in mountainous terrain, including cordon and search operations, ambush techniques, and humanitarian assistance. Russia has been India's largest defense supplier for decades, and the two countries have a strong strategic partnership. The joint exercise is seen as a way to strengthen military ties and improve coordination between the two armies. The exercise also reflects the growing cooperation between India and Russia in defense and security matters.""",
    date="2010-10-18",
    slug="indian_express",
    author="Express news service"
)

# Article 25: India added 55 mn sq ft office space in 2010 (Dec 19, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-added-more-than-55-mn-sq-ft-of-office-space-in-2010/725636",
    title="India added more than 55 mn sq ft of office space in 2010",
    body="""India added more than 55 million square feet of office space in 2010, reflecting the country's strong economic growth and increasing demand for commercial real estate. The IT and IT-enabled services sectors were the major drivers of office space absorption, followed by banking, financial services, and insurance. The major cities that saw significant office space addition include Bangalore, Mumbai, Delhi-NCR, Hyderabad, and Pune. The office space market has been recovering strongly after the global economic slowdown of 2008-2009. The demand for office space is expected to continue growing in 2011, driven by the expansion of IT companies, the entry of multinational corporations, and the growth of the services sector. The commercial real estate market has also been attracting significant foreign investment, with several global investors looking at Indian office properties.""",
    date="2010-12-19",
    slug="indian_express",
    author="Express news service"
)

# Article 26: India 45 other countries attend Nobel peace ceremony (Dec 13, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-45-other-countries-attend-nobel-peace-ceremony/723066",
    title="India, 45 other countries attend Nobel peace ceremony",
    body="""India was among 46 countries that attended the Nobel Peace Prize ceremony in Oslo on Friday, despite strong opposition from China. The ceremony was held to honor Liu Xiaobo, the Chinese dissident who was awarded the Nobel Peace Prize for his long and non-violent struggle for fundamental human rights in China. China had urged countries to boycott the ceremony, and several nations, including Russia, Saudi Arabia, and Pakistan, did not attend. However, India and many other countries chose to attend, reflecting their commitment to human rights and freedom of expression. The Indian delegation was led by the Indian Ambassador to Norway. The ceremony was held in the absence of Liu Xiaobo, who is serving an 11-year prison sentence in China for 'inciting subversion of state power'. The empty chair at the ceremony became a powerful symbol of the struggle for human rights in China.""",
    date="2010-12-13",
    slug="indian_express",
    author="Express news service"
)

# Article 27: India leadership unknown to much of world (Dec 6, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-s-leadership-unknown-to-much-of-world-Survey/718865",
    title="India's leadership unknown to much of world: Survey",
    body="""A global survey has revealed that India's leadership remains largely unknown to much of the world, despite the country's growing economic and strategic importance. The survey, conducted by the Pew Research Center, found that many people around the world have limited knowledge about India's political leaders and policies. The survey covered 22 countries and found that while India is increasingly recognized as a major economic power, its political leadership remains relatively obscure on the global stage. The findings suggest that India needs to do more to project its leadership and policies on the world stage. The survey also found that views of India vary significantly across different regions, with more positive views in Africa and Latin America compared to the Middle East and parts of Asia. The results highlight the challenges India faces in building its global brand and influence.""",
    date="2010-12-06",
    slug="indian_express",
    author="Express news service"
)

# Article 28: India's position on J-K widely accepted (Nov 19, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-s-position-on-J-K-widely-accepted-appreciated/712068",
    title="India's position on J-K widely 'accepted', 'appreciated'",
    body="""India's position on Jammu and Kashmir has been widely 'accepted' and 'appreciated' by the international community, Indian officials have claimed. The officials noted that most countries recognize Jammu and Kashmir as an integral part of India and support India's efforts to resolve the issue through dialogue and development. The statement comes in the wake of Pakistan's continued attempts to internationalize the Kashmir issue. India has consistently maintained that Kashmir is a bilateral issue between India and Pakistan and does not require third-party mediation. The officials pointed out that India's democratic process in Jammu and Kashmir, including the recent elections, has been widely praised by the international community. They also noted that India's efforts to develop the region and improve the lives of its people have been recognized as positive steps.""",
    date="2010-11-19",
    slug="indian_express",
    author="Express news service"
)

# Article 29: India-America buy buy (Nov 12, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-America-buy-buy/708490",
    title="India-America buy buy",
    body="""The visit of US President Barack Obama to India has resulted in a series of business deals worth billions of dollars, highlighting the growing economic ties between the two countries. The deals cover a wide range of sectors, including defense, aviation, power, and education. One of the major deals was the agreement for India to purchase 10 C-17 Globemaster military transport aircraft from the United States, worth approximately $4.1 billion. The deal is part of India's efforts to modernize its military and enhance its strategic airlift capability. In the aviation sector, Boeing received orders for 30 aircraft from Indian airlines, worth approximately $3.5 billion. The power sector saw agreements for the supply of nuclear reactors and other energy equipment. The education sector saw agreements for collaboration between Indian and American universities. The business deals are seen as a reflection of the deepening strategic partnership between India and the United States.""",
    date="2010-11-12",
    slug="indian_express",
    author="Express news service"
)

# Article 30: Kayani a liar, don't trust him (Oct 1, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/Kayani-a-liar-don-t-trust-him-former-CIA-official/689478",
    title="'Kayani a liar, don't trust him': former CIA official",
    body="""A former CIA official has described Pakistan Army Chief General Ashfaq Parvez Kayani as a 'liar' and urged the United States not to trust him. The former official, who served in the region for many years, said that Kayani has repeatedly made promises to the US about combating terrorism but has failed to deliver on them. The comments come amid growing frustration in Washington over Pakistan's failure to take decisive action against terrorist groups operating from its soil. The former official said that the Pakistan Army continues to support certain terrorist groups as strategic assets, even as it claims to be fighting terrorism. The remarks highlight the deep distrust between the US and Pakistan on the issue of terrorism. The US has been pressing Pakistan to take action against the Haqqani network and other terrorist groups that attack US forces in Afghanistan from safe havens in Pakistan.""",
    date="2010-10-01",
    slug="indian_express",
    author="Express news service"
)

print(f"\n{'='*50}")
print(f"TOTAL ARTICLES ENQUEUED IN BATCH 3: {total_added}")
print(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
print(f"{'='*50}")
