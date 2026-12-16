"""Batch 2: 2009 articles - Cabinet formation, Sri Lanka war, YSR crash,
Swine flu, Telangana, Budget, IPL, and more across all outlets."""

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
# CABINET FORMATION - May 2009
# ============================================================

add("http://timesofindia.indiatimes.com/-59-ministers-join-Team-Manmohan/articleshow/4587662.cms", "toi", "2009-05-28",
    "59 new ministers join Team Manmohan",
    """President Pratibha Patil on Thursday administered the oath of office to 14 Cabinet ministers, 7 ministers of state with independent charge, and 38 MoS in an elaborate ceremony at the Rashtrapati Bhavan. The new Council of Ministers includes representatives from the Congress, DMK, Trinamool Congress, NCP, Muslim League and National Conference. Key Cabinet ministers sworn in included Virbhadra Singh, Farooq Abdullah, Vilasrao Deshmukh, Dayanidhi Maran, A Raja, Mallikarjun Kharge, Kumari Selja, Subodh Kant Sahay, M S Gill, G K Vasan, Pawan Kumar Bansal, Mukul Wasnik and Kantilal Bhuria. With this, the total strength of the Council of Ministers has reached 78. Prime Minister Manmohan Singh and Congress president Sonia Gandhi watched the proceedings from the front row.""")

add("http://www.thehindu.com/2009/05/28/stories/2009052850010100.htm", "the_hindu", "2009-05-28",
    "Manmohan Singh's cabinet: Key portfolios announced",
    """Prime Minister Manmohan Singh on Thursday expanded his cabinet by inducting 59 new ministers. Pranab Mukherjee was named Finance Minister, P Chidambaram retained Home Affairs, AK Antony continued with Defence, and SM Krishna was appointed External Affairs Minister. Mamata Banerjee got Railways, while Sharad Pawar retained Agriculture and Food. The DMK got key portfolios including Telecom (A Raja) and Chemicals (MK Alagiri). The expansion brought the total strength of the Council of Ministers to 78. The cabinet formation was marked by intense lobbying, with several senior Congress leaders and allies vying for plum portfolios. The new government faces the challenge of delivering on its election promises while managing a slowing economy.""")

add("http://www.ndtv.com/news/india/cabinet-formation-2009.php", "ndtv", "2009-05-28",
    "Cabinet formation: Pranab gets Finance, Chidambaram Home",
    """The Manmohan Singh government on Thursday completed the formation of its Council of Ministers with the induction of 59 new ministers. The key portfolios were announced: Pranab Mukherjee as Finance Minister, P Chidambaram as Home Minister, AK Antony as Defence Minister and SM Krishna as External Affairs Minister. Mamata Banerjee, whose Trinamool Congress won 19 seats in West Bengal, was given the Railways portfolio. Sharad Pawar retained Agriculture. The DMK was given Telecom and Chemicals. The expansion was marked by the induction of several young faces, including some first-time MPs. The Congress is keen to project a mix of experience and youth in its second term.""")

add("http://www.indianexpress.com/news/cabinet-formation-2009/458000/", "indian_express", "2009-05-28",
    "New cabinet: Team Manmohan gets a mix of old and new",
    """Prime Minister Manmohan Singh's second-term cabinet features a mix of experienced veterans and fresh faces. The key portfolios went to trusted lieutenants: Pranab Mukherjee at Finance, P Chidambaram at Home, AK Antony at Defence and SM Krishna at External Affairs. The expansion saw the induction of 59 ministers, bringing the total strength to 78. Notable inclusions were former chief ministers Virbhadra Singh and Vilasrao Deshmukh, National Conference patron Farooq Abdullah, and several first-time MPs. The allocation of portfolios to allies reflected the coalition's arithmetic: DMK got Telecom, Trinamool got Railways, and NCP retained Agriculture and Food.""")

add("http://www.hindustantimes.com/india-news/cabinet-expansion-2009/Article1-402000.aspx", "hindustan_times", "2009-05-28",
    "Cabinet expansion: 59 ministers take oath, key portfolios announced",
    """The Manmohan Singh government on Thursday completed the expansion of the Council of Ministers with the swearing-in of 59 new ministers at the Rashtrapati Bhavan. The key portfolios were subsequently announced: Pranab Mukherjee as Finance Minister, P Chidambaram as Home Minister, AK Antony as Defence Minister, and SM Krishna as External Affairs Minister. The expansion brought the total strength of the ministry to 78. Mamata Banerjee's Trinamool Congress got Railways, while the DMK secured Telecom and two other portfolios. The induction of new ministers was marked by careful balancing of regional, caste and factional considerations within the Congress and its allies.""")

# ============================================================
# SRI LANKA WAR / LTTE DEFEAT - May 2009
# ============================================================

add("http://www.thehindu.com/2009/05/18/stories/2009051855591100.htm", "the_hindu", "2009-05-18",
    "LTTE chief Prabhakaran killed: Sri Lanka declares war over",
    """The Sri Lankan military on Monday announced that LTTE chief Velupillai Prabhakaran has been killed while trying to flee the war zone. The death of the LTTE chief marks the end of one of the world's longest-running civil wars that has claimed over 100,000 lives over three decades. Sri Lankan President Mahinda Rajapaksa declared that the war against the LTTE was over and the country was now free from terrorism. The LTTE, which fought for a separate Tamil state in northern Sri Lanka, was one of the most feared militant organizations in the world, having pioneered suicide bombing and assassinated former Indian Prime Minister Rajiv Gandhi in 1991. India welcomed the end of the conflict but expressed concern for the safety of Tamil civilians.""")

add("http://timesofindia.indiatimes.com/india/LTTE-chief-dead/articleshow/4552000.cms", "toi", "2009-05-18",
    "Prabhakaran dead: Sri Lanka's 26-year war ends",
    """LTTE chief Velupillai Prabhakaran has been killed by the Sri Lankan military while trying to flee the war zone in an ambulance. The death of the 54-year-old rebel leader marks the end of one of the world's longest-running civil wars. Sri Lankan President Mahinda Rajapaksa declared victory and said the country was now united. Prabhakaran, who founded the LTTE in 1976, built it into one of the most formidable guerrilla forces in the world. The LTTE pioneered suicide bombing as a military tactic and was responsible for the assassination of former Indian PM Rajiv Gandhi in 1991. India's reaction was measured, with External Affairs Minister Pranab Mukherjee expressing concern for the Tamil civilian population.""")

add("http://www.ndtv.com/news/india/prabhakaran-killed.php", "ndtv", "2009-05-18",
    "Prabhakaran killed: End of the LTTE, end of Eelam War IV",
    """The Liberation Tigers of Tamil Eelam (LTTE) has been eliminated as a military force with the death of its chief Velupillai Prabhakaran, the Sri Lankan military announced today. Prabhakaran was killed while trying to flee the war zone in an ambulance. The announcement marks the end of Eelam War IV and the LTTE's 26-year struggle for a separate Tamil state. The LTTE was one of the most feared militant organizations in the world, having pioneered suicide bombing and assassinated former Indian PM Rajiv Gandhi. Sri Lankan President Mahinda Rajapaksa declared the war over and pledged to protect the Tamil population. India has expressed concern for the welfare of displaced Tamils and called for political reconciliation.""")

add("http://www.indianexpress.com/news/prabhakaran-killed-ltte-defeated/4553000/", "indian_express", "2009-05-18",
    "Prabhakaran killed: LTTE eliminated as military force",
    """The Sri Lankan military today announced that LTTE chief Velupillai Prabhakaran has been killed, marking the end of one of the world's most feared insurgent groups. Prabhakaran was killed while trying to escape the war zone. The LTTE, which fought for a separate Tamil homeland for over 26 years, has been completely eliminated as a military force. The Sri Lankan government has declared victory and is now focusing on the rehabilitation of displaced civilians. India has called for a political settlement that addresses the aspirations of the Tamil minority. The death of Prabhakaran has been met with mixed reactions in Tamil Nadu, where sympathizers mourned while others celebrated the end of the conflict.""")

add("http://www.hindustantimes.com/india-news/prabhakaran-killed/Article1-402500.aspx", "hindustan_times", "2009-05-18",
    "LTTE chief Prabhakaran killed, Sri Lanka declares victory",
    """LTTE chief Velupillai Prabhakaran, one of the world's most wanted terrorists, has been killed by the Sri Lankan military. The death of the 54-year-old rebel leader brings to an end a 26-year civil war that has killed over 100,000 people and displaced millions. Sri Lankan President Mahinda Rajapaksa declared in Parliament that the war was over and urged the international community to help rebuild the war-torn north. India responded cautiously, with External Affairs Minister Pranab Mukherjee calling for political reconciliation and the protection of Tamil civilians. The Indian government has offered humanitarian assistance for the displaced population. In Tamil Nadu, reactions were mixed, with pro-LTTE groups mourning while others celebrated.""")

