"""Headlines about unusual weather and what it does, and about fires, bad air, earthquakes, gas leaks, turbulence and animals,
from all over the world, for update_unusual.py.

GDELT (https://www.gdeltproject.org) reads the news of the world, and every 15 minutes publishes a list of what it has read,
with the title, the topics and the places of each article. That needs no key. It reads everything that calls itself news, so only the
sites of outlets.txt are used, which are known to be reliable. What counts here is the title: it has to name
a kind of weather and say that it is out of the ordinary, in one of six languages, or that it cut the power of many people, stopped
flights and trains, or caused an accident. Power cuts and accidents that have nothing to do with the weather or the Earth do not
count. For a fire, bad air, a volcano or an earthquake it is enough that it does harm, but then the story only counts next to one
that was found in another way. Gas leaks, planes in turbulence and strange things that animals do count by themselves.
"""
import concurrent.futures
import datetime as dt
import html
import http.client
import io
import re
import time
import urllib.error
import urllib.request
import zipfile

import numpy as np

import incidents
import namesakes
import outlets
from namesakes import plain
from update_weather import UTC

SOURCES = 'https://data.gdeltproject.org/gdeltv2/', 'https://storage.googleapis.com/data.gdeltproject.org/gdeltv2/'  # GDELT will give up the second one
SORTS = {'english': '', 'translated': '.translation'}  # the lists that there are, with a part of their names
EVERY = dt.timedelta(minutes=15)
LONGEST = 200  # letters in the name of a place
MOST = 1000  # places to read of an article. The most that one had in three weeks is 358
LARGEST = 100_000_000  # bytes to read of a list, which has up to 40 million
LINE = 5_000_000  # and of one article in it
BACK = dt.timedelta(hours=12)  # do not read lists older than this
TIME = 75  # seconds for all of the lists. What is left waits for the next run
KEEP = dt.timedelta(hours=36)
FRESH = dt.timedelta(hours=24)  # how long after its last story something is still going on
FAR = 450  # km from one report to another of the same event
MANY = 4  # sites that have to report something before it counts as an event by itself
FEW = dict.fromkeys(incidents.ANIMALS, 2) | dict.fromkeys(incidents.STRANGE, 3)

