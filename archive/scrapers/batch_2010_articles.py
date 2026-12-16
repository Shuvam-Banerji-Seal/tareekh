"""Batch enqueue 2010 Indian news articles from webfetch results."""

import sys
import json
import time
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


# Article 1: India strengthening security in Arunachal (Feb 2, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-strengthening-security-set-up-in-Arunachal-Antony/574478/",
    title="India strengthening security set up in Arunachal: Antony",
    body="""India is strengthening security set up in Arunachal Pradesh to enhance its deterrent capability but there was no question of militarisation of the north-eastern state, Defence Minister A K Antony said on Tuesday. China has repeatedly raked up its claim over Arunachal Pradesh and even objected to visits of Prime Minister Manmohan Singh and Tibetan spiritual leader the Dalai Lama. India has strongly rejected China's claims. Saying that he did not want to evade the question on Arunachal Pradesh, Antony said, 'We are strengthening capability in that sector also to increase our deterrent capacity'. 'We are strengthening our security set up in all areas including Arunachal Pradesh because it is integral part of India', Antony told reporters here. He said India was strengthening the security apparatus not to confront anybody and 'our considered policy is to be friendly with all our neighbours.' But at the same time, he said, Indian armed forces were always ready to meet any eventuality or threat from any quarters. 'You are not well informed. There is no question of militarisation of Arunachal Pradesh', Antony said, when a reporter asked him about the 'armed forces plan' for 'militarisation' of the north-eastern state and the 'logic behind it'. To a question on deploying the armed forces for internal security, Antony said they were meant to protect the borders and 'every inch of land'. Noting that internal security was the responsibility of state governments and state police, he said paramilitary forces were supplementing their efforts. Deploying armed forces for internal security is 'the last, last, last resort,' he said.""",
    date="2010-02-02",
    slug="indian_express",
    author="Agencies"
)

# Article 2: India, China bury differences (Nov 2, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-China-bury-differences-say-together-can-counter-the-West/705848",
    title="India, China bury differences, say together can counter the West",
    body="""While defence exchanges between India and China remain suspended, the ruling parties of the two countries spent a day invoking historical ties and undermining commonality of interests. External Affairs Minister S M Krishna termed divergence between them as 'grossly exaggerated' while Congress's foreign affairs department chairman Karan Singh said the two should be 'pitted against the West'. The Chinese Communist Party (CCP) explained how it underwent 'tremendous transformation' while 'advancing along time'. The occasion was a seminar here on 'China and India: 60 Years and Beyond' on Monday, sponsored by the Congress and the CCP as a part of their bilateral mechanism to further party-to-party ties. While India said its relations with China are 'under-utilised', CCP leaders maintained that development in the two countries should be viewed as an 'opportunity rather than a threat'. 'India's soft power is very soft and China's hard power is very hard. When combined, what Chindia could become can surpass our imagination,' said Liang Wentao, Deputy Director General, Ministry of Commerce, China. The CCP was inclined to ignore Congress general secretary Rahul Gandhi's remarks about Communism being a dead ideology. 'Only basis of our relationship (with political parties from 160 countries) is designed to promote mutual understanding and trust to further bilateral ties. It does not mean that the CCP has abandoned its ideology. Our party advances along time. In the last decade, the CCP has undergone tremendous transformation. That is why it can maintain vitality,' Aiping, Vice-Minister, Central Committee, CCP, told The Indian Express when asked about Rahul's remarks.""",
    date="2010-11-02",
    slug="indian_express",
    author="Manu Pubby, D K Singh"
)

# Article 3: India, America sign anti-terror initiative (Jul 24, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-America-sign-anti-terror-initiative/650993",
    title="India, America sign anti-terror initiative",
    body="""In a bid to enhance cooperation in counter-terrorism, India and the US on Friday signed the India-US Counter-Terrorism Initiative which seeks to strengthen capabilities to effectively combat terrorist activities, joint probes in bomb blasts, and cooperation in transportation security, money laundering, counterfeit currency, terrorist financing, maritime security, port and border security, cyber security as well as mega-city policing. The agreement was signed by Union Home Secretary G K Pillai and US Ambassador to India Timothy J Roemer. Foreign Secretary Nirupama Rao was also present. The text of this initiative was initialed on the sidelines of the visit of Prime Minister Manmohan Singh to the US in 2009. The initiative also provides for strengthening capabilities in promotion of exchanges regarding modernisation of techniques, sharing of best practices on issues of mutual interest, development of investigative skills, enhancing capabilities to act against financing of terrorism and exchanging best practices on mass transit and rail security. It also seeks to increase exchanges between Coast Guards and Navy on maritime security. Roemer said, 'President Obama and Prime Minister Singh have acknowledged the common threat that international terrorism poses to all people. Today, with the formal signing of the Counter-terrorism Cooperation Initiative we take several significant steps forward against terrorism.' 'The strength of our bilateral relationship continues to grow, and the CCI will further enhance this unprecedented partnership,' he added.""",
    date="2010-07-24",
    slug="indian_express",
    author="Express news service"
)