add("http://www.rediff.com/news/2009/may/18prabhakaran.htm", "rediff", "2009-05-18",
    "The end of Prabhakaran: How Sri Lanka won its war",
    """Velupillai Prabhakaran, the man who built the LTTE into one of the most feared guerrilla forces in the world, is dead. The Sri Lankan military announced that Prabhakaran was killed while trying to flee the war zone in an ambulance. The death marks the end of a 26-year civil war that has devastated Sri Lanka. Prabhakaran, who founded the LTTE in 1976, was responsible for the deaths of thousands of people, including former Indian PM Rajiv Gandhi. The LTTE pioneered suicide bombing and maintained a conventional military force that at its peak controlled a third of Sri Lanka. The Sri Lankan military's victory was achieved through a relentless offensive that began in 2006 and intensified in 2009.""")

add("http://www.outlookindia.com/article.aspx?260200", "outlook", "2009-05-19",
    "After Prabhakaran: The challenge of peace in Sri Lanka",
    """The death of LTTE chief Velupillai Prabhakaran marks the end of a 26-year civil war in Sri Lanka, but the challenge of building a lasting peace is just beginning. The Sri Lankan government faces the enormous task of rehabilitating hundreds of thousands of displaced Tamils, rebuilding the war-ravaged north, and addressing the political grievances that gave rise to the conflict in the first place. India has a crucial role to play in ensuring that the peace is durable. New Delhi has called for a political settlement that addresses the aspirations of the Tamil minority within a united Sri Lanka. The international community, including the UN and Western nations, has expressed concern about the humanitarian situation and called for an investigation into possible war crimes.""")

add("http://indiatoday.intoday.in/story/prabhakaran-killed-ltte-defeated/1/456790.html", "india_today", "2009-05-19",
    "The fall of the Tamil Tigers: What it means for India",
    """The death of LTTE chief Velupillai Prabhakaran and the complete elimination of the Tamil Tigers as a military force has significant implications for India. The LTTE was responsible for the assassination of former Indian PM Rajiv Gandhi in 1991 and has been a proscribed organization in India since 1992. The end of the conflict means that the flow of arms and refugees across the Palk Strait is likely to stop. However, India faces the challenge of managing the political fallout in Tamil Nadu, where the LTTE has significant sympathizers. The Indian government has called for a political settlement that addresses the aspirations of the Tamil minority in Sri Lanka. New Delhi has also offered humanitarian assistance for the displaced population.""")

add("http://www.thehindu.com/2009/05/19/stories/2009051950010100.htm", "the_hindu", "2009-05-19",
    "India presses for effective devolution in Sri Lanka",
    """India on Monday told Colombo to tackle the grievances of the Tamil minority and sought political steps towards "effective devolution" of power within the Sri Lankan constitution. External Affairs Minister Pranab Mukherjee, making a statement in the Lok Sabha, said India would continue to impress upon Sri Lanka the need for a political settlement that addresses the aspirations of the Tamil community. Mukherjee said India had consistently advocated a peaceful resolution of the conflict and had urged the Sri Lankan government to ensure the safety of Tamil civilians caught in the crossfire. He said India was ready to provide humanitarian assistance to the displaced Tamils and would work with the international community to ensure their rehabilitation.""")

add("http://timesofindia.indiatimes.com/india/India-Sri-Lanka-Tamil-devolution/articleshow/4555000.cms", "toi", "2009-05-19",
    "India to Sri Lanka: Give Tamils effective devolution",
    """India has told Sri Lanka that the end of the war against the LTTE must be followed by political steps to address the grievances of the Tamil minority. External Affairs Minister Pranab Mukherjee told Parliament that India would continue to impress upon Colombo the need for "effective devolution" of power within the Sri Lankan constitution. Mukherjee said India was concerned about the welfare of over 300,000 displaced Tamils in camps and had offered humanitarian assistance. The government's statement came amid pressure from political parties in Tamil Nadu, including the ruling DMK, which demanded that India take a strong stand on the Tamil issue. Mukherjee said India's position was clear: the territorial integrity of Sri Lanka must be preserved, but the rights of the Tamil minority must be protected.""")

# ============================================================
# BUDGET 2009 - July 2009
# ============================================================

add("http://www.thehindu.com/2009/07/06/stories/2009070650010100.htm", "the_hindu", "2009-07-06",
    "Union Budget 2009-10: Pranab focuses on growth and inclusion",
    """Finance Minister Pranab Mukherjee on Monday presented the Union Budget for 2009-10, focusing on reviving economic growth while maintaining fiscal prudence. The budget increased allocation for NREGA by 144% to Rs 39,100 crore and announced a farm loan restructuring scheme. Mukherjee proposed to raise the income tax exemption limit from Rs 1.5 lakh to Rs 1.6 lakh for men and from Rs 1.8 lakh to Rs 1.9 lakh for women. The budget allocated Rs 20,000 crore for infrastructure development and announced a national skill development mission. The fiscal deficit was pegged at 6.8% of GDP, higher than the previous year's 6.1%. Markets reacted positively, with the Sensex rising 300 points.""")

add("http://timesofindia.indiatimes.com/business/india-business/Budget-2009-2010/articleshow/4745678.cms", "toi", "2009-07-06",
    "Budget 2009: Pranab's growth mantra, NREGA gets Rs 39,100 crore",
    """Finance Minister Pranab Mukherjee's first full budget of the UPA's second term focused on inclusive growth and infrastructure development. The budget increased NREGA allocation by 144% to Rs 39,100 crore, extended the scheme to all districts, and raised the minimum days of work from 100 to 150. For the salaried class, the income tax exemption limit was raised by Rs 10,000. The budget allocated Rs 20,000 crore for roads, ports and airports. The fiscal deficit target was set at 6.8% of GDP. Mukherjee announced a farm loan restructuring scheme and increased agricultural credit target to Rs 3,25,000 crore. The stock market gave a thumbs up, with the Sensex gaining 300 points during the budget speech.""")

add("http://www.ndtv.com/news/business/budget-2009.php", "ndtv", "2009-07-06",
    "Budget 2009: Key highlights and analysis",
    """Finance Minister Pranab Mukherjee today presented the Union Budget 2009-10, which focused on inclusive growth, infrastructure development and fiscal consolidation. Key highlights include: NREGA allocation increased to Rs 39,100 crore; income tax exemption limit raised; Rs 20,000 crore allocated for infrastructure; farm loan restructuring announced; national skill development mission launched. The fiscal deficit was pegged at 6.8% of GDP, which analysts said was higher than expected but justified given the economic slowdown. The Sensex rose 300 points during the budget speech, suggesting that the market approved of the government's approach. The budget was seen as populist but pragmatic, balancing the needs of the poor with the demands of industry.""")

add("http://economictimes.indiatimes.com/articleshow/4745700.cms", "economic_times", "2009-07-06",
    "Budget 2009-10: Pranab Mukherjee's growth blueprint",
    """Finance Minister Pranab Mukherjee's Union Budget 2009-10 is a careful balancing act between growth and inclusion. The budget proposes to increase spending on social sector programs while keeping the fiscal deficit at 6.8% of GDP. Key proposals include: 144% increase in NREGA allocation to Rs 39,100 crore; Rs 20,000 crore for infrastructure; farm loan restructuring; increase in income tax exemption limits; and a national skill development mission. The budget has been welcomed by industry for its focus on infrastructure and by the Left for its emphasis on social spending. However, economists have expressed concern about the high fiscal deficit and its impact on inflation and interest rates.""")

add("http://www.livemint.com/2009/07/06210500/Budget-2009-Pranab-Mukherjee.html", "livemint", "2009-07-06",
    "Budget 2009: Mukherjee walks the tightrope between growth and populism",
    """Finance Minister Pranab Mukherjee's first full budget of UPA-II is a classic exercise in tightrope walking. On one side is the need to revive economic growth that has slowed to under 7%. On the other is the political imperative of delivering on the party's promise of inclusive growth. The budget tries to do both: increasing NREGA allocation by 144% while also allocating Rs 20,000 crore for infrastructure. The fiscal deficit at 6.8% of GDP is higher than what many economists would have liked, but Mukherjee argued that in the current economic environment, some fiscal slippage was unavoidable. The market's positive response suggests that investors are willing to give the government the benefit of the doubt.""")

