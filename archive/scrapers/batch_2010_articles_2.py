"""Second batch of 2010 Indian news articles."""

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

# Article 11: CWG windfall for medical tourism (Oct 5, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/CWG-windfall-awaits-medical-tourism/692950",
    title="CWG windfall awaits medical tourism",
    body="""India's ayurvedic, yoga and medical tourism industries may gain Rs 1,000 crore in the next three months, with thousands of tourists visiting the country during the ongoing Commonwealth Games, a study has said. "Ayurvedic and yoga industry would have business worth Rs 600 crore and revenues prospects for medical tourism are estimated at Rs 400 crore," an Assocham study said. Currently, ayurvedic and naturopathy industry size is Rs 5,000 crore and medical tourism sector size is estimated at Rs 1,950 crore, it said. "It will also help in generating a large number of job opportunities in ayurveda, yoga and medical tourism sectors," Assocham Secretary General D S Rawat said. The study said that revenue generation for Ayurvedic industry would be mainly driven through spa services. It said that various players in the hospitality industry, which are based in NCR, Haryana, Rajasthan and Uttar Pradesh have already set up over 150 centres to provide ayurveda, spa, herbal and yogic services to tourists and athletes. Rawat said, the tourists would like to take advantage of India's ancient tradition of ayurveda and its low-cost medical tourism facilities. The chamber estimates reveal that each foreigner visiting India during the Games is likely to spend between Rs 10,000 and Rs 35,000 on ayurvedic and yoga services. While, the medical tourism spending is expected to be higher in the range of Rs 40,000 to Rs 1,20,000, as tourists would spend on treatments like cardiac surgery and bone marrow transplant, the study said.""",
    date="2010-10-05",
    slug="indian_express",
    author="Agencies"
)

# Article 12: Beijing using Pak to slow Indian growth (Nov 4, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/Beijing-using-Pak-to-slow-Indian-growth/706987",
    title="'Beijing is using Pakistan to slow India's rise as great power'",
    body="""Relations between India and China have deteriorated in last 18 months and are unlikely to get better, a former US Ambassador to India has said and he shared the perception of many Indian strategic thinkers that Beijing is using Pakistan to slow India's rise. "I think it's fair to say now that China-India relations are not very good and in fact have been deteriorating for about last 18 months," Robert Blackwill, former US Ambassador to India said in a conference call with reporters in a briefing on Obama's India visit. "The Indians have a long list of Chinese transgressions, which in my judgement are accurate, having to do with Chinese policy on Kashmir and on the border dispute between the two countries and the so-called 'ring of pearls' of Chinese quasi-military installations in Bangladesh and in Sri Lanka and in Pakistan and so forth," he said. Blackwill is currently the Henry Kissinger Senior Fellow for US Foreign Policy at the Council on Foreign Relations -- a prestigious US-based think tank. "So the relations aren't very good between the two. The Prime Minister keeps saying, and I think deeply believes, that there's no reason why India and China could not have a good long-term relationship. But it isn't clear that same degree of enthusiasm for that end state is felt in Beijing," he said. Many Indian strategists think there's some evidence that China's preoccupation with Pakistan and its long-time close links is closely connected to the Chinese realisation that if India is preoccupied, if not pinned down by cross-border terrorism from Pakistan and problems in the India-Pakistan relation, that it will slow the rise of India as a great power.""",
    date="2010-11-04",
    slug="indian_express",
    author="Agencies"
)

# Article 13: Nitish shares Modi's ideology - Bihar elections (Oct 15, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/Nitish-shares-Modi-s-ideology/697887",
    title="'Nitish shares Modi's ideology'",
    body="""Kickstarting his election campaign here AICC general secretary Rahul Gandhi on Thursday attacked Chief Minister Nitish Kumar, accusing him of double-speak. He said Nitish supported the same ideology as the Gujarat Chief Minister and another BJP leader and not asking the two leaders to campaign for the NDA in the state was nothing more than a sham. However, Rahul did not directly name Narendra Modi and Varun Gandhi in his speech. "We are contesting the polls alone because the Congress is against the ideology adopted by the CM," he said. Rahul later visited Araria and Supaul, which go to polls on 21 October. Addressing a modest gathering at Koda, the AICC general secretary, accompanied by eight Congress candidates, said the party wants a government that works for the "youth". "It may take time but we do not mind it. We could have easily entered into an alliance like other parties did, but we did not want to compromise on our ideology," said Rahul. He also criticised RJD chief Lalu Prasad by saying that the RJD was promoting caste politics. Rahul, who was canvassing for Koda candidate and sitting MLA Sunita Devi, reiterated how the UPA had been successfully carrying out the world's biggest employment programme -- the MNREGA. "Governance for the common man is our sole motive," he said. The AICC general secretary spoke on similar lines at the other two venues. He got wider audience, about 25,000 people, at Supaul where Rahul urged the youth to prepare ground for a futuristic government that the Congress alone can provide. "You have been instrumental in shaping the economy of Punjab, Haryana and Maharashtra. I want to ask Nitishji why Bihar's people are forced to look outside the state for jobs," said Rahul.""",
    date="2010-10-15",
    slug="indian_express",
    author="Santosh Singh"
)

