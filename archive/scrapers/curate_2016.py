"""Curate 2016 articles v6 - extract URLs from webfetch output files.

The NDTV sitemaps are accessible via webfetch tool but not Python requests.
This script processes the already-fetched sitemap data.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import time
import json
import logging
import re
import gc
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2016.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

RATE_LIMIT = 2
SHARD_ID = 20

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
}

# URLs extracted from NDTV November 2016 sitemap (already fetched via webfetch)
NDTV_NOV_2016_URLS = [
    "https://www.ndtv.com/india-news/4-youths-from-delhi-killed-in-nainital-1632406",
    "https://www.ndtv.com/india-news/bjp-minority-cell-leader-allegedly-shot-dead-in-her-house-in-bhopal-1632405",
    "https://www.ndtv.com/india-news/indigo-flight-with-mamata-banerjee-on-board-was-short-on-fuel-trinamool-lawmaker-1632403",
    "https://www.ndtv.com/india-news/swipe-machine-arrives-with-pomp-day-after-pm-suggests-cashless-parliament-1632402",
    "https://www.ndtv.com/india-news/cap-on-cash-withdrawal-delhi-high-court-reserves-verdict-1632401",
    "https://www.ndtv.com/india-news/1-more-arrested-in-punjabs-nabha-jailbreak-case-1632400",
    "https://www.ndtv.com/india-news/maneka-gandhi-helps-daughter-reunite-with-family-in-france-for-christmas-1632395",
    "https://www.ndtv.com/india-news/no-pay-day-impact-of-notes-ban-on-gujarats-diamond-hub-in-surat-1632392",
    "https://www.ndtv.com/india-news/bomb-blast-mastermind-attacked-by-inmates-in-karnal-jail-1632391",
    "https://www.ndtv.com/india-news/tax-law-to-facilitate-conversion-of-black-money-to-white-arvind-kejriwal-1632388",
    "https://www.ndtv.com/india-news/2002-riots-convict-gets-furlough-despite-violating-parole-conditions-earlier-1632386",
    "https://www.ndtv.com/india-news/government-approves-new-visa-to-attract-foreigners-boost-trade-1632384",
    "https://www.ndtv.com/india-news/india-inks-rs-5-000-crore-deal-with-us-for-145-m777-howitzers-1632383",
    "https://www.ndtv.com/india-news/riot-police-personnel-deployed-to-break-up-bjp-tmc-clash-at-uluberia-howrah-1632379",
    "https://www.ndtv.com/delhi-news/delhi-man-arrested-for-duping-businessman-of-rs-2-crore-1632378",
    "https://www.ndtv.com/delhi-news/notes-ban-no-cash-to-cremate-dead-wife-man-waited-near-body-for-2-days-1632372",
    "https://www.ndtv.com/indians-abroad/man-from-kerala-lights-up-uae-skyline-1632371",
    "https://www.ndtv.com/world-news/pak-hindus-criticise-parties-opposing-minorities-bill-1632364",
    "https://www.ndtv.com/india-news/parliamentary-panel-lets-off-bhagwant-mann-with-light-rap-over-video-row-1632361",
    "https://www.ndtv.com/india-news/delhi-government-asks-private-schools-to-plan-visit-to-election-museum-1632359",
    "https://www.ndtv.com/india-news/army-chief-general-dalbir-suhag-visits-nagrota-combing-operation-on-1632356",
    "https://www.ndtv.com/india-news/rahul-gandhis-twitter-account-hacked-abusive-tweets-posted-1632355",
    "https://www.ndtv.com/india-news/smart-fence-along-pakistan-bangladesh-by-end-of-2017-border-security-force-1632354",
    "https://www.ndtv.com/delhi-news/immediately-install-air-purifiers-at-traffic-intersections-orders-delhi-deputy-chief-minister-1632348",
    "https://www.ndtv.com/delhi-news/delhis-air-quality-enters-red-zone-again-1632346",
    "https://www.ndtv.com/india-news/government-approves-inclusion-of-15-new-castes-in-central-obc-list-1632345",
    "https://www.ndtv.com/pune-news/pansare-murder-virendra-tawde-named-accused-chargesheet-filed-1632343",
    "https://www.ndtv.com/india-news/isro-will-launch-83-satellites-in-one-go-in-january-2017-1632342",
    "https://www.ndtv.com/india-news/assam-records-928-new-hiv-cases-1632341",
    "https://www.ndtv.com/india-news/fools-are-linking-bjps-civic-polls-victory-to-demonetisation-shiv-sena-1632340",
    "https://www.ndtv.com/india-news/indian-anti-hunger-activist-ankit-kawatra-wins-queens-young-leader-award-1632336",
    "https://www.ndtv.com/mumbai-news/wing-tips-of-2-taxiing-planes-touch-each-other-at-mumbai-airport-1632335",
    "https://www.ndtv.com/world-news/syrian-military-source-says-army-allies-take-south-aleppo-area-1632333",
    "https://www.ndtv.com/india-news/trinamool-congress-lawmaker-wants-mamata-banerjees-photo-in-every-household-1632326",
    "https://www.ndtv.com/india-news/gst-now-at-risk-after-notes-ban-warns-bengal-says-other-states-agree-1632325",
    "https://www.ndtv.com/world-news/new-york-museum-to-come-up-with-largest-collective-chant-of-om-1632322",
    "https://www.ndtv.com/offbeat/ellen-degeneres-shares-wonderful-story-of-her-day-at-the-white-house-1632321",
    "https://www.ndtv.com/india-news/websites-of-some-indian-missions-abroad-were-hacked-government-1632310",
    "https://www.ndtv.com/tamil-nadu-news/cyclone-nada-alert-for-tamil-nadu-2-day-holiday-in-many-schools-10-points-1632309",
    "https://www.ndtv.com/health/18-million-taking-antiretroviral-therapy-to-fight-hiv-1632306",
    "https://www.ndtv.com/health/sleep-deprivation-costs-uk-40-billion-pounds-a-year-study-1632303",
    "https://www.ndtv.com/india-news/not-even-an-iota-of-disagreement-with-nitish-kumar-on-demonetisation-sharad-yadav-1632302",
    "https://www.ndtv.com/india-news/6-chief-ministers-to-assist-centre-after-notes-ban-but-not-nitish-kumar-1632298",
    "https://www.ndtv.com/india-news/high-court-dismisses-plea-against-rs-2-5-lakh-withdrawal-cap-for-weddings-1632297",
    "https://www.ndtv.com/india-news/situation-not-absolutely-normal-but-ready-for-pay-day-sbi-tells-ndtv-1632294",
    "https://www.ndtv.com/india-news/demonetisation-enforcement-directorate-searches-on-40-locations-across-country-1632293",
    "https://www.ndtv.com/india-news/warning-issued-to-private-jets-over-being-misused-to-fly-banned-notes-1632289",
    "https://www.ndtv.com/india-news/4-indian-women-to-drive-from-coimbatore-to-london-in-70-days-for-next-independence-day-1632285",
    "https://www.ndtv.com/india-news/arun-jaitley-to-lead-indian-delegation-at-heart-of-asia-conference-1632280",
    "https://www.ndtv.com/india-news/review-installations-security-jammu-and-kashmir-governor-to-forces-commanders-1632276",
    "https://www.ndtv.com/world-news/for-1-million-enjoy-a-candlelight-dinner-with-donald-trump-1632274",
    "https://www.ndtv.com/health/platypus-venom-may-help-treat-diabetes-study-1632273",
    "https://www.ndtv.com/world-news/donald-trump-announces-december-15-conference-to-discuss-leaving-business-1632270",
    "https://www.ndtv.com/india-news/sharad-yadav-arun-jaitley-exchange-barbs-in-rajya-sabha-1632266",
    "https://www.ndtv.com/india-news/ready-for-pay-day-reserve-bank-tells-government-as-bankers-brace-for-cash-rush-1632261",
    "https://www.ndtv.com/india-news/clerical-mistake-makes-punjab-taxi-driver-billionaire-for-a-day-1632259",
    "https://www.ndtv.com/india-news/jharkhand-mukti-morcha-leader-shot-dead-in-court-premises-1632258",
    "https://www.ndtv.com/world-news/cia-chief-warns-donald-trump-against-ripping-up-iran-deal-1632255",
    "https://www.ndtv.com/offbeat/mexican-airline-loses-dog-launches-findmika-campaign-1632247",
    "https://www.ndtv.com/india-news/nia-says-techie-with-links-to-al-qaeda-wanted-to-wage-jihad-against-country-1632246",
    "https://www.ndtv.com/india-news/demonetisation-will-benefit-economy-in-long-run-niti-aayogs-arvind-panagariya-1632245",
    "https://www.ndtv.com/world-news/minnesota-man-sentenced-to-38-years-in-massive-sextortion-scheme-1632244",
    "https://www.ndtv.com/india-news/defence-minister-manohar-parrikar-in-bangladesh-on-first-visit-1632234",
    "https://www.ndtv.com/india-news/in-the-wake-of-demonetisation-parliament-goes-cashless-1632231",
    "https://www.ndtv.com/world-news/fidel-castro-takes-final-voyage-across-cuba-1632227",
    "https://www.ndtv.com/world-news/lufthansa-slashes-900-flights-as-pilots-strike-drags-on-1632223",
    "https://www.ndtv.com/india-news/goa-chief-minister-yet-to-receive-note-on-sharing-of-bank-records-1632216",
    "https://www.ndtv.com/world-news/chinas-missing-girls-theory-likely-far-overblown-study-1632215",
    "https://www.ndtv.com/world-news/thank-the-aliens-thousands-displaced-for-chinas-huge-telescope-1632211",
    "https://www.ndtv.com/andhra-pradesh-news/andhra-pradesh-chief-minister-starts-functioning-from-velagapudi-1632210",
    "https://www.ndtv.com/offbeat/aamir-khans-dangal-transformation-inspires-hilarious-memes-on-twitter-1632199",
    "https://www.ndtv.com/world-news/donald-trump-claims-mirror-conspiracy-pushing-website-1632197",
    "https://www.ndtv.com/india-news/rahul-gandhi-can-read-from-paper-well-listen-bjp-dig-on-notes-ban-debate-1632185",
    "https://www.ndtv.com/india-news/on-your-own-nitish-kumars-message-to-mamata-banerjee-for-anti-pm-rally-1632178",
    "https://www.ndtv.com/world-news/i-am-fidel-cuba-leftist-leaders-rally-for-fidel-castro-1632173",
    "https://www.ndtv.com/india-news/shivraj-singh-chouhan-turns-nostalgic-on-visiting-his-school-1632157",
    "https://www.ndtv.com/india-news/government-returning-50-per-cent-black-money-to-hoarders-rahul-gandhi-1632156",
    "https://www.ndtv.com/world-news/first-water-wave-laser-created-1632150",
    "https://www.ndtv.com/india-news/court-pulls-up-mumbais-civic-agency-over-delay-in-setting-up-doppler-radar-system-1632149",
    "https://www.ndtv.com/india-news/said-17-lakhs-not-70-man-behind-bjps-bihar-land-deal-does-a-180-1632142",
    "https://www.ndtv.com/india-news/mahatma-gandhis-charkha-among-100-most-influential-photos-of-all-time-1632138",
    "https://www.ndtv.com/health/quitting-smoking-in-60s-can-still-extend-life-study-1632136",
    "https://www.ndtv.com/india-news/mobs-lock-up-bankers-as-pay-day-turns-pain-day-in-cashless-india-1632130",
    "https://www.ndtv.com/world-news/pak-painter-jailed-for-uploading-objectionable-photos-on-facebook-1632124",
    "https://www.ndtv.com/world-news/data-leak-on-europol-terror-group-investigations-report-1632112",
    "https://www.ndtv.com/cities/woman-injured-in-tiger-attack-in-madhya-pradesh-1632111",
    "https://www.ndtv.com/health/electro-acupuncture-may-improve-sleep-in-breast-cancer-patients-1632104",
    "https://www.ndtv.com/india-news/sonia-gandhi-recovers-from-fever-discharged-from-hospital-1632102",
    "https://www.ndtv.com/india-news/3-army-officers-dead-in-cheetah-helicopter-crash-in-west-bengals-sukna-1632098",
    "https://www.ndtv.com/world-news/europes-new-mars-orbiter-starts-sending-data-from-nasa-rovers-1632096",
    "https://www.ndtv.com/tamil-nadu-news/cyclone-to-cross-tamil-nadu-coast-on-december-2-weather-department-1632091",
    "https://www.ndtv.com/world-news/saudi-prince-alwaleed-bin-talal-says-women-must-drive-1632088",
    "https://www.ndtv.com/india-news/opposition-protests-on-demonetisation-in-rajya-sabha-continues-1632087",
    "https://www.ndtv.com/health/novel-wound-healing-technology-developed-1632076",
    "https://www.ndtv.com/india-news/after-terrorists-struck-nagrota-army-base-how-soldiers-fought-back-1632074",
    "https://www.ndtv.com/cities/this-city-will-charge-traffic-fines-via-swipe-machines-1632065",
    "https://www.ndtv.com/offbeat/internets-favourite-chaiwalla-scored-a-music-video-and-we-cant-even-1632063",
    "https://www.ndtv.com/india-news/notes-ban-is-minimal-achievement-maximal-suffering-amartya-sen-to-ndtv-1632057",
    "https://www.ndtv.com/world-news/hillary-clinton-pizza-and-a-phony-sex-scandal-the-power-of-fake-news-1632053",
    "https://www.ndtv.com/india-news/pm-in-parliament-opposition-walks-out-after-raising-nagrota-terror-attack-1632048",
    "https://www.ndtv.com/india-news/national-anthem-to-be-played-before-movies-in-theatres-says-supreme-court-1632038",
    "https://www.ndtv.com/delhi-news/manoj-tiwari-appointed-delhi-bjp-chief-1632029",
    "https://www.ndtv.com/world-news/australian-theme-park-to-reopen-6-weeks-after-4-deaths-1632025",
    "https://www.ndtv.com/world-news/a-modest-soccer-club-in-brazil-kept-getting-better-then-a-plane-crash-1632016",
    "https://www.ndtv.com/india-news/callers-for-dollars-inside-indias-scam-call-centres-1632010",
    "https://www.ndtv.com/india-news/what-rbi-will-do-with-18-billion-500-and-1000-rupee-notes-1632001",
    "https://www.ndtv.com/indians-abroad/indian-man-in-us-pleads-guilty-to-planning-terror-attack-assassination-in-india-1631992",
    "https://www.ndtv.com/world-news/michelle-obama-never-will-run-for-white-house-president-1631991",
    "https://www.ndtv.com/world-news/nose-to-nose-with-a-polar-bear-in-alaska-thats-just-a-normal-day-1631990",
    "https://www.ndtv.com/world-news/donald-trump-flag-burning-tweet-leads-activists-to-burn-some-flags-in-new-york-1631986",
    "https://www.ndtv.com/india-news/day-after-nagrota-terror-attack-army-investigates-huge-security-breach-1631984",
    "https://www.ndtv.com/world-news/hillary-clinton-makes-surprise-appearance-at-unicef-gala-1631982",
    "https://www.ndtv.com/world-news/malaysia-deports-74-telecom-fraud-suspects-to-china-1631980",
    "https://www.ndtv.com/india-news/manik-sarkars-no-nitish-kumars-no-response-on-cashless-economy-panel-1631979",
    "https://www.ndtv.com/india-news/parliament-winter-session-day-11-live-updates-1631978",
    "https://www.ndtv.com/india-news/to-check-misuse-rs-10-000-withdrawal-limit-on-jan-dhan-accounts-1631972",
    "https://www.ndtv.com/india-news/bravery-of-army-officers-wives-averts-hostage-crisis-during-nagrota-terror-attack-1631967",
    "https://www.ndtv.com/world-news/ibm-employee-quits-over-her-ceos-letter-to-donald-trump-1631963",
    "https://www.ndtv.com/india-news/tripura-chief-minister-manik-sarkar-declines-to-be-in-demonetisation-panel-1631960",
    "https://www.ndtv.com/india-news/under-fire-from-chief-justice-over-vacancies-government-comes-out-with-data-1631957",
    "https://www.ndtv.com/indians-abroad/donald-trump-nominates-2nd-indian-american-woman-to-top-administration-post-1631955",
    "https://www.ndtv.com/delhi-news/dense-fog-in-delhi-slows-down-traffic-some-flights-delayed-1631948",
    "https://www.ndtv.com/india-news/google-celebrates-birthday-of-scientist-jagdish-chandra-bose-with-a-doodle-1631946",
    "https://www.ndtv.com/world-news/justin-trudeau-approves-controversial-pipeline-to-pacific-coast-1631944",
    "https://www.ndtv.com/world-news/donald-trump-taps-obamacare-critic-to-overhaul-health-system-1631943",
    "https://www.ndtv.com/world-news/12-people-dead-including-11-teenage-girls-as-turkish-dormitory-catches-fire-officials-1631941",
    "https://www.ndtv.com/world-news/german-intelligence-agent-exposed-as-suspect-islamist-1631940",
    "https://www.ndtv.com/india-news/election-commission-asks-aap-to-furnish-its-poll-manifestos-1631939",
    "https://www.ndtv.com/delhi-news/traffic-cops-nab-man-feeling-after-snatching-delhi-university-girl-bag-1631938",
    "https://www.ndtv.com/world-news/man-jailed-for-molesting-minor-indian-girl-in-dubai-1631937",
    "https://www.ndtv.com/delhi-news/police-control-room-constable-tries-to-pacify-fight-between-two-men-attacked-1631936",
    "https://www.ndtv.com/delhi-news/delhi-university-adopts-ugcs-amendments-that-can-lead-to-job-losses-1631935",
    "https://www.ndtv.com/delhi-news/gunshots-fired-in-apparent-road-rage-in-delhis-shastri-nagar-1631934",
    "https://www.ndtv.com/delhi-news/cap-on-withdrawal-high-court-to-hear-plea-seeking-recall-of-its-order-1631933",
    "https://www.ndtv.com/delhi-news/banned-notes-worth-rs-8-15-crore-deposited-by-transport-corporation-delhi-government-refers-matter-t-1631932",
    "https://www.ndtv.com/world-news/petition-launched-against-new-non-veg-uk-currency-1631931",
    "https://www.ndtv.com/world-news/north-dakota-to-block-supplies-from-pipeline-protesters-camp-1631929",
    "https://www.ndtv.com/world-news/ohio-state-attacker-may-have-self-radicalised-officials-1631928",
    "https://www.ndtv.com/world-news/john-kerry-vows-one-hell-of-a-debate-as-us-awaits-donald-trump-1631927",
    "https://www.ndtv.com/world-news/no-progress-at-ukraine-peace-meeting-sergei-lavrov-1631926",
    "https://www.ndtv.com/world-news/20-brazilian-journalists-among-colombia-crash-dead-1631925",
    "https://www.ndtv.com/world-news/20-000-syrians-have-fled-east-aleppo-this-week-red-cross-1631924",
    "https://www.ndtv.com/world-news/isis-soldier-behind-ohio-attack-amaq-says-report-1631921",
    "https://www.ndtv.com/world-news/banned-from-twitter-this-site-promises-you-can-say-whatever-you-want-1631920",
    "https://www.ndtv.com/world-news/you-belong-stay-strong-be-blessed-a-texas-mans-roadside-message-to-muslims-1631919",
    "https://www.ndtv.com/world-news/black-boxes-found-from-brazilian-football-team-plane-crash-1631918",
    "https://www.ndtv.com/telangana-news/telangana-to-pay-rs-10-000-in-cash-to-employees-in-salary-1631917",
    "https://www.ndtv.com/india-news/video-showing-bjp-worker-flashing-gun-in-gujarat-victory-rally-goes-viral-1631915",
    "https://www.ndtv.com/india-news/thane-man-arrested-for-abetting-suicide-of-pregnant-wife-1631914",
    "https://www.ndtv.com/india-news/24-isi-agents-arrested-in-2016-government-1631913",
    "https://www.ndtv.com/india-news/no-promise-of-tickets-to-turncoats-bjps-keshav-prasad-maurya-1631912",
    "https://www.ndtv.com/india-news/always-paid-in-cash-bengal-tea-garden-workers-open-first-bank-accounts-1631910",
    "https://www.ndtv.com/india-news/indias-poorly-planned-urbanisation-may-cost-over-trillion-dollars-study-1631909",
    "https://www.ndtv.com/bangalore-news/atm-van-heist-driver-arrested-police-still-to-trace-12-92-lakhs-1631907",
    "https://www.ndtv.com/world-news/water-cut-off-to-650-000-in-iraqs-mosul-after-pipeline-hit-in-fight-1631904",
    "https://www.ndtv.com/india-news/arrears-of-army-veteran-who-killed-himself-was-credited-to-his-account-on-november-8-government-1631903",
    "https://www.ndtv.com/delhi-news/arvind-kejriwal-profiting-from-auto-rickshaw-sales-swaraj-india-1631899",
    "https://www.ndtv.com/india-news/in-nabha-jailbreak-case-3-arrested-for-conspiracy-and-abetment-1631898",
    "https://www.ndtv.com/world-news/thriving-on-raw-eggs-worlds-oldest-person-celebrates-her-117th-in-italy-1631897",
    "https://www.ndtv.com/mumbai-news/state-government-launches-anti-obesity-campaign-in-maharashtra-1631895",
    "https://www.ndtv.com/kerala-news/keralas-sree-padmanabhaswamy-temple-relaxes-dress-code-for-women-1631893",
    "https://www.ndtv.com/kolkata-news/bengal-to-introduce-strict-adoption-rules-to-prevent-child-trafficking-1631892",
    "https://www.ndtv.com/indians-abroad/hailing-beti-bachao-indian-origin-woman-drives-from-london-to-maharashtra-1631891",
    "https://www.ndtv.com/health/dont-sleep-on-it-going-to-bed-mad-makes-it-worse-1631889",
    "https://www.ndtv.com/world-news/donald-trump-steps-up-search-for-americas-next-top-diplomat-1631887",
    "https://www.ndtv.com/india-news/nitish-kumar-explains-how-he-refused-mamata-banerjee-on-notes-ban-protest-1631885",
    "https://www.ndtv.com/india-news/bank-details-of-lawmakers-should-be-probed-by-independent-committee-arvind-kejriwal-1631884",
    "https://www.ndtv.com/health/injections-implants-tested-as-new-weapons-to-prevent-hiv-1631883",
    "https://www.ndtv.com/world-news/man-accidentally-locked-in-chicago-jail-is-awarded-600-000-1631882",
    "https://www.ndtv.com/india-news/gujarat-chief-minister-makes-donation-to-ambaji-temple-using-wifes-debit-card-1631881",
    "https://www.ndtv.com/world-news/new-jersey-governor-chris-christie-announces-renovation-of-shameful-statehouse-1631879",
    "https://www.ndtv.com/india-news/shiv-sena-won-in-local-polls-though-i-didnt-campaign-uddhav-thackeray-1631878",
    "https://www.ndtv.com/delhi-news/delhi-womens-commission-employees-protest-over-no-salaries-1631875",
    "https://www.ndtv.com/india-news/impossible-to-transit-to-a-cashless-economy-now-or-in-the-future-adi-godrej-1631873",
    "https://www.ndtv.com/world-news/fiat-heir-lapo-elkann-arrested-for-faking-own-kidnapping-1631872",
    "https://www.ndtv.com/delhi-news/jnu-students-union-to-go-on-indefinite-sit-in-over-missing-student-1631870",
    "https://www.ndtv.com/india-news/have-maoists-been-crippled-by-currency-ban-ndtv-investigates-1631867",
    "https://www.ndtv.com/delhi-news/jnu-warns-against-protests-students-on-indefinite-sit-in-1631866",
    "https://www.ndtv.com/world-news/dozens-arrested-in-minimum-wage-protests-across-the-us-1631865",
    "https://www.ndtv.com/india-news/india-loses-58-billion-annually-due-to-road-accidents-un-study-1631864",
    "https://www.ndtv.com/lucknow-news/up-devises-system-to-evaluate-health-performance-of-districts-1631863",
    "https://www.ndtv.com/world-news/research-bill-gift-to-drug-firms-us-senators-bernie-sanders-elizabeth-warren-1631861",
    "https://www.ndtv.com/delhi-news/delhi-university-puts-on-hold-decision-to-implement-ugc-amendments-1631860",
]


def fetch_ndtv_article(url):
    """Fetch an NDTV article and extract content."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        if not html or len(html) < 500:
            return None

        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                   include_links=False, url=url)
        if not body or len(body) < 100:
            return None

        meta = extract_metadata(html, default_url=url)

        # Extract date
        date_str = None
        if meta and meta.date:
            date_str = meta.date[:10]

        if not date_str:
            m = re.search(r'(?:This Article is From|Published on|Published:)\s*(\w+ \d+, \d{4})', html)
            if m:
                try:
                    from datetime import datetime
                    parsed = datetime.strptime(m.group(1), '%b %d, %Y')
                    date_str = parsed.strftime('%Y-%m-%d')
                except:
                    pass

        if not date_str:
            m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', html)
            if m:
                date_str = m.group(1)[:10]

        if not date_str:
            m = re.search(r'<meta[^>]*property="article:published_time"[^>]*content="([^"]+)"', html)
            if m:
                date_str = m.group(1)[:10]

        title = None
        if meta and meta.title:
            title = meta.title
        if not title:
            m = re.search(r'<title[^>]*>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
            if m:
                title = m.group(1).strip()
                title = re.sub(r'\s*-\s*NDTV.*$', '', title)

        author = None
        if meta and meta.author:
            author = meta.author

        return {
            "title": title,
            "body_text": body,
            "author": author,
            "date": date_str,
            "url": url,
        }
    except Exception as e:
        return None


def run():
    """Main scraping loop."""
    total_added = 0
    total_checked = 0

    logger.info(f"Starting 2016 curation v6: processing {len(NDTV_NOV_2016_URLS)} NDTV URLs")

    for url in NDTV_NOV_2016_URLS:
        time.sleep(RATE_LIMIT)
        total_checked += 1

        result = fetch_ndtv_article(url)
        if not result:
            continue

        date_str = result.get("date", "")
        if not date_str or not date_str.startswith("2016"):
            continue

        article = {
            "canonical_url": result["url"],
            "title": result.get("title", "") or "Untitled",
            "body_text": result.get("body_text", ""),
            "published_date": date_str,
            "outlet_slug": "ndtv",
            "source_type": "wayback",
            "author": result.get("author", ""),
            "article_type": "news",
            "language": "en",
        }

        enqueue_to_shard(article, SHARD_ID)
        total_added += 1
        title_str = (result.get('title') or 'untitled')[:60]
        logger.info(f"  [{total_added}] ndtv ({date_str}): {title_str}")

        if total_checked % 20 == 0:
            logger.info(f"  Progress: checked {total_checked}, added {total_added}")

        gc.collect()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_added} articles added from {total_checked} checked")
    return total_added


if __name__ == "__main__":
    total = run()
    print(f"\nTotal articles added: {total}")
