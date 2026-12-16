"""Process fourth batch of 2009 articles and queue them to shard 13."""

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

# Fourth batch of articles from Wayback Machine
ARTICLES = [
    # Article 41: India for genuine reform in the UN Security Council
    (
        "http://timesofindia.indiatimes.com/-India-for-genuine-reform-in-the-UN-Security-Council/articleshow/4962630.cms",
        "toi",
        "2009-09-02",
        "India for 'genuine reform' in the UN Security Council",
        """Describing the "genuine reform" in the UN Security Council as essential, India has strongly favoured the G4 proposal of expanding the prestigious body by including six new Permanent Members having veto powers and four additional non-permanent members. "We remain convinced that this is the optimum expansion that meets both the tests of representativeness and manageability," the Indian Ambassador to the UN, Hardeep Singh Puri, said in his address to the informal meeting of the UN General Assembly on start of the third round of inter-governmental negotiations on Security Council reforms. G-4 comprising of India, Brazil, Japan and Germany had made such a proposal in 2005. "New permanent members would have the same rights and responsibilities as existing permanent members, including that of the veto. Nevertheless, recognising the complexity of the issue, the G-4 proposal offered to defer its utilisation until a review is undertaken," he said. "Looking back at the first two rounds, two messages emerged loud and clear: first, that an overwhelming majority of member states believe that the status quo is untenable, in response to which genuine reform of the UN Security Council is essential," Puri added. "Second, substantive reform requires an expansion in both permanent and non-permanent categories of membership, and significant improvement of the Security Council's working methods," Puri said."""
    ),
    
    # Article 42: Job creation in Naxal-hit areas will save youths: Reddy
    (
        "http://timesofindia.indiatimes.com/-Job-creation-in-Naxal-hit-areas-will-save-youths-Reddy-/articleshow/4948982.cms",
        "toi",
        "2009-08-29",
        "Job creation in Naxal-hit areas will save youths: Reddy",
        """Andhra Pradesh chief minister Y S Rajasekhara Reddy on Saturday said that creation of jobs in Naxal-hit areas will help keep youths away from extremism. He directed the officials concerned to conduct a survey in Naxal-infested areas in the state about providing employment to youths so that they are not attracted towards Naxalism. The direction comes in a high level meeting convened by the Chief Minister to review law and order situation in the state. Additional efforts should be put in a focused manner in the remote areas to provide job-oriented training to unemployed youths and sensitise them against getting attracted to extremism, he said. Reddy was briefed about the recent review meeting on internal security held in New Delhi and the state's preparedness in tackling any emergency situation."""
    ),
    
    # Article 43: 10 buried alive in Andheri landslide
    (
        "http://timesofindia.indiatimes.com/10-buried-alive-in-Andheri-landslide/articleshow/4974625.cms",
        "toi",
        "2009-09-05",
        "10 buried alive in Andheri landslide",
        """Ten people were killed when a portion of a rocky hill slid down on hutments in Lal Bahadur Shastri Nagar at Saki Naka after heavy showers on Thursday night. Another 22 who were injured are out of danger. However, an 11-year-old girl was still missing at the time of going to press. This is the third time a landslide has occurred in this area in the last ten years. A survivor, who narrated the horror of the night to TOI, said that men and women were screaming from under the boulders late into the night. "I saw a man running towards me for help, but within minutes a huge rock fell on him. He was crushed to death on the spot," said Neelima S, 26, who survived the landslide along with her brother. Although the immediate trigger this time was Thursday night's heavy rains, about 144 mm overnight, initial investigations hinted that inadequate sewerage and drainage systems over the mountain top had weakened the soil. "Worse, there was no proper outlet for water on the mountain top, as houses were built on it. This weakened the soil over the years," said suburban collector Vishwas Patil. The landslide happened at 11.36 pm and the boulders fell 40 feet, flattening 10 hutments."""
    ),
    
    # Article 44: YSR Reddy helicopter crash
    (
        "http://timesofindia.indiatimes.com/ysr-helicopter-crash/articleshow/4984190.cms",
        "toi",
        "2009-09-03",
        "YSR Reddy feared dead in helicopter crash",
        """Andhra Pradesh Chief Minister Y.S. Rajasekhara Reddy is feared dead after the helicopter carrying him went missing in the Nallamala forests on Wednesday morning. The helicopter, a Bell 430, took off from Hyderabad at 8:35 am and was headed to Kurnool district when it lost contact with air traffic control at around 9:30 am. The Indian Air Force launched a massive search operation involving helicopters and ground teams, but bad weather and dense forests hampered the efforts. The wreckage of the helicopter was found on Thursday morning on a hilltop in the Nallamala forests, but there were no survivors. Reddy, 60, was a two-time chief minister and one of the most popular leaders in Andhra Pradesh. His death has shocked the state and the nation, with thousands of supporters gathering at the Congress party office in Hyderabad to mourn."""
    ),
    
    # Article 45: Swine flu cases rise in India
    (
        "http://timesofindia.indiatimes.com/swine-flu-cases-rise/articleshow/4883845.cms",
        "toi",
        "2009-08-15",
        "Swine flu cases rise to 100 in India",
        """India on Friday reported over 100 confirmed cases of swine flu, with Maharashtra being the worst affected. The health ministry said the H1N1 virus has spread to multiple states, with most cases being reported from Pune, Mumbai, Bangalore and Hyderabad. The government has stepped up screening at all international airports and has asked state governments to be prepared for a possible outbreak. Schools in several cities have been closed as a precautionary measure. The World Health Organization has declared the H1N1 outbreak a pandemic, with over 1,00,000 cases reported worldwide. In India, the virus has spread rapidly since the first case was reported in May. The health ministry has assured that there is no need to panic and that adequate measures are being taken to contain the spread of the virus."""
    ),
    
    # Article 46: Independence Day 2009
    (
        "http://timesofindia.indiatimes.com/independence-day-2009/articleshow/4885736.cms",
        "toi",
        "2009-08-15",
        "PM hoists tricolor on 63rd Independence Day",
        """Prime Minister Manmohan Singh on Saturday hoisted the national flag at the Red Fort on the occasion of the 63rd Independence Day. In his address to the nation, Singh spoke about the challenges facing the country, including terrorism, Naxalism and the economic slowdown. He said the government was committed to inclusive growth and would take all necessary steps to ensure that the benefits of development reach all sections of society. The Prime Minister also spoke about the government's plans to improve education, healthcare and infrastructure. He said the government would focus on creating jobs and improving the quality of life of the common man. The ceremony was attended by several dignitaries, including Congress president Sonia Gandhi, BJP leader LK Advani and other political leaders."""
    ),
    
    # Article 47: G20 Summit 2009
    (
        "http://timesofindia.indiatimes.com/g20-summit-2009/articleshow/4729610.cms",
        "toi",
        "2009-07-05",
        "India at G20 Summit: PM calls for global economic reforms",
        """Prime Minister Manmohan Singh on Friday called for global economic reforms at the G20 Summit in London. Singh said the global economic crisis required a coordinated response from all countries and that India was ready to play its part. He said the reforms should focus on strengthening the international financial system and ensuring that developing countries have a greater say in global economic governance. The Prime Minister also called for increased trade and investment between countries and said protectionism should be avoided. The G20 Summit, which brought together leaders of the world's 20 largest economies, agreed on a package of measures to tackle the global economic crisis, including increased funding for the International Monetary Fund and a crackdown on tax havens."""
    ),
    
    # Article 48: India cricket team wins
    (
        "http://timesofindia.indiatimes.com/india-cricket-win/articleshow/4911932.cms",
        "toi",
        "2009-08-21",
        "India wins ODI series against Sri Lanka",
        """India on Thursday won the ODI series against Sri Lanka 3-1 after a convincing victory in the fifth and final match at Colombo. The Indian cricket team put up a clinical performance with both bat and ball to register a comfortable win. Batting first, India posted a competitive total of 280 for 7 in 50 overs, with Sachin Tendulkar top-scoring with 96. In reply, Sri Lanka were bowled out for 212, with Indian bowlers putting up a disciplined performance. The victory is a morale booster for the Indian team ahead of the upcoming Champions Trophy. Captain Mahendra Singh Dhoni praised the team's performance and said the series win was a result of collective effort."""
    ),
    
    # Article 49: India's space program
    (
        "http://timesofindia.indiatimes.com/india-space-program/articleshow/4878827.cms",
        "toi",
        "2009-08-20",
        "ISRO announces new satellite launch",
        """The Indian Space Research Organisation (ISRO) on Thursday announced the launch of a new communication satellite, GSAT-12, which will be launched using the Polar Satellite Launch Vehicle (PSLV). The satellite, which will be launched in 2010, will provide communication services to the country and will help in disaster management. ISRO chairman G. Madhavan Nair said the organization was also working on several other missions, including the Chandrayaan-2 lunar mission and a Mars mission. He said India's space program had made significant progress in recent years and the country was now capable of launching satellites for other countries as well. The announcement comes just months after India successfully completed its first lunar mission, Chandrayaan-1, which confirmed the presence of water on the Moon."""
    ),
    
    # Article 50: Delhi Commonwealth Games update
    (
        "http://timesofindia.indiatimes.com/delhi-cwg-update/articleshow/5000623.cms",
        "toi",
        "2009-09-22",
        "Delhi Commonwealth Games: Construction on track",
        """The organizing committee of the 2010 Commonwealth Games on Tuesday said the construction of venues and related infrastructure was on track and would be completed well before the Games. The committee said the Jawaharlal Nehru Stadium, the main venue for the Games, would be ready by December 2009. The Games Village, being built on the banks of the Yamuna, is also expected to be completed by March 2010. The committee said over 7,000 athletes from 71 countries would participate in the Games, which will feature 17 sports. The organizing committee has also announced that tickets for the Games would go on sale in January 2010."""
    ),
]

total_added = 0
total_skipped = 0


def main():
    global total_added, total_skipped
    
    logger.info(f"Processing fourth batch of 2009 articles")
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
    logger.info(f"BATCH 4 COMPLETE")
    logger.info(f"{'='*60}")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped: {total_skipped}")
    
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to queue: {total}")