# In English, Spanish, Portuguese, French, German and Italian.
WEATHER = {
    'heat': r"heat ?waves?|heat|hottest|scorching|sweltering|heat dome|calor|canicule|chaleur|hitze\w*|rekordhitze|caldo|warmest|record warmth",
    'cold': r"cold (?:wave|snap|spell|blast|front)|(?:extreme|record|bitter|severe|intense) cold|coldest|arctic (?:blast|air|outbreak)|polar vortex|deep freeze|frigid|frío|frio|(?:vague de|grand) froid|kälte\w*|gelo|freddo",
    'snow': r"snow\w*|blizzards?|avalanches?|ice storm|black ice|icy (?:roads?|conditions)|freezing rain|glatteis|verglas|gelicidio|nevadas?|nevascas?|avalanchas?|neige|schnee\w*|nevicat[ae]|neve",
    'flood': r"floods?|flooding|flooded|flash floods?|deluge|inundaci\w+|crecidas?|riadas?|enchentes?|inundaç\w+|alagamentos?|inondations?|crues?|hochwasser|überschwemmung\w*|alluvion[ei]|allagament[oi]|esondazion[ei]",
    'rain': r"rains?|rainfall|rainstorms?|downpours?|cloudbursts?|lluvias?|chuvas?|pluies?|starkregen|piogg[ei]a?|nubifragi\w*",
    'tornado': r"tornado(?:e?s)?|twisters?|tornades?|tromba d.aria|trombe d.aria|windhosen?",
    'wind': r"(?:high|strong|damaging|fierce|gale.force|hurricane.force|record) winds?|gales?|rough seas?|(?:high|huge|giant|big) waves|marejadas?|mareggiat[ae]|windstorm|vendaval|vientos|ventos|vents? violents?|orkan\w*|sturmböen",
    'storm': r"storms?|nor.?easters?|thunderstorms?|hailstorms?|hail|cyclones?|typhoons?|hurricanes?|(?:extreme|severe|wild|bad|poor|adverse|inclement|stormy) weather|mal tiempo|mau tempo|mauvais temps|intempéries|lightning (?:strikes?|struck|bolts?)|(?:struck|hit) by lightning|blitz(?:schlag|einschlag)\w*|foudre|fulmin[ei]|tormentas?|temporal|temporais|tempestades?|ciclón|ciclone|tempête|orages?|unwetter\w*|sturm\w*|maltempo|tempesta",
    'fog': r"fog|niebla|neblina|nevoeiro|brouillard|nebel|nebbia",
    'slide': r"landslides?|mudslides?|rockslides?|landslips?|deslizamientos? de tierra|derrumbes?|deslizamentos? de terra|glissements? de terrain|erdrutsch\w*|fran[ae]|smottament[oi]",
    'drought': r"droughts?|sequías?|secas?|sécheresse|dürre\w*|siccità",
    'fire': r"(?:wild|bush|forest|brush|grass|scrub)[ -]?fires?(?! (?:risk|danger|season|prevention|warning|conditions?|weather)\b)|incendios? (?:forestal(?:es)?|de vegetación)|inc[êe]ndios? floresta(?:l|is)|queimadas?|(?:feux?|incendies?) de (?:forêts?|brousse|végétation)|waldbr[äa]nde?n?|buschfeuer|buschbr[äa]nde?n?|incendi?o? boschiv[io]",
    'air': r"air quality|air pollution|smog|(?:toxic|hazardous|unhealthy) air|(?:toxic|hazardous|unhealthy|thick) haze|(?:wild|bush|forest)?fire smoke|smoke from|(?:dust|sand) ?storms?|saharan dust|aqi|pm ?2[.,]?5|calima|polvo (?:del sahara|sahariano)|(?:calidad|contaminación) del aire|qualidade do ar|poluição do ar|(?:qualité|pollution) de l.air|pollution atmosphérique|feinstaub\w*|luftqualität|luftverschmutzung|saharastaub|qualità dell.aria|inquinamento (?:dell.aria|atmosferico)|polveri sottili",
    'volcano': r"volcano(?:es)?|volcanic|volcaniques?|volcánic[oa]s?|volcán|volcanes|vulcão|volcans?|vulkan\w*|vulcano|erupt(?:s|ed|ing)?|[eé]ruptions?|erupción|erupção|eruzione",  # only with the topic, because violence erupts too
    'quake': r"(?:earth)?quakes?|tsunamis?|aftershocks?|sismos?|terremotos?|temblor(?:es)?|séismes?|tremblements? de terre|erdbeben|nachbeben|terremot[oi]|scoss[ae]",  # the same
}
UNUSUAL = (
    r"record(?!ed|ing|er)(?:.breaking|s)?|unprecedented|historic|rare|rarest|unusual(?:ly)?|unseasonal(?:ly)?|unseasonabl[ey]|once.in|worst|heaviest|hottest|coldest|wettest|warmest|strongest|deadliest|deadly|"
    r"in (?:\d+|\w+ty) years|(?:in|for) (?:decades|a decade|a century|centuries)|extreme|exceptional(?:ly)?|freak|abnormal(?:ly)?|never.before|(?:red|highest|top) (?:alert|warning|code)s?|code red|state of emergency|catastrophic|"
    r"récord|históric[oa]s?|sin precedentes|insólit[oa]s?|atípic[oa]s?|inusual(?:es)?|extrem[oa]s?|alerta roja|estado de emergencia|en (?:\d+ años|décadas)|recorde|sem precedentes|incomum|alerta vermelho|em (?:\d+ anos|décadas)|"
    r"historique|exceptionnel(?:le|les|s)?|sans précédent|inédite?s?|extrême|alerte rouge|vigilance rouge|depuis \d+ ans|rekord\w*|historisch\w*|beispiellos\w*|außergewöhnlich\w*|ungewöhnlich\w*|höchste warnstufe|extrem\w*|seit \d+ jahren|"
    r"storic[oa]|eccezional[ei]|senza precedenti|estrem[oa]|allerta rossa|da \d+ anni"
)
# What makes a fire, bad air or a volcano worth a headline here.
HARM = (
    r"evacuat\w*|destroy\w*|kill\w*|dead|deaths?|dies|injur\w*|threat\w*|rag(?:es?|ing)|out of control|flee\w*|burn(?:s|ed|ing)|[eé]rupt\w*|erupci\w+|erupç\w+|eruzion\w*|vulkanausbruch|homes|houses|hectares|acres|smoke|hazardous|toxic|(?:very )?unhealthy|very poor|severe|chok\w+|p[ée]ssim\w+|"
    r"alerts?|schools?|warnings?|evacua\w+|arrasa\w*|consum\w+|hectáreas|muert\w+|viviendas|alerta|emergencia|fumaça|emergência|hectares|mort\w*|casas|évacu\w+|détrui\w+|maisons|fumées?|ravag\w+|"
    r"evakuier\w*|zerstör\w*|tote|hektar|häuser|rauch|evacuat[aei]|distrutt\w+|ettari|fumo|mort[ei]"
)
# Titles about something else, or about another time.
OTHER = (
    r"review|recap|look back|year in|of the year|of 2\d{3}|ago|anniversary|remember\w*|nostradamus|vanga|horoscope|film|movie|album|season tickets|match|cricket|football|nfl|nba|stocks?|shares|markets?|price|prices|recipes?|poll|election|trump|top \d+|"
    r"ice (?:agents?|raids?|detention|custody|deaths?)|museum|book|insurance|study|(?<!baffle )(?<!baffles )(?<!puzzle )(?<!puzzles )scientists|researchers|report (?:finds|says)|(?:hottest|warmest|coldest|wettest|driest) years?|klimabilanz|rekordsommer|lawsuits?|sues|sued|before (?:the )?(?:deadly|fatal)|years? later(?! (?:today|tonight|this|next|on)\b)|(?:today|this day|this week) in (?:\w+ )?history|(?:has|have|had|long|a|look at the) history of|how rare is|shelter programs?|retrospectiva|resumen del año|balance|rückblick|chronik\w*|tiergeschichten|einst\b.{0,40}geschichte|sturmflut von (?:1\d|20)\d\d|unvergessen\w*|bilan|rétrospective|estudio|estudo|étude|studie|studio"
)
# Fires, bad air and volcanoes that are over, but still in court. Only for those kinds, and the English words only in English.
PAST = r"arrest(?:ed|s)?|charged|accused|suspects?|arsonist|trial|judge|lawsuits?|sued|pleads?|sentenced|convicted|jailed|years? after"
JUICIO = r"detenid[oa]s?|juicio|condenad[oa]s?"
# What only says that there might be a fire.
MIGHT = re.compile(
    r"(?<!\w)(?:riesgo|peligro|risco|perigo|rischio|pericolo|risques?|danger|risk) (?:(?:muy|molto|très|very|extrem\w+|extrêmes?|estrem\w+|alt[oa]|máxim[oa]|massim[oa]|élevé|elevado|sévère) )*(?:de |di |d.|of )(?:los |the )?"
    r"(?:incendi\w*|inc[êe]ndi\w*|feux?|(?:wild|bush|forest )fires?)(?: (?:forestal(?:es)?|floresta(?:l|is)|boschiv[io]|de forêts?))?", re.I
)
# Where the weather is only a way to say something else, and where it is only what goes on at the time.
FIGURE = (
    r"(?:tributes?|donations?|messages?|memes?|complaints?|calls?|fans|tourists|reactions?|offers?) (?:flood|pour|rain)\w*(?: in)?|flood(?:s|ed|ing)? (?:social media|the (?:market|internet|web|zone))|floodlights?|heat pumps?|(?:extreme|severe|cold|winter|inclement) weather (?:plans?|shelters?|programs?|polic(?:y|ies)|funds?|cent(?:er|re)s?|kits?)|(?:political|perfect|media|diplomatic|legal) storms?|"
    r"weather(?:s|ed|ing)? the storm|storm(?:s|ed|ing)? (?:the|into|out of)|(?:airport|runway|parliament|capitol) storm(?:s|ed|ing)|(?:protesters?|protestors?|activists?|crowds?|fans|mob) storm\w*|storm of (?:criticism|protest\w*|controversy|outrage)|by storm|brainstorm\w*|"
    r"(?:tormentas?|tempestades?|temp[eê]tes?|tempest[ae]) (?:pol[ií]tic\w+|perfect\w+|perfeita|parfaite|perfetta|medi[aá]tic\w+|judicial(?:es)?|politiques?|médiatiques?|politiche)|"
    r"(?:floods?|storms?|deluge|avalanches?|blizzards?|lluvias?|avalanchas?|chuvas?|pluies?|piogge|pioggia|valang[ah]e?|flut|tormentas?|olas?|ondas?) (?:de|di|of|von) (?:cr[ií]tic\w+|critiques|critiche|denuncias|demandas|querellas|memes|lawsuits?|complaints?|calls|messages|donations|tributes|refugees|tourists|protestas|robos|goles|likes)"
)
AMID = r"(?:en plena|en medio de|em meio a|em plen[ao]|amid|during|mitten in|en pleine?|in pien[ao]|nel pieno|in eisiger|bei eisiger|in freezing|in bitter|nights? in)\b.{0,60}"
YEARLY = r"20\d\d|next year|global(?:ly)?|worldwide|earth.s|planet|año que viene|próximo ano|nächstes jahr"  # of heat: about the climate, and not the weather of now
SPAN = r"(?<!\w)(?:{})(?!\w)"
WEATHER = {kind: re.compile(SPAN.format(words), re.I) for kind, words in WEATHER.items()}
UNUSUAL, HARM, OTHER, PAST, JUICIO, YEARLY, FIGURE, AMID = (re.compile(SPAN.format(words), re.I) for words in (UNUSUAL, HARM, OTHER, PAST, JUICIO, YEARLY, FIGURE, AMID))
STRANGE = {*incidents.STRANGE, *incidents.ANIMALS}
ECHO = {'turbulence': 1, 'gas': .25, 'sinkhole': .25}  # how big another group of the same kind can be, next to the biggest, to be left out. Of animals .5
FAMILIES = {'fire', 'air'}, {'volcano'}, {'quake'}, {'heat', 'drought'}, {'cold', 'snow', 'rain', 'flood', 'wind', 'storm', 'tornado', 'slide'}, {'fog'}, *({kind} for kind in sorted(STRANGE))  # what goes together
SURE = {'volcano': re.compile('VOLCAN|ERUPTION'), 'quake': re.compile('EARTHQUAKE|TSUNAMI')}  # what has to be in the topics too
HARMFUL = {'fire', 'air', 'volcano', 'quake'}
VAST = {'US', 'CA', 'RS', 'CH', 'BR', 'AS', 'IN', 'AR', 'MX', 'KZ', 'ID', 'CG', 'AG', 'SU'}  # countries, by their FIPS code, that are too big for a name alone to be a place
# The country that a site is from, by the end of its address. Also with FIPS codes.
HOME = dict(pair.split(':') for pair in (
    'ar:AR at:AU au:AS bo:BL br:BR ca:CA ch:SZ cl:CI co:CO cr:CS de:GM do:DR ec:EC es:SP fr:FR gt:GT hn:HO ie:EI in:IN it:IT mx:MX ni:NU nz:NZ pa:PM pe:PE pk:PK pt:PO py:PA sv:ES uk:UK uy:UY ve:VE za:SF'
).split())
# What countries are called in the other five languages, without accents, where that is another name than in English.
CALLED = {
    'AU': 'osterreich|autriche', 'BE': 'belgica|belgique|belgien|belgio', 'BL': 'bolivie|bolivien', 'CO': 'colombie|kolumbien', 'DA': 'dinamarca|danemark|danimarca', 'EC': 'equador|equateur',
    'EI': 'irlanda|irlande|irland', 'FI': 'finlandia|finlande|finnland', 'FR': 'francia|franca|frankreich', 'GM': 'alemania|alemanha|allemagne|deutschland|germania', 'GR': 'grecia|grece|griechenland',
    'HU': 'hungria|hongrie|ungarn|ungheria', 'IC': 'islandia|islande|island|islanda', 'IT': 'italia|italie|italien', 'JA': 'japon|japao|giappone', 'MO': 'marruecos|marrocos|maroc|marokko|marocco',
    'NL': 'holanda|pays-bas|niederlande|paesi bassi', 'NO': 'noruega|norvege|norwegen|norvegia', 'NZ': 'nueva zelanda|nova zelandia|nouvelle-zelande|neuseeland|nuova zelanda', 'PA': 'paraguai', 'PE': 'perou',
    'PL': 'polonia|pologne|polen', 'PO': 'portogallo', 'RO': 'rumania|romenia|roumanie|rumanien', 'RP': 'filipinas|philippinen|filippine', 'SF': 'sudafrica|africa do sul|afrique du sud|sudafrika',
    'SP': 'espana|espanha|espagne|spanien|spagna', 'SW': 'suecia|suede|schweden|svezia', 'SZ': 'suiza|suica|suisse|schweiz|svizzera', 'TH': 'tailandia|thailande', 'TU': 'turquia|turquie|turkei|turchia',
    'UK': 'reino unido|royaume-uni|grossbritannien|regno unito', 'UP': 'ucrania|ucraina',
}
# What countries are called on the page, by their FIPS code. GDELT has them only as: Russian, or Slovak Republic.
COUNTRIES = dict(pair.split(':') for pair in (
    "AA:Aruba;AC:Antigua and Barbuda;AE:the United Arab Emirates;AF:Afghanistan;AG:Algeria;AJ:Azerbaijan;AL:Albania;AM:Armenia;AN:Andorra;AO:Angola;AR:Argentina;AS:Australia;AU:Austria;AV:Anguilla;BA:Bahrain;BB:Barbados;BC:Botswana;BD:Bermuda;BE:Belgium;"
    "BF:the Bahamas;BG:Bangladesh;BH:Belize;BK:Bosnia and Herzegovina;BL:Bolivia;BM:Myanmar;BN:Benin;BO:Belarus;BP:the Solomon Islands;BR:Brazil;BT:Bhutan;BU:Bulgaria;BX:Brunei;BY:Burundi;CA:Canada;CB:Cambodia;CD:Chad;CE:Sri Lanka;CF:the Republic of the Congo;"
    "CG:the Democratic Republic of the Congo;CH:China;CI:Chile;CJ:the Cayman Islands;CM:Cameroon;CN:the Comoros;CO:Colombia;CS:Costa Rica;CT:the Central African Republic;CU:Cuba;CV:Cape Verde;CW:the Cook Islands;CY:Cyprus;DA:Denmark;DJ:Djibouti;DO:Dominica;"
    "DR:the Dominican Republic;EC:Ecuador;EG:Egypt;EI:Ireland;EK:Equatorial Guinea;EN:Estonia;ER:Eritrea;ES:El Salvador;ET:Ethiopia;EZ:Czechia;FG:French Guiana;FI:Finland;FJ:Fiji;FK:the Falkland Islands;FM:Micronesia;FO:the Faroe Islands;FP:French Polynesia;FR:France;"
    "GA:the Gambia;GB:Gabon;GG:Georgia;GH:Ghana;GI:Gibraltar;GJ:Grenada;GK:Guernsey;GL:Greenland;GM:Germany;GP:Guadeloupe;GQ:Guam;GR:Greece;GT:Guatemala;GV:Guinea;GY:Guyana;GZ:Gaza;HA:Haiti;HK:Hong Kong;HO:Honduras;HR:Croatia;HU:Hungary;IC:Iceland;ID:Indonesia;IM:the Isle of Man;"
    "IN:India;IR:Iran;IS:Israel;IT:Italy;IV:Ivory Coast;IZ:Iraq;JA:Japan;JE:Jersey;JM:Jamaica;JO:Jordan;KE:Kenya;KG:Kyrgyzstan;KN:North Korea;KR:Kiribati;KS:South Korea;KU:Kuwait;KV:Kosovo;KZ:Kazakhstan;LA:Laos;LE:Lebanon;LG:Latvia;LH:Lithuania;LI:Liberia;LO:Slovakia;LS:Liechtenstein;"
    "LT:Lesotho;LU:Luxembourg;LY:Libya;MA:Madagascar;MB:Martinique;MC:Macau;MD:Moldova;MF:Mayotte;MG:Mongolia;MI:Malawi;MJ:Montenegro;MK:North Macedonia;ML:Mali;MN:Monaco;MO:Morocco;MP:Mauritius;MR:Mauritania;MT:Malta;MU:Oman;MV:the Maldives;MX:Mexico;MY:Malaysia;MZ:Mozambique;"
    "NC:New Caledonia;NG:Niger;NH:Vanuatu;NI:Nigeria;NL:the Netherlands;NO:Norway;NP:Nepal;NS:Suriname;NU:Nicaragua;NZ:New Zealand;OD:South Sudan;PA:Paraguay;PE:Peru;PK:Pakistan;PL:Poland;PM:Panama;PO:Portugal;PP:Papua New Guinea;PS:Palau;PU:Guinea-Bissau;QA:Qatar;RE:Réunion;RI:Serbia;"
    "RM:the Marshall Islands;RO:Romania;RP:the Philippines;RQ:Puerto Rico;RS:Russia;RW:Rwanda;SA:Saudi Arabia;SC:Saint Kitts and Nevis;SE:the Seychelles;SF:South Africa;SG:Senegal;SI:Slovenia;SL:Sierra Leone;SN:Singapore;SO:Somalia;SP:Spain;ST:Saint Lucia;SU:Sudan;SV:Svalbard;SW:Sweden;SY:Syria;"
    "SZ:Switzerland;TD:Trinidad and Tobago;TH:Thailand;TI:Tajikistan;TN:Tonga;TO:Togo;TP:São Tomé and Príncipe;TS:Tunisia;TT:East Timor;TU:Turkey;TW:Taiwan;TX:Turkmenistan;TZ:Tanzania;UG:Uganda;UK:the UK;UP:Ukraine;US:the US;UV:Burkina Faso;UY:Uruguay;UZ:Uzbekistan;VC:Saint Vincent and the Grenadines;"
    "VE:Venezuela;VI:the British Virgin Islands;VM:Vietnam;VQ:the US Virgin Islands;WA:Namibia;WE:the West Bank;WS:Samoa;WZ:Eswatini;YM:Yemen;ZA:Zambia;ZI:Zimbabwe"
).split(';'))
STATES = dict(pair.split(':') for pair in (
    "AL:Alabama;AK:Alaska;AZ:Arizona;AR:Arkansas;CA:California;CO:Colorado;CT:Connecticut;DE:Delaware;DC:Washington, DC;FL:Florida;GA:Georgia;HI:Hawaii;ID:Idaho;IL:Illinois;IN:Indiana;IA:Iowa;KS:Kansas;KY:Kentucky;LA:Louisiana;ME:Maine;MD:Maryland;MA:Massachusetts;MI:Michigan;"
    "MN:Minnesota;MS:Mississippi;MO:Missouri;MT:Montana;NE:Nebraska;NV:Nevada;NH:New Hampshire;NJ:New Jersey;NM:New Mexico;NY:New York;NC:North Carolina;ND:North Dakota;OH:Ohio;OK:Oklahoma;OR:Oregon;PA:Pennsylvania;PR:Puerto Rico;RI:Rhode Island;SC:South Carolina;SD:South Dakota;"
    "TN:Tennessee;TX:Texas;UT:Utah;VT:Vermont;VA:Virginia;WA:Washington;WV:West Virginia;WI:Wisconsin;WY:Wyoming"
).split(';'))
TOPIC = re.compile(r'NATURAL_DISASTER|WEATHER|HEATWAVE|SNOW|FIRE|POLLUTION|SMOG|VOLCANO')


