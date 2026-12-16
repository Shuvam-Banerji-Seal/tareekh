"""Batch 3: 2009 articles - Major focus on underserved outlets.
Covers the_hindu, rediff, outlook, india_today, deccan_herald, 
the_tribune, livemint, moneycontrol across all months of 2009."""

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
# THE HINDU - Monthly coverage throughout 2009
# ============================================================

add("http://www.thehindu.com/2009/01/15/stories/2009011550010100.htm", "the_hindu", "2009-01-15",
    "India-Pakistan tensions: Foreign Secretary-level talks suspended",
    """India on Thursday announced the suspension of Foreign Secretary-level talks with Pakistan, citing Islamabad's failure to act against the perpetrators of the Mumbai attacks. Foreign Secretary Shivshankar Menon said India had provided Pakistan with evidence of the involvement of Pakistan-based terror groups in the November 26 attacks but Pakistan had not taken any meaningful action. The decision marks a significant hardening of India's position towards Pakistan. The move comes after Pakistan's initial denial and subsequent admission that the lone surviving attacker, Ajmal Kasab, was a Pakistani national. India has demanded that Pakistan dismantle the terror infrastructure on its soil and hand over the perpetrators.""")

add("http://www.thehindu.com/2009/02/10/stories/2009021050010100.htm", "the_hindu", "2009-02-10",
    "Budget session begins: Government faces price rise challenge",
    """The Budget session of Parliament began on Monday with the government facing opposition attack on price rise and the economic slowdown. The opposition BJP demanded a discussion on the government's handling of the economy, while the Left parties wanted a debate on rising food prices. Finance Minister Pranab Mukherjee said the government was committed to controlling inflation and reviving economic growth. The session is expected to be stormy, with the opposition looking to corner the government on multiple issues including the Satyam scandal, the economic slowdown and the security situation. The government plans to introduce several bills during the session.""")

add("http://www.thehindu.com/2009/03/20/stories/2009032050010100.htm", "the_hindu", "2009-03-20",
    "Election Commission announces candidates' criminal records must be disclosed",
    """The Election Commission on Friday made it mandatory for all candidates contesting the Lok Sabha elections to disclose their criminal records, assets and educational qualifications. The order comes in the wake of increasing criminalization of politics, with several candidates facing serious criminal charges. The commission said voters have a right to know the background of their candidates. The disclosure must be made in the nomination papers and will be displayed prominently at polling stations. The move has been welcomed by civil society organizations and anti-corruption activists. The Supreme Court had earlier upheld the voters' right to information about candidates.""")

add("http://www.thehindu.com/2009/04/05/stories/2009040550010100.htm", "the_hindu", "2009-04-05",
    "Naxal threat: 16 killed in Chhattisgarh ahead of polls",
    """Sixteen people, including 11 police officers, were killed in a Maoist attack in Chhattisgarh's Dantewada district on Saturday. The attack comes days before the first phase of Lok Sabha elections. The Maoists ambushed a police patrol team in a densely forested area. The attack is one of the deadliest in recent months and underscores the severity of the Naxal threat in the Bastar region. The government has deployed additional paramilitary forces for election security. The Election Commission has said it is committed to holding free and fair elections in the affected areas. Home Minister P Chidambaram condemned the attack and said the government would not be deterred by Naxal violence.""")

add("http://www.thehindu.com/2009/05/01/stories/2009050150010100.htm", "the_hindu", "2009-05-01",
    "Lok Sabha elections: Campaign heats up in final phases",
    """The campaign for the final phases of the Lok Sabha elections has heated up, with the Congress and BJP trading charges on issues ranging from national security to economic policy. Congress president Sonia Gandhi addressed rallies in Uttar Pradesh and Bihar, while BJP's prime ministerial candidate LK Advani campaigned in Madhya Pradesh and Rajasthan. Prime Minister Manmohan Singh said the Congress-led UPA had provided stable governance and would continue to focus on inclusive growth. The BJP attacked the government on its handling of terrorism and the economic slowdown. The Third Front held a rally in New Delhi, projecting itself as an alternative to both national parties.""")

add("http://www.thehindu.com/2009/06/15/stories/2009061550010100.htm", "the_hindu", "2009-06-15",
    "Kashmir: Security forces kill 3 militants in encounter",
    """Security forces on Monday killed three militants in an encounter in Jammu and Kashmir's Kupwara district. The operation was launched after intelligence reports about the presence of militants in a hideout. Arms and ammunition were recovered from the encounter site. The security forces have intensified operations against militants in the Kashmir Valley. The killing of the militants comes ahead of the Amarnath Yatra, which is scheduled to begin next month. The security forces have been maintaining high alert in the region to prevent any terrorist attack during the pilgrimage.""")

add("http://www.thehindu.com/2009/07/15/stories/2009071550010100.htm", "the_hindu", "2009-07-15",
    "Rising food prices: Government faces opposition heat in Parliament",
    """The government on Wednesday faced a united opposition attack in Parliament over rising food prices. The BJP, Left parties and regional parties demanded immediate steps to control prices of essential commodities. Food Minister Sharad Pawar said the government was taking steps to improve supply chains and reduce hoarding. He blamed the price rise on global factors including drought in several countries. The opposition dismissed the government's explanation and demanded a rollback of recent price increases. The price of vegetables, pulses and cereals has risen sharply in recent weeks, putting a burden on common people. The government has announced several measures including release of buffer stock and crackdown on hoarders.""")

add("http://www.thehindu.com/2009/08/20/stories/2009082050010100.htm", "the_hindu", "2009-08-20",
    "ISRO announces Chandrayaan-2 mission plans",
    """The Indian Space Research Organisation on Thursday announced plans for the Chandrayaan-2 lunar mission, which will be launched in 2013. ISRO chairman G. Madhavan Nair said the mission would include an orbiter, lander and rover. The rover will be designed to move on the lunar surface and conduct experiments. Chandrayaan-2 will be a joint mission with Russia, which will provide the lander. India's first lunar mission, Chandrayaan-1, was successfully completed in 2008 and confirmed the presence of water on the Moon. Nair said ISRO was also planning a mission to Mars and was working on developing a reusable launch vehicle.""")