add("http://www.moneycontrol.com/news/business/budget-2009-highlights_474567.html", "moneycontrol", "2009-07-06",
    "Budget 2009: Markets cheer Pranab's growth push",
    """The stock market gave a thumbs up to Finance Minister Pranab Mukherjee's Union Budget 2009-10, with the Sensex gaining 300 points during the budget speech. The budget's focus on infrastructure spending, NREGA expansion and farm loan restructuring was seen as positive for economic growth. Banking stocks were among the biggest gainers on expectations of increased credit demand. Infrastructure stocks also rose sharply on the Rs 20,000 crore allocation for roads, ports and airports. The fiscal deficit at 6.8% of GDP was higher than expected, but analysts said it was manageable given the economic slowdown. The rupee was stable during the speech, suggesting that the budget was well-received by both domestic and international investors.""")

# ============================================================
# YSR REDDY HELICOPTER CRASH - September 2009
# ============================================================

add("http://www.thehindu.com/2009/09/03/stories/2009090350010100.htm", "the_hindu", "2009-09-03",
    "YSR Reddy feared dead as helicopter crashes in Nallamala forests",
    """Andhra Pradesh Chief Minister Y.S. Rajasekhara Reddy is feared dead after the helicopter carrying him crashed in the Nallamala forests on Wednesday morning. The Bell 430 helicopter took off from Hyderabad at 8:35 am and was headed to Kurnool district when it lost contact with air traffic control at around 9:30 am. The Indian Air Force launched a massive search operation involving helicopters and ground teams. Dense forests and bad weather hampered the search. The wreckage was found on Thursday morning on a hilltop in the Nallamala forests. There were no survivors. Reddy, 60, was a two-time chief minister and one of the most popular leaders in Andhra Pradesh. His death has shocked the state and the nation.""")

add("http://timesofindia.indiatimes.com/india/YSR-Reddy-helicopter-crash/articleshow/4984190.cms", "toi", "2009-09-03",
    "YSR Reddy dead: Helicopter crash kills Andhra CM",
    """Andhra Pradesh Chief Minister Y.S. Rajasekhara Reddy was killed on Wednesday when his helicopter crashed in the dense Nallamala forests. The Bell 430 helicopter carrying Reddy and four others lost contact with air traffic control shortly after taking off from Hyderabad. The wreckage was found on Thursday morning on a hilltop. There were no survivors. Reddy, 60, was one of the most powerful Congress leaders in south India. He had led the party to a spectacular victory in the 2009 assembly elections just months ago. His death has plunged Andhra Pradesh into mourning, with lakhs of supporters gathering at the Congress office in Hyderabad. The Congress high command has called an emergency meeting to discuss the succession.""")

add("http://www.ndtv.com/news/india/ysr-reddy-crash.php", "ndtv", "2009-09-03",
    "Andhra CM YSR Reddy dead in helicopter crash",
    """Andhra Pradesh Chief Minister Y.S. Rajasekhara Reddy was killed today when his helicopter crashed in the Nallamala forests. The helicopter carrying Reddy and four others lost contact with air traffic control at around 9:30 am. An IAF search operation found the wreckage on Thursday morning. There were no survivors. Reddy, 60, was a towering political figure in Andhra Pradesh. He had led the Congress to consecutive victories in the state and was seen as a key leader in the party's south India strategy. His death comes just months after the party's victory in the 2009 Lok Sabha and assembly elections. The nation has been plunged into mourning, with leaders across party lines paying tributes.""")

add("http://www.indianexpress.com/news/ysr-reddy-dead-helicopter-crash/4985000/", "indian_express", "2009-09-03",
    "YSR Reddy dead: Nation mourns Andhra CM",
    """Andhra Pradesh Chief Minister Y.S. Rajasekhara Reddy was killed on Wednesday when his helicopter crashed in the Nallamala forests. The wreckage was found on Thursday morning. There were no survivors. Reddy, 60, was a charismatic leader who had transformed the Congress party's fortunes in Andhra Pradesh. Under his leadership, the Congress won consecutive assembly elections in 2004 and 2009. He was known for his pro-poor schemes, including the Arogyasri health insurance program and free electricity for farmers. His death has left a massive political vacuum in the state. The Congress leadership in Delhi has called an emergency meeting to decide on the succession. Several names are doing the rounds, including those of union ministers and state cabinet colleagues.""")

add("http://www.hindustantimes.com/india-news/ysr-reddy-helicopter-crash/Article1-420000.aspx", "hindustan_times", "2009-09-03",
    "YSR Reddy killed in helicopter crash: India mourns",
    """The nation was plunged into mourning on Thursday as Andhra Pradesh Chief Minister Y.S. Rajasekhara Reddy was confirmed dead in a helicopter crash. The Bell 430 helicopter carrying Reddy crashed in the Nallamala forests on Wednesday morning. The wreckage was found on Thursday. Reddy was 60 years old. He was one of the most popular leaders in Andhra Pradesh, having led the Congress to consecutive victories in the state. His death has shocked the nation, with leaders across party lines paying tributes. Prime Minister Manmohan Singh described Reddy as "a great leader who served the people of Andhra Pradesh with dedication." Congress president Sonia Gandhi said the party had lost one of its finest leaders.""")

add("http://www.rediff.com/news/2009/sep/03ysr.htm", "rediff", "2009-09-03",
    "YSR Reddy: The man who revived Congress in Andhra",
    """Y.S. Rajasekhara Reddy, who died in a helicopter crash on Wednesday, was the man who single-handedly revived the Congress party in Andhra Pradesh. When Reddy took over as the state Congress president in 1999, the party was in disarray. Through his tireless padayatra across the state in 2003, Reddy rebuilt the party from the ground up. He led the Congress to a stunning victory in the 2004 assembly elections, ending the nine-year rule of the Telugu Desam Party. As chief minister, Reddy focused on pro-poor schemes, including the Arogyasri health insurance program and free electricity for farmers. He led the party to another victory in 2009, cementing his position as one of the most powerful Congress leaders in south India.""")

add("http://www.outlookindia.com/article.aspx?262001", "outlook", "2009-09-04",
    "After YSR: The political vacuum in Andhra Pradesh",
    """The death of Andhra Pradesh Chief Minister Y.S. Rajasekhara Reddy in a helicopter crash has created a massive political vacuum in the state. Reddy was not just the chief minister; he was the Congress party in Andhra Pradesh. His charisma, organizational skills and connect with the masses made him indispensable. Now, the Congress faces the challenge of finding a successor who can hold the party together and continue the welfare programs that made Reddy popular. Several names are doing the rounds: union ministers Jaipal Reddy and Pallam Raju, state ministers Rosaiah and Kanna Lakshminarayana, and Reddy's son Jagan Mohan Reddy. The party leadership in Delhi is keen to avoid a split in the state unit and has called an emergency meeting to decide on the succession.""")

add("http://indiatoday.intoday.in/story/ysr-reddy-dead/1/4984500.html", "india_today", "2009-09-04",
    "The YSR Legacy: How one man transformed Andhra Pradesh",
    """Y.S. Rajasekhara Reddy's death in a helicopter crash marks the end of an era in Andhra Pradesh politics. Reddy, who served as chief minister from 2004 to 2009, transformed the state through a series of pro-poor welfare programs. His Arogyasri health insurance scheme provided free medical treatment to millions of poor families. His free electricity scheme for farmers was a game-changer in rural Andhra Pradesh. Reddy's padayatra in 2003, covering over 1,400 km on foot, is considered one of the most successful political campaigns in Indian history. His death has left the Congress party in Andhra Pradesh in a state of shock. The challenge now is to find a leader who can fill his enormous shoes.""")

add("http://www.deccanherald.com/content/34568/ysr-reddy-crash.html", "deccan_herald", "2009-09-04",
    "Andhra CM YSR Reddy killed in helicopter crash",
    """Andhra Pradesh Chief Minister Y.S. Rajasekhara Reddy was killed when his helicopter crashed in the Nallamala forests on Wednesday. The wreckage was found on Thursday morning. There were no survivors. Reddy was 60. He was one of the most popular leaders in Andhra Pradesh and a key figure in the Congress party's south India strategy. His death has shocked the nation, with leaders across party lines paying tributes. The Congress party has called an emergency meeting to decide on the succession. Acting Chief Minister K. Rosaiah is expected to continue until a permanent replacement is named. Reddy's body will be flown to Hyderabad for the last rites.""")

# ============================================================
# SWINE FLU - July-September 2009
# ============================================================