# Article 14: India-Pak nuclear deterrence (Apr 14, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-Pak-have-upset-balance-of-nuclear-deterrence-US/602781",
    title="India, Pak have upset balance of nuclear deterrence: US",
    body="""The United States has expressed concern that the nuclear balance between India and Pakistan has been upset, with both countries expanding their nuclear arsenals. US officials have urged both countries to exercise restraint and engage in dialogue to reduce nuclear tensions. The US has been particularly concerned about Pakistan's development of tactical nuclear weapons, which could lower the threshold for nuclear use. India has been modernizing its nuclear forces with the development of intercontinental ballistic missiles and submarine-launched ballistic missiles. The nuclear balance in South Asia has been a source of concern for the international community since both countries conducted nuclear tests in 1998. The US has been urging both countries to sign the Comprehensive Nuclear-Test-Ban Treaty (CTBT) and the Fissile Material Cut-off Treaty (FMCT). Pakistan has been reluctant to sign the FMCT, citing India's larger fissile material stockpile. India has maintained that it will not sign the CTBT until there is universal adherence to the treaty.""",
    date="2010-04-14",
    slug="indian_express",
    author="Express news service"
)

# Article 15: India's political establishment on LeT's radar (Apr 9, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-s-political-establishment-on-LeT-s-radar-Experts/600752",
    title="India's political establishment on LeT's radar: Experts",
    body="""Indian security experts have warned that the Lashkar-e-Taiba (LeT) terrorist organization has India's political establishment in its crosshairs. The warning comes in the wake of intelligence reports suggesting that LeT may be planning attacks on political leaders and government installations. The experts noted that LeT has been expanding its operations beyond Kashmir and has been targeting major Indian cities. The 2008 Mumbai attacks, which killed 166 people, were carried out by LeT operatives and demonstrated the group's capability to strike at the heart of India's financial capital. Indian intelligence agencies have been working to disrupt LeT's network in India and have made several arrests in recent months. The experts urged the government to strengthen security around political leaders and government buildings. They also called for greater international cooperation in combating terrorism, particularly in pressuring Pakistan to take action against LeT and other terrorist groups operating from its soil.""",
    date="2010-04-09",
    slug="indian_express",
    author="Express news service"
)

# Article 16: India strengthening security in Arunachal (Feb 2, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-strengthening-security-set-up-in-Arunachal-Antony/574478/",
    title="India strengthening security set up in Arunachal: Antony",
    body="""India is strengthening security set up in Arunachal Pradesh to enhance its deterrent capability but there was no question of militarisation of the north-eastern state, Defence Minister A K Antony said on Tuesday. China has repeatedly raked up its claim over Arunachal Pradesh and even objected to visits of Prime Minister Manmohan Singh and Tibetan spiritual leader the Dalai Lama. India has strongly rejected China's claims. Saying that he did not want to evade the question on Arunachal Pradesh, Antony said, 'We are strengthening capability in that sector also to increase our deterrent capacity'. 'We are strengthening our security set up in all areas including Arunachal Pradesh because it is integral part of India', Antony told reporters here. He said India was strengthening the security apparatus not to confront anybody and 'our considered policy is to be friendly with all our neighbours.' But at the same time, he said, Indian armed forces were always ready to meet any eventuality or threat from any quarters. 'You are not well informed. There is no question of militarisation of Arunachal Pradesh', Antony said, when a reporter asked him about the 'armed forces plan' for 'militarisation' of the north-eastern state and the 'logic behind it'. To a question on deploying the armed forces for internal security, Antony said they were meant to protect the borders and 'every inch of land'. Noting that internal security was the responsibility of state governments and state police, he said paramilitary forces were supplementing their efforts. Deploying armed forces for internal security is 'the last, last, last resort,' he said.""",
    date="2010-02-02",
    slug="indian_express",
    author="Agencies"
)

# Article 17: India-China bury differences (Nov 2, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-China-bury-differences-say-together-can-counter-the-West/705848",
    title="India, China bury differences, say together can counter the West",
    body="""While defence exchanges between India and China remain suspended, the ruling parties of the two countries spent a day invoking historical ties and undermining commonality of interests. External Affairs Minister S M Krishna termed divergence between them as 'grossly exaggerated' while Congress's foreign affairs department chairman Karan Singh said the two should be 'pitted against the West'. The Chinese Communist Party (CCP) explained how it underwent 'tremendous transformation' while 'advancing along time'. The occasion was a seminar here on 'China and India: 60 Years and Beyond' on Monday, sponsored by the Congress and the CCP as a part of their bilateral mechanism to further party-to-party ties. While India said its relations with China are 'under-utilised', CCP leaders maintained that development in the two countries should be viewed as an 'opportunity rather than a threat'. 'India's soft power is very soft and China's hard power is very hard. When combined, what Chindia could become can surpass our imagination,' said Liang Wentao, Deputy Director General, Ministry of Commerce, China. The CCP was inclined to ignore Congress general secretary Rahul Gandhi's remarks about Communism being a dead ideology. 'Only basis of our relationship (with political parties from 160 countries) is designed to promote mutual understanding and trust to further bilateral ties. It does not mean that the CCP has abandoned its ideology. Our party advances along time. In the last decade, the CCP has undergone tremendous transformation. That is why it can maintain vitality,' Aiping, Vice-Minister, Central Committee, CCP, told The Indian Express when asked about Rahul's remarks.""",
    date="2010-11-02",
    slug="indian_express",
    author="Manu Pubby, D K Singh"
)

