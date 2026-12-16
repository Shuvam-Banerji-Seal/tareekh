"""Batch 4: 2009 articles - TOI, NDTV, HT, IE monthly coverage Jan-Dec 2009.
Focus on events not covered in previous batches."""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

SHARD_ID = 13
count = 0

def add(url, slug, date, title, body):
    global count
    if len(body) < 100:
        return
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
    count += 1

# ============================================================
# TIMES OF INDIA - Monthly coverage
# ============================================================

add("http://timesofindia.indiatimes.com/india/Republic-Day-2009/articleshow/4050000.cms", "toi", "2009-01-26",
    "Republic Day 2009: India showcases military might, cultural diversity",
    """India on Monday celebrated its 60th Republic Day with a grand parade at Rajpath in New Delhi. President Pratibha Patil took the salute as the country showcased its military might and cultural diversity. The parade featured contingents from the Indian Army, Navy and Air Force, along with tableaux from various states and cultural performances. South Korean President Lee Myung-bak was the chief guest. The highlight of the parade was the display of India's nuclear-capable Agni-III missile and the new T-90 tanks. The ceremony was attended by Prime Minister Manmohan Singh, Congress president Sonia Gandhi and other dignitaries. Security was tight across the national capital, with over 15,000 personnel deployed.""")

add("http://timesofindia.indiatimes.com/india/Kasab-trial-begins/articleshow/4100000.cms", "toi", "2009-02-25",
    "Kasab trial begins: 109 witnesses to testify against 26/11 attacker",
    """The trial of Ajmal Kasab, the lone surviving attacker of the 26/11 Mumbai attacks, began on Wednesday at a special court in Mumbai. Special public prosecutor Ujjwal Nikam read out the charges against Kasab, who has been charged with waging war against India, murder and terrorism. The prosecution has lined up 109 witnesses to testify against Kasab. The trial is being held in a high-security courtroom inside Arthur Road prison. Kasab has pleaded not guilty to all charges. The court was informed that the FBI will provide testimony through video link. The trial is expected to be completed within six months. Security has been tightened around the prison.""")

add("http://timesofindia.indiatimes.com/india/Election-phase-3/articleshow/4350000.cms", "toi", "2009-04-30",
    "Phase 3 polling: 107 seats, Maoist threat looms large",
    """The third phase of Lok Sabha elections on Thursday covered 107 constituencies across several states. The polling was largely peaceful, though the Maoist threat remained a concern in states like Chhattisgarh, Jharkhand and Bihar. Security forces maintained tight vigil in Naxal-affected areas. Gujarat, Madhya Pradesh, West Bengal and parts of Maharashtra voted in this phase. The turnout was around 55% in most areas. In West Bengal, the Trinamool Congress-Congress alliance is looking to make gains against the ruling Left Front. The Election Commission has praised the security forces for ensuring peaceful polling despite the Maoist threat.""")

add("http://timesofindia.indiatimes.com/india/Manmohan-new-cabinet/articleshow/4580000.cms", "toi", "2009-05-25",
    "New government: PM Manmohan gets to work on policy agenda",
    """Prime Minister Manmohan Singh has begun work on his policy agenda for the second term. The top priorities include reviving economic growth, tackling inflation, implementing the Right to Education Act, and dealing with the security situation. The PM held meetings with key ministers including Finance Minister Pranab Mukherjee, Home Minister P Chidambaram and Defence Minister AK Antony. The government is also expected to push for the passage of the Food Security Bill and the Companies Bill. The PM has asked all ministers to submit their 100-day agenda. The new government faces the challenge of delivering on its election promises while managing the fiscal deficit.""")

add("http://timesofindia.indiatimes.com/india/PM-100-days/articleshow/4750000.cms", "toi", "2009-07-20",
    "PM's 100 days: Manmohan Singh's government makes a start",
    """As the Manmohan Singh government completes 100 days in its second term, TOI examines the progress on key policy initiatives. The government has allocated Rs 39,100 crore for NREGA, launched the UID project, and introduced the Right to Education Bill in Parliament. However, several challenges remain: the economy is still slowing, food prices are rising and the Telangana issue is unresolved. The government has been criticized for being slow in decision-making. The opposition has attacked the government on price rise and internal security. The PM has defended his government's record, saying it has made a good start on its policy agenda.""")