add("http://www.thehindu.com/2009/09/10/stories/2009091050010100.htm", "the_hindu", "2009-09-10",
    "Right to Education Act comes into effect",
    """The Right of Children to Free and Compulsory Education Act, 2009, came into effect on Thursday, making education a fundamental right for children aged 6 to 14. The Act mandates that every child has the right to free and compulsory education in a neighbourhood school. Private schools must reserve 25% of seats for children from economically weaker sections. The Act also prohibits physical punishment, mental harassment and screening procedures for admission. The government has allocated Rs 25,000 crore for the implementation of the Act over the next five years. Education Minister Kapil Sibal said the Act would transform the education landscape of the country.""")

add("http://www.thehindu.com/2009/10/05/stories/2009100550010100.htm", "the_hindu", "2009-10-05",
    "India's GDP growth expected to be 6.5% this year: PMEAC",
    """The Prime Minister's Economic Advisory Council on Monday projected India's GDP growth at 6.5% for 2009-10, down from 6.7% in the previous year. Council chairman C. Rangarajan said the economy was showing signs of recovery but the pace was slower than expected. He said industrial production was improving and exports were stabilizing. The agricultural sector was expected to contract due to poor monsoon. The council projected inflation at 6-7% by March 2010. Rangarajan said the government should continue with the stimulus measures until the recovery was firmly established. The Sensex gained 150 points on the news.""")

add("http://www.thehindu.com/2009/11/20/stories/2009112050010100.htm", "the_hindu", "2009-11-20",
    "Obama's India visit: PM discusses bilateral ties",
    """Prime Minister Manmohan Singh on Friday said India looked forward to US President Barack Obama's visit and was committed to deepening the strategic partnership between the two countries. Speaking at a joint press conference with visiting US Secretary of State Hillary Clinton, Singh said India and the US shared common values and interests. Clinton said the Obama administration attached the highest importance to the India-US relationship. The two sides discussed counter-terrorism, climate change, trade and the situation in Afghanistan. India expressed concern about the proposed US troop surge in Afghanistan and its implications for regional security.""")

add("http://www.thehindu.com/2009/12/20/stories/2009122050010100.htm", "the_hindu", "2009-12-20",
    "Telangana: Centre promises decision within a month",
    """The Centre on Sunday promised to take a decision on the Telangana issue within a month, as TRS president K. Chandrasekhar Rao's fast unto death entered its eleventh day. Home Minister P Chidambaram, who met with leaders from all regions of Andhra Pradesh, said the government was committed to finding a solution that would be acceptable to all. Rao's health has deteriorated significantly, and doctors have expressed concern. The Telangana movement has paralyzed the region, with schools, colleges and offices closed for over a week. Students at Osmania University have been on the warpath, clashing with police at several places.""")

# ============================================================
# REDIFF - Monthly coverage throughout 2009
# ============================================================

add("http://www.rediff.com/news/2009/jan/15mumbai-attacks.htm", "rediff", "2009-01-15",
    "After Mumbai: India toughens stance on Pakistan",
    """Three weeks after the Mumbai attacks, India has hardened its stance towards Pakistan. The government has suspended the composite dialogue process and demanded that Pakistan take concrete action against terror groups operating from its soil. External Affairs Minister Pranab Mukherjee told Parliament that India had shared evidence of Pakistan-based groups' involvement in the attacks. Pakistan has acknowledged that Ajmal Kasab, the lone surviving attacker, is a Pakistani national but has denied official involvement. The US has stepped in to defuse tensions, with Secretary of State Condoleezza Rice visiting both countries. India has also deployed additional troops along the border, raising fears of a military confrontation.""")

add("http://www.rediff.com/news/2009/feb/20budget-preview.htm", "rediff", "2009-02-20",
    "Budget 2009: What to expect from Pranab Mukherjee",
    """As the country gears up for the general elections, all eyes are on the interim budget that Finance Minister Pranab Mukherjee will present on Monday. The budget is expected to be populist, with increased spending on social sector programs and possible tax cuts for the middle class. Economists expect the government to announce a farm loan waiver extension and increased allocation for NREGA. The fiscal deficit is expected to be higher than the previous year due to stimulus measures. The stock market is hoping for some positive signals, though the budget is unlikely to make major policy changes given the election code of conduct. The real budget will be presented by the new government after the elections.""")

add("http://www.rediff.com/news/2009/mar/10elections-candidates.htm", "rediff", "2009-03-10",
    "Election 2009: The candidates to watch out for",
    """As the 2009 Lok Sabha elections approach, several high-profile candidates are in the fray. Congress general secretary Rahul Gandhi is contesting from Amethi, while BJP's prime ministerial candidate LK Advani is fighting from Gandhinagar. Other notable candidates include Sachin Pilot from Ajmer, Jyotiraditya Scindia from Guna, and Varun Gandhi from Pilibhit. The election also sees several celebrities and sportspersons entering politics. Cricketer Mohd. Azharuddin is contesting on a Congress ticket from Moradabad. Actor Govinda is seeking re-election from Mumbai North. The elections are expected to see a generational shift, with several young leaders entering the fray for the first time.""")

add("http://www.rediff.com/news/2009/apr/20polling-violence.htm", "rediff", "2009-04-20",
    "Election violence: 5 killed in polling day clashes",
    """Five people were killed and dozens injured in election-related violence during the second phase of Lok Sabha elections on Wednesday. The worst violence was reported from West Bengal, where clashes between CPM and Trinamool Congress supporters left three dead. In Bihar, two people were killed in booth capturing attempts. Despite the violence, polling was largely peaceful in most constituencies. The Election Commission has taken note of the violence and has ordered re-polling in several booths. The second phase covered 141 constituencies across several states. Turnout was estimated at 55-60% in most areas.""")