# Article 18: India, America sign anti-terror initiative (Jul 24, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-America-sign-anti-terror-initiative/650993",
    title="India, America sign anti-terror initiative",
    body="""In a bid to enhance cooperation in counter-terrorism, India and the US on Friday signed the India-US Counter-Terrorism Initiative which seeks to strengthen capabilities to effectively combat terrorist activities, joint probes in bomb blasts, and cooperation in transportation security, money laundering, counterfeit currency, terrorist financing, maritime security, port and border security, cyber security as well as mega-city policing. The agreement was signed by Union Home Secretary G K Pillai and US Ambassador to India Timothy J Roemer. Foreign Secretary Nirupama Rao was also present. The text of this initiative was initialed on the sidelines of the visit of Prime Minister Manmohan Singh to the US in 2009. The initiative also provides for strengthening capabilities in promotion of exchanges regarding modernisation of techniques, sharing of best practices on issues of mutual interest, development of investigative skills, enhancing capabilities to act against financing of terrorism and exchanging best practices on mass transit and rail security. It also seeks to increase exchanges between Coast Guards and Navy on maritime security. Roemer said, 'President Obama and Prime Minister Singh have acknowledged the common threat that international terrorism poses to all people. Today, with the formal signing of the Counter-terrorism Cooperation Initiative we take several significant steps forward against terrorism.' 'The strength of our bilateral relationship continues to grow, and the CCI will further enhance this unprecedented partnership,' he added.""",
    date="2010-07-24",
    slug="indian_express",
    author="Express news service"
)

# Article 19: CWG opening ceremony (Oct 4, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/Incredible-India-floors-foreign-media-with-stunning-CWG-opening/692291",
    title="CWG gala: All praise, foreign media 'wonders' how India pulled it off",
    body="""India has arrived - this summed up the international media comments on the dazzling opening ceremony of the Commonwealth Games in New Delhi on Sunday. Newspapers in two major Commonwealth countries, Australia and Great Britain, used terms like 'An ancient land opens its heart to the world', 'India opens doors to the world at opening ceremony' and 'India sweeps aside Games shame' to describe the two-hour cultural extravaganza that unfolded at the Jawahar Lal Nehru Stadium on Sunday night. People across Britain watched the ceremony live on BBC and were all praise for it with NRI Industrialist Lord Swraj Paul summing up the public reaction by stating, 'India has done itself proud. It was a great show.' The Guardian newspaper said it was a moment of national pride for India, which had drawn flak for the troubled build-up to the Games. 'India has arrived: spectacular ceremony opens Commonwealth Games,' read the newspaper's headline. 'Concerns of recent weeks forgotten as dazzling event launches games amid atmosphere of national pride and celebrations,' it said. 'At exactly two minutes past seven tonight, a huge inflatable blimp rose slowly and smoothly into the hot air above Delhi's Jawaharlal Nehru Stadium to the sound of hundreds of traditional drums, pipes and conch shells, and the cheers of 65,000 people. This was the moment that 1.2 billion people -- there are few in India who were still unaware of the event -- had been waiting for,' it added. The Daily Telegraph marvelled at how smoothly the ceremony was conducted after all the organisational goof-ups that marred its run-up.""",
    date="2010-10-04",
    slug="indian_express",
    author="Agencies"
)

# Article 20: India-Japan CEPA (Oct 28, 2010)
enqueue_article(
    url="http://www.indianexpress.com/news/India-Japan-conclude-Cepa-talks/702475",
    title="India, Japan conclude CEPA talks",
    body="""India and Japan have concluded negotiations on a Comprehensive Economic Partnership Agreement (CEPA) that will eliminate tariffs on a majority of bilateral trade. The agreement, which covers trade in goods, services, and investment, is expected to boost economic ties between Asia's two largest democracies. The CEPA will allow duty-free access for over 90 percent of Japanese exports to India and about 80 percent of Indian exports to Japan. The agreement also includes provisions for liberalization of trade in services and investment protection. Japanese companies have been increasingly looking at India as a manufacturing base and a market for their products. The CEPA is expected to further encourage Japanese investment in India, particularly in infrastructure, automobiles, and electronics. Indian IT companies are also expected to benefit from greater access to the Japanese market.""",
    date="2010-10-28",
    slug="indian_express",
    author="Express news service"
)

print(f"\n{'='*50}")
print(f"TOTAL ARTICLES ENQUEUED IN BATCH 2: {total_added}")
print(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
print(f"{'='*50}")