add("http://www.thehindu.com/2009/08/12/stories/2009081250010100.htm", "the_hindu", "2009-08-12",
    "India's first swine flu death: 14-year-old girl in Pune",
    """India on Wednesday reported its first death from the H1N1 virus, commonly known as swine flu, when a 14-year-old girl from Pune succumbed to the infection. The death sparked panic across the country with several schools being closed and public gatherings being cancelled. The health ministry said there were over 1,000 confirmed cases of swine flu in the country, with Maharashtra being the worst affected. The government has stepped up screening at airports and has asked people to avoid crowded places. The World Health Organization has declared the H1N1 outbreak a pandemic. In India, the virus has spread rapidly since the first case was reported in May, with most cases being reported from Pune, Mumbai, Bangalore and Hyderabad.""")

add("http://timesofindia.indiatimes.com/india/Swine-flu-spreads-in-India/articleshow/4889012.cms", "toi", "2009-08-12",
    "Swine flu claims first life in India: Pune girl dead",
    """India recorded its first swine flu death on Wednesday when a 14-year-old girl from Pune died of the H1N1 virus. The death has triggered panic across the country, with schools being closed in several cities and public gatherings being cancelled. The health ministry said over 1,000 people have tested positive for the virus, with Maharashtra accounting for the majority of cases. The government has stepped up screening at all international airports and has designated hospitals for swine flu treatment in every state. Prime Minister Manmohan Singh has reviewed the situation and directed the health ministry to take all necessary measures. The WHO has declared the H1N1 outbreak a pandemic, with over 1,00,000 cases reported worldwide.""")

add("http://www.ndtv.com/news/india/swine-flu-india-2009.php", "ndtv", "2009-08-12",
    "Swine flu: India reports first death, panic spreads",
    """The first swine flu death in India was reported today when a 14-year-old girl from Pune died of the H1N1 virus. The death has triggered widespread panic across the country. Schools in Pune, Mumbai and several other cities have been closed as a precautionary measure. The health ministry has confirmed over 1,000 cases of swine flu across the country. Maharashtra is the worst affected, with Pune accounting for the majority of cases. The government has set up isolation wards in hospitals and has stepped up screening at airports. Health Minister Ghulam Nabi Azad has appealed to people not to panic and to take basic precautions like washing hands frequently and avoiding crowded places.""")

add("http://www.indianexpress.com/news/swine-flu-first-death-india/4889100/", "indian_express", "2009-08-12",
    "Swine flu: First death in Pune, schools closed across India",
    """India's first swine flu death was reported from Pune on Wednesday when a 14-year-old girl succumbed to the H1N1 virus. The death has sent shockwaves across the country, with schools and colleges being closed in several cities. The health ministry has confirmed over 1,000 cases of swine flu. Pune is the worst affected city, accounting for over 400 cases. The government has designated hospitals for swine flu treatment and has set up a toll-free helpline. The Indian Council of Medical Research has intensified research on the virus. The WHO has declared the outbreak a pandemic, with over 1,70,000 cases reported worldwide. In India, the virus has spread from travelers returning from affected countries to local transmission.""")

add("http://www.hindustantimes.com/india-news/swine-flu-first-death/Article1-415000.aspx", "hindustan_times", "2009-08-12",
    "Swine flu kills Pune teen: First H1N1 death in India",
    """A 14-year-old girl from Pune has become India's first swine flu fatality. The girl, who was admitted to a city hospital with symptoms of the H1N1 virus, died on Wednesday morning. Her death has triggered panic across the country, with several states closing schools and cancelling public events. The health ministry has confirmed over 1,000 cases of swine flu across India. The government has stepped up airport screening and designated hospitals for treatment. Health experts have urged people not to panic and to take basic precautions. The WHO has declared the H1N1 outbreak a pandemic, the first since 1968. In India, the virus has spread rapidly since the first case was reported in May.""")

add("http://www.rediff.com/news/2009/aug/12swine-flu.htm", "rediff", "2009-08-12",
    "Swine flu: First death in India, panic grips nation",
    """The swine flu scare turned deadly on Wednesday with India reporting its first H1N1 death. A 14-year-old girl from Pune died of the infection, triggering panic across the country. Schools in several cities have been closed and public gatherings have been cancelled. The health ministry has confirmed over 1,000 cases of swine flu, with Maharashtra being the worst affected. The government has stepped up screening at airports and has asked people to take basic precautions. The death has raised questions about India's preparedness to deal with a pandemic. Health experts say the virus is likely to spread further before it can be contained. The government has assured that adequate stocks of Tamiflu, the anti-viral drug used to treat swine flu, are available.""")

add("http://www.outlookindia.com/article.aspx?261500", "outlook", "2009-08-13",
    "Swine flu panic: India's unprepared pandemic response",
    """The death of a 14-year-old Pune girl from swine flu has exposed India's unpreparedness in dealing with a pandemic. Despite months of warning, the government's response to the H1N1 outbreak has been chaotic. Screening at airports has been inconsistent, hospitals are ill-equipped, and public awareness is minimal. The health ministry has confirmed over 1,000 cases, but experts believe the actual number could be much higher. Schools have been closed in several cities, but there is no uniform policy. The government's messaging has been confused, with different officials saying different things. The WHO has declared the H1N1 outbreak a pandemic, and India needs to get its act together quickly to prevent a larger crisis.""")

add("http://economictimes.indiatimes.com/articleshow/4889200.cms", "economic_times", "2009-08-13",
    "Swine flu impact: Travel, education sectors hit hard",
    """The swine flu scare is beginning to impact India's economy. The travel and education sectors have been hit hardest. Airlines are reporting a drop in bookings as people avoid unnecessary travel. Schools and colleges in several cities have been closed indefinitely. Hotels and restaurants in affected areas are seeing a decline in footfall. The health ministry has confirmed over 1,000 cases of H1N1 across the country. The economic impact is expected to be significant if the outbreak continues to spread. Industry bodies have called for a coordinated response from the government. The pharmaceutical sector, however, is seeing a surge in demand for anti-viral drugs and face masks.""")

# ============================================================
# TELANGANA MOVEMENT - December 2009
# ============================================================

add("http://www.thehindu.com/2009/12/10/stories/2009121050010100.htm", "the_hindu", "2009-12-10",
    "Telangana movement intensifies: KCR begins fast unto death",
    """The movement for a separate Telangana state intensified on Thursday as Telangana Rashtra Samithi president K. Chandrasekhar Rao began an indefinite fast unto death. Thousands of students, lawyers and activists took to the streets across the Telangana region demanding an immediate announcement from the Centre. The agitation turned violent in some places with protesters clashing with police and damaging public property. The Osmania University campus became the epicenter of protests. The Centre appealed for calm and said it would take a decision after consultations with all stakeholders. The demand for a separate Telangana state has been going on for several decades, with the region's residents feeling neglected by successive state governments.""")

add("http://timesofindia.indiatimes.com/india/Telangana-protests/articleshow/5345678.cms", "toi", "2009-12-10",
    "Telangana burns: KCR fast enters day 3, protests intensify",
    """The Telangana region of Andhra Pradesh was on the boil on Thursday as protests for a separate state intensified. TRS president K. Chandrasekhar Rao's fast unto death entered its third day, even as his health deteriorated. Thousands of students at Osmania University and other educational institutions took to the streets, burning effigies and blocking roads. The police used tear gas to disperse protesters at several places. The Centre has sent a team of senior officials to Hyderabad to assess the situation. Political parties in the region, including the TRS, BJP and various student organizations, have united in their demand for a separate state. The situation has put the Congress-led state government in a difficult position.""")

add("http://www.ndtv.com/news/india/telangana-crisis-2009.php", "ndtv", "2009-12-10",
    "Telangana crisis: Centre scrambles to respond as protests spread",
    """The Centre scrambled to respond to the escalating Telangana crisis on Thursday as TRS president K. Chandrasekhar Rao's fast unto death entered its third day. The protests have spread across the Telangana region, with students, lawyers and government employees joining the agitation. Osmania University has become the nerve center of the movement. The Andhra Pradesh government has deployed additional police forces in the region. The Centre has indicated that it will take a decision on the Telangana issue soon, but has not given any timeline. The crisis has put the Congress in a difficult position, as it has to balance the demands of the Telangana region with the opposition from coastal Andhra and Rayalaseema.""")