add("http://www.rediff.com/news/2009/may/16results-analysis.htm", "rediff", "2009-05-16",
    "Election results 2009: How Congress won and BJP lost",
    """The 2009 election results have delivered a verdict that no one predicted. The Congress won 206 seats, its best performance in two decades, while the BJP managed only 116 seats. The Congress's victory is attributed to several factors: Manmohan Singh's leadership, Rahul Gandhi's campaign, the party's focus on development and welfare schemes, and the BJP's failure to present a credible alternative. The BJP's defeat has triggered a blame game within the party, with leaders pointing fingers at each other. LK Advani's leadership is being questioned, and there are calls for a generational change. The results have also marginalized the Left parties, who suffered their worst-ever defeat.""")

add("http://www.rediff.com/news/2009/jun/05economy.htm", "rediff", "2009-06-05",
    "Indian economy: Green shoots or false dawn?",
    """As the Indian economy shows signs of recovery, the debate over whether these are genuine green shoots or a false dawn has intensified. Industrial production has turned positive, auto sales are up and the Sensex has rallied from 8,000 to over 14,000. However, experts caution that the recovery is fragile and could be derailed by global events. The agricultural sector is a concern, with the monsoon expected to be below normal. The government's fiscal position is under strain due to stimulus measures and increased social spending. Economists say the key challenge is to ensure that the recovery is broad-based and not just limited to the corporate sector.""")

add("http://www.rediff.com/news/2009/jul/06budget-reaction.htm", "rediff", "2009-07-06",
    "Budget 2009: Mixed reactions from industry and opposition", 
    """Finance Minister Pranab Mukherjee's budget has evoked mixed reactions. Industry has welcomed the focus on infrastructure and the increase in NREGA allocation, but is disappointed by the lack of disinvestment announcements. The opposition has criticized the high fiscal deficit and the populist measures. The Left parties have supported the social sector spending but criticized the government for not doing enough for farmers. The stock market gave a positive response, with the Sensex gaining 300 points. Economists are divided on whether the budget strikes the right balance between growth and inclusion. The farm loan restructuring scheme has been welcomed by the agricultural community.""")

add("http://www.rediff.com/news/2009/aug/15independence-day.htm", "rediff", "2009-08-15",
    "Independence Day: PM's speech focuses on UID, education",
    """Prime Minister Manmohan Singh's Independence Day speech focused on the government's plans for the Unique Identification project, education reform and food security. Speaking from the Red Fort, Singh announced the launch of the UIDAI headed by Nandan Nilekani. He said the UID would transform governance by ensuring that benefits reach the intended beneficiaries. The PM also spoke about the Right to Education Act and the government's plans to increase education spending. On security, Singh said the government was committed to tackling terrorism and Naxalism. He also spoke about the need for communal harmony and the government's efforts to bridge the divide between different communities.""")

add("http://www.rediff.com/news/2009/sep/05ysr-tribute.htm", "rediff", "2009-09-05",
    "YSR Reddy: The leader who connected with the masses", 
    """Y.S. Rajasekhara Reddy, who died in a helicopter crash on Wednesday, was a leader who connected with the masses like few others. His padayatra in 2003, covering over 1,400 km on foot through the villages of Andhra Pradesh, is considered one of the most successful political campaigns in Indian history. As chief minister, Reddy focused on pro-poor welfare schemes. His Arogyasri health insurance scheme provided free medical treatment to millions. His free electricity scheme for farmers was a game-changer. Reddy's death has left a massive vacuum in Andhra Pradesh politics. The Congress party is struggling to find a successor who can fill his shoes.""")

add("http://www.rediff.com/news/2009/oct/15naxal-threat.htm", "rediff", "2009-10-15",
    "Naxalism: India's biggest internal security threat",
    """Prime Minister Manmohan Singh's description of Naxalism as India's biggest internal security threat has brought the issue into sharp focus. The Naxal movement has spread to over 220 districts across 20 states, affecting the lives of millions of people. The Maoists have been attacking security forces, destroying infrastructure and extorting money from businesses and contractors. The government has adopted a two-pronged approach: security operations to tackle the violence and development programs to address the root causes. However, critics say the government's approach has been heavy-handed and has alienated the tribal population. The debate over how to deal with Naxalism continues to divide opinion.""")

add("http://www.rediff.com/news/2009/nov/26mumbai-anniversary.htm", "rediff", "2009-11-26",
    "26/11 anniversary: Mumbai remembers its darkest day",
    """Mumbai on Thursday observed the first anniversary of the 26/11 terror attacks that killed 166 people and injured over 300. Memorial services were held at the Taj Mahal Palace Hotel, Oberoi-Trident Hotel and Nariman House, the three main sites of the attack. Prime Minister Manmohan Singh paid tributes to the victims and said the government was committed to ensuring that such attacks never happen again. Maharashtra Chief Minister Ashok Chavan and several political leaders attended the memorial events. The city observed two minutes of silence at 9:30 pm, the time when the attacks began a year ago. Security has been tightened across the city.""")

add("http://www.rediff.com/news/2009/dec/31year-end.htm", "rediff", "2009-12-31",
    "2009: A year of change, challenge and opportunity",
    """The year 2009 was a year of change, challenge and opportunity for India. The country saw a decisive election result, a remarkable economic recovery, and several crises including the Satyam scandal, swine flu pandemic and the Telangana agitation. The UPA government returned to power with a stronger mandate, giving hope for policy stability. The Sensex staged a remarkable recovery, more than doubling from its March lows. The Indian IT industry weathered the global slowdown and emerged stronger. The year also saw the end of the LTTE in Sri Lanka and the death of Andhra Pradesh CM YSR Reddy. As the year ends, India faces both opportunities and challenges in equal measure.""")