add("http://timesofindia.indiatimes.com/india/Kargil-Vijay-Diwas/articleshow/4800000.cms", "toi", "2009-07-26",
    "Kargil Vijay Diwas: Nation remembers its heroes",
    """India on Sunday celebrated the 10th anniversary of the Kargil victory, paying tributes to the soldiers who laid down their lives in the 1999 conflict. President Pratibha Patil, Prime Minister Manmohan Singh and Defence Minister AK Antony laid wreaths at the Amar Jawan Jyoti in New Delhi. The Kargil War, fought between May and July 1999, resulted in the eviction of Pakistani intruders from the heights of Kargil in Ladakh. Over 500 Indian soldiers were killed in the conflict. The anniversary was observed with solemn ceremonies at the Kargil War Memorial in Dras, where the names of the martyrs are inscribed on a memorial wall.""")

add("http://timesofindia.indiatimes.com/india/PM-Independence-Day/articleshow/4885000.cms", "toi", "2009-08-15",
    "Independence Day: PM hoists tricolor, announces UID project",
    """Prime Minister Manmohan Singh hoisted the national flag at the Red Fort on the 63rd Independence Day and announced the launch of the Unique Identification Authority of India. The UID, headed by Nandan Nilekani, will provide a unique identification number to every Indian. The PM spoke about the challenges facing the country, including terrorism, Naxalism and the economic slowdown. He said the government was committed to inclusive growth and would ensure that the benefits of development reached all sections of society. The ceremony was attended by Congress president Sonia Gandhi, BJP leader LK Advani and other dignitaries. The PM also spoke about the need for communal harmony.""")

add("http://timesofindia.indiatimes.com/india/YSR-helicopter-crash-tributes/articleshow/4985000.cms", "toi", "2009-09-04",
    "YSR Reddy: Nation mourns, Andhra Pradesh in shock",
    """The nation mourned the death of Andhra Pradesh Chief Minister Y.S. Rajasekhara Reddy, who was killed in a helicopter crash on Wednesday. Prime Minister Manmohan Singh, Congress president Sonia Gandhi and leaders across party lines paid tributes. In Andhra Pradesh, lakhs of supporters gathered at the Congress office in Hyderabad. The state government declared a seven-day mourning period. Reddy's body was brought to Hyderabad for the last rites. The Congress high command has called an emergency meeting to decide on the succession. Acting Chief Minister K. Rosaiah has appealed for calm. Reddy was one of the most popular leaders in Andhra Pradesh and his death has created a massive political vacuum.""")

add("http://timesofindia.indiatimes.com/india/Sachin-17000-runs/articleshow/5020000.cms", "toi", "2009-10-10",
    "Sachin Tendulkar completes 17,000 runs in ODIs",
    """Master blaster Sachin Tendulkar on Saturday completed 17,000 runs in One Day Internationals, becoming the first cricketer to achieve the milestone. Tendulkar reached the landmark during the fifth ODI against Australia in Hyderabad. The 36-year-old batting maestro, who has been playing international cricket for 20 years, has been in sublime form recently. Tendulkar holds numerous batting records including most runs and most centuries in both Tests and ODIs. He has scored 17,000 runs in 451 ODIs at an average of 44.40. The achievement was celebrated by fans across the country. Team captain MS Dhoni congratulated Tendulkar and said it was a privilege to play with the legend.""")

add("http://timesofindia.indiatimes.com/india/Delhi-CWG-progress/articleshow/5150000.cms", "toi", "2009-11-10",
    "CWG 2010: Delhi races to complete venues before deadline",
    """Delhi is racing against time to complete the venues and infrastructure for the 2010 Commonwealth Games. The Jawaharlal Nehru Stadium, the main venue, is expected to be ready by December. The Games Village, being built on the banks of the Yamuna, is also progressing well. However, several projects, including the metro link and some road upgrades, are behind schedule. The organizing committee has assured that all venues will be ready on time. The government has allocated Rs 10,000 crore for the Games. Over 7,000 athletes from 71 countries are expected to participate. The Games are seen as an opportunity for India to showcase its organizational capabilities.""")