def kinds(title, english, topics):
    """What a title is about, or nothing if it is not worth a circle: the kinds of weather that it calls unusual, or that did what is second
    here, and the fires, bad air, volcanoes and earthquakes that it says are unusual or do harm. Or else a gas leak and the like."""
    if english:
        title = re.sub(r'\bnevadas?\b', '', title, flags=re.I)  # which is snow in Spanish, and here the state
    title = FIGURE.sub(' ', MIGHT.sub(' ', title))
    if OTHER.search(title):
        return [], []
    strange = incidents.strange(title)
    if strange or not TOPIC.search(topics):
        return strange, []
    unusual, over, did = UNUSUAL.search(title), (PAST if english else JUICIO).search(title), incidents.effects(title)
    if not (unusual or did or HARM.search(title)):
        return [], []
    found = [kind for kind, words in WEATHER.items() if (not over if kind in HARMFUL else unusual or did) and words.search(title)]
    found = [kind for kind in found if (kind not in SURE or SURE[kind].search(topics)) and not (kind == 'heat' and YEARLY.search(title))]
    if not unusual:  # the power can also fail in a heat wave for another reason
        found = [kind for kind in found if kind not in ('heat', 'cold') or WEATHER[kind].search(AMID.sub(' ', title))]
    return found, did if found else []