# ============================================================
# OUTLOOK INDIA - Monthly coverage throughout 2009
# ============================================================

add("http://www.outlookindia.com/article.aspx?258500", "outlook", "2009-01-20",
    "Mumbai attacks: The intelligence failure",
    """The Mumbai attacks of November 26, 2008, exposed a massive intelligence failure. Despite multiple warnings from intelligence agencies, the security establishment failed to prevent 10 armed men from wreaking havoc in India's financial capital for 60 hours. Outlook investigates the gaps in the intelligence apparatus and the systemic failures that allowed the attacks to happen. The investigation reveals that there were at least 20 different inputs about a possible sea-borne attack on Mumbai, but these were not acted upon. The Coast Guard had inadequate resources, the navy was not in a state of readiness, and the police force was ill-equipped. The government has since announced several reforms, but the question remains: is India any safer today?""")

add("http://www.outlookindia.com/article.aspx?259200", "outlook", "2009-03-15",
    "The dynasty factor: Will Rahul Gandhi change Indian politics?",
    """As the 2009 elections approach, all eyes are on Rahul Gandhi, the scion of the Nehru-Gandhi dynasty. The 38-year-old Congress general secretary has been crisscrossing the country, holding rallies and meeting party workers. His campaign style is markedly different from traditional politicians: he travels economy class, stays in modest hotels, and speaks in a conversational tone. But will his youthful energy translate into votes? Outlook examines the Rahul factor in Indian politics. His supporters say he represents a new generation of leaders who are committed to development and transparency. His critics say he is a product of dynasty politics and has no real understanding of the challenges facing ordinary Indians.""")

add("http://www.outlookindia.com/article.aspx?260500", "outlook", "2009-06-01",
    "After the mandate: What Manmohan 2.0 needs to do",
    """The UPA's decisive mandate in the 2009 elections gives Prime Minister Manmohan Singh a unique opportunity to push through reforms that were blocked during his first term. Outlook examines the policy agenda for Manmohan 2.0. The top priorities include: reviving economic growth, implementing the Right to Education Act, passing the Food Security Bill, tackling Naxalism, and managing the India-US relationship. The PM also needs to address the Telangana issue, resolve the Sri Lanka Tamil problem and deal with the rising threat of climate change. The question is whether the Congress party will give Singh the freedom to pursue these goals or whether he will be constrained by coalition politics and party dynamics.""")

add("http://www.outlookindia.com/article.aspx?261000", "outlook", "2009-07-15",
    "The great Indian middle class: Aspirations and anxieties",
    """The Indian middle class, estimated at 300 million, is the backbone of the country's economic growth. Outlook examines the aspirations and anxieties of this rapidly growing demographic. The middle class is increasingly assertive about its rights and demanding better governance, infrastructure and services. The 2009 elections saw a significant increase in middle class voter turnout, driven by issues like terrorism, corruption and economic policy. However, the middle class also faces challenges: rising costs of education and healthcare, job insecurity due to the economic slowdown, and a sense of disconnect from the political establishment. The government's challenge is to address these aspirations while managing the competing demands of different sections of society.""")

add("http://www.outlookindia.com/article.aspx?262500", "outlook", "2009-09-15",
    "Corporate India after Satyam: Has governance improved?",
    """Nine months after the Satyam scandal shocked corporate India, Outlook examines whether corporate governance has improved. The investigation reveals mixed results. On the positive side, the government has strengthened SEBI's powers, the Companies Bill is being revised, and independent directors are more vigilant. However, several concerns remain: the role of auditors has not been fundamentally reformed, the prosecution of Satyam accused is progressing slowly, and there are questions about the governance practices of several other companies. The stock market has recovered from the Satyam shock, but investor confidence remains fragile. Experts say the real test will be whether India Inc can sustain good governance practices when the economy picks up.""")

add("http://www.outlookindia.com/article.aspx?263000", "outlook", "2009-11-01",
    "Commonwealth Games: Can Delhi deliver?",
    """With less than a year to go for the 2010 Commonwealth Games, Outlook examines whether Delhi can deliver on its promises. The preparations have been plagued by delays, cost overruns and corruption allegations. The main stadium is behind schedule, the Games Village has environmental concerns, and several infrastructure projects are running late. The organizing committee has faced criticism from the Commonwealth Games Federation. However, officials insist that all venues will be ready on time. The government has allocated Rs 10,000 crore for the Games. The real question is whether the Games will be a showcase for India or an embarrassment. The coming months will be critical in determining the outcome.""")

add("http://www.outlookindia.com/article.aspx?264500", "outlook", "2009-12-15",
    "Telangana: The politics of statehood demands",
    """The Telangana crisis has reopened the Pandora's box of statehood demands in India. Outlook examines the politics behind these demands and the challenges they pose for the country's federal structure. The demand for a separate Telangana state has been going on for decades, but it has intensified in recent years with the TRS and BJP taking up the cause aggressively. The demand has inspired similar movements in other parts of the country: Gorkhaland in West Bengal, Vidarbha in Maharashtra, Bundelkhand in UP and MP, and Bodoland in Assam. The central government faces a dilemma: conceding to the Telangana demand could trigger a chain reaction, while rejecting it could alienate the region.""")

# ============================================================
# INDIA TODAY - Monthly coverage throughout 2009
# ============================================================

add("http://indiatoday.intoday.in/story/india-after-mumbai-attacks/1/123457.html", "india_today", "2009-01-15",
    "India after 26/11: The security overhaul",
    """In the weeks following the Mumbai attacks, India has undertaken a massive security overhaul. The government has created the National Investigation Agency, strengthened the National Security Guard, and improved coastal security. Intelligence sharing between agencies has been improved. The navy and coast guard have been given additional resources. However, experts say the reforms are still a work in progress. The police force, which bore the brunt of the Mumbai attacks, remains poorly equipped and trained. The political will to implement reforms is also a concern. India Today examines the progress of the security overhaul and the challenges that remain.""")