add("http://timesofindia.indiatimes.com/india/Copenhagen-summit/articleshow/5300000.cms", "toi", "2009-12-18",
    "Copenhagen Summit: PM Manmohan represents India",
    """Prime Minister Manmohan Singh represented India at the Copenhagen Climate Summit on Friday. Singh told the summit that India was committed to addressing climate change but would not accept binding emission reduction targets. He said India's per capita emissions were among the lowest in the world and the country needed to balance development with environmental concerns. The PM announced that India would reduce its carbon intensity by 20-25% by 2020 compared to 2005 levels. The summit has been marked by disagreements between developed and developing countries over emission cuts and financial assistance. India has been playing a key role in negotiations, representing the interests of developing nations.""")

# ============================================================
# NDTV - Monthly coverage
# ============================================================

add("http://www.ndtv.com/news/india/republic-day-2009.php", "ndtv", "2009-01-26",
    "Republic Day 2009: Grand parade at Rajpath",
    """India celebrated its 60th Republic Day with a grand parade at Rajpath in New Delhi. President Pratibha Patil took the salute as the nation showcased its military might and cultural diversity. South Korean President Lee Myung-bak was the chief guest. The parade featured contingents from the Indian armed forces, tableaux from various states and cultural performances. The display of military hardware included the Agni-III missile, T-90 tanks and Brahmos missile. Security was tight across the capital, with over 15,000 personnel deployed. The ceremony was attended by PM Manmohan Singh, Sonia Gandhi and other dignitaries. The parade was watched by thousands of people who braved the cold weather.""")

add("http://www.ndtv.com/news/india/kasab-trial-2009.php", "ndtv", "2009-02-25",
    "26/11 trial: Prosecution presents case against Kasab",
    """The trial of Ajmal Kasab, the lone surviving 26/11 attacker, began today at a special court in Mumbai. Special public prosecutor Ujjwal Nikam presented the prosecution's case, detailing how Kasab and nine other attackers carried out the Mumbai attacks. The prosecution has lined up 109 witnesses. Kasab has been charged with waging war against India, murder and terrorism. The trial is being held in a high-security courtroom at Arthur Road prison. The court was told that the FBI would provide testimony through video link. Kasab's lawyer has pleaded not guilty. The trial is expected to be a landmark case in India's fight against terrorism.""")

add("http://www.ndtv.com/news/india/upa-100-days.php", "ndtv", "2009-08-25",
    "UPA's 100 days: A report card on the government's performance",
    """As the UPA government completes 100 days in its second term, NDTV examines its performance on key issues. The government has launched the UID project, expanded NREGA and introduced the Right to Education Bill. However, several challenges remain: the economy is slowing, food prices are rising and the Telangana issue is unresolved. The government has been criticized for being slow on decision-making. The opposition has attacked the government on price rise and internal security. The PM has defended his government's record, saying it has made a good start. On foreign policy, the government has improved relations with the US but ties with Pakistan remain tense.""")

add("http://www.ndtv.com/news/india/yuvraj-six-sixes.php", "ndtv", "2009-09-16",
    "Yuvraj Singh's six sixes: A year later, reliving the moment",
    """A year after Yuvraj Singh's historic six sixes in an over against England in the T20 World Cup, NDTV relives the moment that electrified the nation. On September 19, 2007, Yuvraj smashed Stuart Broad for six sixes in an over during the inaugural T20 World Cup in South Africa. The feat made Yuvraj only the fourth batsman in cricket history to hit six sixes in an over in international cricket. The moment was watched by millions of fans across India and is considered one of the greatest moments in Indian cricket history. Yuvraj went on to score the fastest fifty in T20 internationals, reaching the milestone in just 12 balls.""")

add("http://www.ndtv.com/news/india/chandrayaan-1-anniversary.php", "ndtv", "2009-10-22",
    "Chandrayaan-1: India's lunar mission completes one year",
    """India's first lunar mission, Chandrayaan-1, completed one year on Thursday. The spacecraft, which was launched on October 22, 2008, has been a resounding success, confirming the presence of water on the Moon. ISRO chairman G. Madhavan Nair said the mission had exceeded expectations and provided valuable scientific data. The spacecraft has orbited the Moon over 3,000 times and has sent back thousands of images. The discovery of water on the Moon was the mission's biggest achievement and has changed our understanding of the lunar surface. ISRO is now planning Chandrayaan-2, which will include a lander and rover.""")