def called(level, name, country, region):
    """A place of GDELT in words, such as: in Asansol, India. Or None for a country that is not in the list. Some regions are claimed by several, so those go without."""
    near = COUNTRIES.get(country)
    if level == '1' or not near:
        return near and f'in {near}'
    if level == '2':
        return region[2:] in STATES and f'in {STATES[region[2:]]}, US' or None  # and not: Hawaiian
    names = [one.strip() for one in name.split(',')][:2 if country == 'US' and level == '3' else 1]
    names = [re.sub(r"(?<= )(?:Of|The|And|De|Del|La|Do|Da|Dos|Des|Du)(?= )", lambda word: word[0].lower(), one.strip(' -')) for one in names]
    if re.match(r'gaza|rafah|khan yunis|khan younis|(?:azad )?kashmir|jammu|srinagar|ladakh|crimea|sevastopol|simferopol', names[0], re.I):
        return f'in {names[0]}'
    return f"in {', '.join(names)}, {near.removeprefix('the ')}" if names[0] != near else f'in {near}'


def on_earth(north, east):
    try:
        return abs(float(north)) <= 90 and abs(float(east)) <= 180  # which is false for what is not a number
    except ValueError:
        return False


def place(places, title, english, site='', flight=False, airline=False):
    """Where an article is mostly about: latitude, longitude, whether the title names it, and what it is called. Or None. A place in the title counts most, and after
    that the one the text names most often. When that is only a country, and not the one that the site is from, it has to
    be in the title, because small places are easily taken for another country. Where a flight came from or was going to counts little.
    airline: whether Alaska Airlines is in the text, which GDELT takes for the state too."""
    written, (title, states), known = title, namesakes.spelled(title, site), []
    own, briefly = f' {namesakes.words(written)} ', {plain(one[1].split(',')[0]) for one in states}
    spots, title = {}, re.sub(r'\balaska[ -]air(?:lines?\b|(?= (?:flights?|jets?|planes?|passengers?)\b))', ' ', plain(title))
    for one in places.split(';')[:MOST]:
        part = one.split('#')
        if len(part) >= 9 and on_earth(part[5], part[6]) and len(part[1]) <= LONGEST:
            known.append((*part[:4], float(part[5]), float(part[6])))
    known = namesakes.right(known + states, title, site)
    for number, (level, full, country, region, *at) in enumerate(known + namesakes.missed(written, known, site)):
        name, *around = [plain(one.strip()) for one in full.split(',')]
        if region == 'USNV' and not english and re.search(r'\bnevad', title):  # which is snow in Spanish
            continue
        if airline and region == 'USAK' and level == '2' and not re.search(r'\balas[kc]a', title):
            continue
        home = HOME.get(site.rsplit('.', 1)[-1], country if english else None)
        spot = spots.setdefault(region if level != '1' else country, {'count': 0, 'names': {}, 'called': {}, 'vague': True, 'said': False, 'best': {}})
        named = name in title or re.search(rf"\b(?:{CALLED.get(country) or re.escape(name)})\b", title)
        spot['vague'] = spot['vague'] and level == '1' and (country in VAST or country != home and not named)
        said = len(name) > 3 and name in title
        if flight and re.search(rf"\b(?<!diverted )(?<!diverts )(?:to|from|for|para|a|de|desde|nach|von|aus|vers|per|da|di)\s+{re.escape(name)}\b|\b{re.escape(name)}.bound", title):
            said, around = False, []
            count = .3
        else:
            count = 1
        weight = count + 8 * said + 4 * (len(around) > 1 and len(around[-2]) > 3 and around[-2] in title) + .5 * (number == 0)  # the second is the state or province
        spot['said'] = spot['said'] or weight > 4
        spot['count'] += weight * (.6 if level == '1' else 1)
        at = tuple(at)
        spot['names'][at] = spot['names'].get(at, 0) + weight
        spot['called'][at] = called(level, full, country, region)
        # A city that the title names comes first, then a state for which it has two letters.
        spot['best'][at] = 2 if said and level in '34' and f' {namesakes.words(name)} ' in own else said and name in briefly
    if not spots:
        return None
    best, total = max(spots.values(), key=lambda s: s['count']), sum(s['count'] for s in spots.values())
    at = max(best['names'], key=lambda at: (best['best'][at], best['names'][at]))
    return (*at, best['said'], best['called'][at]) if best['count'] >= .3 * total and not best['vague'] else None