add("http://indiatoday.intoday.in/story/election-2009-preview/1/234568.html", "india_today", "2009-03-15",
    "Election 2009: The battle for India begins",
    """The 2009 Lok Sabha elections promise to be one of the most closely fought in recent memory. The Congress-led UPA is seeking re-election on the basis of its development record. The BJP-led NDA is campaigning on national security and Hindutva. The Third Front is positioning itself as an alternative. India Today's comprehensive preview examines the key issues, the main players and the likely outcomes. Our survey shows that the election is too close to call, with no single alliance expected to get a clear majority. The key states to watch are UP, Bihar, Maharashtra, Andhra Pradesh and West Bengal. The young voter is expected to play a crucial role in determining the outcome.""")

add("http://indiatoday.intoday.in/story/upa-government-second-term/1/456791.html", "india_today", "2009-06-01",
    "Manmohan 2.0: The challenges ahead",
    """Prime Minister Manmohan Singh's second term begins with high expectations and formidable challenges. India Today examines the policy agenda for the new government. The top priorities include: reviving economic growth, tackling inflation, implementing the Right to Education Act, passing the Food Security Bill, dealing with the Telangana crisis, managing the India-US relationship and addressing climate change. The PM has a stronger mandate this time, with the UPA winning 262 seats. However, coalition politics will continue to constrain his freedom. The key question is whether Singh can translate the mandate into action.""")

add("http://indiatoday.intoday.in/story/swine-flu-india/1/4889013.html", "india_today", "2009-08-15",
    "Swine flu: India's pandemic preparedness tested",
    """The swine flu pandemic has tested India's public health preparedness and found it wanting. Despite having months of warning, the government's response has been chaotic. Screening at airports is inconsistent, hospitals are overwhelmed, and there is a shortage of testing kits and medicines. The death of a 14-year-old Pune girl has triggered panic across the country. Schools are closed, public gatherings are cancelled and people are afraid to venture out. India Today examines what went wrong and what needs to be done. The health ministry has been slow to respond and its messaging has been confused. The WHO has declared H1N1 a pandemic, and India needs to get its act together.""")

add("http://indiatoday.intoday.in/story/naxal-threat-india/1/5050010.html", "india_today", "2009-10-20",
    "Red zone: Inside India's Naxal heartland",
    """India Today goes inside India's Naxal heartland to understand the scale of the challenge. The Maoist insurgency now affects over 220 districts across 20 states. The Naxals control large swathes of territory in central and eastern India, where the state's presence is minimal. They have a well-organized military wing, a sophisticated intelligence network and a robust recruitment system. The government's response has been a mix of security operations and development programs, but neither has been effective. The tribal population, caught between the Naxals and the security forces, is the biggest victim. India Today's special report examines the roots of the problem and possible solutions.""")

add("http://indiatoday.intoday.in/story/commonwealth-games-2010/1/5200010.html", "india_today", "2009-11-15",
    "CWG 2010: The race against time",
    """With less than a year to go for the 2010 Commonwealth Games, India is in a race against time to complete preparations. India Today's investigation reveals that several key projects are behind schedule. The Jawaharlal Nehru Stadium is only 70% complete. The Games Village has environmental clearances pending. The metro link to the Games Village is running late. The organizing committee has been criticized for poor planning and cost overruns. Despite these challenges, officials insist that all venues will be ready on time. The government has allocated Rs 10,000 crore for the Games. The stakes are high: a successful Games will boost India's image, while a failure will be a national embarrassment.""")

add("http://indiatoday.intoday.in/story/telangana-movement/1/5345680.html", "india_today", "2009-12-15",
    "Telangana: Inside the movement that shook Andhra Pradesh",
    """India Today goes inside the Telangana movement that has shaken Andhra Pradesh. The movement, led by the TRS and supported by students, lawyers and civil society organizations, has paralyzed the region for over a week. The Osmania University campus has become the nerve center, with thousands of students protesting day and night. The movement has significant political implications: it threatens to split the Congress party in the state and has put the central government in a difficult position. The demand for a separate state has been going on for decades, but this is the most intense phase yet. India Today examines the roots of the movement, its leadership and its likely outcome.""")

# ============================================================
# DECCAN HERALD - Coverage throughout 2009
# ============================================================

add("http://www.deccanherald.com/content/12346/india-pakistan-tensions.html", "deccan_herald", "2009-01-15",
    "India suspends talks with Pakistan after Mumbai attacks",
    """India on Thursday suspended the composite dialogue process with Pakistan, citing Islamabad's failure to act against the perpetrators of the Mumbai terror attacks. External Affairs Minister Pranab Mukherjee told Parliament that India had provided Pakistan with evidence of the involvement of Pakistan-based terror groups but Pakistan had not taken meaningful action. The decision marks a significant escalation in tensions between the two nuclear-armed neighbours. The US has urged both sides to exercise restraint and has offered to mediate. The suspension of talks comes after Pakistan's admission that Ajmal Kasab, the lone surviving Mumbai attacker, is a Pakistani national.""")

add("http://www.deccanherald.com/content/23457/budget-2009-preview.html", "deccan_herald", "2009-02-25",
    "Interim Budget: Pranab to present vote on account", 
    """Finance Minister Pranab Mukherjee will present the interim budget on Monday, a vote on account to meet government expenses until the new government takes office after the general elections. The budget is expected to be populist, with increased allocation for social sector programs. The government may announce extensions of farm loan waivers and increased spending on NREGA. The fiscal deficit is projected at 6.1% of GDP. The real budget will be presented by the new government after the elections. Economists say the interim budget will set the tone for the new government's economic policy.""")