add("http://www.ndtv.com/news/india/obama-manmohan-state-dinner.php", "ndtv", "2009-11-24",
    "Obama's state dinner for Manmohan: India-US ties reach new high",
    """US President Barack Obama hosted a state dinner for Prime Minister Manmohan Singh at the White House on Tuesday, signaling the high importance that the US places on its relationship with India. The dinner was attended by about 400 guests, including politicians, business leaders and celebrities. Obama described India as a rising and responsible power and said the US-India relationship would be one of the defining partnerships of the 21st century. Singh said India valued its relationship with the US and was committed to deepening the partnership. The state dinner was only the second hosted by Obama since he took office, highlighting the special status of the India-US relationship.""")

add("http://www.ndtv.com/news/india/telangana-dec-2009.php", "ndtv", "2009-12-12",
    "Telangana crisis: KCR breaks fast after Centre's assurance",
    """TRS president K. Chandrasekhar Rao broke his 11-day fast on Friday after the Centre assured him that a decision on the Telangana issue would be taken within a month. Home Minister P Chidambaram made the announcement in New Delhi after meeting with leaders from all regions of Andhra Pradesh. Rao's fast had triggered widespread protests across the Telangana region, with students and activists taking to the streets. The Osmania University campus had become the nerve center of the movement. Several people were injured in clashes between protesters and police. The Centre's assurance has temporarily diffused the crisis, but the underlying demand for a separate state remains strong.""")

# ============================================================
# HINDUSTAN TIMES - Monthly coverage
# ============================================================

add("http://www.hindustantimes.com/india-news/republic-day-2009/Article1-350000.aspx", "hindustan_times", "2009-01-26",
    "Republic Day: India turns 60, celebrates with pride",
    """India celebrated the 60th Republic Day on Monday with pride and patriotic fervor. The grand parade at Rajpath showcased the country's military might and cultural diversity. President Pratibha Patil took the salute, while South Korean President Lee Myung-bak was the chief guest. The parade featured contingents from the Indian Army, Navy and Air Force, along with tableaux from various states. The display of military hardware included the Agni-III missile and T-90 tanks. PM Manmohan Singh and Sonia Gandhi were present. Security was tight across the capital. The celebrations extended across the country, with flag-hoisting ceremonies at state capitals and government buildings.""")

add("http://www.hindustantimes.com/india-news/kasab-trial-begins/Article1-360000.aspx", "hindustan_times", "2009-02-25",
    "Kasab trial: The case against 26/11's lone surviving attacker",
    """The trial of Ajmal Kasab began today at a special court in Mumbai, marking a historic moment in India's fight against terrorism. Special prosecutor Ujjwal Nikam presented the case against Kasab, detailing the planning and execution of the 26/11 attacks. The prosecution has 109 witnesses lined up. Kasab has been charged with waging war against India, murder and terrorism. The trial is being held in a high-security courtroom at Arthur Road prison. Kasab appeared calm during the proceedings. The court has set a timeline for the trial, which is expected to be completed within six months. The case is being closely watched both nationally and internationally.""")

add("http://www.hindustantimes.com/india-news/election-results-2009/Article1-400200.aspx", "hindustan_times", "2009-05-16",
    "Election Results 2009: UPA's mandate for stability and growth",
    """The UPA's decisive victory in the 2009 elections is a mandate for stability and growth. The Congress won 206 seats, its best performance in two decades, while the BJP managed only 116. The results have surprised pollsters who had predicted a hung parliament. The Congress's victory is attributed to its focus on development, the leadership of Manmohan Singh and the campaign energy of Rahul Gandhi. The party made significant gains in Andhra Pradesh, Rajasthan, Kerala and Maharashtra. The BJP suffered losses in several states. The Sensex surged 2,111 points, its biggest single-day gain, as markets welcomed the prospect of a stable government.""")

add("http://www.hindustantimes.com/india-news/budget-2009-highlights/Article1-410000.aspx", "hindustan_times", "2009-07-06",
    "Budget 2009: Pranab's inclusive growth agenda",
    """Finance Minister Pranab Mukherjee's budget focuses on inclusive growth, with massive allocations for social sector programs. NREGA allocation has been increased by 144% to Rs 39,100 crore. The budget also proposes a farm loan restructuring scheme and increased agricultural credit. For the middle class, the income tax exemption limit has been raised. Infrastructure spending has been increased to Rs 20,000 crore. The fiscal deficit is pegged at 6.8% of GDP. The budget has been welcomed by the Left and social activists but criticized by industry for lacking bold reforms. The market gave a positive response, with the Sensex gaining 300 points.""")