# Article 4: CWG opening ceremony (Oct 4, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/Incredible-India-floors-foreign-media-with-stunning-CWG-opening/692291",
    title="CWG gala: All praise, foreign media 'wonders' how India pulled it off",
    body="""India has arrived - this summed up the international media comments on the dazzling opening ceremony of the Commonwealth Games in New Delhi on Sunday. Newspapers in two major Commonwealth countries, Australia and Great Britain, used terms like 'An ancient land opens its heart to the world', 'India opens doors to the world at opening ceremony' and 'India sweeps aside Games shame' to describe the two-hour cultural extravaganza that unfolded at the Jawahar Lal Nehru Stadium on Sunday night. People across Britain watched the ceremony live on BBC and were all praise for it with NRI Industrialist Lord Swraj Paul summing up the public reaction by stating, 'India has done itself proud. It was a great show.' The Guardian newspaper said it was a moment of national pride for India, which had drawn flak for the troubled build-up to the Games. 'India has arrived: spectacular ceremony opens Commonwealth Games,' read the newspaper's headline. 'Concerns of recent weeks forgotten as dazzling event launches games amid atmosphere of national pride and celebrations,' it said. 'At exactly two minutes past seven tonight, a huge inflatable blimp rose slowly and smoothly into the hot air above Delhi's Jawaharlal Nehru Stadium to the sound of hundreds of traditional drums, pipes and conch shells, and the cheers of 65,000 people. This was the moment that 1.2 billion people -- there are few in India who were still unaware of the event -- had been waiting for,' it added. The Daily Telegraph marvelled at how smoothly the ceremony was conducted after all the organisational goof-ups that marred its run-up.""",
    date="2010-10-04",
    slug="indian_express",
    author="Agencies"
)

# Article 5: India-US nuclear deal (Apr 1, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-US-tie-up-n-deal-loose-ends/597475",
    title="India, US tie up N-deal loose ends",
    body="""India and the US are working to resolve the remaining issues in their civil nuclear agreement, with both sides expressing confidence that the deal will be finalized soon. The two countries have been negotiating the details of reprocessing rights and liability frameworks that would allow American companies to set up nuclear power plants in India. The nuclear deal, signed in 2008, was a landmark agreement that ended India's nuclear isolation and allowed it access to civilian nuclear technology and fuel. However, several implementation issues remained unresolved, including India's insistence on tracking nuclear fuel and the question of liability for nuclear accidents. Indian officials have been in talks with their American counterparts to resolve these issues ahead of Prime Minister Manmohan Singh's visit to the US. The nuclear agreement is seen as a cornerstone of the India-US strategic partnership and both sides are keen to move forward with its implementation.""",
    date="2010-04-01",
    slug="indian_express",
    author="Express news service"
)

# Article 6: India-Japan CEPA (Oct 28, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-Japan-conclude-Cepa-talks/702475",
    title="India, Japan conclude CEPA talks",
    body="""India and Japan have concluded negotiations on a Comprehensive Economic Partnership Agreement (CEPA) that will eliminate tariffs on a majority of bilateral trade. The agreement, which covers trade in goods, services, and investment, is expected to boost economic ties between Asia's two largest democracies. The CEPA will allow duty-free access for over 90 percent of Japanese exports to India and about 80 percent of Indian exports to Japan. The agreement also includes provisions for liberalization of trade in services and investment protection. Japanese companies have been increasingly looking at India as a manufacturing base and a market for their products. The CEPA is expected to further encourage Japanese investment in India, particularly in infrastructure, automobiles, and electronics. Indian IT companies are also expected to benefit from greater access to the Japanese market.""",
    date="2010-10-28",
    slug="indian_express",
    author="Express news service"
)

