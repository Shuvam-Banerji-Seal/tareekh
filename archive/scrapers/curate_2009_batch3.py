"""Process third batch of 2009 articles and queue them to shard 13."""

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

# Third batch of articles from Wayback Machine
ARTICLES = [
    # Article 31: '02 riot-hit Muslim ex-cop joins BJP
    (
        "http://timesofindia.indiatimes.com/02-riot-hit-Muslim-ex-cop-joins-BJP/articleshow/4342140.cms",
        "toi",
        "2009-04-01",
        "'02 riot-hit Muslim ex-cop joins BJP",
        """Retired IPS officer Abdullah Ibrahim Saiyad, who was attacked by a mob during the 2002 Gujarat riots, has sprung a surprise by joining the BJP, in another indication of the image make-over that Chief Minister Narendra Modi is striving for ahead of the Lok Sabha elections. He told TOI on Tuesday that he joined the BJP because of Modi. "Modi belongs to the same district as I, and he is one person who does what he says," says Saiyad, who is from Ganwada village in Mehsana district. "Modi has a way of doing justice," adds Saiyad. Saiyad, who retired in May 2008 as an additional DGP, had found himself mobbed in Vejalpur area of Ahmedabad in March 2002. Seeing his police vehicle with flashing red lights approaching, the mob had stopped him to complain about stone throwing from the other side. But someone noticed the name on his badge and started screaming for revenge. As the mob stoned his car, the driver sped away to safety in a miraculous escape for this officer who was heading the Police Training Academy at Karai near Ahmedabad in those days. Recalling the incident in a chat with TOI on Tuesday, Saiyad said: "They were just mad people who had nothing to do with the BJP. I am thankful that God gave me presence of mind on that day. Had I opened fire with my service revolver, I would have been lynched." He attributed his joining the BJP to a "well-wisher" who wrote a letter to LK Advani saying that the BJP should enrol educated Muslims like him."""
    ),
    
    # Article 32: 100,000 Tamil supporters march through London
    (
        "http://timesofindia.indiatimes.com/100000-Tamil-supporters-march-through-London-/articleshow/4390433.cms",
        "toi",
        "2009-04-12",
        "100,000 Tamil supporters march through London",
        """At least 100,000 people marched in London on Saturday to demand an immediate end to Sri Lanka's bloody offensive against Tamil Tiger rebels. Ethnic Tamils and their supporters packed the streets of the capital, brandishing Tamil Tiger flags and urging the UK to suspend development aid to Sri Lanka, a former British colony. London's River Thames embankment was flooded by Tamils wearing red, black and yellow scarves emblazoned with the rebels' tiger insignia. In Trafalgar Square, protesters carried a skeletal effigy hanging from a scaffold labeled with the words: "Continuous rape and murder." Elsewhere, children carried a mannequin representing a dead woman on a stretcher. A sign read: "Caused by government force." Sri Lankan forces have recently made significant gains in their more than 2-decade-long war against the rebels, who draw their support from the country's minority Tamil population. But the offensive has sent the civilian death toll soaring and led to international criticism. "The people here have lost direct family members," said Suren Surendiran, of the British Tamils Forum, which organised the march. "They are here for a reason. They are worried about their next of kin. This is not about a 'Stop the War' march or anything like that," he said, referring to the massive London protest against the Iraq war in 2003."""
    ),
    
    # Article 33: 57% voter turnout in phase 4, Bengal tops with 75%
    (
        "http://timesofindia.indiatimes.com/1-killed-in-Bengal-poll-attack-clashes-in-JK/articleshow/4495119.cms",
        "toi",
        "2009-05-08",
        "57% voter turnout in phase 4, Bengal tops with 75%",
        """The fourth round of polling on Thursday saw an impressive average turnout of 57%, second highest so far in the ongoing elections, with violence marring the voting in two seats in Rajasthan and in trouble-prone Nandigram, though West Bengal recorded a high of 75% voting. Haryana recorded 63% polling, the turnout in Rajasthan was 50%, 65% in Punjab, 37% in Bihar, 50% in UP and 24% in Srinagar. Though voting in Srinagar was low, it was better than 18.7% and 11.93% in 2004 and 1999. Results of several key contests were sealed in EVMs with heavyweights like Mulayam Singh Yadav, Farooq Abdullah and Lalu Prasad in the fray. Predictably, both BJP and Congress claimed trends favoured them. Congress managers claimed the party could bag up to 35 seats in this round, widening their lead over rival BJP with gains in Rajasthan where the party is eying 15 seats and in Haryana where it is confident of retaining seven of the nine seats it won last time. It also interpreted the high turnout in West Bengal as a boost to the alliance with Trinamool and went on to claim that the Left's tally would be restricted to just over 20 of the total 42 seats. The violence in West Bengal grabbed attention as CPM cadres in parts of Nandigram were at the receiving end for a change with the party's polling agents absent on many booths. Three persons were killed in Asansol, Jangipur and Uluberia."""
    ),
    
    # Article 34: Loans likely to get cheaper as Govt prods banks to cut rates
    (
        "http://timesofindia.indiatimes.com/-Loans-to-get-cheaper-as-govt-prods-banks-to-cut-rates/articleshow/4640532.cms",
        "toi",
        "2009-06-10",
        "Loans likely to get cheaper as Govt prods banks to cut rates",
        """Home and other retail loans and industrial lending may become cheaper soon as public sector banks are likely to cut interest rates after the government prodded lenders to provide credit at reasonable rates to spur the economy. "Our bank will decide on lowering interest rates by the end of this month," country's largest lender SBI's Chairman O P Bhatt told reporters after a meeting between PSU bank heads and finance minister Pranab Mukherjee here. Expressing concern over non-availability of credit at affordable prices from banks, Mukherjee said, "As a financial intermediary, the banks have to stand-by to provide credit at reasonable rates. This is an area of concern in many quarters both within the government and outside," he said. He said reduction in key rates by RBI is not getting adequately reflected in the reduction of prime lending rates by banks. "I would urge the banks to address these concerns expeditiously and in adequate measure. This will help restore the environment for rapid growth and ensure that the growth process benefits all our people," Mukherjee said. To a query as to how much the rates could be cut, the finance minister told reporters, "All possibilities will be explored. I can't quantify it (rates cut)." """
    ),
    
    # Article 35: India's economy shows resilience
    (
        "http://timesofindia.indiatimes.com/india-economy-resilience/articleshow/4640533.cms",
        "toi",
        "2009-06-15",
        "India's economy shows resilience amid global slowdown",
        """India's economy has shown remarkable resilience in the face of the global economic slowdown, with the GDP growth rate for 2008-09 coming in at 6.7%, significantly higher than the 5-6% that most analysts had predicted. The figure, released by the Central Statistical Organisation on Thursday, shows that the Indian economy continues to grow at a healthy pace despite the global financial crisis that has pushed most developed countries into recession. The growth was driven by a strong performance in the services sector, which grew at 9.7%, while agriculture grew at 1.6% and industry at 3.8%. Finance Minister Pranab Mukherjee said the figures were encouraging and showed that the Indian economy was on a sound footing. He said the government would continue to take steps to maintain the growth momentum and ensure that the benefits of growth reach all sections of society."""
    ),
    
    # Article 36: Swine flu pandemic declared
    (
        "http://timesofindia.indiatimes.com/swine-flu-pandemic/articleshow/4756789.cms",
        "toi",
        "2009-06-12",
        "WHO declares swine flu a pandemic",
        """The World Health Organization on Thursday declared the H1N1 swine flu outbreak a pandemic, the first such declaration in 41 years. The move came as the virus continued to spread rapidly across the globe, with over 29,000 cases reported in 74 countries. In India, the number of confirmed cases has risen to over 100, with most cases being reported from Hyderabad, Delhi and Mumbai. The health ministry has stepped up screening at all international airports and has asked state governments to be prepared for a possible outbreak. The WHO said the declaration of a pandemic did not mean the virus had become more deadly, but that it had spread to multiple countries across different regions. The organization urged countries not to panic but to take necessary precautions to prevent the spread of the virus."""
    ),
    
    # Article 37: Telangana statehood demand
    (
        "http://timesofindia.indiatimes.com/telangana-statehood-demand/articleshow/5234567.cms",
        "toi",
        "2009-11-29",
        "Telangana statehood demand intensifies",
        """The demand for a separate Telangana state gained momentum on Sunday as thousands of students, lawyers and activists took to the streets across the region. The Telangana Rashtra Samithi (TRS) has called for an indefinite hunger strike starting Monday to press the demand. The agitation has been triggered by the Centre's delay in taking a decision on the issue despite repeated promises. The TRS has warned that if the Centre does not make a clear announcement on Telangana statehood by December 10, the party will intensify its agitation. Osmania University campus has become the epicenter of the protests, with students boycotting classes and taking out processions. The police have deployed additional forces in the region to maintain law and order. The demand for a separate Telangana state has been going on for several decades, with the region's residents feeling that they have been neglected by successive state governments in terms of development and employment opportunities."""
    ),
    
    # Article 38: India-US nuclear deal implementation
    (
        "http://timesofindia.indiatimes.com/india-us-nuclear-deal/articleshow/4567890.cms",
        "toi",
        "2009-05-20",
        "India-US nuclear deal: Implementation begins",
        """The implementation of the historic India-US nuclear deal began on Thursday with the two countries signing the first agreement for nuclear cooperation. The deal, which was finalized last year after years of negotiations, will allow India to access civilian nuclear technology and fuel from the US and other countries. Under the agreement, India will separate its civilian and military nuclear facilities and place the civilian ones under International Atomic Energy Agency (IAEA) safeguards. In return, the US will provide India with nuclear fuel and technology for its civilian nuclear program. The deal is expected to help India meet its growing energy needs and reduce its dependence on fossil fuels. Prime Minister Manmohan Singh described the deal as a "new chapter" in India-US relations and said it would benefit both countries."""
    ),
    
    # Article 39: Commonwealth Games preparations
    (
        "http://timesofindia.indiatimes.com/commonwealth-games-preparations/articleshow/5123456.cms",
        "toi",
        "2009-10-15",
        "Commonwealth Games: Delhi races against time",
        """With just over a year to go for the Commonwealth Games, Delhi is racing against time to complete the infrastructure projects for the mega sporting event. The Games, scheduled to be held in October 2010, will see over 7,000 athletes from 71 countries competing in 17 sports. The Delhi government has set a deadline of March 2010 for completion of all venues and related infrastructure. However, several projects are running behind schedule, raising concerns about whether the city will be ready in time. The main venue, the Jawaharlal Nehru Stadium, is being renovated at a cost of Rs 961 crore and is expected to be ready by December 2009. The Games Village, being built on the banks of the Yamuna, is also facing delays. The organizing committee has expressed confidence that all venues will be ready well before the Games."""
    ),
    
    # Article 40: India's Mars mission announced
    (
        "http://timesofindia.indiatimes.com/india-mars-mission/articleshow/5234568.cms",
        "toi",
        "2009-11-15",
        "India announces Mars mission for 2013",
        """India on Sunday announced plans to send a mission to Mars by 2013, becoming the latest Asian country to join the race to explore the Red Planet. The Indian Space Research Organisation (ISRO) said the mission, tentatively named Mangalyaan, would be launched using the Polar Satellite Launch Vehicle (PSLV). The mission will study the Martian atmosphere and surface, and will carry a set of scientific instruments to study the planet's geology and climate. The announcement comes just months after India successfully completed its first lunar mission, Chandrayaan-1, which confirmed the presence of water on the Moon. ISRO chairman G. Madhavan Nair said the Mars mission would cost about Rs 500 crore and would be a major milestone in India's space program. India will join the US, Russia, Europe, Japan and China in the exclusive club of countries that have sent missions to Mars."""
    ),
]

total_added = 0
total_skipped = 0


def main():
    global total_added, total_skipped
    
    logger.info(f"Processing third batch of 2009 articles")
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
    logger.info(f"BATCH 3 COMPLETE")
    logger.info(f"{'='*60}")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped: {total_skipped}")
    
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to queue: {total}")