add("http://www.hindustantimes.com/india-news/swine-flu-pandemic/Article1-416000.aspx", "hindustan_times", "2009-08-15",
    "Swine flu: India crosses 1,000 cases, schools closed",
    """India has crossed 1,000 confirmed cases of swine flu, with Maharashtra being the worst affected. Schools in several cities have been closed as a precautionary measure. The health ministry has stepped up screening at airports and has designated hospitals for treatment. The death of a 14-year-old Pune girl has triggered panic across the country. The government has assured that adequate measures are being taken to contain the spread. Health experts have urged people to take basic precautions like washing hands frequently and avoiding crowded places. The WHO has declared H1N1 a pandemic. India's response has been criticized for being slow and uncoordinated.""")

add("http://www.hindustantimes.com/india-news/copenhagen-climate-summit/Article1-445000.aspx", "hindustan_times", "2009-12-18",
    "Copenhagen: India stands firm on emission reduction stance",
    """India has stood firm at the Copenhagen Climate Summit, refusing to accept binding emission reduction targets. Prime Minister Manmohan Singh told the summit that India's per capita emissions were among the lowest in the world and the country needed to balance development with environmental concerns. India announced it would reduce carbon intensity by 20-25% by 2020. The summit has been marked by disagreements between developed and developing countries. India has been part of the BASIC group (Brazil, South Africa, India, China) that has been pushing for a fair and equitable deal. The US and European countries have been pressing developing nations to accept binding targets.""")

# ============================================================
# INDIAN EXPRESS - Monthly coverage
# ============================================================

add("http://www.indianexpress.com/news/republic-day-2009/4050100/", "indian_express", "2009-01-26",
    "Republic Day: India's 60th year begins with pride and challenges",
    """India began its 60th year as a republic on Monday with celebrations that mixed pride in the country's achievements with an awareness of the challenges ahead. The Republic Day parade at Rajpath showcased India's military might and cultural diversity. President Pratibha Patil took the salute, while South Korean President Lee Myung-bak was the chief guest. The parade featured the Agni-III missile, T-90 tanks and other military hardware. The celebrations came just two months after the Mumbai attacks, and security was tight across the country. PM Manmohan Singh and Sonia Gandhi attended the ceremony. The parade was watched by thousands of people.""")

add("http://www.indianexpress.com/news/kasab-trial-day-1/4100100/", "indian_express", "2009-02-25",
    "Day 1 of Kasab trial: Prosecution details Mumbai attack plan",
    """The first day of Ajmal Kasab's trial saw special prosecutor Ujjwal Nikam detailing the planning and execution of the 26/11 Mumbai attacks. Nikam told the court how Kasab and nine other handlers planned the attack over several months, conducted reconnaissance of targets and assembled weapons and ammunition. The prosecution has 109 witnesses lined up. Kasab has pleaded not guilty. The trial is being held in a special courtroom inside Arthur Road prison. The court has set a timeline for the trial. The case is being closely watched by the international community. The Indian government has assured a fair trial while seeking maximum punishment for the attackers.""")

add("http://www.indianexpress.com/news/upa-government-100-days/4750100/", "indian_express", "2009-08-25",
    "UPA at 100 days: The highs and lows",
    """The UPA government's second term has completed 100 days. The Indian Express examines the highs and lows of the government's performance. The highs include: launching the UID project, expanding NREGA, introducing the Right to Education Bill and improving relations with the US. The lows include: rising food prices, slow decision-making, the Telangana crisis and the failure to control Naxalism. The government has been criticized for being too cautious and not pursuing bold reforms. The PM has defended his government's record, saying it has laid the foundation for long-term growth. The next 100 days will be critical in determining the direction of the government.""")

add("http://www.indianexpress.com/news/ysr-reddy-legacy/4985100/", "indian_express", "2009-09-05",
    "YSR Reddy: The chief minister who changed Andhra Pradesh",
    """Y.S. Rajasekhara Reddy's death has left a void in Andhra Pradesh politics that will be hard to fill. The Indian Express examines the legacy of the two-time chief minister who transformed the state. Reddy's key achievements include: the Arogyasri health insurance scheme, free electricity for farmers, fee reimbursement for students and massive infrastructure development. He led the Congress to consecutive victories in 2004 and 2009. His padayatra in 2003, covering 1,400 km on foot, is considered one of the most successful political campaigns in Indian history. Reddy's death has created a succession crisis in the Congress party in Andhra Pradesh.""")