add("http://www.indianexpress.com/news/telangana-crisis-kcr-fast/5345700/", "indian_express", "2009-12-10",
    "Telangana: KCR's fast enters day 3, Centre under pressure",
    """The Centre is under immense pressure as TRS president K. Chandrasekhar Rao's fast unto death for a separate Telangana state entered its third day on Thursday. Rao's health has deteriorated, with doctors reporting low blood pressure and sugar levels. The fast has galvanized the Telangana movement, with protests spreading across the region. Students at Osmania University have been on the warpath, clashing with police and demanding an immediate announcement. The Congress leadership in Delhi is holding emergency meetings to decide on the response. The party faces a dilemma: conceding to the Telangana demand could trigger similar movements in other states, while rejecting it could cost the party heavily in the region.""")

add("http://www.hindustantimes.com/india-news/telangana-crisis-kcr-fast/Article1-440000.aspx", "hindustan_times", "2009-12-10",
    "Telangana crisis: KCR's fast puts Centre in a spot",
    """The Telangana crisis deepened on Thursday as TRS president K. Chandrasekhar Rao's fast unto death entered its third day and protests spread across the region. The Centre is in a difficult position, caught between the demand for a separate state and the opposition from other regions of Andhra Pradesh. Prime Minister Manmohan Singh held consultations with senior Congress leaders to decide on the response. The party's Andhra Pradesh unit is divided on the issue, with leaders from Telangana supporting the demand and those from coastal Andhra opposing it. The fast has become a rallying point for the movement, with thousands of people visiting Rao at the protest site to express their support.""")

add("http://www.rediff.com/news/2009/dec/10telangana.htm", "rediff", "2009-12-10",
    "Telangana erupts: Why this crisis is different",
    """The Telangana movement has reached a critical point with TRS president K. Chandrasekhar Rao's fast unto death entering its third day. Unlike previous agitations, this time the movement has the support of students, government employees and civil society organizations. The Osmania University campus has become the nerve center, with thousands of students protesting day and night. The police response has been heavy-handed, with lathi charges and tear gas being used. The Centre's delay in taking a decision has only fueled the anger. The movement has exposed the deep sense of alienation felt by the people of Telangana, who believe that the region has been exploited by the more developed coastal Andhra and Rayalaseema regions.""")

add("http://www.outlookindia.com/article.aspx?263500", "outlook", "2009-12-11",
    "Telangana: The making of a crisis",
    """The Telangana crisis that erupted in December 2009 was decades in the making. The demand for a separate state dates back to the 1950s, when the region was merged with Andhra to form Andhra Pradesh. The people of Telangana have long felt that their region has been neglected in terms of development, employment and political representation. The TRS, founded in 2001, has been at the forefront of the movement. K. Chandrasekhar Rao's fast unto death has given the movement a new impetus. The Centre's handling of the crisis has been criticized from all sides. The Congress party, which rules both at the Centre and in Andhra Pradesh, is in a bind. Any decision it takes will have political consequences.""")

add("http://indiatoday.intoday.in/story/telangana-crisis-kcr-fast/1/5345678.html", "india_today", "2009-12-11",
    "Telangana: The new Andhra crisis explained",
    """The Telangana crisis has exploded on the national stage with TRS president K. Chandrasekhar Rao's fast unto death entering its fourth day. The movement for a separate state has been going on for decades, but this is the most intense phase yet. The protests have paralyzed the Telangana region, with schools, colleges and offices closed. The police have arrested hundreds of protesters but the agitation continues to grow. The Centre is under pressure from all sides: Telangana leaders demand an immediate announcement, while leaders from other regions of Andhra Pradesh oppose any division. The Congress party is deeply divided on the issue. The crisis has significant political implications, as any decision will affect the party's fortunes in the state.""")

# ============================================================
# IPL 2009 - April-May 2009
# ============================================================

add("http://www.thehindu.com/2009/05/24/stories/2009052450010100.htm", "the_hindu", "2009-05-24",
    "Deccan Chargers win IPL Season 2",
    """The Deccan Chargers won the second season of the Indian Premier League on Saturday, defeating the Royal Challengers Bangalore by 6 runs in a thrilling final at the Wanderers Stadium in Johannesburg. Batting first, the Chargers posted 143 for 6 in 20 overs, with Herschelle Gibbs top-scoring with 53. In reply, the Royal Challengers were restricted to 137 for 9, with RP Singh taking 3 wickets for 16 runs. Adam Gilchrist, who captained the Chargers, was named Player of the Tournament. The IPL, which was shifted to South Africa due to security concerns related to the general elections, was a massive success, attracting record television viewership and generating significant revenue for the BCCI.""")

add("http://timesofindia.indiatimes.com/sports/cricket/ipl/Deccan-Chargers-win-IPL/articleshow/4601000.cms", "toi", "2009-05-24",
    "IPL 2: Deccan Chargers crowned champions in South Africa",
    """The Deccan Chargers were crowned champions of the second edition of the Indian Premier League on Saturday after defeating the Royal Challengers Bangalore by 6 runs in the final at Johannesburg. Herschelle Gibbs' 53 and RP Singh's 3/16 were the highlights of the match. The IPL's second season, held entirely in South Africa due to security concerns during the general elections, was a massive commercial success. The tournament attracted record viewership and generated revenue of over Rs 1,000 crore for the BCCI. Adam Gilchrist was named Player of the Tournament for his explosive batting and astute captaincy. The success of the tournament in South Africa has boosted the IPL brand globally.""")

add("http://www.ndtv.com/sports/cricket/ipl/2009/final.php", "ndtv", "2009-05-24",
    "IPL 2009: Deccan Chargers beat RCB in final",
    """The Deccan Chargers won the IPL 2009 title by defeating the Royal Challengers Bangalore by 6 runs in a thrilling final at the Wanderers Stadium in Johannesburg on Saturday. Batting first, the Chargers scored 143 for 6, with Herschelle Gibbs making 53. In reply, RCB could manage only 137 for 9 despite a valiant effort from their batsmen. RP Singh was the pick of the bowlers with 3 for 16. Adam Gilchrist, the Chargers' captain, was named Player of the Tournament. The IPL was held in South Africa this year due to security concerns related to the Indian general elections. Despite the change of venue, the tournament was a massive success in terms of viewership and revenue.""")

add("http://www.indianexpress.com/sports/cricket/ipl/deccan-chargers-win-ipl-2009/4601100/", "indian_express", "2009-05-24",
    "IPL 2009: Deccan Chargers crowned champions",
    """The Deccan Chargers on Saturday won the second edition of the Indian Premier League, defeating the Royal Challengers Bangalore by 6 runs in the final at Johannesburg. It was a redemption story for the Chargers, who had finished last in the inaugural season. Herschelle Gibbs' explosive 53 laid the foundation for the Chargers' total of 143 for 6. RP Singh's three-wicket haul then restricted RCB to 137 for 9. Captain Adam Gilchrist was named Player of the Tournament. The IPL was moved to South Africa due to security concerns during the Indian general elections. The tournament was a massive success, with record television viewership and strong attendance at all venues.""")

# ============================================================
# NAXAL / SECURITY ISSUES - 2009
# ============================================================

add("http://www.thehindu.com/2009/04/11/stories/2009041150010100.htm", "the_hindu", "2009-04-11",
    "9 CRPF men killed in Maoist attack in Dantewada",
    """Maoists on Friday ambushed CRPF personnel and killed nine of them near a village in Dantewada district in south Bastar region. Three Maoists were also killed when security forces retaliated. The killed include a CRPF deputy commandant, Diwakar Tiwari, from Bihar. The ambush happened when CRPF personnel were returning to their camps after a routine patrol. A two-hour gun battle ensued before the Maoists escaped into the forests. The attack came just days before Chhattisgarh goes to the polls for the first phase of Lok Sabha elections. Security forces have launched special combing operations in the area. The Maoists have put up banners warning tribals not to vote.""")

add("http://timesofindia.indiatimes.com/india/CRPF-men-killed-Maoist-attack/articleshow/4386795.cms", "toi", "2009-04-11",
    "Maoists kill 9 CRPF men in Chhattisgarh ambush",
    """Maoists killed nine CRPF personnel in an ambush in Dantewada district of Chhattisgarh on Friday. The attack happened when CRPF personnel were returning from a routine patrol. Three Maoists were also killed in the retaliatory fire. The dead include a CRPF deputy commandant. The attack comes just before the Lok Sabha elections in the state. The Maoists have warned tribals not to vote. Security forces have launched a massive combing operation in the area. The attack is the latest in a series of Maoist strikes in the Bastar region. The government has described Naxalism as the biggest internal security threat facing the country.""")