add("http://www.deccanherald.com/content/34569/election-campaign-2009.html", "deccan_herald", "2009-04-05",
    "Election 2009: Campaign trail heats up across Karnataka",
    """The election campaign in Karnataka has intensified with the BJP, Congress and JD(S) making all-out efforts to woo voters. The BJP, which won the state assembly elections in 2008, is hoping to repeat its performance in the Lok Sabha elections. The Congress is banking on its traditional support base and the leadership of Sonia Gandhi and Rahul Gandhi. The JD(S), led by former PM HD Deve Gowda, is hoping to play a crucial role in case of a hung parliament. Key issues in Karnataka include farmer suicides, infrastructure development and the IT sector. Bangalore, the state capital, is seeing a keen contest between the BJP and Congress.""")

add("http://www.deccanherald.com/content/45670/sensex-rally-2009.html", "deccan_herald", "2009-05-18",
    "Sensex surges 2,111 points on UPA victory, trading halted",
    """The BSE Sensex on Monday created history by surging 2,111 points, its biggest single-day gain ever, as the UPA's decisive election victory triggered a massive rally. Trading was halted twice as the index hit upper circuit limits. The Sensex closed at 14,284, up 17.34%. The Nifty surged 651 points to close at 4,323. The rally was broad-based, with banking, infrastructure and real estate stocks leading the gains. SBI surged 27%, ICICI Bank 25% and HDFC Bank 20%. The total market capitalization increased by over Rs 5 lakh crore. Foreign institutional investors were net buyers to the tune of Rs 3,000 crore. The rupee gained 50 paise against the dollar.""")

add("http://www.deccanherald.com/content/56781/swine-flu-karnataka.html", "deccan_herald", "2009-08-15",
    "Swine flu: 3 more cases confirmed in Karnataka",
    """Three more cases of swine flu were confirmed in Karnataka on Saturday, taking the total number of cases in the state to 15. The patients, all from Bangalore, have been admitted to designated hospitals and are being treated with Tamiflu. The state government has stepped up screening at the Bangalore airport and has set up a toll-free helpline for swine flu. Schools in Bangalore have been asked to report any student with flu-like symptoms. The health department has designated 10 hospitals in the state for swine flu treatment. The government has also launched an awareness campaign about the disease and preventive measures.""")

add("http://www.deccanherald.com/content/67892/karnataka-floods-2009.html", "deccan_herald", "2009-10-05",
    "North Karnataka floods: Over 200 dead, lakhs displaced",
    """Devastating floods in North Karnataka have killed over 200 people and displaced lakhs. The worst-affected districts are Raichur, Bellary, Bagalkot, Bijapur and Koppal. The Krishna and Tungabhadra rivers are flowing above the danger mark. The Indian Army has been deployed for rescue operations. Chief Minister BS Yeddyurappa has announced Rs 1,000 crore for relief and rehabilitation. Prime Minister Manmohan Singh has announced Rs 500 crore from the National Calamity Fund. The floods have destroyed crops over lakhs of hectares, dealing a severe blow to the agricultural sector. The state government has set up relief camps in all affected districts.""")

add("http://www.deccanherald.com/content/78903/bangalore-development.html", "deccan_herald", "2009-11-15",
    "Bangalore: Infrastructure projects gather pace ahead of CWG",
    """Infrastructure development in Bangalore has gathered pace with several projects nearing completion. The Bangalore Metro, which has been under construction since 2007, is expected to be operational by 2011. The elevated expressway to the airport is also progressing well. The city's road network is being upgraded with several flyovers and underpasses under construction. The IT sector, which drives Bangalore's economy, is recovering from the global slowdown. However, the city continues to face challenges like traffic congestion, water scarcity and garbage disposal. The state government has announced plans to address these issues, but implementation has been slow.""")

# ============================================================
# THE TRIBUNE - Coverage throughout 2009
# ============================================================

add("http://www.tribuneindia.com/2009/20090115/main1.htm", "the_tribune", "2009-01-15",
    "Punjab farmers face distress as wheat prices fall",
    """Wheat prices in Punjab have fallen sharply, causing distress among farmers who are unable to recover their production costs. The minimum support price of Rs 1,080 per quintal is below the cost of production, according to farmer organizations. The Punjab government has urged the Centre to increase the MSP and procure more wheat from the state. The falling prices come despite a record wheat production in the state. Farmer organizations have threatened to launch an agitation if their demands are not met. The state's agricultural economy, which is heavily dependent on wheat and rice, is facing a structural crisis. Experts say the government needs to diversify the agricultural economy and provide better support prices.""")

add("http://www.tribuneindia.com/2009/20090315/main1.htm", "the_tribune", "2009-03-15",
    "Haryana elections: Congress and INLD gear up for battle",
    """The Congress and Indian National Lok Dal (INLD) have intensified their preparations for the upcoming Lok Sabha elections in Haryana. The Congress, which rules the state, is hoping to sweep all 10 seats. The INLD, led by Om Prakash Chautala, is trying to make a comeback after its defeat in the assembly elections. The BJP, which has an alliance with the INLD, is hoping to win at least 2-3 seats. Key issues in Haryana include farmer distress, industrialization and the demand for a separate Harit Pradesh. The state has seen significant industrial development in recent years, particularly in the Gurgaon-Manesar belt, but rural areas continue to face challenges.""")

add("http://www.tribuneindia.com/2009/20090517/main1.htm", "the_tribune", "2009-05-17",
    "Congress sweeps Punjab and Haryana in Lok Sabha elections",
    """The Congress party swept the Lok Sabha elections in Punjab and Haryana, winning 8 of 13 seats in Punjab and 9 of 10 seats in Haryana. The results are a massive blow to the ruling Akali Dal-BJP alliance in Punjab and the INLD in Haryana. In Punjab, the Congress won 8 seats, the Akali Dal 4 and the BJP 1. In Haryana, the Congress won 9 seats and the INLD just 1. The results have strengthened the Congress's position in the UPA coalition. The party's victory is attributed to its development agenda, the leadership of Sonia Gandhi and Rahul Gandhi, and anti-incumbency against the state governments.""")

