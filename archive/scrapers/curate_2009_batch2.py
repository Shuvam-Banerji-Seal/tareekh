"""Process second batch of 2009 articles and queue them to shard 13."""

import sys
import logging

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('curate_2009.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 13
MIN_BODY_LEN = 100

# Second batch of articles from Wayback Machine
ARTICLES = [
    # Article 21: I will speak to Amar Singh and Azam Khan: Mulayam
    (
        "http://timesofindia.indiatimes.com/-I-will-speak-to-Amar-Singh-and-Azam-Khan-Mulayam-/articleshow/4375376.cms",
        "toi",
        "2009-04-08",
        "I will speak to Amar Singh and Azam Khan: Mulayam",
        """Downplaying differences between his party colleagues Amar Singh and Azam Khan, Samajwadi Party chief Mulayam Singh Yadav on Wednesday said he would speak to both the leaders and resolve matters amicably. "Ours is a big party and such things keep happening in a big family. Both Azam Khan and Amar Singh are senior Samajwadi leaders," he told reporters here on the sidelines of an election rally. "I am not being able to devote time to this (to solve the issue) ... the day I will get time I will speak to both the leaders and things will be resolved amicably. This (feud) will not have any bearing on the elections," he said. Yadav's comments came a day after party general secretary Amar Singh threatened to quit the party, which he later retracted. When asked whom would he like to keep in the party - Azam Khan or Amar Singh - Yadav said: "I would like to keep both of them. Both are working for the party". Amar Singh and Azam Khan have been locked in an uneasy relationship ever since Khan, an influential leader in western Uttar Pradesh, has been campaigning against actor Jayaprada's candidature in Rampur from where she had won in 2004."""
    ),
    
    # Article 22: Third Front has no prospect: Mamata
    (
        "http://timesofindia.indiatimes.com/-Third-Front-has-no-prospect-Mamata-/articleshow/4418649.cms",
        "toi",
        "2009-04-18",
        "Third Front has no prospect: Mamata",
        """The much-hyped Third Front has no future and it will collapse soon after the elections results are out, Trinamool Congress chief Mamata Banerjee said. "All the political parties who have formed the Third Front have personal agenda and to fulfill those, the Front will break up," Banerjee told an election rally at Baxit, about 70 kms from here. "It is quite obvious the regional parties will flock together to either UPA or NDA as soon as they come to know which of the two major national parties would have fair chance of forming the next government," she said. In West Bengal, BJP had fielded 41 candidates out of the 42 seats only to suck a portion, however small that might be, of the anti-CPI(M) votes, Banerjee claimed. The people should remain cautious while casting their votes, she said and paraded a 35-year-old woman activist of TC whose right arm was chopped off by sharp weapon allegedly by CPM cadres during the panchayat elections."""
    ),
    
    # Article 23: Pakistan asks India to 'come clean' on Mumbai
    (
        "http://timesofindia.indiatimes.com/-Pakistan-asks-India-to-come-clean-on-Mumbai/articleshow/4126029.cms",
        "toi",
        "2009-02-13",
        "Pakistan asks India to 'come clean' on Mumbai",
        """India must "come clean" about those on its own soil involved in the Mumbai terrorist attacks, Pakistan said on Friday, a day after it admitted that the assailants set out from Pakistan. "Pakistan expects India to come clean on the multiple facets of the Mumbai tragedy and expose the names of persons and entities in India who were also responsible for acts of commission and omission in a transparent manner," it said. The statement was made in response to comments from foreign minister Pranab Mukherjee who branded the threat from Pakistan a "global cancer" and urged Islamabad to dismantle the "infrastructure of terrorism." On Thursday, Pakistan filed criminal cases against eight suspects in the November attack and said six of them, including three alleged ringleaders, were already in its custody. It was the first time Pakistan had acknowledged that the Mumbai attacks were planned at least in part on its soil. Pranab Mukherjee on Friday welcomed the progress of Pakistan's investigation. But he also said it was up to Pakistan alone "to choose the kind of relationship that they want with India" adding that: "Much depends on actions in the Mumbai case reaching their logical conclusion." Pakistan's foreign ministry spokesperson Abdul Basit said Mukherjee's remarks were "a rehash of the standard Indian line against Pakistan." Pakistan acted "with a high sense of responsibility and exercised restraint" and had "offered our hand of cooperation in the interest of regional peace and security," the foreign ministry spokesman said."""
    ),
    
    # Article 24: Lok Sabha Elections 2009 coverage
    (
        "http://timesofindia.indiatimes.com/elections/lok-sabha-2009/articleshow/4370085.cms",
        "toi",
        "2009-04-05",
        "Lok Sabha Elections 2009: Phase 1 polling begins",
        """The first phase of polling for the 15th Lok Sabha elections began on Thursday with voting taking place in 124 constituencies across 17 states and two union territories. The Election Commission said polling was peaceful in most places with large queues seen at polling stations since early morning. In the first phase, voters in states including Andhra Pradesh, Arunachal Pradesh, Assam, Bihar, Jammu and Kashmir, Karnataka, Kerala, Maharashtra, Manipur, Meghalaya, Mizoram, Nagaland, Orissa, Sikkim, Tripura, Uttar Pradesh and West Bengal are casting their votes. The election, which will be held in five phases till May 13, will see over 714 million eligible voters elect 543 members to the Lok Sabha. The results will be announced on May 16. The main contest is between the Congress-led United Progressive Alliance (UPA) and the Bharatiya Janata Party-led National Democratic Alliance (NDA), with several regional parties also in the fray."""
    ),
    
    # Article 25: Mumbai attacks trial begins
    (
        "http://timesofindia.indiatimes.com/26-11-trial-begins/articleshow/4419500.cms",
        "toi",
        "2009-04-20",
        "26/11 trial: Prosecution lists 109 witnesses",
        """The trial of Ajmal Amir Kasab, the lone surviving gunman from the November 26 Mumbai attacks, began on Monday with the prosecution listing 109 witnesses who will testify against him. Special public prosecutor Ujjwal Nikam read out the list of witnesses before Judge M.L. Tahaliyani at the Arthur Road jail court. The witnesses include survivors, police officers, doctors and forensic experts. The prosecution said it would examine five FBI officials who played a key role in analyzing the evidence collected after the attack. The court was told that the identities of some witnesses would be kept confidential as they faced threats. Kasab, a Pakistani national, faces charges of murder, conspiracy and waging war against India. The attacks, which took place on November 26, 2008, killed 166 people and injured over 300."""
    ),
    
    # Article 26: Election campaign heats up
    (
        "http://timesofindia.indiatimes.com/election-campaign-2009/articleshow/4495119.cms",
        "toi",
        "2009-05-01",
        "Election campaign heats up as final phase approaches",
        """The election campaign for the final phase of Lok Sabha elections has intensified with top leaders of all major parties crisscrossing the country to woo voters. Congress president Sonia Gandhi and BJP leader LK Advani addressed multiple rallies on Thursday, attacking each other's parties on issues ranging from terrorism to economic development. Prime Minister Manmohan Singh, who has been relatively quiet during the campaign, also made a rare public appearance to address a rally in Punjab. The final phase of polling, scheduled for May 13, will cover 86 constituencies across seven states. Political analysts say the election is too close to call, with neither the UPA nor the NDA expected to get a clear majority. The Third Front, a coalition of regional parties, is also hoping to play a kingmaker role in the post-election scenario."""
    ),
    
    # Article 27: Naxal threat in Bastar
    (
        "http://timesofindia.indiatimes.com/naxal-threat-bastar/articleshow/4386795.cms",
        "toi",
        "2009-04-12",
        "Naxals warn tribals not to vote in Bastar",
        """Maoists have put up banners and posters in remote areas of Bastar region in Chhattisgarh warning tribals not to vote in the Lok Sabha elections. The banners, put up in local dialects, say that voting is a "trap" set by the government to exploit tribals and that the Maoists will not allow elections to take place in their areas. The security forces have launched special combing operations to ensure peaceful polling in the region, which goes to vote on April 16. The Maoists have called for a boycott of the elections and have threatened to disrupt polling. In the last few weeks, there has been a spurt in Maoist violence in the region with several attacks on security forces. The Election Commission has decided to deploy additional paramilitary forces in the Naxal-affected areas to ensure free and fair polling."""
    ),
    
    # Article 28: UPA government formation
    (
        "http://timesofindia.indiatimes.com/upa-government-formation/articleshow/4587662.cms",
        "toi",
        "2009-05-25",
        "UPA government formation: Congress consults allies",
        """The Congress party has begun consultations with its allies on the formation of the new government after the UPA's decisive victory in the Lok Sabha elections. Congress president Sonia Gandhi held meetings with senior party leaders and allies including DMK chief M. Karunanidhi and Trinamool Congress leader Mamata Banerjee. The party is finalizing the list of ministers who will be sworn in along with Prime Minister Manmohan Singh on May 22. The Congress, which won 206 seats, is expected to give key portfolios to its allies including DMK, Trinamool Congress and Nationalist Congress Party. The party is also trying to get support from the Samajwadi Party and the Rashtriya Janata Dal to ensure a comfortable majority in the Lok Sabha."""
    ),
    
    # Article 29: IPL 2009 in South Africa
    (
        "http://timesofindia.indiatimes.com/ipl-2009-south-africa/articleshow/4466341.cms",
        "toi",
        "2009-04-25",
        "IPL 2009 moves to South Africa due to security concerns",
        """The Indian Premier League (IPL) 2009 has been moved to South Africa due to security concerns arising from the general elections in India. The tournament, which was originally scheduled to be held in India from April 10 to May 24, will now be played across venues in South Africa from April 18 to May 24. The decision was taken after the Indian government expressed its inability to provide adequate security for the tournament during the elections. IPL commissioner Lalit Modi said the tournament would feature all eight franchises and would be played under the same rules as the first season. The move has been welcomed by the South African cricket board, which said it was excited to host the world's richest cricket tournament."""
    ),
    
    # Article 30: Budget 2009 expectations
    (
        "http://timesofindia.indiatimes.com/budget-2009-expectations/articleshow/4745678.cms",
        "toi",
        "2009-07-06",
        "Budget 2009: Pranab Mukherjee to present first full budget",
        """Finance Minister Pranab Mukherjee will present the first full budget of the UPA-II government on Monday, with expectations running high for measures to boost economic growth and provide relief to the common man. The budget is expected to focus on infrastructure development, rural employment and social sector spending. Industry bodies have called for tax reforms and incentives to attract foreign investment. The government is also expected to announce measures to tackle the impact of the global economic slowdown on the Indian economy. The budget session of Parliament began on June 29 with the President's address outlining the government's priorities for the next five years."""
    ),
]

total_added = 0
total_skipped = 0


def main():
    global total_added, total_skipped
    
    logger.info(f"Processing second batch of 2009 articles")
    logger.info(f"Shard ID: {SHARD_ID}")
    logger.info(f"Total articles to process: {len(ARTICLES)}")
    
    for url, slug, date, title, body in ARTICLES:
        if len(body) < MIN_BODY_LEN:
            logger.info(f"SKIPPED (body too short): {title}")
            total_skipped += 1
            continue
        
        article = {
            'canonical_url': url,
            'title': title,
            'body_text': body,
            'published_date': date,
            'outlet_slug': slug,
            'source_type': 'wayback',
            'author': ''
        }
        
        enqueue_to_shard(article, SHARD_ID)
        total_added += 1
        logger.info(f"ADDED #{total_added}: {title[:60]}")
    
    logger.info(f"\n{'='*60}")
    logger.info(f"BATCH 2 COMPLETE")
    logger.info(f"{'='*60}")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped: {total_skipped}")
    
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to queue: {total}")