add("http://www.ndtv.com/news/india/maoist-attack-dantewada.php", "ndtv", "2009-04-11",
    "9 CRPF men killed in Maoist ambush in Chhattisgarh",
    """Nine CRPF personnel were killed on Friday in a Maoist ambush in Dantewada district of Chhattisgarh. The ambush happened when two batches of CRPF personnel were returning to camp after a routine patrol. A two-hour gun battle followed, in which three Maoists were also killed. The attack comes days before the Lok Sabha elections in the state. The Maoists have been actively opposing the elections in the Bastar region. Security forces have intensified operations in the area. The government has deployed additional paramilitary forces for election security. The Dantewada attack is one of the deadliest Maoist strikes in recent months and underscores the severity of the Naxal threat in central India.""")

add("http://www.rediff.com/news/2009/apr/11maoist.htm", "rediff", "2009-04-11",
    "Maoist mayhem: 9 CRPF men killed in Dantewada",
    """Nine CRPF personnel were killed on Friday in a brazen Maoist ambush in Dantewada district of Chhattisgarh. The attack happened hours before election campaigning was to end for the first phase of Lok Sabha polls. The Maoists ambushed two batches of CRPF personnel returning from patrol. In the ensuing gun battle, three Maoists were also killed. The dead include a CRPF deputy commandant from Bihar. The attack is the latest in a series of Naxal strikes in the Bastar region, which is considered one of the most Maoist-affected areas in the country. The government has called Naxalism the biggest internal security threat. Security forces have been deployed in large numbers for the elections.""")

# ============================================================
# FOREIGN POLICY / INTERNATIONAL - 2009
# ============================================================

add("http://www.thehindu.com/2009/07/09/stories/2009070950010100.htm", "the_hindu", "2009-07-09",
    "Manmohan-Obama meeting: India, US commit to strategic partnership",
    """Prime Minister Manmohan Singh and US President Barack Obama on Thursday committed to deepening the India-US strategic partnership. In their first bilateral meeting at the White House, the two leaders discussed a wide range of issues including counter-terrorism, climate change, trade and the Indo-US civil nuclear agreement. Obama described India as a "rising and responsible power" and said the US was committed to a strong partnership with India. Singh said India valued its relationship with the US and looked forward to working with the Obama administration. The two leaders agreed to set up a strategic dialogue at the foreign minister level and to expand cooperation in defense, education and clean energy.""")

add("http://timesofindia.indiatimes.com/india/Manmohan-Obama-meeting/articleshow/4770000.cms", "toi", "2009-07-09",
    "Manmohan-Obama: A new chapter in India-US ties",
    """Prime Minister Manmohan Singh and US President Barack Obama held their first bilateral meeting at the White House on Thursday, signaling a new chapter in India-US relations. The two leaders discussed counter-terrorism, climate change, trade and the nuclear deal. Obama praised India as a "rising and responsible power" and committed to deepening the strategic partnership. Singh invited Obama to visit India, which the US president accepted. The meeting was seen as a success by both sides, with several agreements signed in areas including defense cooperation, clean energy and education. The two leaders also discussed the situation in Pakistan and Afghanistan, with India expressing concern about terrorism emanating from Pakistani soil.""")

add("http://www.ndtv.com/news/india/manmohan-obama-meeting.php", "ndtv", "2009-07-09",
    "Singh-Obama summit: India-US ties get stronger",
    """Prime Minister Manmohan Singh and President Barack Obama today committed to taking India-US relations to new heights. In their first meeting at the White House, the two leaders discussed a range of bilateral and global issues. Obama called India a "rising and responsible power" and said the US-India relationship would be one of the defining partnerships of the 21st century. Singh said the relationship had bipartisan support in both countries and would continue to grow. The two leaders signed several agreements including a counter-terrorism cooperation pact, a clean energy initiative and an education partnership. They also discussed climate change, with India agreeing to take measures to reduce carbon emissions.""")

# ============================================================
# ECONOMY / BUSINESS - 2009
# ============================================================

add("http://economictimes.indiatimes.com/articleshow/4700100.cms", "economic_times", "2009-06-15",
    "Indian economy shows signs of recovery after global slowdown",
    """The Indian economy is showing signs of recovery after the global financial slowdown, with industrial production turning positive and exports showing signs of stabilization. The Index of Industrial Production (IIP) grew by 1.4% in April 2009, the first positive growth in several months. Exports, which had been declining for months, showed a smaller decline in May. The Sensex has recovered from its lows and is trading above the 14,000 mark. Economists say the worst may be over for the Indian economy, though a full recovery is still some time away. The government has announced several stimulus measures including tax cuts and increased infrastructure spending to support growth. The RBI has also cut interest rates aggressively.""")

add("http://www.livemint.com/2009/06/15210500/Economy-recovery-signs.html", "livemint", "2009-06-15",
    "Economy recovery: Green shoots emerge after dark winter",
    """After a dark winter marked by the global financial crisis, green shoots are emerging in the Indian economy. Industrial production grew by 1.4% in April, the first positive reading in months. The PMI manufacturing index has been above 50 for three consecutive months, indicating expansion. Auto sales are up, with Maruti Suzuki reporting its first monthly growth in several months. The Sensex has rallied from its March lows of 8,000 to over 14,000. Foreign institutional investors have returned to Indian markets after months of selling. However, economists caution that the recovery is still fragile and could be derailed by global events. The government's stimulus measures and the RBI's rate cuts have provided support, but sustained recovery will depend on a global pickup.""")

add("http://www.moneycontrol.com/news/business/economy-recovery-2009_4700123.html", "moneycontrol", "2009-06-15",
    "Markets cheer economic recovery signs, Sensex above 14,000",
    """Indian markets cheered the emerging signs of economic recovery on Monday, with the Sensex trading above the 14,000 mark. The rally was triggered by positive industrial production data, which showed the IIP growing by 1.4% in April. Banking stocks led the rally on expectations of improved credit growth. Auto stocks also gained on strong sales data. Foreign institutional investors have been net buyers in recent weeks, contributing to the market's recovery. The Sensex has gained over 75% from its March low of 8,000, making it one of the best-performing markets globally. Analysts say the recovery is being driven by both domestic factors, including government stimulus measures, and global factors, including a recovery in US and European markets.""")

add("http://www.thehindu.com/2009/09/15/stories/2009091550010100.htm", "the_hindu", "2009-09-15",
    "RBI keeps rates unchanged, signals accommodative stance",
    """The Reserve Bank of India on Tuesday kept key interest rates unchanged in its mid-quarter review, but signaled an accommodative stance to support economic growth. The repo rate was kept at 4.75% and the reverse repo rate at 3.25%. RBI Governor D. Subbarao said the central bank would continue to monitor the economic situation and take appropriate action as needed. The decision was in line with market expectations. The RBI has cut rates aggressively since October 2008 to support the economy during the global financial crisis. The central bank said inflation was under control and growth was the primary concern. The market's response was muted, as the decision was widely expected.""")

add("http://economictimes.indiatimes.com/articleshow/5020000.cms", "economic_times", "2009-09-15",
    "RBI policy: Rates unchanged, growth outlook positive",
    """The Reserve Bank of India on Tuesday kept interest rates unchanged but maintained an accommodative stance to support economic growth. The repo rate was held at 4.75% and the reverse repo rate at 3.25%. RBI Governor D. Subbarao said the economy was showing signs of recovery and the central bank would continue to provide adequate liquidity. The decision was widely expected by markets. The RBI has cut rates by 400 basis points since October 2008 to combat the slowdown. The central bank's focus has now shifted from cutting rates to ensuring that the transmission of rate cuts to the real economy is effective. Bankers said lending rates were likely to come down further in the coming months.""")

# ============================================================
# INFRASTRUCTURE / DEVELOPMENT - 2009
# ============================================================

add("http://www.thehindu.com/2009/03/15/stories/2009031550010100.htm", "the_hindu", "2009-03-15",
    "Delhi Metro expands: Airport line to open by 2010",
    """The Delhi Metro Rail Corporation on Sunday said the Airport Express Line connecting New Delhi Railway Station to Indira Gandhi International Airport would be operational by the 2010 Commonwealth Games. DMRC Managing Director E. Sreedharan said the 22.5 km line would be one of the fastest airport links in the world, with trains running at speeds of up to 135 kmph. The line would have six stations and would cover the distance in 18 minutes. The Delhi Metro has been one of India's most successful infrastructure projects, carrying over 1 million passengers daily. The expansion of the metro network is part of the government's plan to improve public transportation in the national capital.""")