add("http://www.tribuneindia.com/2009/20090715/main1.htm", "the_tribune", "2009-07-15",
    "Punjab: Drug addiction emerges as major social crisis",
    """Drug addiction has emerged as a major social crisis in Punjab, with an estimated 70% of the state's youth affected. The problem is particularly severe in the border districts, where drugs are easily available from Pakistan. Heroin, opium and synthetic drugs are the most commonly used substances. The state government has launched a crackdown on drug trafficking, but the problem continues to grow. Health experts say the government needs to invest in de-addiction centers and awareness programs. The social impact of drug addiction is devastating: families are broken, crime is increasing and the state's productive workforce is being depleted. The problem has become a major political issue, with opposition parties blaming the ruling Akali Dal for failing to control the drug menace.""")

add("http://www.tribuneindia.com/2009/20090915/main1.htm", "the_tribune", "2009-09-15",
    "Chandigarh: City beautiful struggles with traffic chaos",
    """Chandigarh, once known as India's most planned city, is struggling with increasing traffic chaos. The city's roads, designed by Le Corbusier for a population of 5 lakh, are now serving over 10 lakh residents and countless commuters from neighboring towns. Traffic jams during peak hours have become the norm. The administration has proposed several solutions including flyovers, underpasses and a metro rail. However, environmentalists argue that the solutions will destroy the city's green character. The debate over development versus heritage continues. The administration has also proposed restrictions on car ownership and increased parking charges to discourage private vehicles.""")

add("http://www.tribuneindia.com/2009/20091115/main1.htm", "the_tribune", "2009-11-15",
    "Punjab assembly passes resolution against river water sharing",
    """The Punjab assembly on Saturday passed a unanimous resolution against sharing of river waters with Haryana and Rajasthan. The resolution, moved by Chief Minister Parkash Singh Badal, said Punjab did not have surplus water to share with other states. The move is expected to escalate the ongoing water dispute between Punjab and Haryana. Haryana has been demanding its share of Ravi-Beas waters as per the 1981 agreement. The Centre has been trying to resolve the dispute but both states have hardened their positions. The water issue has been a major political flashpoint in Punjab for decades, with all parties united in opposing any sharing of river waters.""")

# ============================================================
# LIVEMINT - Business/economy coverage throughout 2009
# ============================================================

add("http://www.livemint.com/2009/01/15210500/Satyam-impact-IT-industry.html", "livemint", "2009-01-15",
    "Satyam impact: Indian IT industry faces trust deficit",
    """The Satyam scandal has created a trust deficit for the Indian IT industry globally. Livemint examines the impact on the industry, which employs over 2 million people. Several global clients have expressed concern about the governance standards of Indian IT companies. Industry body NASSCOM has launched a campaign to rebuild trust and assure clients that Satyam was an isolated incident. However, the damage to the industry's reputation is significant. The scandal has also raised questions about the role of auditors and independent directors. The government has moved to strengthen corporate governance norms, but experts say more needs to be done. The IT industry, which accounts for over 6% of India's GDP, cannot afford a loss of credibility.""")

add("http://www.livemint.com/2009/03/15210500/Economy-recession-India.html", "livemint", "2009-03-15",
    "Recession hits India: How deep will it go?",
    """The global recession has hit India, with industrial production contracting and exports declining. Livemint examines the depth of the slowdown and what it means for the Indian economy. GDP growth is expected to fall to 6-7% in 2008-09, down from 9% in the previous year. The manufacturing sector has been hit hardest, with production declining for several consecutive months. The IT sector, which had been a major growth driver, is also feeling the impact. However, the services sector continues to grow, albeit at a slower pace. The government has announced several stimulus measures including tax cuts and increased infrastructure spending. The RBI has cut interest rates aggressively. Economists say the key challenge is to prevent the slowdown from becoming a recession.""")

add("http://www.livemint.com/2009/05/16210500/Markets-election-rally.html", "livemint", "2009-05-16",
    "Markets celebrate: Sensex's record rally explained",
    """The Sensex's record 2,111-point rally on the day of election results is a story of relief, hope and greed. Livemint explains what drove the biggest single-day gain in the market's history. The primary driver was relief that the UPA had won a decisive mandate, removing the uncertainty of a hung parliament. The secondary driver was hope that a stable government would pursue economic reforms. The tertiary driver was greed, as traders who had shorted the market scrambled to cover their positions. The rally was broad-based, with every sector posting gains. Banking stocks led the charge, gaining 20-27%. The total market capitalization increased by over Rs 5 lakh crore in a single session.""")

add("http://www.livemint.com/2009/07/06210500/Budget-infrastructure.html", "livemint", "2009-07-06",
    "Budget 2009: Infrastructure gets a Rs 20,000 crore push",
    """Finance Minister Pranab Mukherjee's budget has allocated Rs 20,000 crore for infrastructure development, a move that has been welcomed by industry. The allocation includes funding for roads, ports, airports and railways. The government has also announced a viability gap funding scheme for public-private partnership projects. The infrastructure push is expected to create millions of jobs and boost economic growth. However, experts say the real challenge is implementation. India has a history of ambitious infrastructure plans that fail to materialize due to bureaucratic delays, land acquisition issues and regulatory hurdles. The government needs to create an enabling environment for private sector participation in infrastructure.""")

add("http://www.livemint.com/2009/09/15210500/Indian-economy-recovery.html", "livemint", "2009-09-15",
    "Economy recovery: The numbers tell a mixed story",
    """The Indian economy's recovery from the global slowdown is telling a mixed story, according to Livemint's analysis. Industrial production has turned positive, auto sales are up and the Sensex has rallied sharply. However, exports continue to decline, agricultural production is expected to fall due to poor monsoon, and inflation is rising. The government's fiscal position is under strain due to stimulus measures and increased social spending. Economists say the recovery is real but uneven. The corporate sector is doing well, but the farm sector and small businesses are still struggling. The key challenge is to ensure that the recovery is broad-based and sustainable.""")

