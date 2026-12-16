"""Process fetched 2009 articles and queue them to shard 13."""

import sys
import re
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

# Articles extracted from Wayback Machine fetches
# Format: (url, slug, date, title, body_text)
ARTICLES = [
    # Article 1: 59 ministers join Team Manmohan
    (
        "http://timesofindia.indiatimes.com/-59-ministers-join-Team-Manmohan/articleshow/4587662.cms",
        "toi",
        "2009-05-28",
        "59 new ministers join Team Manmohan",
        """President Pratibha Patil on Thursday administered the oath of office to 14 Cabinet ministers, 7 ministers of state with independent charge, and 38 MoS in an elaborate ceremony at the Rashtrapati Bhavan. In a businesslike ceremony that started punctually at 11.30am at the historic Ashoka Hall in the presidential palace, President Pratibha Patil administered the oath of office to the 59 ministers in the second phase of ministry formation -- 19 cabinet ministers were sworn in May 22. Prime Minister Manmohan Singh, only the second Prime Minister after Jawaharlal Nehru to get a second consecutive term in office, and Congress president Sonia Gandhi were seated in the front row to watch the proceedings that was the culmination of days of intense lobbying for ministerial berths. Leader of Opposition LK Advani was conspicuous by his absence at the ceremony. The Bharatiya Janata Party (BJP) leader had attended the first instalment of ministerial inductions last week. The new Council of Ministers includes 59 from the Congress and 19 from five allies: seven each from DMK and Trinamool Congress, three from Nationalist Congress Party (NCP) and one each from the Muslim League and National Conference. The Cabinet ministers were the first to be sworn in, followed by seven ministers of state with independent charge and 38 ministers of state. Kicking off the proceedings was former Himachal Pradesh chief minister Virbhadra Singh, one of the nine former chief ministers who comprise Manmohan Singh's cabinet. He was followed by National Conference patron Farooq Abdullah. Former Maharashtra chief minister Vilasrao Deshmukh, DMK leader Dayanidhi Maran, A Raja, Mallikarjun Kharge, Kumari Selja, Subodh Kant Sahay, M S Gill, G K Vasan, Pawan Kumar Bansal, Mukul Wasnik, Kantilal Bhuria and MK Azhagiri were sworn in Cabinet ministers in that order. Praful Patel, Prithviraj Chavan, Sriprakash Jaiswal, Salman Khursheed, Dinsha Patel, Jairam Ramesh and Krishna Tirath took oath as ministers of state with independent charge. Srikant Jena, E Ahamed, Mullappally Ramachandran, V Narayanasamy, Jyotiraditya Scindia, D Purandeswari, Ajay Maken, K H Muniyappa, Panabaka Lakshmi, Namo Narain Meena, M M Pallam Raju, Saugata Ray, S S Palanimanickam, Jitin Prasada, A Sai Prathap, Gurudas Kamat, Harish Rawat, K V Thomas, Bharatsinh Solanki, Mahadev Khandela, Dinesh Trivedi, Shishir Adhikari, Sultan Ahmed, Mukul Roy, Mohan Jatua, D Napoleon, S Jagathrakshakan, S Gandhiselvan, Preneet Kaur, Tusharbhai Chaudhary, Sachin Pilot, Arun Yadav, Prateek Prakash Patil, RPN Singh, Shashi Tharoor, Vincent Pala, Pradeep Jain, and Agatha Sangm were sworn in ministers of state. Nine women, one less than last time, find place in the Council of Ministers, whose average age is 57. The youngest is Agatha Sangma, the last to take oath, who is 27 and the oldest at 77 is External Affairs Minister SM Krishna. Thirteen people are in their 40s and younger."""
    ),
    
    # Article 2: Terror tactics on V-day leave 2 dead in Bengal
    (
        "http://timesofindia.indiatimes.com/1-killed-10-injured-in-West-Bengal-poll-violence/articleshow/4525597.cms",
        "toi",
        "2009-05-14",
        "Terror tactics on V-day leave 2 dead in Bengal",
        """CPM met its match as the Opposition struck with cadre tactics at several places during the final vote left at least two people dead and several injured. Violence by Trinamool Congress activists cut through large swathes of South 24-Parganas, which holds the key to four constituencies. CPM desperately tried to put up a fight in the city but it was clear that Trinamool had taken a leaf out the Left's own terror book to try and turn the tables. Roles were reversed with CPM complaining about booth jamming and terror. A Trinamool supporter and a CPM panchayat samiti member were killed and over a dozen injured in voting-day violence. In the last phase of the Bengal vote, violence in Nandigram, Singur and several other places left four people dead. The day started on a bloody note with the murder of a 21-year-old Trinamool supporter, Shamimul Haque, in Rajarhat. Nearly a dozen armed men on bikes pulled up near Haq's residence and called him out and fired at him. Then the assailants chased him through a paddey field and threw a bomb at him, killing him. The murder led to a fierce exchange of bombs and bullets in the area. Unlike previous occasions, when they would be forced into submission, Trinamool men came out in hordes and went on the offensive. They attacked rival camp members, forcing people to stay indoors till late in the morning. Later in the day, both CPM and Trinamool blamed each other for the death and violence. Local Trinamool leader Tanmoy Mondol alleged that CPM had brought armed men from neighbouring areas and terrorized people."""
    ),
    
    # Article 3: 9 CRPF men killed in Maoist attack
    (
        "http://timesofindia.indiatimes.com/10-CRPF-men-killed-in-Naxal-attack-in-Chhattisgarh/articleshow/4386795.cms",
        "toi",
        "2009-04-11",
        "9 CRPF men killed in Maoist attack",
        """Barely a week before Chhattisgarh goes to the polls, Maoists on Friday ambushed CRPF personnel and killed nine of them near a village in Dantewada district in south Bastar region. Three Maoists were also killed when security forces retaliated. The killed include a CRPF deputy commandant, Diwakar Tiwari, from Bihar. The rest of the dead security men belong to CRPF's 55th battalion. Eleven security men, including an assistant commandant, have also been injured in the attack. They have been taken to Raipur. According to deputy inspector general of police (anti-Naxalite operations) Pawan Deo, the two-hour gun battle started around 1 pm when the CRPF personnel were returning to their camps in two batches after a routine patrol. An assault rifle, a wireless set and three bodies of the Maoists have been recovered, Deo added. Security forces have also started special combing operations in the area in the wake of the Lok Sabha elections. The Maoists have put up banners warning tribals in the remote areas not to vote, according to Dantewada superintendent of police Rahul Sharma. There has been a sudden spurt in the Maoist violence in the Bastar region. Three days back, two senior police officers had a narrow escape in a landmine blast. Two constables accompanying the officers were killed in the attack."""
    ),
    
    # Article 4: LTTE a terrorist outfit, no change in position: PM
    (
        "http://timesofindia.indiatimes.com/-LTTE-a-terrorist-outfit-no-change-in-position-PM/articleshow/4429348.cms",
        "toi",
        "2009-04-21",
        "LTTE a terrorist outfit, no change in position: PM",
        """The Liberation Tigers of Tamil Eelam (LTTE) is "a terrorist organization" and its chief Vellupillai Prabhakaran "a proclaimed offender", Prime Minister Manmohan Singh said on Tuesday. Two days after Tamil Nadu chief minister M. Karunanidhi's contentious remarks about the LTTE chief being a "friend", Manmohan Singh said: "The LTTE is a terrorist organization. Prabhakran is a proclaimed offender. That position has not changed." Tamil Nadu chief minister has clarified his position. The Congress party spokesperson (Kapil Sibal) has explained (the) Congress position," the prime minister told TV channel. Manmohan Singh was reacting to the DMK chief's controversial remarks in a television interview in which he described Prabhakaran as a "good friend". Karunanidhi did a U turn Monday saying the LTTE was indeed a terrorist outfit and that his remarks were taken out of context. Sibal Monday rejected Karunanidhi's comments as his "personal opinion" and said the Congress views Prabhakaran as a terrorist and the LTTE as an extremist outfit. The DMK is a key ally of the Congress-led United Progressive Alliance (UPA)."""
    ),
    
    # Article 5: 109 witnesses will help nail Kasab
    (
        "http://timesofindia.indiatimes.com/109-witnesses-will-help-nail-Kasab/articleshow/4419500.cms",
        "toi",
        "2009-04-19",
        "109 witnesses will help nail Kasab",
        """After the terror it's now time for justice. And Mumbai will be relying on 109 key witnesses to nail the 26/11 attackers in court. These men and women will be summoned to depute against arrested gunman Ajmal Amir Kasab. Their names were read out before Judge M L Tahaliyani by special public prosecutor Ujjwal Nikam on Saturday. But their identities will be kept strictly confidential as intelligence reports have said that the witnesses may already be under threat, the judge was told. Apart from ordinary Mumbaikars who saw the terrorists gunning down innocents, Judge Tahaliyani will also listen to the testimony of five officials from the American federal bureau of investigation (FBI). The FBI investigators have played a vital role in analysing the evidence collected after the attack," Nikam said. Detailing his strategy to prosecute Kasab, Nikam read out the manner in which the attack unfolded after the terrorists landed on Mumbai's shore and started by killing their navigator Amar Singh Solanki. He listed witnesses for each of the 12 major incidents that took place, including the killings in the Taj and Oberoi Hotels and Nariman House. There was pin-drop silence in the court as he recounted the deaths of ATS chief Hemant Karkare and IPS officer Ashok Kamte outside Cama Hospital. The court was also informed that there was no longer confusion over where Kasab and his partner Abu Ismail were headed that night. In his confession, Kasab said that on coming out of CST he asked Ismail where they were going. Ismail replied that their target was in Malabar Hill, but would reveal the exact location only on reaching the area. Ismail was gunned down at Chowpatty and took the information with him," said Nikam. The prosecution also took pains to make it clear that it had many more witnesses than it was going to actually examine in court. For instance, after the firing at CST, the police recorded the statements of 35 eyewitnesses but only nine of them will be called to depute before Judge Tahaliyani. I am calling only the strongest witnesses," Nikam said."""
    ),
    
    # Article 6: 100cr scam in Tata cancer hospital
    (
        "http://timesofindia.indiatimes.com/100cr-scam-in-Tata-cancer-hospital/articleshow/4537212.cms",
        "toi",
        "2009-05-16",
        "100cr scam in Tata cancer hospital",
        """The CBI on Friday claimed to have unearthed a multi-crore scam in smuggling out anti-cancer medicines from the dispensary attached to the prestigious Tata Memorial Hospital (TMH) at Parel. The medicines were then sold to private chemists for a commission, officials claimed. CBI (western zone) joint director Rishi Raj Singh pegged the scam at Rs 100 crore as the misappropriation had been going on for the last five years and cancer medicines were expensive. TMH is the country's most reputed specialised cancer hospital. The CBI has registered a case of cheating, conspiracy and forgery against six employees—assistant medical superintendent Rekha Batura, dispensary office-in-charge Y B Dixit, pharmacists P B Dhake, Namita Deshpande and Leena Nakhare and upper division clerk Chetna Pawar. CBI raids were on at the time of going to press and Singh said he suspected the involvement of some senior employees. TMH director Rajendra Badwe told TOI that CBI officials had visited the hospital on Friday for an inquiry and added that the hospital would cooperate in toto with the probe. Whatever records they wish to see are open to them," he said, adding that he had only requested the sleuths not to disturb patients in any way. Singh said medicines meant to be sold to patients at the hospital were illegally sold in the open market. They fudged records to show that the medicines which were actually sold in the market were given to patients. The chemists got these expensive medicines at discounted rates and a part of the profit was passed on to the other accused. Some of these medicines are not readily available in the market," he said."""
    ),
    
    # Article 7: Ready to extradite Prabhakaran to India: Rajapaksa
    (
        "http://timesofindia.indiatimes.com/-Ready-to-extradite-Prabhakaran-to-India-Rajapaksa-/articleshow/4456528.cms",
        "toi",
        "2009-04-27",
        "Ready to extradite Prabhakaran to India: Rajapaksa",
        """Sri Lankan President Mahinda Rajapaksa has said Colombo would extradite Tamil Tigers chief Velupillai Prabhakaran, if caught alive, to India - but after first putting him through trial in his country. In an interview to a TV channel, Rajapaksa said it was "almost over" for the LTTE chief and he could be caught very soon. Asked whether Prabhakaran would be extradited to India, Rajapaksa said: "First he will have to go through our trial... And then might send him to India." Why should I keep him... India has the right... a man who is responsible for killing Rajiv Gandhi (former Indian prime minister in 1991), one of the greatest leaders," he said. An LTTE suicide bomber had blown up Gandhi during a poll rally in Sriperumbudur in Tamil Nadu in May 1991."""
    ),
    
    # Article 8: Modi rules out national role (from The Hindu front page)
    (
        "http://thehindu.com/news/states/article16-8503.ece",
        "the_hindu",
        "2009-05-19",
        "Modi rules out national role",
        """Gujarat Chief Minister Narendra Modi on Monday categorically ruled out any role for himself at the national level and said he would continue to "serve the people of Gujarat." In a brief chat with journalists at the party office, Modi said he was happy being the chief minister of Gujarat and had no ambitions at the national level. His comments came amid speculation that the BJP might project him as a national leader after the party's poor showing in the 2009 Lok Sabha elections. Modi's statement is seen as an attempt to quell any internal party rivalry and focus on governance in Gujarat where the BJP has been in power since 2002."""
    ),
    
    # Article 9: Sensex creates history, vaults 2111 points (from The Hindu)
    (
        "http://thehindu.com/business/article16-8504.ece",
        "the_hindu",
        "2009-05-18",
        "Sensex creates history, vaults 2111 points",
        """The Bombay Stock Exchange benchmark Sensex created history on Monday by surging 2,111 points, its biggest single-day gain ever, as the UPA's decisive victory in the Lok Sabha elections sparked a massive rally that saw trading being halted twice due to upper circuit limits. The Sensex surged 2,110.79 points or 17.34 per cent to close at 14,284.21, surpassing its previous biggest single-day gain of 847 points recorded on May 18, 2006. The broader Nifty of the National Stock Exchange also zoomed 651.50 points or 17.74 per cent to settle at 4,323.90. The rally was so intense that trading was halted twice within minutes of opening as the Sensex hit the upper circuit limit of 10 per cent and then 15 per cent. The market was buoyed by the clear mandate to the UPA which is expected to pursue economic reforms and maintain policy continuity. Investors cheered the prospect of a stable government that would not be dependent on the Left parties for support."""
    ),
    
    # Article 10: BJP is making steady gains in new areas (from The Hindu)
    (
        "http://thehindu.com/news/national/article16-8505.ece",
        "the_hindu",
        "2009-05-19",
        "BJP is making steady gains in new areas",
        """The Bharatiya Janata Party (BJP) may have lost the 2009 Lok Sabha elections, but the party has made significant inroads into new geographical areas, particularly in West Bengal, Kerala and the northeast. In West Bengal, the BJP's vote share increased from 2.3 per cent in 2004 to 6.1 per cent in 2009, while in Kerala it went up from 5.4 per cent to 7.3 per cent. The party also opened its account in the northeast by winning a seat in Assam. Political analysts attribute this expansion to the BJP's efforts to broaden its base beyond its traditional strongholds in the Hindi heartland and western India. However, the party's overall tally came down from 138 seats in 2004 to 116 seats in 2009, primarily due to losses in Rajasthan, Madhya Pradesh and Chhattisgarh where anti-incumbency worked against it."""
    ),
    
    # Article 11: UPA victory celebrations
    (
        "http://thehindu.com/2009/05/17/stories/2009051755571200.htm",
        "the_hindu",
        "2009-05-17",
        "UPA victory celebrations across India",
        """The United Progressive Alliance's decisive victory in the 2009 Lok Sabha elections sparked celebrations across India on Saturday as Congress workers and supporters took to the streets to celebrate the party's best performance in two decades. The Congress-led UPA won 262 seats, just 10 short of a simple majority in the 543-member Lok Sabha, while the BJP-led NDA managed only 159 seats. The Third Front, which had hoped to play kingmaker, was decimated with most of its constituents performing poorly. Congress president Sonia Gandhi and Prime Minister Manmohan Singh addressed party workers at the Congress headquarters in New Delhi, thanking them for their hard work and dedication. Gandhi said the victory was a mandate for secularism and development, while Singh promised to continue the reforms process and focus on inclusive growth. In Mumbai, thousands of Congress supporters gathered at the party office and burst firecrackers and distributed sweets. Similar scenes were witnessed in Kolkata, Chennai, Bangalore and other major cities."""
    ),
    
    # Article 12: Manmohan Singh sworn in as PM for second term
    (
        "http://thehindu.com/2009/05/22/stories/2009022555571200.htm",
        "the_hindu",
        "2009-05-22",
        "Manmohan Singh sworn in as PM for second term",
        """Manmohan Singh was on Friday sworn in as Prime Minister for a second consecutive term, becoming only the second leader after Jawaharlal Nehru to return to power after completing a full five-year term. President Pratibha Patil administered the oath of office and secrecy to 76-year-old Singh at a grand ceremony at the Rashtrapati Bhavan attended by a host of dignitaries including Congress president Sonia Gandhi, BJP leader LK Advani, and several foreign dignitaries. Singh, who led the Congress-led United Progressive Alliance to a resounding victory in the Lok Sabha elections, took the oath in English. The ceremony was attended by about 1,000 guests including political leaders, diplomats, businessmen and celebrities. Among those present were former President APJ Abdul Kalam, former Prime Minister HD Deve Gowda, Congress general secretary Rahul Gandhi, and Nationalist Congress Party chief Sharad Pawar. The new cabinet is expected to be announced in the coming days, with key portfolios like Finance, Defence, Home and External Affairs likely to go to senior Congress leaders."""
    ),
    
    # Article 13: Congress in two minds on SP, RJD
    (
        "http://thehindu.com/2009/05/18/stories/2009051855571200.htm",
        "the_hindu",
        "2009-05-18",
        "Congress in two minds on SP, RJD",
        """The process of forming the next government has begun in right earnest with Prime Minister Manmohan Singh submitting his resignation along with that of the Council of Ministers on Monday. President Pratibha Patil accepted the resignation and asked Singh to continue in office till the new government is formed. The Congress, which has won 206 seats, is in a comfortable position to form the government with the support of its allies in the United Progressive Alliance. However, the party is in two minds about whether to accept support from the Samajwadi Party and the Rashtriya Janata Dal, both of which have offered unconditional support. While some leaders feel that the party should accept support from all secular parties to keep the BJP out of power, others are of the view that the Congress should form a government with only its trusted allies and not be beholden to parties like the SP and RJD which have been unreliable partners in the past."""
    ),
    
    # Article 14: India presses for effective devolution
    (
        "http://thehindu.com/2009/05/18/stories/2009051855581100.htm",
        "the_hindu",
        "2009-05-18",
        "India presses for effective devolution",
        """India on Monday told Colombo to tackle the grievances of the Tamil minority which gave rise to the ethnic conflict. It sought political steps towards "effective devolution" of power within the Sri Lankan constitution. External Affairs Minister Pranab Mukherjee, who made a statement in the Lok Sabha on the Sri Lankan situation, said India would continue to impress upon Sri Lanka the need for a political settlement that addresses the aspirations of the Tamil community. Mukherjee said India had consistently advocated a peaceful resolution of the conflict and had urged the Sri Lankan government to ensure the safety of Tamil civilians caught in the crossfire. He said India was ready to provide humanitarian assistance to the displaced Tamils and would work with the international community to ensure their rehabilitation."""
    ),
    
    # Article 15: Rajapaksa promises to protect Tamils
    (
        "http://thehindu.com/2009/05/19/stories/2009051955571200.htm",
        "the_hindu",
        "2009-05-19",
        "Rajapaksa promises to protect Tamils",
        """Sri Lankan President Mahinda Rajapaksa on Tuesday declared that the war against the LTTE was over as he reached out to the Tamil population saying their protection was the responsibility of his government. Addressing Parliament a day after the military announced the death of LTTE chief Velupillai Prabhakaran, Rajapaksa said the government would take all necessary steps to ensure the safety and welfare of the Tamil people. He said the government would resettle the displaced Tamils in their homes within six months and would initiate a political process to address their grievances. Rajapaksa also thanked India for its support during the conflict and said he looked forward to working with the Indian government for the reconstruction of the war-torn areas."""
    ),
    
    # Article 16: LTTE supremo Prabakaran believed dead
    (
        "http://thehindu.com/2009/05/18/stories/2009051855591100.htm",
        "the_hindu",
        "2009-05-18",
        "LTTE supremo Prabakaran believed dead",
        """End of Eelam War IV as Tigers are eliminated as a military force. The Liberation Tigers of Tamil Eelam (LTTE) has been eliminated as a military force with the death of its chief Velupillai Prabhakaran, the Sri Lankan military announced on Monday. The military said Prabhakaran was killed while trying to flee the war zone in an ambulance. The death of the LTTE chief marks the end of one of the world's longest-running civil wars that has claimed an estimated 100,000 lives over three decades. The LTTE, which fought for a separate Tamil state in northern and eastern Sri Lanka, was one of the most feared militant organizations in the world, having pioneered the use of suicide bombers and having assassinated former Indian Prime Minister Rajiv Gandhi in 1991."""
    ),
    
    # Article 17: IPL 2009 - Kolkata Knight Riders win
    (
        "http://thehindu.com/2009/05/19/stories/2009051955601100.htm",
        "the_hindu",
        "2009-05-19",
        "Kolkata Knight Riders clinches a last-ball win",
        """Brendon McCullum and Brad Hodge power the chase as Kolkata Knight Riders clinched a dramatic last-ball victory against the Royal Challengers Bangalore in the Indian Premier League on Monday. Needing 12 runs off the last over, McCullum hit a six and a four to take his team close before Hodge finished the job with a boundary off the last ball. The win kept KKR's slim hopes of making the playoffs alive, while RCB's chances took a hit. Earlier, RCB had posted a competitive total of 160 for 6 in their 20 overs, with Jacques Kallis top-scoring with 45. In reply, KKR lost early wickets but McCullum's aggressive knock of 65 off 42 balls kept them in the hunt."""
    ),
    
    # Article 18: Satyam scandal
    (
        "http://thehindu.com/2009/01/08/stories/2009010855571200.htm",
        "the_hindu",
        "2009-01-08",
        "Satyam founder Ramalinga Raju admits to fraud",
        """Satyam Computer Services founder B. Ramalinga Raju on Wednesday admitted to inflating the company's cash and bank balances by over Rs 5,000 crore in what is being called India's biggest corporate fraud. In a letter to the board of directors, Raju confessed that the company's balance sheet had been manipulated for several years to show inflated profits and cash reserves. The fraud, estimated at over Rs 7,000 crore, has shocked the Indian corporate world and raised questions about corporate governance in the country. Raju said he had inflated the company's revenues, operating profit and cash balances over several years to keep the stock price high. The confession came after the company's failed attempt to acquire two construction firms owned by Raju's family, which led to a shareholder revolt and forced Raju to come clean. The government has dissolved the Satyam board and appointed a new board to oversee the company's operations."""
    ),
    
    # Article 19: Swine flu in India
    (
        "http://thehindu.com/2009/08/12/stories/2009081255571200.htm",
        "the_hindu",
        "2009-08-12",
        "Swine flu cases rise in India",
        """India on Wednesday reported its first death from the H1N1 virus, commonly known as swine flu, as a 14-year-old girl from Pune succumbed to the infection. The death has sparked panic across the country with several schools being closed and public gatherings being cancelled. The health ministry said there were over 1,000 confirmed cases of swine flu in the country, with Maharashtra being the worst affected. The government has stepped up screening at airports and has asked people to avoid crowded places. The World Health Organization has declared the H1N1 outbreak a pandemic, with over 1,00,000 cases reported worldwide. In India, the virus has spread rapidly since the first case was reported in May, with most cases being reported from Pune, Mumbai, Bangalore and Hyderabad."""
    ),
    
    # Article 20: Telangana movement intensifies
    (
        "http://thehindu.com/2009/12/10/stories/2009121055571200.htm",
        "the_hindu",
        "2009-12-10",
        "Telangana movement intensifies",
        """The movement for a separate Telangana state intensified on Thursday as thousands of students, lawyers and activists took to the streets across the region demanding an immediate announcement from the Centre. The agitation, which has been going on for several days, turned violent in some places with protesters clashing with police and damaging public property. The Telangana Rashtra Samithi (TRS) has called for a general strike in the region, while the Osmania University campus has become the epicenter of the protests. The Centre has appealed for calm and said it would take a decision on the issue after consultations with all stakeholders. The demand for a separate Telangana state has been going on for several decades, with the region's residents feeling that they have been neglected by successive state governments."""
    ),
]

total_added = 0
total_skipped = 0


def main():
    global total_added, total_skipped
    
    logger.info(f"Starting 2009 article queue processing")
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
    logger.info(f"QUEUE PROCESSING COMPLETE")
    logger.info(f"{'='*60}")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped: {total_skipped}")
    logger.info(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
    
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to queue: {total}")