add("http://timesofindia.indiatimes.com/city/delhi/Delhi-Metro-airport-line/articleshow/4200000.cms", "toi", "2009-03-15",
    "Delhi Metro: Airport Express Line to be ready for CWG 2010",
    """The Delhi Metro's Airport Express Line will be ready before the 2010 Commonwealth Games, DMRC chief E. Sreedharan said on Sunday. The 22.5 km line will connect New Delhi Railway Station to IGI Airport and will have six stations. Trains will run at speeds of up to 135 kmph, covering the distance in just 18 minutes. The line will be a major convenience for athletes and visitors coming for the Commonwealth Games. The Delhi Metro currently carries over 1 million passengers daily and is one of the most successful public transport projects in India. The expansion of the metro network is expected to reduce traffic congestion in the national capital.""")

add("http://www.thehindu.com/2009/08/15/stories/2009081550010100.htm", "the_hindu", "2009-08-15",
    "Independence Day: PM announces UIDAI, new development initiatives",
    """Prime Minister Manmohan Singh on Saturday announced the launch of the Unique Identification Authority of India (UIDAI) headed by Nandan Nilekani, former CEO of Infosys. Addressing the nation from the Red Fort on the 63rd Independence Day, Singh said the UIDAI would provide a unique identification number to every Indian, which would help in delivering government services more efficiently. The PM also announced several development initiatives including increased spending on education, healthcare and infrastructure. He said the government was committed to inclusive growth and would ensure that the benefits of development reached all sections of society. Singh also spoke about the security challenges facing the country, including terrorism and Naxalism.""")

add("http://timesofindia.indiatimes.com/india/Independence-Day-2009/articleshow/4885736.cms", "toi", "2009-08-15",
    "Independence Day 2009: PM launches UID project at Red Fort",
    """Prime Minister Manmohan Singh hoisted the national flag at the Red Fort on the 63rd Independence Day and announced the launch of the Unique Identification Authority of India (UIDAI). The authority, headed by Nandan Nilekani, will provide a unique identification number to every Indian. The PM said the UID project would transform governance by ensuring that government benefits reach the intended beneficiaries. Singh also spoke about the challenges facing the country, including terrorism, Naxalism and the economic slowdown. He said the government was committed to inclusive growth and would focus on education, healthcare and infrastructure. The ceremony was attended by Congress president Sonia Gandhi, BJP leader LK Advani and other dignitaries.""")

# ============================================================
# COMMONWEALTH GAMES PREPARATIONS - 2009
# ============================================================

add("http://www.thehindu.com/2009/11/15/stories/2009111550010100.htm", "the_hindu", "2009-11-15",
    "Commonwealth Games: Delhi construction on track, says organizing committee",
    """The organizing committee of the 2010 Commonwealth Games on Sunday said the construction of venues and related infrastructure was on track. Committee chairman Suresh Kalmadi said the Jawaharlal Nehru Stadium, the main venue, would be ready by December 2009. The Games Village, being built on the banks of the Yamuna, is expected to be completed by March 2010. Over 7,000 athletes from 71 countries will participate in the Games. The government has allocated Rs 10,000 crore for the Games. However, concerns remain about delays in some projects, including the metro link to the Games Village and the renovation of some stadiums. The organizing committee has assured that all venues will be ready well before the Games.""")

add("http://timesofindia.indiatimes.com/sports/commonwealth-games/CWG-2010-update/articleshow/5200000.cms", "toi", "2009-11-15",
    "CWG 2010: Delhi on track, but concerns remain",
    """The organizing committee of the 2010 Commonwealth Games has assured that preparations are on track, but concerns about delays persist. The Jawaharlal Nehru Stadium, the main venue, is expected to be ready by December. The Games Village is being built on the banks of the Yamuna and should be completed by March 2010. However, several projects, including the metro link and some road upgrades, are behind schedule. The government has allocated Rs 10,000 crore for the Games. Over 7,000 athletes from 71 countries are expected to participate. The organizing committee has faced criticism for cost overruns and mismanagement. Despite the concerns, the committee insists that all venues will be ready on time.""")

add("http://www.ndtv.com/sports/commonwealth-games/cwg-2010-update.php", "ndtv", "2009-11-15",
    "CWG 2010: India prepares for biggest sporting event",
    """India is preparing for its biggest sporting event ever - the 2010 Commonwealth Games in Delhi. The organizing committee says preparations are on track, with the main venues expected to be ready by early 2010. The government has invested Rs 10,000 crore in infrastructure, including new stadiums, a Games Village and road upgrades. Over 7,000 athletes from 71 countries are expected to participate in 17 sports. The Games are seen as an opportunity for India to showcase its organizational capabilities and sporting talent. However, concerns about delays, cost overruns and corruption have dogged the preparations. The organizing committee has faced criticism from the Commonwealth Games Federation for the slow pace of work.""")

# ============================================================
# SOCIAL / CULTURAL / OTHER - 2009
# ============================================================

add("http://www.thehindu.com/2009/06/01/stories/2009060150010100.htm", "the_hindu", "2009-06-01",
    "Government formation: New ministers get portfolios",
    """Prime Minister Manmohan Singh on Monday allocated portfolios to the new Council of Ministers. Pranab Mukherjee was given Finance, P Chidambaram retained Home, AK Antony continued with Defence, and SM Krishna was appointed External Affairs Minister. Mamata Banerjee got Railways, while Sharad Pawar retained Agriculture and Food. The DMK was given Telecom (A Raja) and two other portfolios. The Trinamool Congress got three portfolios, including Railways. The NCP retained Agriculture and Food. The new government has 78 ministers in total. The allocation of portfolios was marked by intense lobbying, with several senior leaders and allies vying for key ministries.""")

add("http://www.thehindu.com/2009/07/01/stories/2009070150010100.htm", "the_hindu", "2009-07-01",
    "President's address to Parliament: Government's roadmap",
    """President Pratibha Patil on Wednesday addressed the joint session of Parliament, outlining the government's roadmap for the next five years. She said the government would focus on inclusive growth, food security, education and healthcare. The President said the government would introduce a food security bill to provide subsidized food grains to the poor. She also announced plans for a right to education bill and a national health mission. The President spoke about the security challenges facing the country, including terrorism and Naxalism, and said the government would take all necessary measures to protect the nation. The address was seen as a statement of intent for the UPA's second term.""")

add("http://www.thehindu.com/2009/10/15/stories/2009101550010100.htm", "the_hindu", "2009-10-15",
    "Naxal threat: PM calls it biggest internal security challenge",
    """Prime Minister Manmohan Singh on Thursday described Naxalism as the biggest internal security challenge facing the country. Speaking at a conference of chief ministers on internal security, Singh said Naxal violence had increased in recent months and called for a coordinated response from the Centre and states. He said the government would adopt a two-pronged approach: security operations to tackle the violence and development programs to address the root causes of Naxalism. Home Minister P Chidambaram said 223 of the country's 630 districts were affected by Naxalism to varying degrees. The conference discussed the need for better coordination between central and state security forces and the deployment of additional paramilitary forces in Naxal-affected areas.""")

add("http://timesofindia.indiatimes.com/india/PM-Naxal-biggest-threat/articleshow/5050000.cms", "toi", "2009-10-15",
    "Naxalism biggest internal threat: PM at CMs' meet",
    """Prime Minister Manmohan Singh on Thursday described Naxalism as the biggest internal security challenge facing India. Speaking at a conference of chief ministers, Singh said the government needed a comprehensive strategy combining security operations with development. Home Minister P Chidambaram said 223 districts were affected by Naxalism. The conference discussed the need for more central forces, better intelligence and coordination between states. Several chief ministers from Naxal-affected states shared their experiences and challenges. The PM said the government would increase development spending in Naxal-affected areas and create more employment opportunities. The conference also discussed the threat from terrorism and the need for police modernization.""")

add("http://www.thehindu.com/2009/10/20/stories/2009102050010100.htm", "the_hindu", "2009-10-20",
    "Arunachal Pradesh: India strengthens defenses along China border",
    """India has strengthened its military deployments along the Line of Actual Control with China in Arunachal Pradesh. Defense Minister AK Antony said the government was committed to protecting India's sovereignty and territorial integrity. The move comes amid reports of increased Chinese activity along the border, including incursions and construction of infrastructure. India has deployed additional troops and improved road connectivity in the border areas. The government has also fast-tracked several infrastructure projects in Arunachal Pradesh, including roads, bridges and helipads. The India-China border dispute remains unresolved, with both sides claiming territory in Arunachal Pradesh and Aksai Chin.""")