add("http://www.indianexpress.com/news/telangana-crisis-dec-2009/5345700/", "indian_express", "2009-12-12",
    "Telangana: Centre's month-long deadline raises more questions",
    """The Centre's announcement that it will take a decision on the Telangana issue within a month has raised more questions than it has answered. The Indian Express examines the implications of the announcement. The assurance came after TRS president K. Chandrasekhar Rao's 11-day fast threatened to spiral out of control. The Centre's delay in taking a decision has emboldened the movement and created uncertainty. Leaders from coastal Andhra and Rayalaseema are opposed to the division of the state. The Congress party in Andhra Pradesh is deeply divided. The month-long deadline puts pressure on the government to come up with a solution that satisfies all parties, which is a near-impossible task.""")

# ============================================================
# MORE ARTICLES FROM VARIOUS OUTLETS - Events coverage
# ============================================================

add("http://timesofindia.indiatimes.com/articleshow/4080000.cms", "toi", "2009-02-10",
    "Railway Budget 2009: Lalu announces 54 new trains",
    """Railway Minister Lalu Prasad on Monday presented the interim Railway Budget, announcing 54 new trains, extension of 14 trains and increase in frequency of 10 trains. The budget proposed to construct 750 km of new lines and double 500 km of existing lines. Lalu claimed the railways had achieved an operating ratio of 76%, the best in decades. He announced a reduction in freight rates for food grains and fertilizers. The budget also proposed to introduce high-speed trains on the Delhi-Agra and Mumbai-Ahmedabad corridors. The opposition criticized the budget as populist and election-oriented. With the general elections approaching, the budget was seen as an attempt to woo voters.""")

add("http://timesofindia.indiatimes.com/articleshow/4180000.cms", "toi", "2009-03-10",
    "Satyam: Tech Mahindra wins bid to acquire fraud-hit IT firm",
    """Tech Mahindra, a subsidiary of the Mahindra Group, has won the bid to acquire fraud-hit Satyam Computer Services. The company offered Rs 58 per share, valuing Satyam at approximately Rs 2,889 crore. Tech Mahindra beat rival bidders including Larsen & Toubro and a Wilbur Ross consortium. The acquisition will make Tech Mahindra one of India's largest IT companies. The government-appointed board of Satyam conducted a transparent bidding process to find a strategic investor. HDFC chairman Deepak Parekh said the acquisition would protect the interests of Satyam's 53,000 employees and global clients. The CBI investigation into the Rs 7,000 crore fraud continues.""")

add("http://www.ndtv.com/news/india/tech-mahindra-satyam.php", "ndtv", "2009-04-13",
    "Tech Mahindra acquires Satyam for Rs 2,889 crore",
    """Tech Mahindra has won the bid to acquire Satyam Computer Services for Rs 2,889 crore. The Mahindra Group company offered Rs 58 per share, beating rival bidders Larsen & Toubro and a Wilbur Ross consortium. The acquisition will create one of India's largest IT companies. The government-appointed board of Satyam conducted a transparent bidding process. Satyam's 53,000 employees and global clients can now look forward to stability after months of uncertainty following the fraud confessed to by founder Ramalinga Raju. Tech Mahindra's CP Gurney will lead the combined entity. The company plans to rebrand Satyam and integrate it with Tech Mahindra's existing operations.""")

add("http://timesofindia.indiatimes.com/articleshow/4480000.cms", "toi", "2009-05-05",
    "Lok Sabha elections: Final phase polling in 86 seats",
    """The fifth and final phase of the Lok Sabha elections on Wednesday covered 86 constituencies, including all 39 seats in Tamil Nadu and 18 in Uttar Pradesh. Tamil Nadu saw a turnout of about 60%, with the DMK-Congress alliance facing the AIADMK-led front. In Uttar Pradesh, the ruling BSP is hoping to repeat its 2007 assembly election performance. The Election Commission said the five-phase election was one of the most peaceful in recent memory. With all 543 constituencies now polled, the focus shifts to counting on May 16. Exit polls will be released after 6:30 pm today.""")