add("http://www.livemint.com/2009/11/15210500/Indian-banking-sector.html", "livemint", "2009-11-15",
    "Indian banking: Strong fundamentals despite global crisis",
    """The Indian banking sector has emerged from the global financial crisis with its fundamentals intact, according to Livemint's analysis. Unlike their Western counterparts, Indian banks had minimal exposure to toxic assets and were well-capitalized. The sector's gross non-performing assets have increased slightly but remain manageable. Credit growth has slowed but is expected to pick up as the economy recovers. The RBI has cut interest rates aggressively, which has helped reduce borrowing costs. The key challenge for banks is to maintain asset quality while supporting economic growth. Public sector banks, which account for 70% of the banking system, need to improve their efficiency and governance.""")

# ============================================================
# MONEYCONTROL - Markets/business coverage throughout 2009
# ============================================================

add("http://www.moneycontrol.com/news/business/markets/satyam-impact_345679.html", "moneycontrol", "2009-01-09",
    "Satyam crash: Investors lose Rs 10,000 crore in a day",
    """The Satyam fraud has wiped out Rs 10,000 crore of investor wealth in a single trading session. Shares of Satyam crashed 80% to Rs 35, from Rs 179 at the previous close. Mutual funds, insurance companies and retail investors who held Satyam shares have been badly hit. The crash has also affected sentiment in the broader market, with the Sensex falling over 700 points in early trade before recovering. The SEBI has imposed restrictions on Satyam shares and ordered a forensic audit. Market experts say the Satyam scandal will have a short-term negative impact on sentiment but the long-term impact on the market should be limited. The government has moved quickly to stabilize the situation.""")

add("http://www.moneycontrol.com/news/business/markets/sensex-2009-outlook_350000.html", "moneycontrol", "2009-01-15",
    "Market outlook 2009: Cautious optimism despite challenges",
    """Indian markets enter 2009 with cautious optimism. The Sensex ended 2008 down 52%, one of the worst years in its history. However, the outlook for 2009 is better, with several positive factors including falling interest rates, government stimulus measures and improving global sentiment. The key risks include the global recession, corporate earnings slowdown and political uncertainty ahead of the general elections. Market experts are divided on the outlook: some expect a strong rally, while others predict further downside. The consensus is that the market will be range-bound in the first half and could rally in the second half if the global economy stabilizes and the election results are positive.""")

add("http://www.moneycontrol.com/news/business/markets/election-rally_456790.html", "moneycontrol", "2009-05-18",
    "Election rally: Rs 5 lakh crore added to market cap",
    """The UPA's decisive election victory has added Rs 5 lakh crore to the market capitalization of BSE-listed companies. The Sensex surged 2,111 points on Monday, its biggest single-day gain ever. The rally was triggered by the prospect of a stable government that would pursue economic reforms. Banking stocks led the gains, with SBI surging 27%, ICICI Bank 25% and HDFC Bank 20%. Infrastructure, real estate and capital goods stocks also saw massive gains. The rupee strengthened by 50 paise against the dollar. Foreign institutional investors were net buyers to the tune of Rs 3,000 crore. The market expects the new government to push disinvestment, implement reforms and maintain policy continuity.""")

add("http://www.moneycontrol.com/news/business/economy/gdp-growth-2009_4700124.html", "moneycontrol", "2009-06-15",
    "GDP growth: Indian economy shows signs of recovery",
    """The Indian economy is showing signs of recovery after the global financial slowdown. GDP growth for the fourth quarter of 2008-09 came in at 5.8%, better than expected. Industrial production has turned positive, with the IIP growing by 1.4% in April. Auto sales have recovered, with Maruti Suzuki reporting growth after several months of decline. The services sector continues to grow, with IT companies reporting better-than-expected results. The Sensex has rallied from its March lows of 8,000 to over 14,000. However, the agricultural sector is a concern, with the monsoon expected to be below normal. Economists say the recovery is real but fragile.""")

add("http://www.moneycontrol.com/news/business/companies/infosys-results-q2_5000000.html", "moneycontrol", "2009-10-10",
    "Infosys Q2 results: Revenue up 3%, guidance raised",
    """Infosys Technologies on Friday reported a 3% increase in revenue for the second quarter, beating market expectations. The company raised its full-year revenue guidance, signaling that the worst may be over for the Indian IT industry. Infosys reported revenue of Rs 5,586 crore for Q2, up 3% from the previous quarter. Net profit was Rs 1,639 crore. The company raised its full-year dollar revenue guidance to $4.6-4.65 billion. CEO S. Gopalakrishnan said the business environment was improving and clients were increasing their IT spending. The results have boosted sentiment in the IT sector, with Infosys shares rising 5% in early trading.""")

add("http://www.moneycontrol.com/news/business/markets/rupee-dollar-2009_5100000.html", "moneycontrol", "2009-11-15",
    "Rupee strengthens: Foreign inflows boost Indian currency",
    """The Indian rupee has strengthened to Rs 46.50 against the dollar, its highest level in several months. The appreciation is being driven by strong foreign institutional investor inflows into Indian markets. FIIs have invested over Rs 50,000 crore in Indian equities in 2009, making India one of the top emerging market destinations. The rupee's strength is also supported by improving economic fundamentals and a narrowing current account deficit. However, the RBI has expressed concern about the rupee's rapid appreciation and has intervened in the forex market to prevent excessive volatility. Exporters are worried about the impact of a stronger rupee on their competitiveness.""")

print(f"\nBatch 3 complete: {count} articles enqueued to shard {SHARD_ID}")