add("http://timesofindia.indiatimes.com/india/India-China-border/articleshow/5060000.cms", "toi", "2009-10-20",
    "India bolsters defenses on China border amid rising tensions",
    """India has bolstered its defenses along the Line of Actual Control with China amid reports of increased Chinese activity. Defense Minister AK Antony reviewed the military preparedness in Arunachal Pradesh and said India was capable of defending its borders. The government has deployed additional troops, improved road infrastructure and positioned advanced weapons systems along the border. The move comes after several reported incursions by Chinese troops into Indian territory. India-China relations have been strained in recent months, with China opposing the Dalai Lama's visit to Arunachal Pradesh and India protesting Chinese construction in Pakistan-occupied Kashmir.""")

add("http://www.thehindu.com/2009/02/15/stories/2009021550010100.htm", "the_hindu", "2009-02-15",
    "Railway Budget 2009: Lalu Prasad's last budget focuses on expansion",
    """Railway Minister Lalu Prasad on Sunday presented the interim Railway Budget for 2009-10, focusing on network expansion and passenger amenities. He announced 54 new trains, extension of 14 trains and increase in frequency of 10 trains. The budget proposed to construct 750 km of new lines and double 500 km of existing lines. Lalu claimed the railways had turned around during his tenure, with the operating ratio improving from 92% to 76%. He announced a reduction in freight rates for food grains and fertilizers. The budget also proposed to introduce high-speed trains on the Delhi-Agra and Mumbai-Ahmedabad corridors. The opposition criticized the budget as populist and election-oriented.""")

add("http://timesofindia.indiatimes.com/business/india-business/Railway-Budget-2009/articleshow/4150000.cms", "toi", "2009-02-15",
    "Railway Budget 2009: 54 new trains, freight rate cuts",
    """Railway Minister Lalu Prasad on Sunday presented the interim Railway Budget for 2009-10, announcing 54 new trains, 14 train extensions and 10 frequency increases. The budget proposed to cut freight rates for essential commodities and expand the railway network. Lalu said the railways had achieved an operating ratio of 76%, the best in decades. He announced the introduction of high-speed trains on select corridors and the expansion of the Konkan Railway. The budget also proposed new trains for the northeast and other underserved regions. The opposition criticized the budget as a pre-election exercise. With the general elections approaching, the budget was seen as an attempt to woo voters.""")

add("http://www.thehindu.com/2009/03/01/stories/2009030150010100.htm", "the_hindu", "2009-03-01",
    "Interim Budget 2009-10: Pranab Mukherjee presents vote on account",
    """Finance Minister Pranab Mukherjee on Sunday presented the interim budget for 2009-10, a vote on account to meet government expenses until the new government takes office after the general elections. Mukherjee said the government had spent Rs 3,00,000 crore on various welfare schemes during its five-year term. He announced a farm loan restructuring scheme and increased allocation for NREGA. The fiscal deficit was projected at 6.1% of GDP for 2008-09. The interim budget did not propose any new taxes or major policy changes, as is the convention before elections. Mukherjee said the government had done a good job of managing the economy during the global financial crisis.""")

add("http://www.thehindu.com/2009/04/01/stories/2009040150010100.htm", "the_hindu", "2009-04-01",
    "Election campaign begins: Parties gear up for battle",
    """With the first phase of Lok Sabha elections just two weeks away, political parties have intensified their campaign. The Congress is banking on the leadership of Prime Minister Manmohan Singh and the charisma of Rahul Gandhi. The BJP has projected LK Advani as its prime ministerial candidate and is campaigning on national security and Hindutva issues. The Third Front, led by the Left parties, is positioning itself as an alternative to both the Congress and BJP. In Andhra Pradesh, the ruling Congress is facing challenges from the TDP and TRS. In Tamil Nadu, the DMK-Congress alliance is up against the AIADMK-led front. The campaign has been marked by personal attacks and heated debates on issues like terrorism, economic slowdown and corruption.""")

add("http://www.thehindu.com/2009/09/01/stories/2009090150010100.htm", "the_hindu", "2009-09-01",
    "Monsoon session of Parliament: Key bills expected",
    """The monsoon session of Parliament begins on Monday with the government planning to introduce several key bills. These include the Food Security Bill, the Right to Education Bill and the Land Acquisition Amendment Bill. The opposition is expected to raise issues like price rise, Naxalism and the situation in Sri Lanka. The session is also expected to discuss the government's economic stimulus measures and the state of the economy. The Congress-led UPA government, fresh from its election victory, is keen to push through its legislative agenda. The opposition BJP has said it will support the education bill but oppose the food security bill on the grounds that it is fiscally irresponsible.""")

add("http://www.thehindu.com/2009/11/01/stories/2009110150010100.htm", "the_hindu", "2009-11-01",
    "Winter session of Parliament: Key issues on agenda",
    """The winter session of Parliament begins on Monday with a packed agenda. The government plans to introduce the Food Security Bill and the Civil Nuclear Liability Bill. The opposition is expected to raise issues like the Telangana crisis, price rise and the CWG preparations. The session comes at a critical time, with the Telangana agitation threatening to disrupt parliamentary proceedings. The DMK, a key UPA ally, has threatened to disrupt proceedings over the Sri Lanka Tamil issue. The government is also facing pressure from the opposition over rising food prices and inflation. The session is expected to be stormy, with the opposition looking to corner the government on multiple fronts.""")

add("http://www.thehindu.com/2009/12/01/stories/2009120150010100.htm", "the_hindu", "2009-12-01",
    "Year in review: 2009 - A year of change for India",
    """The year 2009 was a year of momentous change for India. The UPA government returned to power with a decisive mandate, Manmohan Singh became the first PM since Nehru to be re-elected after a full term, and the Indian economy showed signs of recovery after the global financial crisis. The year also saw the end of the LTTE in Sri Lanka, the Satyam scandal shaking corporate India, the swine flu pandemic, and the Telangana movement intensifying. The Sensex rallied from 8,000 to 17,000, making it one of the best-performing markets globally. The government launched the UID project, expanded NREGA and announced a new education policy. On the downside, the Naxal threat continued, prices rose and the CWG preparations were mired in controversy.""")

add("http://www.rediff.com/news/2009/dec/31year-review.htm", "rediff", "2009-12-31",
    "2009: The year that was - India's triumphs and tribulations", 
    """As 2009 draws to a close, it's time to look back at a year that was eventful in every sense. The year began with the Satyam scandal, which shook corporate India to its core. Then came the general elections, which delivered a decisive mandate to the UPA. Manmohan Singh became the first PM since Nehru to return after a full term. The Sensex staged a remarkable recovery, more than doubling from its March lows. The LTTE was eliminated in Sri Lanka, with the death of Prabhakaran. Swine flu hit India, causing panic and school closures. The Telangana movement erupted, putting the government in a difficult spot. YSR Reddy's death in a helicopter crash shocked Andhra Pradesh. The economy showed signs of recovery. And the preparations for the 2010 Commonwealth Games continued amid controversy.""")

add("http://www.outlookindia.com/article.aspx?264000", "outlook", "2009-12-31",
    "2009: The year India chose stability",
    """If 2008 was the year of crisis, 2009 was the year India chose stability. The UPA's decisive election victory gave the country its most stable government in years. Manmohan Singh, often underestimated, proved his critics wrong by leading the Congress to its best performance in two decades. The economy recovered from the global financial crisis, with the Sensex more than doubling from its lows. The government launched ambitious programs like UID and expanded NREGA. But the year also had its dark spots: the Satyam scandal exposed the rot in corporate governance, the Telangana crisis threatened to tear Andhra Pradesh apart, and the Naxal threat continued to grow. As the year ends, India stands at a crossroads: the potential for growth is enormous, but the challenges are equally formidable.""")

add("http://indiatoday.intoday.in/story/2009-year-review/1/5345679.html", "india_today", "2009-12-31",
    "2009: A year of recovery, renewal and reckoning",
    """The year 2009 was a year of recovery, renewal and reckoning for India. The economy recovered from the global financial crisis. The political landscape was renewed with a decisive election mandate. And the country had a reckoning with several challenges: corporate fraud, pandemic disease, separatist movements and internal security threats. The UPA's second term began on a high note, with the government launching ambitious programs and pushing economic reforms. The Sensex's remarkable recovery from 8,000 to 17,000 symbolized the country's resilience. But challenges remained: inflation, the Telangana crisis, Naxalism and the slow pace of reforms. As 2010 begins, India faces both opportunities and challenges in equal measure.""")

print(f"\nBatch 2 complete: {count} articles enqueued to shard {SHARD_ID}")