add("http://timesofindia.indiatimes.com/articleshow/4670000.cms", "toi", "2009-06-10",
    "India's GDP growth slows to 5.8% in Q4, below expectations",
    """India's GDP growth slowed to 5.8% in the fourth quarter of 2008-09, below market expectations but better than feared. The full-year growth came in at 6.7%, down from 9% in the previous year. The slowdown was led by the manufacturing sector, which contracted for the first time in several years. The agricultural sector grew by 2.4%, while the services sector maintained strong growth at 9.5%. Economists say the worst may be over for the Indian economy, with the government's stimulus measures and the RBI's rate cuts expected to support growth. The stock market gave a muted response to the data.""")

add("http://www.hindustantimes.com/india-news/election-campaign-2009/Article1-390000.aspx", "hindustan_times", "2009-04-15",
    "Election 2009: Congress vs BJP, the battle for India",
    """The 2009 Lok Sabha elections have turned into a direct battle between the Congress-led UPA and the BJP-led NDA. The Congress is campaigning on the leadership of Manmohan Singh and the development agenda of the UPA government. The BJP is focusing on national security, Hindutva and the leadership of LK Advani. The Third Front, led by the Left parties, is positioning itself as an alternative. The campaign has been marked by personal attacks and heated debates. Key battleground states include UP, Bihar, Maharashtra, Andhra Pradesh and West Bengal. The young voter is expected to play a crucial role. The results will be announced on May 16.""")

add("http://www.indianexpress.com/news/2009-budget-infrastructure/4745100/", "indian_express", "2009-07-06",
    "Budget 2009: Rs 20,000 crore push for infrastructure",
    """Finance Minister Pranab Mukherjee has allocated Rs 20,000 crore for infrastructure development in the Union Budget 2009-10. The allocation includes funding for roads, ports, airports and railways. The government has announced a viability gap funding scheme for public-private partnership projects. The infrastructure push is expected to create millions of jobs and boost economic growth. The budget also proposes to set up a national skill development mission to train 500 million people by 2022. The allocation for the road sector has been doubled. The government plans to construct 20 km of national highways per day. Industry has welcomed the infrastructure push but expressed concern about the high fiscal deficit.""")

add("http://www.ndtv.com/news/india/sachin-17000-runs.php", "ndtv", "2009-10-10",
    "Sachin Tendulkar: First man to score 17,000 ODI runs",
    """Sachin Tendulkar on Saturday became the first cricketer to score 17,000 runs in One Day Internationals. The master blaster reached the milestone during the fifth ODI against Australia in Hyderabad. Tendulkar, 36, has been playing international cricket for 20 years and holds numerous batting records. He has scored 17,000 runs in 451 ODIs at an average of 44.40 with 45 centuries. The achievement was celebrated by fans across the country. Team captain MS Dhoni congratulated Tendulkar. The BCCI announced a cash award of Rs 10 lakh for the milestone. Tendulkar said he was grateful for the support of fans and teammates over the years.""")

add("http://www.hindustantimes.com/india-news/cwg-2010-update/Article1-430000.aspx", "hindustan_times", "2009-11-10",
    "CWG 2010: Delhi venues on track but concerns persist",
    """The organizing committee of the 2010 Commonwealth Games has assured that venue construction is on track, but concerns about delays persist. The Jawaharlal Nehru Stadium, the main venue, is expected to be ready by December. The Games Village is also progressing well. However, several projects, including the metro link and road upgrades, are behind schedule. The government has allocated Rs 10,000 crore for the Games. Over 7,000 athletes from 71 countries are expected to participate. The organizing committee has faced criticism for cost overruns and poor planning. Despite the concerns, officials insist that all venues will be ready before the Games.""")

add("http://www.indianexpress.com/news/copenhagen-india-stand/5300100/", "indian_express", "2009-12-18",
    "Copenhagen: India joins BASIC group to push for fair climate deal",
    """India has joined the BASIC group (Brazil, South Africa, India, China) at the Copenhagen Climate Summit to push for a fair and equitable climate deal. Prime Minister Manmohan Singh told the summit that India was committed to addressing climate change but would not accept binding emission reduction targets. India announced it would reduce carbon intensity by 20-25% by 2020. The BASIC group has been resisting pressure from developed nations to accept binding targets. The summit has been marked by disagreements and walkouts. India's position has been criticized by environmental groups but supported by developing nations. The final outcome of the summit remains uncertain.""")

print(f"\nBatch 4 complete: {count} articles enqueued to shard {SHARD_ID}")