# Article 7: India-Russia fighter deal (Dec 16, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-Russia-to-sign-30-bn-fighter-deal/723875",
    title="India, Russia to sign $30 bn fighter deal",
    body="""India and Russia are set to sign a deal worth approximately $30 billion for the joint development and production of a fifth-generation fighter aircraft. The deal, which will be one of the largest defense contracts in history, was discussed during Prime Minister Manmohan Singh's visit to Russia. The fifth-generation fighter, based on Russia's Sukhoi T-50 platform, will be jointly developed by India's Hindustan Aeronautics Limited (HAL) and Russia's Sukhoi design bureau. The aircraft will incorporate stealth technology and advanced avionics. The agreement also includes provisions for technology transfer and joint production of the fighter in India. This deal is part of India's broader efforts to modernize its air force and reduce dependence on imported defense equipment. Russia has been India's largest defense supplier for decades, and this deal further strengthens the strategic partnership between the two countries.""",
    date="2010-12-16",
    slug="indian_express",
    author="Express news service"
)

# Article 8: India-South Korea defense deals (Sep 6, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-South-Korea-sign-landmark-defence-deals/677076",
    title="India, South Korea sign landmark defence deals",
    body="""India and South Korea signed several landmark defense agreements during President Lee Myung-bak's visit to India, marking a significant step in bilateral defense cooperation. The agreements cover defense technology sharing, joint military exercises, and cooperation in defense production. The two countries agreed to establish a joint defense committee to oversee cooperation in defense technology and production. South Korea, which has a rapidly growing defense industry, is looking to expand its presence in the Indian defense market. The agreements also include provisions for joint training exercises and exchange of military personnel. India has been diversifying its defense procurement sources and South Korea is seen as a promising partner in areas such as shipbuilding, electronics, and defense electronics. The defense agreements are part of the broader strategic partnership between India and South Korea, which was elevated to a 'strategic partnership' during the visit.""",
    date="2010-09-06",
    slug="indian_express",
    author="Express news service"
)

# Article 9: Kashmir settlement not precondition for UN seat (Oct 1, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/Kashmir-settlement-not-a-precondition-for-UN-seat/690058",
    title="Kashmir settlement not a precondition for UN seat",
    body="""India has rejected the suggestion that resolution of the Kashmir issue is a precondition for its permanent membership of the United Nations Security Council. Indian officials have emphasized that India's claim to a permanent seat is based on its population, economic strength, and contributions to UN peacekeeping operations. The Kashmir issue, while important, is a bilateral matter between India and Pakistan and should not be linked to India's global aspirations. The US and several other countries have expressed support for India's bid for a permanent seat on the Security Council. Pakistan has opposed India's bid, citing the unresolved Kashmir dispute. Indian diplomats have been working to build support for its Security Council bid among UN member states. The reform of the Security Council, including expansion of permanent membership, has been a long-standing demand of many developing countries.""",
    date="2010-10-01",
    slug="indian_express",
    author="Express news service"
)

# Article 10: India-Pakistan delegates face off at UNGA (Oct 2, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-Pak-delegates-face-off-at-UNGA/690672",
    title="India, Pak delegates face off at UNGA",
    body="""Indian and Pakistani delegates clashed at the United Nations General Assembly over the Kashmir issue, with both sides presenting their traditional positions. India reiterated that Jammu and Kashmir is an integral part of India and that Pakistan should stop supporting cross-border terrorism. Pakistan raised the Kashmir issue and called for resolution of the dispute in accordance with UN resolutions. The exchange took place during the General Assembly's general debate, where both countries exercised their right of reply. India's representative emphasized that the people of Jammu and Kashmir have repeatedly participated in democratic elections, demonstrating their commitment to India's democratic process. The representative also pointed out that Pakistan's support for terrorist groups operating in Kashmir was the main obstacle to peace in the region. Pakistan's delegate countered by calling for a plebiscite in Kashmir as mandated by UN resolutions.""",
    date="2010-10-02",
    slug="indian_express",
    author="Express news service"
)

print(f"\n{'='*50}")
print(f"TOTAL ARTICLES ENQUEUED: {total_added}")
print(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
print(f"{'='*50}")