def stories(data):
    """The articles of one list that are about unusual weather."""
    archive = zipfile.ZipFile(io.BytesIO(data))
    found = []
    size = 0
    with io.BufferedReader(archive.open(archive.namelist()[0])) as file:  # line by line, because all lines at once take many times the memory
        while line := file.readline(LINE):
            size += len(line)
            if size > LARGEST or len(line) == LINE:
                raise zipfile.BadZipFile(f'more than {LARGEST} bytes, or a line of more than {LINE}')
            row = line.decode('utf-8', 'replace').rstrip('\n').split('\t')
            if len(row) < 27:
                continue
            title = re.search(r'<PAGE_TITLE>(.*?)</PAGE_TITLE>', row[26])
            try:
                one = story(html.unescape(title[1]) if title else '', row[1], row[4], row[7], row[10], not row[25], 'alaska airlines' in (row[14] + row[23]).lower())
            except Exception as error:  # an odd one must not cost all the others
                print(f'news: {row[4][:200]!r}: {error!r}')
                continue
            if one:
                found.append(one)
    return found


def story(title, when, url, topics, places, english, airline=False):
    url, site = outlets.article(url)
    if not site:
        return None
    title = outlets.clean(title)
    title = re.sub(r'\s+[|–—-]\s+[^|–—-]{2,40}$', '', title)  # the name of the site
    what, did = kinds(title, english, topics) if 20 <= len(title) <= 220 else ([], [])
    at = what and place(places, title, english, site, 'turbulence' in what, airline)
    if not at:
        return None
    return {'at': f'{when[:4]}-{when[4:6]}-{when[6:8]}T{when[8:10]}:{when[10:12]}:00Z', 'site': site, 'url': url, 'title': title, 'english': english, 'kinds': what, 'did': did, 'unusual': bool(did or STRANGE & set(what) or UNUSUAL.search(title)), 'place': [round(at[1], 2), round(at[0], 2)], 'said': at[2], 'where': at[3]}


def ask(url):
    """A file from GDELT. Sooner tired of waiting than get() in update_weather.py, because there is always a next time."""
    for last in (False, True):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'globe-updater/1'}), timeout=15) as answer:
                data = answer.read(LARGEST + 1)
            if len(data) > LARGEST:
                raise ValueError(f'more than {LARGEST} bytes from {url}')
            if answer.length:  # what is still to come
                raise http.client.IncompleteRead(data, answer.length)
            return data
        except (OSError, http.client.HTTPException) as error:  # the second is a download cut short
            if last or isinstance(error, urllib.error.HTTPError) and error.code == 404:
                raise
            time.sleep(1)


def newest(kind):
    """When the newest list of a kind is from, and where to get it."""
    for source in SOURCES:
        try:
            text = ask(f"{source}lastupdate{'-translation' if kind else ''}.txt").decode()
            return dt.datetime.strptime(re.search(r'/(\d{14})\.', text)[1], '%Y%m%d%H%M%S').replace(tzinfo=UTC), source
        except (OSError, http.client.HTTPException, TypeError, ValueError) as error:
            print(f'news: {source}: {error!r}')
    return None, None


def of_day(day):
    """All stories of a day that is over. Raises an error if too many of the lists cannot be had, or not in time."""
    until, start = time.monotonic() + TIME, dt.datetime.combine(day, dt.time(), UTC)
    names = [f'{start + EVERY * number:%Y%m%d%H%M%S}{kind}' for number in range(dt.timedelta(days=1) // EVERY) for kind in SORTS.values()]
    for source in SOURCES:
        if one_list(source + names[0]) is not None or one_list(source + names[-1]) is not None:
            break
    else:
        raise ValueError('the news cannot be had')
    found, missing = {}, 0
    with concurrent.futures.ProcessPoolExecutor() as pool:  # most of the time goes into reading them, not into waiting
        try:
            for some in pool.map(one_list, [source + name for name in names], timeout=until - time.monotonic()):
                found |= {one['url']: one for one in some or ()}
                missing += some is None
                if missing > len(names) / 10:
                    raise ValueError(f'more than {missing} of {len(names)} lists of the news are missing')
        finally:
            pool.shutdown(cancel_futures=True)
    return list(found.values())


def one_list(address):
    """The stories of one list, or None if it cannot be had."""
    try:
        return stories(ask(f'{address}.gkg.csv.zip'))
    except urllib.error.HTTPError as error:
        return [] if error.code == 404 else None  # now and then there is none
    except zipfile.BadZipFile:
        return []
    except (OSError, http.client.HTTPException, ValueError) as error:
        print(f'news: {address}: {error!r}')
        return None


def read(now, work):
    """The stories in the lists that have come out since the last time. work: what this has to remember until the next time, which is
    changed: the time of the newest list of each sort, and the names of those that could not be read. Returns None if there is
    nothing new to be had."""
    until, names, sources = time.monotonic() + TIME, list(work.get('missed', [])), {}
    for sort, kind in SORTS.items():  # the translated ones come later
        latest, sources[kind] = newest(kind)
        if latest is None or now - latest > dt.timedelta(hours=3):
            print(f'news: the newest {sort} list is from {latest}')
            continue
        last = max(now - BACK, dt.datetime.fromisoformat(work[sort]) if sort in work else now - BACK)
        names += [f'{latest - EVERY * back:%Y%m%d%H%M%S}{kind}' for back in range(max(0, -((last - latest) // EVERY)))]
        work[sort] = latest.isoformat()
        sources['found'] = True

    def one(name):
        source = sources[SORTS['translated'] if name.endswith(SORTS['translated']) else SORTS['english']]
        if source is None or time.monotonic() > until:
            return None
        return one_list(source + name)

    names = [name for name in dict.fromkeys(names) if now - dt.datetime.strptime(name[:14], '%Y%m%d%H%M%S').replace(tzinfo=UTC) <= BACK]
    names.sort(reverse=True)  # the latest first, should the time not be enough for all
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        found = dict(zip(names, pool.map(one, names)))
    work['missed'] = [name for name, some in found.items() if some is None]
    return [story for some in found.values() for story in some or []] if 'found' in sources else None


def apart(one, others):
    """Kilometres from a longitude and latitude to others."""
    (x, y), (east, north) = np.radians(one), np.radians(np.array(others, dtype=float).reshape(-1, 2)).T
    return 6371 * np.arccos(np.clip(np.sin(y) * np.sin(north) + np.cos(y) * np.cos(north) * np.cos(east - x), -1, 1))


def same(title):
    """What two copies of an article have in common."""
    return ' '.join(re.findall(r'\w+', title.lower())[:7])


def spread(some):
    """On how many sites something is, where many copies of the same text count for little."""
    copies = {}
    for one in some:
        copies.setdefault(same(one['title']), set()).add(one['site'])
    return min(len({one['site'] for one in some}), 2 * len(copies))


def middle(some):
    """The place that most of some stories are about. One that is named in the title counts for more, because GDELT can take a name for a place elsewhere."""
    count = {}
    for one in some:
        spot = tuple(one['place'])
        weight, number = count.get(spot, (0, 0))
        count[spot] = weight + (3 if one.get('said') else 1), number + 1
    if namesakes.ISLE in count and namesakes.AT_SEA in count:  # those that only say Hawaii are about the same island, and not about the sea
        count[namesakes.ISLE] = tuple(map(sum, zip(count[namesakes.ISLE], count.pop(namesakes.AT_SEA))))
    return max(count, key=count.get)


def common(some):
    """The kinds that some stories are about, what most of them have first, and without what only a few have beside that."""
    kinds = [kind for one in some for kind in one['kinds']]
    most = max(map(kinds.count, set(kinds)))
    return sorted({kind for kind in kinds if kinds.count(kind) >= most / 4}, key=lambda kind: (kinds.count(kind), kind), reverse=True)


def groups(some):
    """The stories that belong together, because they are about the same sort of thing at places near each other. The biggest first."""
    left, found = list(some), []
    while left:
        spots = [one['place'] for one in left]
        fits = np.array([[bool(family & set(one['kinds'])) for one in left] for family in FAMILIES])  # one story can fit several
        near = [np.flatnonzero((apart(one['place'], spots) < FAR) & fit) for i, one in enumerate(left) for fit in fits if fit[i]]
        most = max(near, key=lambda members: spread([left[i] for i in members]))
        members = [left[i] for i in most]
        found.append(members)
        left = [one for i, one in enumerate(left) if i not in set(most.tolist())]
    # What is rare is hardly ever in two places at a time. So a few stories from elsewhere are likely about the same, only misplaced, such as at
    # the place that the plane was going to. Those are left out.
    first, kept = {}, []
    for members in sorted(found, key=spread, reverse=True):
        kind, size = common(members)[0], spread(members)
        if kind in incidents.ANIMALS and not any(one['said'] for one in members):
            continue  # no title names the place, so it is a guess
        if kind not in STRANGE or size > first.setdefault(kind, 0) * ECHO.get(kind, .5):
            kept.append(members)
            first[kind] = max(first.get(kind, 0), size)
    return kept
